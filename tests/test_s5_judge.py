from halleval.config import load_settings
from halleval.models import (
    Claim, ClaimType, Evidence, EvidenceLevel, ResolutionStatus, ResolvedSource,
    TaxonomyCategory, Verdict,
)
from halleval.s5_judge import JudgeOutput, judge_all, judge_claim, quote_is_grounded

S = load_settings()

CLAIM = Claim(claim_id="c1", sent_id="s1", section_id="sec01",
              text="DenseNet-169 achieved mean AUC of 0.952 for breast cancer detection.",
              claim_type=ClaimType.NUMERIC_PERFORMANCE, check_worthy=True, ref_ids=[15])


class FakeLLM:
    def __init__(self, payload=None, by_schema=None):
        self.payload, self.by_schema, self.models = payload, by_schema or {}, []

    def structured(self, prompt, schema, settings, **kw):
        self.models.append(kw.get("model"))
        if schema.__name__ in self.by_schema:
            return self.by_schema[schema.__name__]
        return self.payload


def test_supported_verdict_with_a_real_quote_is_kept():
    ev = Evidence(ref_id=15, level=EvidenceLevel.ABSTRACT,
                  text="DenseNet-169 reached a mean AUC of 0.952 on digital mammograms.")
    llm = FakeLLM(JudgeOutput(verdict=Verdict.SUPPORTED, category=TaxonomyCategory.NONE,
                              rationale="stated directly", quote="mean AUC of 0.952"))
    assert judge_claim(CLAIM, 15, ev, S, llm).verdict is Verdict.SUPPORTED


def test_supported_verdict_with_a_hallucinated_quote_is_downgraded():
    """The core defence: a judge cannot claim support with a span that isn't there."""
    ev = Evidence(ref_id=15, level=EvidenceLevel.ABSTRACT,
                  text="The study evaluated several CNN architectures on mammograms.")
    llm = FakeLLM(JudgeOutput(verdict=Verdict.SUPPORTED, category=TaxonomyCategory.NONE,
                              rationale="stated directly", quote="mean AUC of 0.952"))
    v = judge_claim(CLAIM, 15, ev, S, llm)
    assert v.verdict is Verdict.INSUFFICIENT_EVIDENCE
    assert "not found in the evidence" in v.rationale


def test_quote_grounding_tolerates_whitespace_and_smart_punctuation():
    assert quote_is_grounded("mean  AUC of 0.952", "the mean AUC of 0.952 was reported")
    assert quote_is_grounded("radiologists’ performance", "Improving radiologists' performance")
    assert not quote_is_grounded("AUC of 0.99", "the mean AUC of 0.952 was reported")


def test_metadata_only_evidence_short_circuits_to_insufficient():
    ev = Evidence(ref_id=15, level=EvidenceLevel.METADATA_ONLY, text="A Paper | Journal | 2023")
    v = judge_claim(CLAIM, 15, ev, S, FakeLLM())
    assert v.verdict is Verdict.INSUFFICIENT_EVIDENCE
    assert v.evidence_level is EvidenceLevel.METADATA_ONLY


def test_missing_evidence_marks_the_reference_fabricated():
    ev = Evidence(ref_id=99, level=EvidenceLevel.NONE, text="")
    assert judge_claim(CLAIM, 99, ev, S, FakeLLM()).category is TaxonomyCategory.H1


def test_contradiction_needs_no_quote():
    ev = Evidence(ref_id=15, level=EvidenceLevel.ABSTRACT, text="DenseNet-169 reached AUC 0.71.")
    llm = FakeLLM(JudgeOutput(verdict=Verdict.CONTRADICTED, category=TaxonomyCategory.H6,
                              rationale="0.71 not 0.952", quote=None))
    v = judge_claim(CLAIM, 15, ev, S, llm)
    assert v.verdict is Verdict.CONTRADICTED
    assert v.category is TaxonomyCategory.H6


def test_uncited_claim_is_h8_and_never_reaches_the_judge():
    uncited = CLAIM.model_copy(update={"ref_ids": []})
    v = judge_claim(uncited, None, None, S, FakeLLM())
    assert v.category is TaxonomyCategory.H8
    assert v.ref_id is None


def test_judge_uses_the_stronger_judge_model():
    ev = Evidence(ref_id=15, level=EvidenceLevel.ABSTRACT, text="DenseNet-169 reached AUC 0.71.")
    llm = FakeLLM(JudgeOutput(verdict=Verdict.CONTRADICTED, category=TaxonomyCategory.H6,
                              rationale="r", quote=None))
    judge_claim(CLAIM, 15, ev, S, llm)
    assert llm.models == [S.model_judge]


def test_topical_screen_short_circuits_before_the_expensive_judge():
    """Ref [22]: breast-screening CNN paper cited for renal cell carcinoma cfDNA."""
    from halleval.s5_judge import ScreenOutput
    claim = CLAIM.model_copy(update={
        "text": "cfDNA fragmentomics assays for renal cell carcinoma show early-detection promise.",
        "ref_ids": [22]})
    src = ResolvedSource(ref_id=22, status=ResolutionStatus.RESOLVED,
                         canonical_title="Deep Neural Networks Improve Radiologists' Performance")
    ev = Evidence(ref_id=22, level=EvidenceLevel.ABSTRACT, text="A breast screening study.")
    llm = FakeLLM(by_schema={
        "ScreenOutput": ScreenOutput(same_domain=False, rationale="different domain"),
        "JudgeOutput": JudgeOutput(verdict=Verdict.SUPPORTED, category=TaxonomyCategory.NONE,
                                   rationale="should never be reached", quote="A breast"),
    })
    verdicts = judge_all([claim], {22: src}, {22: ev}, S, llm)
    assert len(verdicts) == 1
    assert verdicts[0].category is TaxonomyCategory.H3
    assert "different research domain" in verdicts[0].rationale


def test_judge_all_emits_one_verdict_per_citation_on_multi_cited_claims():
    claim = CLAIM.model_copy(update={"ref_ids": [46, 13]})
    ev = {n: Evidence(ref_id=n, level=EvidenceLevel.METADATA_ONLY, text="t") for n in (46, 13)}
    srcs = {n: ResolvedSource(ref_id=n, status=ResolutionStatus.RESOLVED) for n in (46, 13)}
    verdicts = judge_all([claim], srcs, ev, S, FakeLLM())
    assert sorted(v.ref_id for v in verdicts) == [13, 46]


def test_non_check_worthy_claims_are_skipped_entirely():
    claim = CLAIM.model_copy(update={"check_worthy": False})
    assert judge_all([claim], {}, {}, S, FakeLLM()) == []


SCREEN_CASES = [
    # (expect_same_domain, claim, cited_title) — validated against gpt-5-mini
    (False, "cfDNA fragmentomics assays for renal cell carcinoma showed early-detection promise.",
            "Deep Neural Networks Improve Radiologists' Performance in Breast Cancer Screening"),
    (False, "Fate-AI achieved AUC 0.973 for colon cancer using circulating DNA fragmentomics.",
            "Artificial Intelligence in Ultrasound Imaging: Current Research and Applications"),
    (True, "Multi-modal approaches increase complexity in data integration.",
           "Systematic Review: Comparing AI-Based Algorithms and Radiologists in Lung Nodules"),
    (True, "Cost-effectiveness analyses inform resource allocation in constrained settings.",
           "Early Cancer Detection Using Deep Learning and Medical Imaging: A Survey"),
    (True, "Attention mechanisms enhance clinical trust in models.",
           "The use of AI tools in cancer detection compared to traditional imaging"),
]


def test_screen_prompt_encodes_the_false_positive_guardrails():
    """The first screen flagged 128 misattributions; most were generic discussion
    claims, not real domain clashes. The prompt must name that failure explicitly."""
    from halleval.s5_judge import SCREEN_PROMPT
    lowered = SCREEN_PROMPT.lower()
    assert "default to same_domain=true" in lowered
    assert "review" in lowered and "survey" in lowered
    assert "uncertainty is not mismatch" in lowered
    assert "renal cell carcinoma" in lowered  # the worked positive example


def test_screen_cases_are_documented_for_regression():
    assert sum(1 for e, _, _ in SCREEN_CASES if not e) == 2
    assert sum(1 for e, _, _ in SCREEN_CASES if e) == 3


def test_judge_prompt_v2_fixes_the_diagnosed_failure_modes():
    """Validation showed two specific errors; the prompt must address each by name.

    gpt-5 was hyper-literal (demanding restatement, not entailment) and the quote gate
    made UNSUPPORTED the cheap default. gpt-4.1 called CONTRADICTED on mere absence.
    """
    from halleval.s5_judge import JUDGE_PROMPT
    p = JUDGE_PROMPT.lower()
    assert "entailment, not word-matching" in p          # literalism
    assert "non-invasive" in p                            # worked inference example
    assert "symmetric on purpose" in p                    # quote-cost asymmetry
    assert "closest relevant span" in p                   # UNSUPPORTED must also cite
    assert "is not contradiction" in p                    # absence != contradiction
    assert "partially_supported, not unsupported" in p    # synthesis handling
