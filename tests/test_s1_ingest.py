import pathlib

from halleval.s1_ingest import (
    ingest, parse_references, split_body_and_references, split_sentences,
)

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "report_p01.md"
REAL = pathlib.Path(__file__).parents[1] / "test_data" / "ai_cancer_detection_report (1).md"


def test_split_separates_body_from_references():
    body, refs = split_body_and_references(FIXTURE.read_text())
    assert "## References" not in body
    assert refs.lstrip().startswith("[1]")


def test_parse_references_extracts_structured_fields():
    _, refs = split_body_and_references(FIXTURE.read_text())
    first = parse_references(refs)[0]
    assert first.ref_id == 1
    assert "Artificial intelligence in early cancer detection" in first.title
    assert first.year == 2025
    assert first.doi == "10.62019/22204z93"


def test_parse_references_handles_url_only_entries():
    refs = ('[23]G. Girish, "Breast cancer detection using deep learning," Apr. 20, 2023. '
            "[Online]. Available: https://arxiv.org/abs/2304.10386v1")
    ref = parse_references(refs)[0]
    assert ref.doi is None
    assert ref.url == "https://arxiv.org/abs/2304.10386v1"


def test_sentence_splitter_does_not_break_on_abbreviations_or_decimals():
    text = "Wu et al. reported AUC of 0.95 in the cohort [22]. A second study disagreed [13]."
    assert split_sentences(text) == [
        "Wu et al. reported AUC of 0.95 in the cohort [22].",
        "A second study disagreed [13].",
    ]


def test_sentence_captures_multi_citation_groups():
    assert len(split_sentences("Single-cancer approaches achieved 0.92-0.99 [46], [13].")) == 1


def test_ingest_on_the_real_report_matches_measured_structure():
    doc = ingest("P01", REAL, "prompt text")
    assert len(doc.references) == 51
    assert [r.ref_id for r in doc.references] == list(range(1, 52))
    cited = {rid for s in doc.sentences for rid in s.ref_ids}
    assert cited == set(range(1, 52))
    assert sum(len(s.ref_ids) for s in doc.sentences) == 169
    assert sum(1 for r in doc.references if r.doi) == 48
    assert doc.title.startswith("AI-Based Early Cancer Detection")


def test_table_of_contents_is_excluded_from_claims():
    doc = ingest("P01", REAL, "prompt text")
    toc = [s for s in doc.sentences if s.section_title.lower() == "table of contents"]
    assert toc == []
