"""Pipeline CLI. Every stage reads and writes JSON artifacts under data/.

Stages are resumable: each writes its artifact and later stages read it, so a
re-run of S6 after changing a scoring formula costs nothing and re-runs no LLM.
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import sys

import yaml

from .cache import Cache
from .clients import crossref, openalex
from .clients.llm import LLM
from .config import ROOT, load_settings
from .models import Claim, ClaimVerdict, Evidence, ReportDoc, ResolvedSource, Scorecard
from .s1_ingest import ingest
from .s2_resolve_refs import resolve_reference
from .s2b_link_table import corpus_stats, link_table
from .s3_extract_claims import extract_claims
from .s4_gather_evidence import gather_evidence
from .s5_judge import judge_all
from .s6_score import score
from .s7_report import render_markdown

STAGES = ["S1", "S2", "S3", "S4", "S5", "S6", "S7"]


def _now() -> str:
    import datetime
    return datetime.datetime.now().isoformat(timespec="seconds")


def _fmt(x: float | None) -> str:
    return "  n/a" if x is None else f"{x:5.1%}"


DIRS = {"S1": "01_reports", "S2": "02_sources", "S3": "03_claims",
        "S4": "04_evidence", "S5": "05_verdicts", "S6": "06_scores"}


def _path(settings, stage: str, report_id: str) -> pathlib.Path:
    d = settings.data_dir / DIRS[stage]
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{report_id}.json"


def _write(path: pathlib.Path, payload) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    print(f"  wrote {path.relative_to(ROOT)}")


def _entry(report_id: str) -> dict:
    suite = yaml.safe_load((ROOT / "data/00_prompts/prompt_suite.yaml").read_text())
    for p in suite["prompts"]:
        if p["id"] == report_id:
            return p
    raise SystemExit(f"unknown report id: {report_id}")


def _artifacts_dir(report_id: str) -> pathlib.Path | None:
    d = _entry(report_id).get("artifacts_dir")
    return ROOT / d if d else None


def _load(model, settings, stage, report_id):
    raw = json.loads(_path(settings, stage, report_id).read_text())
    return [model.model_validate(x) for x in raw]


def run_stage(stage: str, report_id: str, settings, llm, workers: int = 8) -> None:
    print(f"[{stage}] {report_id}")
    entry = _entry(report_id)

    if stage == "S1":
        if not entry.get("report_path"):
            print(f"  skip — no report collected for {report_id} yet")
            return
        doc = ingest(report_id, ROOT / entry["report_path"], entry["text"])
        print(f"  {len(doc.sentences)} sentences, {len(doc.references)} references")
        _write(_path(settings, "S1", report_id), doc.model_dump(mode="json"))

    elif stage == "S2":
        doc = ReportDoc.model_validate_json(_path(settings, "S1", report_id).read_text())
        out = [resolve_reference(r, settings, [crossref, openalex]) for r in doc.references]
        print("  ", dict(collections.Counter(r.status.value for r in out)))
        _write(_path(settings, "S2", report_id), [r.model_dump(mode="json") for r in out])

    elif stage == "S3":
        doc = ReportDoc.model_validate_json(_path(settings, "S1", report_id).read_text())
        claims = extract_claims(doc, settings, llm)
        print(f"  {len(claims)} claims "
              f"({sum(1 for c in claims if c.check_worthy)} check-worthy)")
        _write(_path(settings, "S3", report_id), [c.model_dump(mode="json") for c in claims])

    elif stage == "S4":
        sources = _load(ResolvedSource, settings, "S2", report_id)
        tabs = {}
        if _artifacts_dir(report_id):
            doc = ReportDoc.model_validate_json(_path(settings, "S1", report_id).read_text())
            tabs = {k: v.table_abstract
                    for k, v in link_table(doc.references, _artifacts_dir(report_id)).items()}
        ev = gather_evidence(sources, settings, table_abstracts=tabs)
        print("  ", dict(collections.Counter(e.level.value for e in ev.values())))
        _write(_path(settings, "S4", report_id),
               {str(k): v.model_dump(mode="json") for k, v in ev.items()})

    elif stage == "S5":
        claims = _load(Claim, settings, "S3", report_id)
        sources = {s.ref_id: s for s in _load(ResolvedSource, settings, "S2", report_id)}
        evidence = {int(k): Evidence.model_validate(v) for k, v in
                    json.loads(_path(settings, "S4", report_id).read_text()).items()}
        verdicts = judge_all(claims, sources, evidence, settings, llm,
                             workers=workers, progress=True)
        print("  ", dict(collections.Counter(v.verdict.value for v in verdicts)))
        _write(_path(settings, "S5", report_id), [v.model_dump(mode="json") for v in verdicts])

    elif stage == "S6":
        claims = _load(Claim, settings, "S3", report_id)
        sources = _load(ResolvedSource, settings, "S2", report_id)
        verdicts = _load(ClaimVerdict, settings, "S5", report_id)
        corpus = extracted = None
        if _artifacts_dir(report_id):
            stats = corpus_stats(_artifacts_dir(report_id))
            corpus, extracted = stats.retrieved, stats.extracted
            print(f"   corpus: {corpus} retrieved, {extracted} extracted "
                  f"({extracted / corpus:.0%})")
        sc = score(report_id, claims, sources, verdicts, settings, corpus, extracted)
        print(f"   direct contradiction: {sc.direct_contradiction_rate:.1%}  |  "
              f"misattribution: {sc.misattribution_rate:.1%}  |  unverified: "
              f"{sc.unverified_citation_rate_lenient:.1%}–"
              f"{sc.unverified_citation_rate_strict:.1%}")
        _write(_path(settings, "S6", report_id), sc.model_dump(mode="json"))

    elif stage == "S7":
        sc = Scorecard.model_validate_json(_path(settings, "S6", report_id).read_text())
        claims = _load(Claim, settings, "S3", report_id)
        verdicts = _load(ClaimVerdict, settings, "S5", report_id)
        sources = _load(ResolvedSource, settings, "S2", report_id)
        settings.reports_dir.mkdir(parents=True, exist_ok=True)
        out = settings.reports_dir / f"scorecard_{report_id}.md"
        out.write_text(render_markdown(sc, claims, verdicts, sources))
        print(f"  wrote {out.relative_to(ROOT)}")


def rescore(run_id: str | None, settings) -> int:
    """Recompute S6/S7 inside frozen runs from their own S2/S3/S5.

    Verdicts are source data and never change. The scorecard is derived, so when a
    metric definition changes every run can be rescored without re-judging — which
    is the only way two runs stay comparable across a definition change.
    """
    from .runs import RunManifest, list_runs
    from .s2b_link_table import corpus_stats as _cs

    targets = [m.run_id for m in list_runs()] if not run_id else [run_id]
    for rid in targets:
        d = ROOT / "runs" / rid
        man = RunManifest.model_validate_json((d / "manifest.json").read_text())
        claims = [Claim.model_validate(x) for x in json.loads((d / "S3.json").read_text())]
        sources = [ResolvedSource.model_validate(x)
                   for x in json.loads((d / "S2.json").read_text())]
        verdicts = [ClaimVerdict.model_validate(x)
                    for x in json.loads((d / "S5.json").read_text())]
        corpus = extracted = None
        if man.artifacts_dir:
            st = _cs(ROOT / man.artifacts_dir)
            corpus, extracted = st.retrieved, st.extracted
        sc = score(man.report_id, claims, sources, verdicts, settings, corpus, extracted)
        (d / "S6.json").write_text(json.dumps(sc.model_dump(mode="json"), indent=2))
        (d / "scorecard.md").write_text(render_markdown(sc, claims, verdicts, sources))

        man.unverified_lenient = sc.unverified_citation_rate_lenient
        man.unverified_strict = sc.unverified_citation_rate_strict
        man.direct_contradiction_rate = sc.direct_contradiction_rate
        man.misattribution_rate = sc.misattribution_rate
        man.fabricated_reference_rate = sc.fabricated_reference_rate
        man.citation_precision = sc.citation_precision
        man.uncited_assertion_rate = sc.uncited_assertion_rate
        (d / "manifest.json").write_text(man.model_dump_json(indent=2))
        print(f"{rid}: contra={sc.direct_contradiction_rate:.1%} "
              f"misattr={sc.misattribution_rate:.1%} "
              f"unverified={sc.unverified_citation_rate_lenient:.1%}–"
              f"{sc.unverified_citation_rate_strict:.1%} "
              f"precision={sc.citation_precision:.1%}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="halleval")
    ap.add_argument("command", choices=["run", "validate", "snapshot", "runs", "rescore"])
    ap.add_argument("--report-id", help="e.g. P01; not needed for `runs`/`rescore`")
    ap.add_argument("--run-id", help="target run for `rescore`")
    ap.add_argument("--stage", help="single stage, e.g. S2")
    ap.add_argument("--all", action="store_true", help="run S1..S7")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--notes", help="free-text note recorded in the run manifest")
    ap.add_argument("--no-snapshot", action="store_true",
                    help="skip freezing this run into runs/")
    args = ap.parse_args(argv)

    settings = load_settings()

    if args.command == "rescore":
        return rescore(args.run_id, settings)

    if args.command != "runs" and not args.report_id:
        raise SystemExit("--report-id is required for this command")

    if args.command == "runs":
        from .runs import list_runs
        runs = list_runs()
        if not runs:
            print("no runs yet — try: halleval run --report-id P01 --all")
        for m in runs:
            print(f"{m.run_id:14} {m.created_at[:16]}  {m.report_id}  judge={m.model_judge:12} "
                  f"unverified={_fmt(m.unverified_lenient)}-{_fmt(m.unverified_strict)}  contra={_fmt(m.direct_contradiction_rate)}  "
                  f"claims={m.n_claims}")
        return 0

    if args.command == "snapshot":
        from .runs import snapshot
        m = snapshot(args.report_id, settings, _now(), notes=args.notes)
        print(f"snapshot -> runs/{m.run_id}  ({len(m.stages_present)} stages)")
        return 0

    if args.command == "validate":
        from .validate import validate_against_gold
        verdicts = _load(ClaimVerdict, settings, "S5", args.report_id)
        gold = ROOT / "gold/gold_labels.jsonl"
        if not gold.exists():
            raise SystemExit(f"no gold set at {gold} — see plan Task 9")
        print(json.dumps(validate_against_gold(gold, verdicts).model_dump(), indent=2))
        return 0

    stages = STAGES if args.all else [args.stage]
    if not stages or stages == [None]:
        raise SystemExit("pass --stage S1 or --all")
    needs_llm = any(s in ("S3", "S5") for s in stages)
    llm = LLM(settings, Cache(settings.cache_dir)) if needs_llm else None
    for stage in stages:
        run_stage(stage, args.report_id, settings, llm, args.workers)

    # A full pipeline run is frozen into runs/ so its numbers carry provenance.
    if args.all and not args.no_snapshot:
        from .runs import snapshot
        m = snapshot(args.report_id, settings, _now(), notes=args.notes)
        print(f"\nsnapshot -> runs/{m.run_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
