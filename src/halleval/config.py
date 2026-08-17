from __future__ import annotations

import os
import pathlib

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel

ROOT = pathlib.Path(__file__).resolve().parents[2]


class Settings(BaseModel):
    model: str                 # default / fallback
    model_extract: str
    model_judge: str
    model_screen: str
    temperature: float
    self_consistency_samples: int
    self_consistency_temperature: float
    max_evidence_chars: int
    title_match_threshold: float
    title_review_threshold: float
    year_tolerance: int
    corpus_claim_tolerance: float
    data_dir: pathlib.Path
    reports_dir: pathlib.Path
    cache_dir: pathlib.Path

    @property
    def api_key(self) -> str:
        key = os.environ.get("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("OPENAI_API_KEY not set — copy .env.example to .env")
        return key


def load_settings(path: pathlib.Path | None = None) -> Settings:
    load_dotenv(ROOT / ".env")
    cfg = yaml.safe_load((path or ROOT / "config.yaml").read_text())
    models = cfg.get("models", {})
    # EVAL_MODEL, when set, overrides every stage — useful for a single-model A/B.
    override = os.environ.get("EVAL_MODEL")
    # JUDGE_MODEL swaps only the judge, so a cross-model reliability run reuses the
    # exact same extracted claims instead of confounding extraction with judging.
    judge_override = os.environ.get("JUDGE_MODEL")
    return Settings(
        model=judge_override or override or models.get("judge", "gpt-4.1"),
        model_extract=override or models.get("extract", "gpt-4.1"),
        model_judge=judge_override or override or models.get("judge", "gpt-4.1"),
        model_screen=override or models.get("screen", "gpt-4.1"),
        temperature=cfg["judge"]["temperature"],
        self_consistency_samples=cfg["judge"]["self_consistency_samples"],
        self_consistency_temperature=cfg["judge"]["self_consistency_temperature"],
        max_evidence_chars=cfg["judge"]["max_evidence_chars"],
        title_match_threshold=cfg["resolve"]["title_match_threshold"],
        title_review_threshold=cfg["resolve"]["title_review_threshold"],
        year_tolerance=cfg["resolve"]["year_tolerance"],
        corpus_claim_tolerance=cfg["provenance"]["corpus_claim_tolerance"],
        data_dir=ROOT / cfg["paths"]["data"],
        reports_dir=ROOT / cfg["paths"]["reports"],
        cache_dir=ROOT / cfg["paths"]["cache"],
    )
