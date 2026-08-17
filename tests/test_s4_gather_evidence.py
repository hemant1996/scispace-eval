from halleval.config import load_settings
from halleval.models import EvidenceLevel, ResolutionStatus, ResolvedSource
from halleval.s4_gather_evidence import build_evidence

S = load_settings()


def test_abstract_becomes_abstract_level_evidence():
    src = ResolvedSource(ref_id=4, status=ResolutionStatus.RESOLVED,
                         abstract="Pooled sensitivity was 88% and AUC was 0.92.")
    ev = build_evidence(src, full_text=None, settings=S)
    assert ev.level is EvidenceLevel.ABSTRACT
    assert "0.92" in ev.text


def test_full_text_wins_over_abstract():
    src = ResolvedSource(ref_id=4, status=ResolutionStatus.RESOLVED, abstract="short")
    ev = build_evidence(src, full_text="a much longer body " * 50, settings=S)
    assert ev.level is EvidenceLevel.FULL_TEXT


def test_no_abstract_yields_metadata_only():
    src = ResolvedSource(ref_id=9, status=ResolutionStatus.RESOLVED,
                         canonical_title="AI in Ultrasound Imaging", abstract=None)
    ev = build_evidence(src, full_text=None, settings=S)
    assert ev.level is EvidenceLevel.METADATA_ONLY
    assert "AI in Ultrasound Imaging" in ev.text


def test_unresolved_reference_yields_no_evidence():
    src = ResolvedSource(ref_id=99, status=ResolutionStatus.NOT_FOUND)
    assert build_evidence(src, full_text=None, settings=S).level is EvidenceLevel.NONE


def test_evidence_is_truncated_to_the_configured_budget():
    src = ResolvedSource(ref_id=4, status=ResolutionStatus.RESOLVED, abstract="x" * 100)
    ev = build_evidence(src, full_text="y" * 999_999, settings=S)
    assert len(ev.text) <= S.max_evidence_chars


def test_html_tags_are_stripped_from_crossref_abstracts():
    src = ResolvedSource(ref_id=4, status=ResolutionStatus.RESOLVED,
                         abstract="<jats:p>AUC was 0.92</jats:p>")
    assert build_evidence(src, None, S).text == "AUC was 0.92"


def test_table_abstract_fills_a_gap_the_apis_left():
    """The agent's own retrieved abstract beats having no evidence at all."""
    src = ResolvedSource(ref_id=9, status=ResolutionStatus.RESOLVED,
                         canonical_title="AI in Ultrasound Imaging", abstract=None)
    ev = build_evidence(src, None, S, table_abstract="Ultrasound AI reached AUC 0.936.")
    assert ev.level is EvidenceLevel.ABSTRACT
    assert "0.936" in ev.text


def test_a_much_richer_api_abstract_still_wins_over_a_stub_table_abstract():
    src = ResolvedSource(ref_id=9, status=ResolutionStatus.RESOLVED,
                         abstract="A" * 400)
    ev = build_evidence(src, None, S, table_abstract="short stub")
    assert ev.text.startswith("A")
