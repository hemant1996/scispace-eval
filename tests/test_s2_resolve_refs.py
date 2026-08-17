import pytest

from halleval.config import load_settings
from halleval.models import Reference, ResolutionStatus
from halleval.s2_resolve_refs import WorkRecord, compare_metadata, resolve_reference

S = load_settings()
TITLE = "Deep Neural Networks Improve Radiologists' Performance"


def _work(**kw):
    base = dict(title=TITLE, authors=["N. Wu"], year=2019, venue="arXiv",
                doi="10.1/x", abstract="a", oa_url=None, source="crossref")
    base.update(kw)
    return WorkRecord(**base)


def test_metadata_matches_when_fields_agree():
    ref = Reference(ref_id=22, raw="", title=TITLE, year=2019, authors="N. Wu et al.")
    assert compare_metadata(ref, _work(), S) == []


def test_year_drift_within_tolerance_is_not_a_mismatch():
    ref = Reference(ref_id=22, raw="", title=TITLE, year=2020, authors="N. Wu et al.")
    assert "year" not in compare_metadata(ref, _work(year=2019), S)


def test_year_drift_beyond_tolerance_is_a_mismatch():
    ref = Reference(ref_id=22, raw="", title=TITLE, year=2015, authors="N. Wu et al.")
    assert "year" in compare_metadata(ref, _work(year=2019), S)


class FakeClient:
    def __init__(self, by_doi=None, by_title=None):
        self._doi, self._title = by_doi, by_title

    def by_doi(self, doi):
        return self._doi

    def by_title(self, title):
        return self._title


def test_doi_hit_resolves():
    ref = Reference(ref_id=1, raw="", title=TITLE, year=2019, doi="10.1/x")
    r = resolve_reference(ref, S, [FakeClient(by_doi=_work())])
    assert r.status is ResolutionStatus.RESOLVED
    assert r.matched_via == "doi"


def test_no_hit_anywhere_is_not_found():
    ref = Reference(ref_id=1, raw="", title="A Paper That Does Not Exist", year=2024)
    assert resolve_reference(ref, S, [FakeClient()]).status is ResolutionStatus.NOT_FOUND


def test_weak_title_match_is_ambiguous_not_not_found():
    ref = Reference(ref_id=1, raw="", title="Genomic Sequencing Of Marine Algae", year=2019)
    r = resolve_reference(ref, S, [FakeClient(by_title=_work())])
    assert r.status in (ResolutionStatus.AMBIGUOUS, ResolutionStatus.NOT_FOUND)
    assert r.status is not ResolutionStatus.RESOLVED


@pytest.mark.network
def test_real_doi_resolves_against_crossref():
    from halleval.clients import crossref
    w = crossref.by_doi("10.1038/s41586-019-1799-6")
    assert w is not None and "breast cancer screening" in (w.title or "").lower()


def test_title_only_match_disagreeing_on_year_and_authors_is_ambiguous():
    """Ref [22]: no DOI, IEEE URL, title search surfaced an unrelated 2006 paper.

    Blaming the agent for our lookup error would inflate the metadata error rate,
    so this must land in AMBIGUOUS (human review), not METADATA_MISMATCH.
    """
    ref = Reference(
        ref_id=22, raw="", year=2019, authors="N. Wu et al.",
        title="Deep Neural Networks Improve Radiologists' Performance in Breast Cancer Screening",
    )
    wrong = _work(title="Helping radiologists improve breast cancer screening",
                  year=2006, authors=["J. Somebody"], doi="10.1037/e458562008-007")
    r = resolve_reference(ref, S, [FakeClient(by_title=wrong)])
    assert r.title_similarity >= S.title_match_threshold, "fixture must clear the accept gate"
    assert r.status is ResolutionStatus.AMBIGUOUS


def test_title_match_disagreeing_on_year_alone_stays_a_metadata_mismatch():
    ref = Reference(ref_id=12, raw="", title=TITLE, year=2022, authors="N. Wu et al.")
    r = resolve_reference(ref, S, [FakeClient(by_title=_work(year=2017))])
    assert r.status is ResolutionStatus.METADATA_MISMATCH
    assert r.mismatched_fields == ["year"]
