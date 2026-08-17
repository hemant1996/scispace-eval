"""Cross-run reliability: how much does a number depend on who judged it?

A single run reports a hallucination rate. Two runs over identical claims and
evidence, differing only in judge model, report how much of that rate is a
property of the report and how much is a property of the judge. Without this an
eval has no error bar at all.
"""
from __future__ import annotations

import collections
import json

from pydantic import BaseModel

from .runs import load_run
from .validate import cohens_kappa

HALLUCINATION = {"UNSUPPORTED", "CONTRADICTED"}


class RunComparison(BaseModel):
    run_a: str
    run_b: str
    judge_a: str
    judge_b: str
    n_paired: int
    raw_agreement: float
    kappa: float
    binary_agreement: float
    binary_kappa: float
    interval_a: tuple[float, float] | None = None
    interval_b: tuple[float, float] | None = None
    disagreements: list[tuple[str, str, int]] = []

    @property
    def interval_swing(self) -> float | None:
        if not (self.interval_a and self.interval_b):
            return None
        return abs(self.interval_a[0] - self.interval_b[0])


def _interval(d) -> tuple[float, float] | None:
    p = d / "S6.json"
    if not p.exists():
        return None
    sc = json.loads(p.read_text())
    return (sc["unverified_citation_rate_lenient"], sc["unverified_citation_rate_strict"])


def compare_runs(run_a: str, run_b: str) -> RunComparison:
    ma, da = load_run(run_a)
    mb, db = load_run(run_b)

    a = {(v["claim_id"], v["ref_id"]): v["verdict"]
         for v in json.loads((da / "S5.json").read_text())}
    b = {(v["claim_id"], v["ref_id"]): v["verdict"]
         for v in json.loads((db / "S5.json").read_text())}
    keys = [k for k in a if k in b]

    A = [a[k] for k in keys]
    B = [b[k] for k in keys]
    Ab = [str(x in HALLUCINATION) for x in A]
    Bb = [str(x in HALLUCINATION) for x in B]

    disagree = [(x, y, n) for (x, y), n in collections.Counter(zip(A, B)).most_common()
                if x != y][:10]

    return RunComparison(
        run_a=run_a, run_b=run_b, judge_a=ma.model_judge, judge_b=mb.model_judge,
        n_paired=len(keys),
        raw_agreement=sum(1 for x, y in zip(A, B) if x == y) / len(keys) if keys else 0.0,
        kappa=cohens_kappa(A, B),
        binary_agreement=sum(1 for x, y in zip(Ab, Bb) if x == y) / len(keys) if keys else 0.0,
        binary_kappa=cohens_kappa(Ab, Bb),
        interval_a=_interval(da), interval_b=_interval(db),
        disagreements=disagree,
    )
