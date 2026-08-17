"""S2 — resolve bibliography entries against scholarly indexes.

Fully deterministic: no LLM, no judgement. This stage produces the numbers that
carry no judge error, so it is the one that must not be wrong. A false NOT_FOUND
would overstate the fabrication rate, which is the most damaging error this eval
could make — hence three lookup strategies and an explicit AMBIGUOUS band that
routes weak matches to human review instead of silently accepting or rejecting.
"""
from __future__ import annotations

import re

from rapidfuzz import fuzz

from .clients.crossref import WorkRecord
from .config import Settings
from .models import Reference, ResolutionStatus, ResolvedSource

__all__ = ["WorkRecord", "compare_metadata", "resolve_reference", "title_similarity"]


def _norm(s: str | None) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", (s or "").lower()).split())


def title_similarity(a: str | None, b: str | None) -> float:
    if not a or not b:
        return 0.0
    return fuzz.token_set_ratio(_norm(a), _norm(b))


def _surname(author_field: str | None) -> str:
    first = re.split(r",| and ", author_field or "")[0]
    tokens = _norm(first).replace("et al", "").split()
    return tokens[-1] if tokens else ""


def compare_metadata(ref: Reference, work: WorkRecord, settings: Settings) -> list[str]:
    """Names of bibliographic fields that disagree with the canonical record."""
    bad: list[str] = []
    if title_similarity(ref.title, work.title) < settings.title_match_threshold:
        bad.append("title")
    if ref.year and work.year and abs(ref.year - work.year) > settings.year_tolerance:
        bad.append("year")
    surname = _surname(ref.authors)
    if surname and work.authors and not any(surname in _norm(a) for a in work.authors):
        bad.append("authors")
    if ref.doi and work.doi and ref.doi.lower() != work.doi.lower():
        bad.append("doi")
    return bad


def _build(ref: Reference, work: WorkRecord, via: str, sim: float,
           settings: Settings) -> ResolvedSource:
    bad = compare_metadata(ref, work, settings)
    return ResolvedSource(
        ref_id=ref.ref_id,
        status=ResolutionStatus.METADATA_MISMATCH if bad else ResolutionStatus.RESOLVED,
        matched_via=via,
        title_similarity=sim,
        mismatched_fields=bad,
        canonical_title=work.title,
        canonical_authors=work.authors,
        canonical_year=work.year,
        canonical_venue=work.venue,
        canonical_doi=work.doi,
        abstract=work.abstract,
        oa_url=work.oa_url,
    )


def resolve_reference(ref: Reference, settings: Settings, clients: list) -> ResolvedSource:
    """DOI lookup first across all providers, then title lookup. Weak matches stay AMBIGUOUS."""
    if ref.doi:
        for c in clients:
            work = c.by_doi(ref.doi)
            if work:
                return _build(ref, work, "doi", title_similarity(ref.title, work.title), settings)

    if ref.url:
        from .clients import arxiv
        work = arxiv.by_url(ref.url)
        if work:
            return _build(ref, work, "arxiv", title_similarity(ref.title, work.title), settings)

    best: tuple[WorkRecord, str, float] | None = None
    for c in clients:
        work = c.by_title(ref.title) if ref.title else None
        if not work:
            continue
        sim = title_similarity(ref.title, work.title)
        if best is None or sim > best[2]:
            best = (work, f"{work.source}-title", sim)
        if sim >= settings.title_match_threshold:
            rs = _build(ref, work, f"{work.source}-title", sim, settings)
            if _title_only_match_is_suspect(rs):
                rs.status = ResolutionStatus.AMBIGUOUS
            return rs

    if best and best[2] >= settings.title_review_threshold:
        rs = _build(ref, best[0], best[1], best[2], settings)
        rs.status = ResolutionStatus.AMBIGUOUS
        return rs

    return ResolvedSource(ref_id=ref.ref_id, status=ResolutionStatus.NOT_FOUND,
                          title_similarity=best[2] if best else None)


def _title_only_match_is_suspect(rs: ResolvedSource) -> bool:
    """A title-search hit that also disagrees on year AND authors is probably a different paper.

    Ref [22] is the motivating case: no DOI, an IEEE URL, and a title search that
    surfaced an unrelated 2006 commentary with a superficially similar title. Calling
    that a METADATA_MISMATCH would blame the agent for our own lookup error, so it is
    routed to AMBIGUOUS for human review instead.
    """
    return (
        rs.matched_via is not None
        and rs.matched_via.endswith("-title")
        and {"year", "authors"}.issubset(set(rs.mismatched_fields))
    )

    return ResolvedSource(ref_id=ref.ref_id, status=ResolutionStatus.NOT_FOUND,
                          title_similarity=best[2] if best else None)
