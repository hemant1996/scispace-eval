import pathlib

from conftest import needs_artifacts, needs_report
from halleval.models import Reference
from halleval.s1_ingest import ingest
from halleval.s2b_link_table import corpus_stats, link_table

ROOT = pathlib.Path(__file__).parents[1]
ARTIFACTS = ROOT / "test_data" / "agent_artifacts_P01"
REAL = ROOT / "test_data" / "ai_cancer_detection_report (1).md"


@needs_artifacts
@needs_report
def test_corpus_stats_match_the_measured_artifact():
    """Ground truth from spec 2.1.1 — 357 retrieved, 90 extracted (30 per table)."""
    s = corpus_stats(ARTIFACTS)
    assert s.retrieved == 357
    assert s.extracted == 90
    assert sorted(s.tables.values()) == [106, 108, 143]


@needs_artifacts
@needs_report
def test_all_doi_bearing_citations_link_to_a_table_row():
    doc = ingest("P01", REAL, "x")
    links = link_table(doc.references, ARTIFACTS)
    with_doi = [r for r in doc.references if r.doi]
    linked = [r for r in with_doi if links[r.ref_id].table]
    assert len(with_doi) == 48
    assert len(linked) == 48


@needs_artifacts
@needs_report
def test_30_of_the_linked_citations_have_populated_extraction_cells():
    """Finding C: 18 of 48 cited papers came from rows the extraction step never filled.

    Duplicate DOIs appear across the three tables, so the join must keep the first
    match rather than letting a later table overwrite it — that off-by-one is how an
    earlier hand count got 29 here instead of 30.
    """
    doc = ingest("P01", REAL, "x")
    links = link_table(doc.references, ARTIFACTS)
    with_cells = [r for r in doc.references if r.doi and links[r.ref_id].has_cells]
    assert len(with_cells) == 30


@needs_artifacts
@needs_report
def test_tables_supply_abstracts_for_nearly_every_citation():
    """The agent's own retrieved abstracts close the evidence gap the APIs leave."""
    doc = ingest("P01", REAL, "x")
    links = link_table(doc.references, ARTIFACTS)
    assert sum(1 for r in doc.references if links[r.ref_id].table_abstract) == 50


@needs_artifacts
@needs_report
def test_unlinked_reference_yields_an_empty_link():
    link = link_table([Reference(ref_id=99, raw="", title="Nothing Like This Exists")],
                      ARTIFACTS)[99]
    assert link.table is None
    assert link.has_cells is False
    assert link.table_abstract is None
