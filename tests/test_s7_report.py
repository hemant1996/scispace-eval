from halleval.models import (
    Claim, ClaimType, ClaimVerdict, EvidenceLevel, ResolutionStatus,
    ResolvedSource, Scorecard, TaxonomyCategory, Verdict,
)
from halleval.s7_report import render_markdown

SC = Scorecard(
    report_id="P01", n_references=51, n_claims=700, n_check_worthy=680,
    fabricated_reference_rate=0.0, reference_metadata_error_rate=0.04,
    uncited_assertion_rate=0.18, citation_precision=0.62, citation_recall=0.55,
    claim_support_rate=0.62, contradiction_rate=0.03,
    hallucination_rate_strict=0.38, hallucination_rate_lenient=0.19,
    category_counts={"H3": 4, "H4": 20}, evidence_level_counts={"ABSTRACT": 200},
    provenance_findings=["[H9] Claim asserts all studies were processed, but only 90 of 357"],
)


def test_scorecard_reports_the_interval_not_a_single_number():
    md = render_markdown(SC, [], [], [])
    assert "19.0%" in md and "38.0%" in md
    assert "Citation precision (ALCE)" in md


def test_metrics_table_marks_which_numbers_carry_judge_error():
    md = render_markdown(SC, [], [], [])
    assert "Carries judge error?" in md
    fabricated = [ln for ln in md.splitlines() if "Fabricated reference rate" in ln][0]
    assert fabricated.rstrip().endswith("| no |")


def test_provenance_findings_are_surfaced():
    assert "90 of 357" in render_markdown(SC, [], [], [])


def test_audit_trail_lists_each_failing_claim_with_its_rationale():
    claim = Claim(claim_id="c1", sent_id="s", section_id="sec01",
                  text="cfDNA assays for renal cell carcinoma show promise.",
                  claim_type=ClaimType.DESCRIPTIVE, check_worthy=True, ref_ids=[22])
    verdict = ClaimVerdict(claim_id="c1", ref_id=22, verdict=Verdict.UNSUPPORTED,
                           category=TaxonomyCategory.H3,
                           rationale="Cited source is a breast-screening CNN paper.",
                           evidence_level=EvidenceLevel.ABSTRACT)
    src = ResolvedSource(ref_id=22, status=ResolutionStatus.RESOLVED,
                         canonical_title="Deep Neural Networks Improve Radiologists' Performance")
    md = render_markdown(SC, [claim], [verdict], [src])
    assert "renal cell carcinoma" in md
    assert "H3" in md and "Citation misattribution" in md
    assert "breast-screening CNN paper" in md


def test_supported_claims_are_not_in_the_failure_audit_trail():
    claim = Claim(claim_id="c9", sent_id="s", section_id="sec01", text="A supported claim.",
                  claim_type=ClaimType.DESCRIPTIVE, check_worthy=True, ref_ids=[1])
    verdict = ClaimVerdict(claim_id="c9", ref_id=1, verdict=Verdict.SUPPORTED,
                           category=TaxonomyCategory.NONE, rationale="ok",
                           quote="A supported claim", evidence_level=EvidenceLevel.ABSTRACT)
    assert "A supported claim." not in render_markdown(SC, [claim], [verdict], [])
