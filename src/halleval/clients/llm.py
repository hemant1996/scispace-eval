"""OpenAI structured-output wrapper.

Every call is cached content-addressed on (model, temperature, schema, prompt),
so re-running a stage after an unrelated code change costs nothing.
"""
from __future__ import annotations

import json

from pydantic import BaseModel

from ..config import Settings


class LLM:
    def __init__(self, settings: Settings, cache=None) -> None:
        from openai import OpenAI

        self._client = OpenAI(api_key=settings.api_key)
        self._settings = settings
        self._cache = cache

    def structured(self, prompt: str, schema: type[BaseModel], settings: Settings,
                   temperature: float | None = None, cache=None,
                   model: str | None = None, nonce: int = 0) -> BaseModel:
        temp = settings.temperature if temperature is None else temperature
        model = model or settings.model
        cache = cache if cache is not None else self._cache
        # `nonce` varies the cache key so a self-consistency pass draws fresh
        # samples instead of replaying one cached response N times.
        key = json.dumps({"m": model, "t": temp, "s": schema.__name__,
                          "p": prompt, "n": nonce})

        def call() -> dict:
            kwargs = dict(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                response_format=schema,
            )
            # Reasoning models (gpt-5 family) reject an explicit temperature; the
            # 4.x family needs it pinned to 0 for determinism. Try pinned, then fall
            # back to the model's own default rather than failing the run.
            try:
                completion = self._client.beta.chat.completions.parse(
                    temperature=temp, **kwargs
                )
            except Exception as exc:
                if "temperature" not in str(exc):
                    raise
                completion = self._client.beta.chat.completions.parse(**kwargs)

            parsed = completion.choices[0].message.parsed
            if parsed is None:
                raise RuntimeError(f"model returned no parseable {schema.__name__}")
            return parsed.model_dump(mode="json")

        payload = cache.get_or_compute(key, call) if cache else call()
        return schema.model_validate(payload)
