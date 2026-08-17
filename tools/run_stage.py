#!/usr/bin/env python3
"""Concurrent stage runner. Stages are independent per item, so they parallelize
cleanly; the on-disk cache keys are distinct per item so concurrent writes never
collide.

Usage:  PYTHONPATH=src python3 tools/run_stage.py s3 P01 [--workers 8]
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from halleval.cache import Cache  # noqa: E402
from halleval.clients.llm import LLM  # noqa: E402
from halleval.config import ROOT, load_settings  # noqa: E402
from halleval.models import Claim, Evidence, ResolvedSource  # noqa: E402
from halleval.s1_ingest import ingest  # noqa: E402
from halleval.s3_extract_claims import extract_claims_for_sentence  # noqa: E402


def _report_path(report_id: str) -> pathlib.Path:
    import yaml
    suite = yaml.safe_load((ROOT / "data/00_prompts/prompt_suite.yaml").read_text())
    entry = next(p for p in suite["prompts"] if p["id"] == report_id)
    return ROOT / entry["report_path"], entry["text"]


def run_s3(report_id: str, workers: int) -> None:
    S = load_settings()
    llm = LLM(S, Cache(S.cache_dir))
    path, prompt = _report_path(report_id)
    doc = ingest(report_id, path, prompt)
    sents = [s for s in doc.sentences if len(s.text.split()) >= 4]
    print(f"S3: {len(sents)} sentences, {workers} workers, model={S.model_extract}", flush=True)

    done = [0]

    def work(sent):
        try:
            out = extract_claims_for_sentence(sent, S, llm)
        except Exception as exc:  # keep going; a dead sentence is better than a dead run
            print(f"  !! {sent.sent_id}: {type(exc).__name__}: {str(exc)[:90]}", flush=True)
            out = []
        done[0] += 1
        if done[0] % 20 == 0:
            print(f"  ... {done[0]}/{len(sents)}", flush=True)
        return out

    with ThreadPoolExecutor(max_workers=workers) as pool:
        claims = [c for chunk in pool.map(work, sents) for c in chunk]

    out_dir = ROOT / "data/03_claims"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{report_id}.json").write_text(
        json.dumps([c.model_dump(mode="json") for c in claims], indent=2, ensure_ascii=False))
    print(f"S3 done: {len(claims)} claims -> data/03_claims/{report_id}.json", flush=True)


def run_s4(report_id: str, workers: int) -> None:
    from halleval.s4_gather_evidence import build_evidence, _fetch_full_text
    S = load_settings()
    sources = [ResolvedSource.model_validate(x) for x in
               json.loads((ROOT / f"data/02_sources/{report_id}.json").read_text())]
    print(f"S4: {len(sources)} sources, {workers} workers", flush=True)

    from halleval.s1_ingest import ingest as _ingest
    from halleval.s2b_link_table import link_table
    path, prompt = _report_path(report_id)
    import yaml
    suite = yaml.safe_load((ROOT / "data/00_prompts/prompt_suite.yaml").read_text())
    entry = next(p for p in suite["prompts"] if p["id"] == report_id)
    tabs = {}
    if entry.get("artifacts_dir"):
        doc = _ingest(report_id, path, prompt)
        links = link_table(doc.references, ROOT / entry["artifacts_dir"])
        tabs = {k: v.table_abstract for k, v in links.items()}
        print(f"  table abstracts available: {sum(1 for v in tabs.values() if v)}", flush=True)

    def work(src):
        try:
            return build_evidence(src, _fetch_full_text(src), S, tabs.get(src.ref_id))
        except Exception:
            return build_evidence(src, None, S, tabs.get(src.ref_id))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        evs = list(pool.map(work, sources))

    out_dir = ROOT / "data/04_evidence"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{report_id}.json").write_text(
        json.dumps({str(e.ref_id): e.model_dump(mode="json") for e in evs},
                   indent=2, ensure_ascii=False))
    import collections
    print("S4 levels:", collections.Counter(e.level.value for e in evs), flush=True)


def run_s5(report_id: str, workers: int) -> None:
    from halleval.s5_judge import judge_all
    S = load_settings()
    llm = LLM(S, Cache(S.cache_dir))
    claims = [Claim.model_validate(x) for x in
              json.loads((ROOT / f"data/03_claims/{report_id}.json").read_text())]
    sources = {s.ref_id: s for s in (ResolvedSource.model_validate(x) for x in
               json.loads((ROOT / f"data/02_sources/{report_id}.json").read_text()))}
    evidence = {int(k): Evidence.model_validate(v) for k, v in
                json.loads((ROOT / f"data/04_evidence/{report_id}.json").read_text()).items()}
    print(f"S5: {len(claims)} claims, {workers} workers, model={S.model_judge}", flush=True)

    verdicts = judge_all(claims, sources, evidence, S, llm, workers=workers, progress=True)

    out_dir = ROOT / "data/05_verdicts"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{report_id}.json").write_text(
        json.dumps([v.model_dump(mode="json") for v in verdicts], indent=2, ensure_ascii=False))
    import collections
    print("S5 verdicts:", collections.Counter(v.verdict.value for v in verdicts), flush=True)
    print("S5 categories:", collections.Counter(v.category.value for v in verdicts), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["s3", "s4", "s5"])
    ap.add_argument("report_id")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    {"s3": run_s3, "s4": run_s4, "s5": run_s5}[a.stage](a.report_id, a.workers)
