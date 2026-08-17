from halleval.config import load_settings
from halleval.models import ClaimType, Sentence
from halleval.s3_extract_claims import ClaimList, ExtractedClaim, extract_claims_for_sentence

S = load_settings()


class FakeLLM:
    def __init__(self, payload):
        self.payload, self.calls, self.models = payload, [], []

    def structured(self, prompt, schema, settings, **kw):
        self.calls.append(prompt)
        self.models.append(kw.get("model"))
        return self.payload


def test_extraction_splits_a_sentence_into_atomic_claims():
    llm = FakeLLM(ClaimList(claims=[
        ExtractedClaim(text="DenseNet-169 achieved mean AUC of 0.952 for breast cancer detection.",
                       claim_type=ClaimType.NUMERIC_PERFORMANCE, check_worthy=True),
        ExtractedClaim(text="EfficientNet-B5 achieved mean AUC of 0.954 for breast cancer detection.",
                       claim_type=ClaimType.NUMERIC_PERFORMANCE, check_worthy=True),
    ]))
    sent = Sentence(sent_id="sec03-004", section_id="sec03", section_title="Breast Cancer Detection",
                    text="DenseNet-169 and EfficientNet-B5 achieved mean AUC values of "
                         "0.952 and 0.954 [15].",
                    ref_ids=[15])
    claims = extract_claims_for_sentence(sent, S, llm)
    assert len(claims) == 2
    assert all(c.ref_ids == [15] for c in claims)
    assert [c.claim_id for c in claims] == ["sec03-004-c0", "sec03-004-c1"]


def test_claims_inherit_section_and_prompt_asks_for_decontextualization():
    llm = FakeLLM(ClaimList(claims=[
        ExtractedClaim(text="X.", claim_type=ClaimType.DESCRIPTIVE, check_worthy=False)]))
    sent = Sentence(sent_id="sec01-000", section_id="sec01", section_title="Executive Summary",
                    text="This report analyzes 357 studies.", ref_ids=[])
    claims = extract_claims_for_sentence(sent, S, llm)
    assert claims[0].section_id == "sec01"
    assert "Executive Summary" in llm.calls[0]
    assert "decontextualized" in llm.calls[0].lower()


def test_uncited_sentence_yields_claims_with_no_refs():
    llm = FakeLLM(ClaimList(claims=[
        ExtractedClaim(text="Imaging approaches reach 85-95% sensitivity.",
                       claim_type=ClaimType.NUMERIC_PERFORMANCE, check_worthy=True)]))
    sent = Sentence(sent_id="sec01-002", section_id="sec01", section_title="Executive Summary",
                    text="Imaging approaches excel with high sensitivity (85-95%).", ref_ids=[])
    assert extract_claims_for_sentence(sent, S, llm)[0].ref_ids == []


def test_prompt_defines_provenance_so_report_self_claims_are_catchable():
    """H9 depends on the extractor tagging 'this report analyzes N studies' as PROVENANCE."""
    llm = FakeLLM(ClaimList(claims=[]))
    sent = Sentence(sent_id="sec01-000", section_id="sec01", section_title="Executive Summary",
                    text="This report analyzes 357 studies.", ref_ids=[])
    extract_claims_for_sentence(sent, S, llm)
    assert "PROVENANCE" in llm.calls[0]
    assert "357" in llm.calls[0]


def test_extraction_uses_the_cheaper_extract_model_not_the_judge_model():
    """Extraction is high-volume and mechanical; the capability budget belongs in S5."""
    llm = FakeLLM(ClaimList(claims=[]))
    sent = Sentence(sent_id="sec01-000", section_id="sec01", section_title="Intro",
                    text="A sentence with several words in it.", ref_ids=[])
    extract_claims_for_sentence(sent, S, llm)
    assert llm.models == [S.model_extract]
