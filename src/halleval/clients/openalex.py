from __future__ import annotations

from .crossref import WorkRecord
from .http import get_json

API = "https://api.openalex.org/works"


def _inverted_to_text(inv: dict | None) -> str | None:
    """OpenAlex stores abstracts as {word: [positions]}; rebuild the prose."""
    if not inv:
        return None
    positions = [(p, w) for w, ps in inv.items() for p in ps]
    return " ".join(w for _, w in sorted(positions))


def _to_record(item: dict) -> WorkRecord:
    loc = (item.get("primary_location") or {}).get("source") or {}
    return WorkRecord(
        title=item.get("title"),
        authors=[a["author"]["display_name"] for a in item.get("authorships", [])
                 if a.get("author")],
        year=item.get("publication_year"),
        venue=loc.get("display_name"),
        doi=(item.get("doi") or "").replace("https://doi.org/", "") or None,
        abstract=_inverted_to_text(item.get("abstract_inverted_index")),
        oa_url=(item.get("best_oa_location") or {}).get("pdf_url"),
        source="openalex",
    )


def by_doi(doi: str) -> WorkRecord | None:
    data = get_json(f"{API}/https://doi.org/{doi}")
    return _to_record(data) if data and data.get("id") else None


def by_title(title: str) -> WorkRecord | None:
    data = get_json(API, {"filter": f"title.search:{title}", "per-page": 1})
    results = (data or {}).get("results", [])
    return _to_record(results[0]) if results else None
