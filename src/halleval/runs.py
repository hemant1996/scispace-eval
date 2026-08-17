"""Runs as first-class, immutable artifacts.

A stage writes to data/ as its working area. A *run* is a frozen snapshot of that
working area plus the exact configuration that produced it — models, thresholds,
code revision, input files, timing. Without this an eval has no provenance: you
cannot say which model produced which number, or compare two runs, or reproduce
one. Snapshots are immutable; re-running writes a new run.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import shutil
import subprocess

from pydantic import BaseModel

from .config import ROOT, Settings

RUNS_DIR = ROOT / "runs"

STAGE_FILES = {
    "S1": "data/01_reports/{rid}.json",
    "S2": "data/02_sources/{rid}.json",
    "S3": "data/03_claims/{rid}.json",
    "S4": "data/04_evidence/{rid}.json",
    "S5": "data/05_verdicts/{rid}.json",
    "S6": "data/06_scores/{rid}.json",
}


class RunManifest(BaseModel):
    run_id: str
    report_id: str
    created_at: str
    git_sha: str | None = None
    git_dirty: bool = False

    # exact configuration that produced the numbers
    model_extract: str
    model_judge: str
    model_screen: str
    title_match_threshold: float
    corpus_claim_tolerance: float
    full_text_enabled: bool = False

    # inputs, hashed so a changed input is detectable
    input_report: str | None = None
    input_report_sha: str | None = None
    artifacts_dir: str | None = None

    # headline results, denormalized so the index needs no other file
    n_references: int | None = None
    n_claims: int | None = None
    n_judged: int | None = None
    unverified_lenient: float | None = None
    unverified_strict: float | None = None
    direct_contradiction_rate: float | None = None
    misattribution_rate: float | None = None
    fabricated_reference_rate: float | None = None
    citation_precision: float | None = None
    uncited_assertion_rate: float | None = None

    stages_present: list[str] = []
    notes: str | None = None


def _git(*args: str) -> str | None:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True,
                              text=True, timeout=10).stdout.strip() or None
    except Exception:
        return None


def _sha256(path: pathlib.Path) -> str | None:
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def next_run_id() -> str:
    RUNS_DIR.mkdir(exist_ok=True)
    existing = [int(p.name.split("-")[0]) for p in RUNS_DIR.iterdir()
                if p.is_dir() and p.name.split("-")[0].isdigit()]
    return f"{max(existing, default=0) + 1:03d}"


def snapshot(report_id: str, settings: Settings, created_at: str,
             notes: str | None = None, run_id: str | None = None) -> RunManifest:
    """Freeze the current data/ artifacts and config into runs/<run_id>/."""
    run_id = run_id or f"{next_run_id()}-{report_id}"
    out = RUNS_DIR / run_id
    out.mkdir(parents=True, exist_ok=True)

    present: list[str] = []
    for stage, tmpl in STAGE_FILES.items():
        src = ROOT / tmpl.format(rid=report_id)
        if src.exists():
            shutil.copy2(src, out / f"{stage}.json")
            present.append(stage)

    scorecard = ROOT / "reports" / f"scorecard_{report_id}.md"
    if scorecard.exists():
        shutil.copy2(scorecard, out / "scorecard.md")
        present.append("S7")

    entry_report = entry_artifacts = None
    try:
        import yaml
        suite = yaml.safe_load((ROOT / "data/00_prompts/prompt_suite.yaml").read_text())
        entry = next(p for p in suite["prompts"] if p["id"] == report_id)
        entry_report, entry_artifacts = entry.get("report_path"), entry.get("artifacts_dir")
    except Exception:
        pass

    sc = {}
    sc_path = out / "S6.json"
    if sc_path.exists():
        sc = json.loads(sc_path.read_text())

    n_judged = None
    if (out / "S5.json").exists():
        n_judged = sum(1 for v in json.loads((out / "S5.json").read_text())
                       if v.get("ref_id") is not None)

    manifest = RunManifest(
        run_id=run_id,
        report_id=report_id,
        created_at=created_at,
        git_sha=_git("rev-parse", "--short", "HEAD"),
        git_dirty=bool(_git("status", "--porcelain")),
        model_extract=settings.model_extract,
        model_judge=settings.model_judge,
        model_screen=settings.model_screen,
        title_match_threshold=settings.title_match_threshold,
        corpus_claim_tolerance=settings.corpus_claim_tolerance,
        full_text_enabled=False,
        input_report=entry_report,
        input_report_sha=_sha256(ROOT / entry_report) if entry_report else None,
        artifacts_dir=entry_artifacts,
        n_references=sc.get("n_references"),
        n_claims=sc.get("n_claims"),
        n_judged=n_judged,
        unverified_lenient=sc.get("unverified_citation_rate_lenient"),
        unverified_strict=sc.get("unverified_citation_rate_strict"),
        direct_contradiction_rate=sc.get("direct_contradiction_rate"),
        misattribution_rate=sc.get("misattribution_rate"),
        fabricated_reference_rate=sc.get("fabricated_reference_rate"),
        citation_precision=sc.get("citation_precision"),
        uncited_assertion_rate=sc.get("uncited_assertion_rate"),
        stages_present=present,
        notes=notes,
    )
    (out / "manifest.json").write_text(manifest.model_dump_json(indent=2))
    return manifest


def list_runs() -> list[RunManifest]:
    if not RUNS_DIR.exists():
        return []
    out = []
    for d in sorted(RUNS_DIR.iterdir(), reverse=True):
        m = d / "manifest.json"
        if m.exists():
            try:
                out.append(RunManifest.model_validate_json(m.read_text()))
            except Exception:
                continue
    return out


def load_run(run_id: str) -> tuple[RunManifest, pathlib.Path]:
    d = RUNS_DIR / run_id
    return RunManifest.model_validate_json((d / "manifest.json").read_text()), d
