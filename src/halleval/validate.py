"""Judge validation: agreement with hand labels, and self-consistency.

A judge whose accuracy is unmeasured produces numbers of unknown worth. Every
judge-derived metric in the scorecard ships alongside the kappa computed here.
"""
from __future__ import annotations

import collections
import json
import pathlib

from pydantic import BaseModel

from .models import ClaimVerdict, Verdict


class ValidationReport(BaseModel):
    n_compared: int
    kappa: float
    accuracy: float
    per_label: dict[str, dict[str, float]]
    confusion: dict[str, int]
    flip_rate: float | None = None


def cohens_kappa(a: list[str], b: list[str]) -> float:
    """Agreement corrected for chance. 1.0 = perfect, 0.0 = chance level."""
    if not a:
        return 0.0
    n = len(a)
    observed = sum(1 for x, y in zip(a, b) if x == y) / n
    ca, cb = collections.Counter(a), collections.Counter(b)
    expected = sum((ca[k] / n) * (cb[k] / n) for k in set(a) | set(b))
    return 1.0 if expected == 1.0 else (observed - expected) / (1 - expected)


def confusion_matrix(a: list[str], b: list[str]) -> dict[tuple[str, str], int]:
    return dict(collections.Counter(zip(a, b)))


def flip_rate(samples: list[list[Verdict]]) -> float:
    """Fraction of claims where repeated draws disagreed — a stability measure."""
    if not samples:
        return 0.0
    return sum(1 for s in samples if len(set(s)) > 1) / len(samples)


def validate_against_gold(gold_path: pathlib.Path,
                          verdicts: list[ClaimVerdict],
                          flips: float | None = None) -> ValidationReport:
    gold: dict[tuple[str, int | None], str] = {}
    for line in pathlib.Path(gold_path).read_text().splitlines():
        if line.strip():
            rec = json.loads(line)
            gold[(rec["claim_id"], rec["ref_id"])] = rec["label"]

    human: list[str] = []
    judge: list[str] = []
    for v in verdicts:
        key = (v.claim_id, v.ref_id)
        if key in gold:
            human.append(gold[key])
            judge.append(v.verdict.value)

    per_label: dict[str, dict[str, float]] = {}
    for label in sorted(set(human)):
        tp = sum(1 for h, j in zip(human, judge) if h == label and j == label)
        fp = sum(1 for h, j in zip(human, judge) if h != label and j == label)
        fn = sum(1 for h, j in zip(human, judge) if h == label and j != label)
        per_label[label] = {
            "precision": tp / (tp + fp) if tp + fp else 0.0,
            "recall": tp / (tp + fn) if tp + fn else 0.0,
            "support": float(tp + fn),
        }

    return ValidationReport(
        n_compared=len(human),
        kappa=cohens_kappa(human, judge),
        accuracy=sum(1 for h, j in zip(human, judge) if h == j) / len(human) if human else 0.0,
        per_label=per_label,
        confusion={f"{h}->{j}": c for (h, j), c in confusion_matrix(human, judge).items()},
        flip_rate=flips,
    )
