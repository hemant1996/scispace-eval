from halleval.config import load_settings
from halleval.models import EvidenceLevel, ResolutionStatus, ResolvedSource
from halleval.s4_gather_evidence import build_evidence

S = load_settings()

# Varied prose: the chrome detector keys on low lexical diversity, so filler built
# by repeating one sentence would (correctly) trip it.
LONG_PROSE = " ".join(
    f"In cohort {i} the model reached an AUC of 0.9{i:02d} across {i * 37} patients "
    f"recruited at {i} centres, with sensitivity {60 + i}% and specificity {70 + i}%."
    for i in range(1, 40)
)


def test_abstract_becomes_abstract_level_evidence():
    src = ResolvedSource(ref_id=4, status=ResolutionStatus.RESOLVED,
                         abstract="Pooled sensitivity was 88% and AUC was 0.92.")
    ev = build_evidence(src, full_text=None, settings=S)
    assert ev.level is EvidenceLevel.ABSTRACT
    assert "0.92" in ev.text


def test_full_text_wins_over_abstract():
    src = ResolvedSource(ref_id=4, status=ResolutionStatus.RESOLVED, abstract="short")
    ev = build_evidence(src, full_text=LONG_PROSE, settings=S)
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


def test_pdf_binary_is_rejected_and_falls_back_to_the_abstract():
    """6 of 16 full-text fetches came back as raw PDF; judging against that
    produced confident UNSUPPORTED verdicts and silently inflated the rate."""
    src = ResolvedSource(ref_id=6, status=ResolutionStatus.RESOLVED,
                         abstract="Pooled AUC was 0.94.")
    ev = build_evidence(src, full_text="%PDF-1.4 %\xd0\xd4\xc5\xd8 236 0 obj > endobj xref", settings=S)
    assert ev.level is EvidenceLevel.ABSTRACT
    assert "0.94" in ev.text


def test_high_byte_noise_is_treated_as_binary():
    from halleval.s4_gather_evidence import looks_binary
    assert looks_binary("\x00\x01\x02 garbage \x7f\x08" * 60)
    assert not looks_binary("A perfectly ordinary abstract about AUC of 0.92.")


def test_binary_with_no_abstract_degrades_to_metadata_only_not_full_text():
    src = ResolvedSource(ref_id=6, status=ResolutionStatus.RESOLVED,
                         canonical_title="A Paper", abstract=None)
    ev = build_evidence(src, full_text="%PDF-1.4 stream", settings=S)
    assert ev.level is EvidenceLevel.METADATA_ONLY


def test_html_page_chrome_is_rejected_and_falls_back_to_the_abstract():
    """Refs [50] and [23] returned nav/JS/CSS, not article text — judging a claim
    against page furniture is the same silent inflation as judging against binary."""
    src = ResolvedSource(ref_id=50, status=ResolutionStatus.RESOLVED,
                         abstract="Multimodal cfDNA analysis reached 72.4% sensitivity.")
    chrome = ("<html><head><style>@charset \"UTF-8\";@font-face{}</style>"
              "<script>document.querySelector('html').classList.add('js');</script></head>"
              "<body><nav>Skip to main content Search Submit Donate Log in</nav>"
              "<a>Advanced search</a></body></html>") * 8
    ev = build_evidence(src, full_text=chrome, settings=S)
    assert ev.level is EvidenceLevel.ABSTRACT
    assert "72.4%" in ev.text


def test_real_article_prose_is_not_mistaken_for_chrome():
    from halleval.s4_gather_evidence import looks_like_page_chrome
    assert not looks_like_page_chrome(LONG_PROSE)


def test_script_and_style_bodies_are_stripped_not_just_tags():
    from halleval.s4_gather_evidence import _clean
    assert "alert" not in _clean("<p>Real text</p><script>alert('x')</script>")
