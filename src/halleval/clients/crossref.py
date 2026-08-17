from __future__ import annotations

from dataclasses import dataclass, field

from .http import get_json

API = "https://api.crossref.org/works"


@dataclass
class WorkRecord:
    """Canonical bibliographic record, normalized across every provider."""
    title: str | None
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    venue: str | None = None
    doi: str | None = None
    abstract: str | None = None
    oa_url: str | None = None
    source: str = "crossref"


def _to_record(item: dict) -> WorkRecord:
    parts = item.get("issued", {}).get("date-parts") or [[None]]
    return WorkRecord(
        title=(item.get("title") or [None])[0],
        authors=[f"{a.get('given', '')} {a.get('family', '')}".strip()
                 for a in item.get("author", [])],
        year=parts[0][0] if parts and parts[0] else None,
        venue=(item.get("container-title") or [None])[0],
        doi=item.get("DOI"),
        abstract=item.get("abstract"),
        oa_url=None,
        source="crossref",
    )


def by_doi(doi: str) -> WorkRecord | None:
    data = get_json(f"{API}/{doi}")
    return _to_record(data["message"]) if data and "message" in data else None


def by_title(title: str) -> WorkRecord | None:
    data = get_json(API, {"query.bibliographic": title, "rows": 1})
    items = (data or {}).get("message", {}).get("items", [])
    return _to_record(items[0]) if items else None
