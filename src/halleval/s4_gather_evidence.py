"""S4 — assemble the best available evidence text for each resolved reference.

`evidence_level` is load-bearing: it feeds the strict/lenient interval in S6.
A verdict derived from METADATA_ONLY evidence must never be counted as a
hallucination, because the absence of evidence is ours, not the agent's.
"""
from __future__ import annotations

import re

from .clients import unpaywall
from .clients.http import get_text
from .config import Settings
from .models import Evidence, EvidenceLevel, ResolutionStatus, ResolvedSource

_TAGS = re.compile(r"<[^>]+>")


def _clean(text: str) -> str:
    return " ".join(_TAGS.sub(" ", text).split())


def build_evidence(src: ResolvedSource, full_text: str | None, settings: Settings,
                   table_abstract: str | None = None) -> Evidence:
    """Choose the strongest evidence available and label its level honestly.

    `table_abstract` comes from the agent's own consolidated table. It is preferred
    over an API abstract of the same length because it is literally the text the
    agent had in hand, which is the correct evidence for a faithfulness question.
    """
    if src.status is ResolutionStatus.NOT_FOUND:
        return Evidence(ref_id=src.ref_id, level=EvidenceLevel.NONE, text="")

    abstract = table_abstract or src.abstract
    if table_abstract and src.abstract and len(src.abstract) > len(table_abstract) * 2:
        abstract = src.abstract  # a much richer API abstract still wins

    if full_text and len(full_text) > len(abstract or ""):
        return Evidence(ref_id=src.ref_id, level=EvidenceLevel.FULL_TEXT,
                        text=_clean(full_text)[: settings.max_evidence_chars],
                        source_url=src.oa_url)

    if abstract:
        return Evidence(ref_id=src.ref_id, level=EvidenceLevel.ABSTRACT,
                        text=_clean(abstract)[: settings.max_evidence_chars],
                        source_url=src.oa_url)

    meta = " | ".join(x for x in [src.canonical_title, src.canonical_venue,
                                  str(src.canonical_year or "")] if x)
    return Evidence(ref_id=src.ref_id, level=EvidenceLevel.METADATA_ONLY, text=meta)


def _fetch_full_text(src: ResolvedSource) -> str | None:
    url = src.oa_url or (unpaywall.oa_pdf_url(src.canonical_doi) if src.canonical_doi else None)
    if not url or url.lower().endswith(".pdf"):
        return None  # PDF extraction is out of scope; abstracts carry the load
    return get_text(url)


def gather_evidence(sources: list[ResolvedSource], settings: Settings,
                    fetch_full_text: bool = True,
                    table_abstracts: dict[int, str | None] | None = None
                    ) -> dict[int, Evidence]:
    table_abstracts = table_abstracts or {}
    return {
        s.ref_id: build_evidence(
            s,
            _fetch_full_text(s) if fetch_full_text else None,
            settings,
            table_abstracts.get(s.ref_id),
        )
        for s in sources
    }
