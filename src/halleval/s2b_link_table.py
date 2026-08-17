"""S2b — join the bibliography to the agent's own consolidated paper tables.

The tables are the agent's retrieved context: what it actually had in hand when
it wrote. Linking to them buys two things.

1. Evidence. The tables carry abstracts for ~87% of the corpus, offline, which
   fills gaps the scholarly APIs leave and narrows the strict/lenient interval.
2. Ground truth for provenance claims. "357 studies" is only checkable against
   the retrieval corpus, and "all studies were evaluated" only against the
   extraction coverage.

Deterministic: no LLM, no network.
"""
from __future__ import annotations

import csv
import pathlib
import re

from pydantic import BaseModel

from .models import Reference

BIBLIOGRAPHIC = {
    "Paper Title", "Paper Link", "Publication Year", "Publication Type",
    "Publication Title", "Author Names", "DOI", "PDF Link", "Relevance", "Abstract",
}
EMPTY = {"", "n/a", "na", "none", "not specified", "not available", "-"}


class TableLink(BaseModel):
    ref_id: int
    table: str | None = None
    row_index: int | None = None
    matched_via: str | None = None          # doi | title
    extraction_cells: dict[str, str] = {}
    table_abstract: str | None = None
    has_cells: bool = False


class CorpusStats(BaseModel):
    tables: dict[str, int] = {}
    retrieved: int = 0
    extracted: int = 0
    abstracts: int = 0


def _norm_doi(s: str | None) -> str:
    return (s or "").strip().lower().replace("https://doi.org/", "").rstrip(".")


def _norm_title(s: str | None) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", (s or "").lower()).split())


def _filled(v: str | None) -> bool:
    return bool(v) and v.strip().lower() not in EMPTY


def _tables(artifacts_dir: pathlib.Path | str) -> list[pathlib.Path]:
    return sorted(pathlib.Path(artifacts_dir).glob("combined_*.csv"))


def corpus_stats(artifacts_dir: pathlib.Path) -> CorpusStats:
    stats = CorpusStats()
    for path in _tables(artifacts_dir):
        rows = list(csv.DictReader(path.open(encoding="utf-8")))
        criteria = [c for c in (rows[0] if rows else {}) if c not in BIBLIOGRAPHIC]
        stats.tables[path.name] = len(rows)
        stats.retrieved += len(rows)
        stats.extracted += sum(1 for r in rows if any(_filled(r.get(c)) for c in criteria))
        stats.abstracts += sum(1 for r in rows if _filled(r.get("Abstract")))
    return stats


def link_table(refs: list[Reference], artifacts_dir: pathlib.Path) -> dict[int, TableLink]:
    by_doi: dict[str, tuple[str, int, dict]] = {}
    by_title: dict[str, tuple[str, int, dict]] = {}
    criteria_cols: dict[str, list[str]] = {}

    for path in _tables(artifacts_dir):
        rows = list(csv.DictReader(path.open(encoding="utf-8")))
        if not rows:
            continue
        criteria_cols[path.name] = [c for c in rows[0] if c not in BIBLIOGRAPHIC]
        for i, row in enumerate(rows):
            doi = _norm_doi(row.get("DOI"))
            title = _norm_title(row.get("Paper Title"))
            if doi:
                by_doi.setdefault(doi, (path.name, i, row))
            if title:
                by_title.setdefault(title, (path.name, i, row))

    out: dict[int, TableLink] = {}
    for ref in refs:
        hit, via = None, None
        if ref.doi and _norm_doi(ref.doi) in by_doi:
            hit, via = by_doi[_norm_doi(ref.doi)], "doi"
        elif ref.title and _norm_title(ref.title) in by_title:
            hit, via = by_title[_norm_title(ref.title)], "title"

        if hit is None:
            out[ref.ref_id] = TableLink(ref_id=ref.ref_id)
            continue

        table, idx, row = hit
        cells = {c: row[c].strip() for c in criteria_cols.get(table, []) if _filled(row.get(c))}
        abstract = row.get("Abstract") if _filled(row.get("Abstract")) else None
        out[ref.ref_id] = TableLink(
            ref_id=ref.ref_id, table=table, row_index=idx, matched_via=via,
            extraction_cells=cells, table_abstract=abstract, has_cells=bool(cells),
        )
    return out
