import pytest
from pydantic import ValidationError

from halleval.models import (
    ClaimVerdict, EvidenceLevel, Reference, ReportDoc, Section, Sentence,
    TaxonomyCategory, Verdict,
)


def test_report_doc_roundtrips_through_json():
    doc = ReportDoc(
        report_id="P01",
        title="A Report",
        source_path="test_data/x.md",
        prompt="write a report",
        sections=[Section(section_id="s2", title="Imaging", level=2)],
        sentences=[Sentence(sent_id="s2-000", section_id="s2", section_title="Imaging",
                            text="AI achieved AUC of 0.92 [4].", ref_ids=[4])],
        references=[Reference(ref_id=4, raw="[4]Smith, ...", title="A Paper", year=2023)],
    )
    assert ReportDoc.model_validate_json(doc.model_dump_json()) == doc


def test_verdict_requires_quote_when_supported():
    with pytest.raises(ValidationError, match="quote"):
        ClaimVerdict(claim_id="c1", ref_id=4, verdict=Verdict.SUPPORTED,
                     category=TaxonomyCategory.NONE, rationale="it matches",
                     quote=None, evidence_level=EvidenceLevel.ABSTRACT)


def test_verdict_allows_missing_quote_when_unsupported():
    v = ClaimVerdict(claim_id="c1", ref_id=4, verdict=Verdict.UNSUPPORTED,
                     category=TaxonomyCategory.H4, rationale="absent",
                     quote=None, evidence_level=EvidenceLevel.ABSTRACT)
    assert v.quote is None


def test_taxonomy_has_exactly_the_ten_spec_categories():
    assert [c.value for c in TaxonomyCategory if c.value != "NONE"] == [
        "H1", "H2", "H3", "H4", "H5", "H6", "H7", "H8", "H9", "H10"
    ]
