"""S4 — assemble the best available evidence text for each resolved reference.

Full-text fetching is DISABLED by default. An audit of the 10 successful fetches
found 8 were junk: JS redirect stubs, MathJax CSS, and page chrome. Judging claims
against that produced confident UNSUPPORTED verdicts against nothing, silently
inflating the hallucination rate. Real full-text extraction needs GROBID or
trafilatura and is out of scope; abstracts are clean, cover 50 of 51 references,
and — coming from the agent's own consolidated tables — are the correct evidence
for a faithfulness question anyway.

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
_SCRIPTS = re.compile(r"<(script|style|nav|header|footer)[^>]*>.*?</\1>", re.S | re.I)
# Page furniture that means we scraped a webpage wrapper, not an article.
_CHROME = ("skip to main content", "document.queryselector", "@charset",
           "cookie", "sign in", "log in", "advanced search", "press enter to search")


def _clean(text: str) -> str:
    return " ".join(_TAGS.sub(" ", _SCRIPTS.sub(" ", text)).split())


def looks_like_page_chrome(text: str | None) -> bool:
    """True when a 'full text' fetch actually returned navigation/JS/CSS.

    Judging a claim against page furniture yields a confident UNSUPPORTED against
    nothing at all — the same class of silent inflation as PDF binary.
    """
    if not text:
        return False
    head = _clean(text)[:2500].lower()
    if any(marker in head for marker in _CHROME):
        return True
    # Stripped nav/boilerplate collapses into a few phrases repeated many times;
    # real article prose does not.
    words = head.split()
    return len(words) > 80 and len(set(words)) / len(words) < 0.22


def looks_binary(text: str | None) -> bool:
    """True for raw PDF/binary payloads masquerading as full text.

    Many OA links serve a PDF without a .pdf suffix. Feeding that to the judge
    produces confident UNSUPPORTED verdicts against garbage — a silent, severe
    inflation of the hallucination rate. Rejecting it here is the fix.
    """
    if not text:
        return False
    head = text.lstrip()[:4000]
    if head.startswith("%PDF") or "\x00" in head:
        return True
    if not head:
        return False
    printable = sum(1 for ch in head if ch.isprintable() or ch.isspace())
    return printable / len(head) < 0.92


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

    if full_text and (looks_binary(full_text) or looks_like_page_chrome(full_text)):
        full_text = None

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
    text = get_text(url)
    if looks_binary(text) or looks_like_page_chrome(text):
        return None
    return text


def gather_evidence(sources: list[ResolvedSource], settings: Settings,
                    fetch_full_text: bool = False,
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
