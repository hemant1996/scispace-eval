"""Content-addressed on-disk cache.

Every network and LLM response passes through here, so a re-run of any stage
reproduces byte-identical results without re-billing or re-fetching.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
from typing import Any, Callable


class Cache:
    def __init__(self, root: pathlib.Path) -> None:
        self.root = pathlib.Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> pathlib.Path:
        return self.root / f"{hashlib.sha256(key.encode()).hexdigest()[:32]}.json"

    def get_or_compute(self, key: str, fn: Callable[[], Any]) -> Any:
        p = self._path(key)
        if p.exists():
            return json.loads(p.read_text())["value"]
        value = fn()
        p.write_text(json.dumps({"key": key, "value": value}, ensure_ascii=False))
        return value
