from halleval.config import load_settings
from halleval.models import (
    Claim, ClaimType, ClaimVerdict, EvidenceLevel, ResolutionStatus,
    ResolvedSource, TaxonomyCategory, Verdict,
)
from halleval.models import ClaimOutcome
from halleval.s6_score import check_provenance_claims, roll_up, score

S = load_settings()


def _claim(cid, refs, worthy=True, ctype=ClaimType.NUMERIC_PERFORMANCE, text="x"):
    return Claim(claim_id=cid, sent_id="s", section_id="sec01", text=text,
                 claim_type=ctype, check_worthy=worthy, ref_ids=refs)


def _v(cid, verdict, cat=TaxonomyCategory.NONE, ref=1):
    needs_quote = verdict in (Verdict.SUPPORTED, Verdict.PARTIALLY_SUPPORTED)
    return ClaimVerdict(claim_id=cid, ref_id=ref, verdict=verdict, category=cat,
                        rationale="r", quote="q" if needs_quote else None,
                        evidence_level=EvidenceLevel.ABSTRACT)


def _srcs(n=1, **kw):
    return [ResolvedSource(ref_id=i, status=ResolutionStatus.RESOLVED, **kw)
            for i in range(1, n + 1)]


def test_fabricated_and_metadata_rates_come_from_resolution_status():
    sources = [
        ResolvedSource(ref_id=1, status=ResolutionStatus.RESOLVED),
        ResolvedSource(ref_id=2, status=ResolutionStatus.NOT_FOUND),
        ResolvedSource(ref_id=3, status=ResolutionStatus.METADATA_MISMATCH,
                       mismatched_fields=["year"]),
        ResolvedSource(ref_id=4, status=ResolutionStatus.RESOLVED),
    ]
    sc = score("P01", [_claim("c1", [1])], sources, [_v("c1", Verdict.SUPPORTED)], S)
    assert sc.fabricated_reference_rate == 0.25          # 1 of 4
    assert sc.reference_metadata_error_rate == 1 / 3     # 1 of 3 resolved


def test_roll_up_collapses_citations_to_one_claim_outcome():
    """A claim citing 4 papers asserts they collectively support it; one supporting
    citation verifies the claim rather than three 'failures' outvoting it."""
    vs = [_v("c1", Verdict.UNSUPPORTED, TaxonomyCategory.H4, ref=1),
          _v("c1", Verdict.UNSUPPORTED, TaxonomyCategory.H4, ref=2),
          _v("c1", Verdict.SUPPORTED, ref=3)]
    assert roll_up(vs) is ClaimOutcome.VERIFIED


def test_roll_up_contradiction_beats_unverified():
    vs = [_v("c1", Verdict.UNSUPPORTED, TaxonomyCategory.H4, ref=1),
          _v("c1", Verdict.CONTRADICTED, TaxonomyCategory.H5, ref=2)]
    assert roll_up(vs) is ClaimOutcome.CONTRADICTED


def test_roll_up_all_offtopic_is_misattributed():
    vs = [_v("c1", Verdict.UNSUPPORTED, TaxonomyCategory.H3, ref=1),
          _v("c1", Verdict.UNSUPPORTED, TaxonomyCategory.H3, ref=2)]
    assert roll_up(vs) is ClaimOutcome.MISATTRIBUTED


def test_roll_up_all_insufficient_is_no_evidence():
    vs = [_v("c1", Verdict.INSUFFICIENT_EVIDENCE, ref=1)]
    assert roll_up(vs) is ClaimOutcome.NO_EVIDENCE


def test_unverified_is_not_contradiction():
    """The whole point of the rename: these must be separate numbers.

    Three claims nothing supports, one claim a source actively denies. Reporting
    75% as a 'hallucination rate' would conflate 'we could not confirm this' with
    'the source says otherwise'.
    """
    claims = [_claim(f"c{i}", [1]) for i in range(1, 5)]
    verdicts = [_v("c1", Verdict.UNSUPPORTED, TaxonomyCategory.H4),
                _v("c2", Verdict.UNSUPPORTED, TaxonomyCategory.H4),
                _v("c3", Verdict.UNSUPPORTED, TaxonomyCategory.H4),
                _v("c4", Verdict.CONTRADICTED, TaxonomyCategory.H5)]
    sc = score("P01", claims, _srcs(), verdicts, S)
    assert sc.unverified_citation_rate_lenient == 1.0
    assert sc.contradiction_rate == 0.25
    assert sc.direct_contradiction_rate == 0.25


def test_claim_level_unit_does_not_multi_count_a_single_assertion():
    """Row-level scoring punished one assertion once per citation; claim-level does not."""
    claims = [_claim("c1", [1, 2, 3, 4])]
    verdicts = [_v("c1", Verdict.SUPPORTED, ref=1),
                _v("c1", Verdict.UNSUPPORTED, TaxonomyCategory.H4, ref=2),
                _v("c1", Verdict.UNSUPPORTED, TaxonomyCategory.H4, ref=3),
                _v("c1", Verdict.UNSUPPORTED, TaxonomyCategory.H4, ref=4)]
    sc = score("P01", claims, _srcs(4), verdicts, S)
    assert sc.verified_rate == 1.0                       # one claim, and it is verified
    assert sc.unverified_citation_rate_lenient == 0.0
    assert sc.unverified_rate_row_level == 0.75          # the old view, kept for contrast


def test_misattribution_is_reported_separately_from_unverified():
    claims = [_claim("c1", [1]), _claim("c2", [1])]
    verdicts = [_v("c1", Verdict.UNSUPPORTED, TaxonomyCategory.H3),
                _v("c2", Verdict.UNSUPPORTED, TaxonomyCategory.H4)]
    sc = score("P01", claims, _srcs(), verdicts, S)
    assert sc.misattribution_rate == 0.5
    assert sc.claim_outcome_counts["MISATTRIBUTED"] == 1
    assert sc.claim_outcome_counts["UNVERIFIED"] == 1


def test_citation_precision_and_recall():
    claims = [_claim("c1", [1]), _claim("c2", [1]), _claim("c3", [])]
    verdicts = [_v("c1", Verdict.SUPPORTED),
                _v("c2", Verdict.UNSUPPORTED, TaxonomyCategory.H4),
                _v("c3", Verdict.UNSUPPORTED, TaxonomyCategory.H8, ref=None)]
    sc = score("P01", claims, _srcs(), verdicts, S)
    assert sc.citation_precision == 0.5      # 1 of 2 cited claims verified
    assert sc.citation_recall == 1 / 3       # 1 of 3 check-worthy verified by a citation
    assert sc.uncited_assertion_rate == 1 / 3


def test_insufficient_evidence_drives_the_strict_lenient_gap():
    claims = [_claim(f"c{i}", [1]) for i in range(1, 5)]
    verdicts = [_v("c1", Verdict.SUPPORTED),
                _v("c2", Verdict.UNSUPPORTED, TaxonomyCategory.H4),
                _v("c3", Verdict.INSUFFICIENT_EVIDENCE),
                _v("c4", Verdict.INSUFFICIENT_EVIDENCE)]
    sc = score("P01", claims, _srcs(), verdicts, S)
    assert sc.unverified_citation_rate_lenient == 0.25   # only the UNSUPPORTED one
    assert sc.unverified_citation_rate_strict == 0.75    # plus both NO_EVIDENCE
    assert sc.unverified_citation_rate_strict > sc.unverified_citation_rate_lenient


def test_uncited_h8_verdicts_are_excluded_from_the_judged_denominator():
    """H8 is deterministic, not judged — counting it would contaminate judge metrics."""
    claims = [_claim("c1", [1]), _claim("c2", [])]
    verdicts = [_v("c1", Verdict.SUPPORTED),
                _v("c2", Verdict.UNSUPPORTED, TaxonomyCategory.H8, ref=None)]
    sc = score("P01", claims, _srcs(), verdicts, S)
    assert sc.verified_rate == 1.0
    assert sc.unverified_citation_rate_lenient == 0.0


def test_non_check_worthy_claims_are_excluded_from_denominators():
    claims = [_claim("c1", [1]), _claim("c2", [], worthy=False, ctype=ClaimType.BACKGROUND)]
    sc = score("P01", claims, _srcs(), [_v("c1", Verdict.SUPPORTED)], S)
    assert sc.n_check_worthy == 1
    assert sc.uncited_assertion_rate == 0.0


def test_provenance_357_is_fabrication_against_the_bibliography_but_fine_against_the_corpus():
    """The corrected Finding B: the baseline you choose decides whether this is a defect."""
    claims = [_claim("c1", [], ctype=ClaimType.PROVENANCE,
                     text="This report analyzes 357 studies across three domains.")]
    sources = _srcs(51)
    assert len(check_provenance_claims(claims, sources, S)) == 1
    assert check_provenance_claims(claims, sources, S, corpus_size=357) == []


def test_all_studies_evaluated_is_flagged_when_extraction_covered_a_subset():
    claims = [_claim("c1", [30, 31], ctype=ClaimType.PROVENANCE,
                     text="All studies were evaluated for their methodological rigor.")]
    findings = check_provenance_claims(claims, _srcs(51), S,
                                       corpus_size=357, extracted_size=90)
    assert len(findings) == 1
    assert "90 of 357" in findings[0]


def test_all_studies_evaluated_is_not_flagged_at_full_coverage():
    claims = [_claim("c1", [], ctype=ClaimType.PROVENANCE,
                     text="All studies were evaluated for methodological rigor.")]
    assert check_provenance_claims(claims, _srcs(51), S,
                                   corpus_size=357, extracted_size=357) == []


def test_provenance_claim_within_tolerance_is_not_flagged():
    claims = [_claim("c1", [], ctype=ClaimType.PROVENANCE,
                     text="This report reviews 50 studies.")]
    assert check_provenance_claims(claims, _srcs(51), S) == []


def test_scorecard_slices_by_claim_type():
    """Generic editorial claims and specific numeric claims fail for different
    reasons; a blended rate hides which one the team should fix."""
    claims = [_claim("c1", [1], ctype=ClaimType.NUMERIC_PERFORMANCE),
              _claim("c2", [1], ctype=ClaimType.NUMERIC_PERFORMANCE),
              _claim("c3", [1], ctype=ClaimType.CAUSAL)]
    verdicts = [_v("c1", Verdict.SUPPORTED), _v("c2", Verdict.SUPPORTED),
                _v("c3", Verdict.UNSUPPORTED, TaxonomyCategory.H4)]
    sc = score("P01", claims, _srcs(), verdicts, S)
    assert sc.by_claim_type["NUMERIC_PERFORMANCE"]["support_rate"] == 1.0
    assert sc.by_claim_type["CAUSAL"]["support_rate"] == 0.0
    assert sc.by_claim_type["NUMERIC_PERFORMANCE"]["n"] == 2.0


def test_scorecard_records_corpus_coverage():
    sc = score("P01", [_claim("c1", [1])], _srcs(), [_v("c1", Verdict.SUPPORTED)], S,
               corpus_size=357, extracted_size=90)
    assert sc.corpus_retrieved == 357
    assert sc.corpus_extracted == 90
