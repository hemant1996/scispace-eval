import json

from halleval.models import ClaimVerdict, EvidenceLevel, TaxonomyCategory, Verdict
from halleval.validate import cohens_kappa, confusion_matrix, flip_rate, validate_against_gold


def test_perfect_agreement_is_kappa_one():
    labels = ["SUPPORTED", "UNSUPPORTED", "SUPPORTED", "CONTRADICTED"]
    assert cohens_kappa(labels, list(labels)) == 1.0


def test_chance_level_agreement_is_near_zero():
    a = ["SUPPORTED", "UNSUPPORTED"] * 10
    b = ["SUPPORTED", "UNSUPPORTED", "UNSUPPORTED", "SUPPORTED"] * 5
    assert abs(cohens_kappa(a, b)) < 0.3


def test_confusion_matrix_counts_disagreements():
    cm = confusion_matrix(["SUPPORTED", "SUPPORTED"], ["SUPPORTED", "UNSUPPORTED"])
    assert cm[("SUPPORTED", "SUPPORTED")] == 1
    assert cm[("SUPPORTED", "UNSUPPORTED")] == 1


def test_flip_rate_counts_non_unanimous_claims():
    samples = [
        [Verdict.SUPPORTED, Verdict.SUPPORTED, Verdict.SUPPORTED],
        [Verdict.SUPPORTED, Verdict.UNSUPPORTED, Verdict.SUPPORTED],
    ]
    assert flip_rate(samples) == 0.5


def test_validation_reports_kappa_against_gold(tmp_path):
    gold = tmp_path / "gold.jsonl"
    gold.write_text("\n".join(json.dumps(r) for r in [
        {"claim_id": "c1", "ref_id": 1, "label": "SUPPORTED"},
        {"claim_id": "c2", "ref_id": 1, "label": "UNSUPPORTED"},
    ]))
    verdicts = [
        ClaimVerdict(claim_id="c1", ref_id=1, verdict=Verdict.SUPPORTED,
                     category=TaxonomyCategory.NONE, rationale="r", quote="q",
                     evidence_level=EvidenceLevel.ABSTRACT),
        ClaimVerdict(claim_id="c2", ref_id=1, verdict=Verdict.UNSUPPORTED,
                     category=TaxonomyCategory.H4, rationale="r",
                     evidence_level=EvidenceLevel.ABSTRACT),
    ]
    report = validate_against_gold(gold, verdicts)
    assert report.n_compared == 2
    assert report.kappa == 1.0
    assert report.per_label["SUPPORTED"]["recall"] == 1.0


def test_a_judge_that_says_supported_to_everything_scores_zero_kappa(tmp_path):
    """The failure this guards against: a judge that agrees with all fluent prose."""
    gold = tmp_path / "gold.jsonl"
    gold.write_text("\n".join(json.dumps(
        {"claim_id": f"c{i}", "ref_id": 1,
         "label": "SUPPORTED" if i % 2 else "UNSUPPORTED"}) for i in range(10)))
    verdicts = [ClaimVerdict(claim_id=f"c{i}", ref_id=1, verdict=Verdict.SUPPORTED,
                             category=TaxonomyCategory.NONE, rationale="r", quote="q",
                             evidence_level=EvidenceLevel.ABSTRACT) for i in range(10)]
    assert validate_against_gold(gold, verdicts).kappa == 0.0
