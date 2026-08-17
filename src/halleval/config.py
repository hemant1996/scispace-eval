from __future__ import annotations

import os
import pathlib

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel

ROOT = pathlib.Path(__file__).resolve().parents[2]


class Settings(BaseModel):
    model: str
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
    return Settings(
        model=os.environ.get("EVAL_MODEL", "gpt-4.1"),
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
