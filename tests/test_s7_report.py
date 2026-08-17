from halleval.models import (
    Claim, ClaimType, ClaimVerdict, EvidenceLevel, ResolutionStatus,
    ResolvedSource, Scorecard, TaxonomyCategory, Verdict,
)
from halleval.s7_report import render_markdown

SC = Scorecard(
    report_id="P01", n_references=51, n_claims=700, n_check_worthy=680,
    fabricated_reference_rate=0.0, reference_metadata_error_rate=0.04,
    contradiction_rate=0.02, numeric_distortion_rate=0.01,
    direct_contradiction_rate=0.03, misattribution_rate=0.16,
    uncited_assertion_rate=0.18, citation_precision=0.27, citation_recall=0.20,
    verified_rate=0.27, unverified_citation_rate_lenient=0.475,
    unverified_citation_rate_strict=0.735, unverified_rate_row_level=0.606,
    claim_outcome_counts={"UNVERIFIED": 200, "VERIFIED": 132},
    category_counts={"H3": 4, "H4": 20}, evidence_level_counts={"ABSTRACT": 200},
    provenance_findings=["[H9] Claim asserts all studies were processed, but only 90 of 357"],
)


def test_scorecard_reports_the_interval_not_a_single_number():
    md = render_markdown(SC, [], [], [])
    assert "47.5%" in md and "73.5%" in md
    assert "Citation precision (ALCE)" in md


def test_fabrication_and_verification_are_separate_sections():
    """The rename's whole purpose: 3% contradiction must not read as 47% fabrication."""
    md = render_markdown(SC, [], [], [])
    assert "Tier 1 — Fabrication signals" in md
    assert "Tier 3 — Verification coverage" in md
    assert md.index("Tier 1") < md.index("Tier 3")
    assert "not a fabrication measure" in md.lower()
    assert "3.0%" in md          # direct contradiction
    assert "47.5%" in md         # unverified — a different number in a different section


def test_row_level_number_is_shown_only_as_contrast():
    md = render_markdown(SC, [], [], [])
    i = md.index("60.6%")
    assert "For contrast" in md[max(0, i - 300):i]


def test_metrics_tables_mark_which_numbers_carry_judge_error():
    md = render_markdown(SC, [], [], [])
    assert "Judge error?" in md
    fabricated = [ln for ln in md.splitlines() if "Fabricated references" in ln][0]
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
