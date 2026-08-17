#!/usr/bin/env python3
"""Sample a stratified gold set for hand labelling.

Stratifies across verdict buckets so rare labels (CONTRADICTED, H3) are actually
represented — a random sample would be dominated by whatever the judge says most.

The `judge_said` field is written to a SEPARATE file that the labeller should not
open until after labelling. Anchoring your labels to the judge's would make the
resulting kappa meaningless.

Usage:  PYTHONPATH=src python3 tools/make_gold_template.py P01 --n 40
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import random
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("report_id")
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--seed", type=int, default=17)
    a = ap.parse_args()

    claims = {c["claim_id"]: c for c in
              json.loads((ROOT / f"data/03_claims/{a.report_id}.json").read_text())}
    verdicts = json.loads((ROOT / f"data/05_verdicts/{a.report_id}.json").read_text())
    evidence = json.loads((ROOT / f"data/04_evidence/{a.report_id}.json").read_text())

    buckets: dict[str, list] = collections.defaultdict(list)
    for v in verdicts:
        buckets[v["verdict"]].append(v)

    rng = random.Random(a.seed)
    per = max(1, a.n // max(1, len(buckets)))
    sample = []
    for label in sorted(buckets):
        pool = buckets[label]
        sample.extend(rng.sample(pool, min(per, len(pool))))
    rng.shuffle(sample)
    sample = sample[: a.n]

    gold_dir = ROOT / "gold"
    gold_dir.mkdir(exist_ok=True)

    with (gold_dir / "gold_labels_TODO.jsonl").open("w") as f:
        for v in sample:
            claim = claims.get(v["claim_id"], {})
            ev = evidence.get(str(v["ref_id"]), {})
            f.write(json.dumps({
                "claim_id": v["claim_id"],
                "ref_id": v["ref_id"],
                "claim_text": claim.get("text"),
                "cited_ref": v["ref_id"],
                "evidence_level": v["evidence_level"],
                "evidence": (ev.get("text") or "")[:1500],
                "label": "FILL_ME",
            }, ensure_ascii=False) + "\n")

    with (gold_dir / "_judge_said_DO_NOT_OPEN_UNTIL_LABELLED.jsonl").open("w") as f:
        for v in sample:
            f.write(json.dumps({"claim_id": v["claim_id"], "ref_id": v["ref_id"],
                                "judge_said": v["verdict"],
                                "category": v["category"]}) + "\n")

    print(f"wrote {len(sample)} rows -> gold/gold_labels_TODO.jsonl")
    print("strata:", dict(collections.Counter(v['verdict'] for v in sample)))
    print("\nLabel each row's `label` field with one of:")
    print("  SUPPORTED PARTIALLY_SUPPORTED UNSUPPORTED CONTRADICTED INSUFFICIENT_EVIDENCE")
    print("Then save as gold/gold_labels.jsonl and run:")
    print(f"  PYTHONPATH=src python3 -m halleval.cli validate --report-id {a.report_id}")


if __name__ == "__main__":
    main()
