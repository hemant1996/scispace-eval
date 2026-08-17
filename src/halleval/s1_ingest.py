"""S1 — parse a SciSpace markdown report into a normalized ReportDoc.

Markdown only. The PDF export is truncated and mangles inline citation markers
into stray digits, so it is explicitly unsupported (see spec 2.1).
"""
from __future__ import annotations

import pathlib
import re

from .models import Reference, ReportDoc, Section, Sentence

REF_HEADING = re.compile(r"^##\s+References\s*$", re.M)
REF_ENTRY = re.compile(r"^\[(\d+)\]\s*(.+?)(?=^\[\d+\]|\Z)", re.M | re.S)
CITATION = re.compile(r"\[(\d+)\]")
HEADING = re.compile(r"^(#{1,3})\s+(.*)$", re.M)
DOI = re.compile(r"doi:\s*(10\.\S+?)[.\s]*$", re.I | re.M)
URL = re.compile(r"(https?://\S+)")
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
TITLE = re.compile(r"[\u201c\"](.+?),?[\u201d\"]", re.S)

# Years hide inside DOIs ("10.1016/S1470-2045(23)...") and page ranges
# ("pp. 2089-2125"). Strip those spans before looking for a publication year,
# and prefer a year that follows a month name.
_PAGES = re.compile(r"\bpp?\.\s*[\d\u2013-]+", re.I)
_VOLNO = re.compile(r"\b(?:vol|no)\.\s*\d+", re.I)
_MONTH_YEAR = re.compile(
    r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)[a-z]*\.?\s+((?:19|20)\d{2})\b",
    re.I,
)


def _extract_year(raw: str) -> int | None:
    """Publication year, ignoring digits that belong to DOIs, volumes, and page ranges."""
    cleaned = URL.sub(" ", raw)
    cleaned = re.sub(r"doi:\s*\S+", " ", cleaned, flags=re.I)
    cleaned = _PAGES.sub(" ", cleaned)
    cleaned = _VOLNO.sub(" ", cleaned)

    month = _MONTH_YEAR.search(cleaned)
    if month:
        return int(month.group(1))
    years = [int(y.group(0)) for y in YEAR.finditer(cleaned)]
    return max(years) if years else None

# tokens ending in '.' that do not end a sentence
_ABBREV = ["et al", "vol", "no", "pp", "Fig", "Dr", "e.g", "i.e", "approx", "cf", "Inc",
           "Jan", "Feb", "Mar", "Apr", "Jun", "Jul", "Aug", "Sept", "Sep", "Oct", "Nov", "Dec"]
_SENT_BOUNDARY = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\[\u201c\"])")


def split_body_and_references(text: str) -> tuple[str, str]:
    m = REF_HEADING.search(text)
    if not m:
        return text, ""
    return text[: m.start()], text[m.end():]


def parse_references(refs_text: str) -> list[Reference]:
    out: list[Reference] = []
    for m in REF_ENTRY.finditer(refs_text.strip()):
        ref_id, raw = int(m.group(1)), " ".join(m.group(2).split())
        title_m = TITLE.search(raw)
        doi_m = DOI.search(raw)
        url_m = URL.search(raw)
        authors = re.split(r"[\u201c\"]", raw)[0].strip().rstrip(",")
        out.append(
            Reference(
                ref_id=ref_id,
                raw=raw,
                authors=authors or None,
                title=title_m.group(1).strip() if title_m else None,
                year=_extract_year(raw),
                doi=doi_m.group(1).rstrip(".") if doi_m else None,
                url=url_m.group(1).rstrip(".") if url_m and not doi_m else None,
            )
        )
    return out


def split_sentences(text: str) -> list[str]:
    """Split on sentence boundaries, protecting abbreviations and decimal numbers."""
    guarded = text
    for i, ab in enumerate(_ABBREV):
        guarded = guarded.replace(f"{ab}.", f"{ab}\x00{i}\x00")
    guarded = re.sub(r"(\d)\.(\d)", "\\1\x01\\2", guarded)

    parts = [p.strip() for p in _SENT_BOUNDARY.split(guarded) if p.strip()]

    restored: list[str] = []
    for p in parts:
        for i, ab in enumerate(_ABBREV):
            p = p.replace(f"{ab}\x00{i}\x00", f"{ab}.")
        restored.append(p.replace("\x01", "."))
    return restored


def ingest(report_id: str, path: pathlib.Path, prompt: str) -> ReportDoc:
    text = pathlib.Path(path).read_text(encoding="utf-8")
    body, refs_text = split_body_and_references(text)

    title_m = re.search(r"^#\s+(.*)$", body, re.M)
    title = title_m.group(1).strip() if title_m else report_id

    marks = [(m.start(), len(m.group(1)), m.group(2).strip()) for m in HEADING.finditer(body)]
    sections: list[Section] = []
    sentences: list[Sentence] = []

    for idx, (start, level, heading) in enumerate(marks):
        if level == 1:
            continue
        end = marks[idx + 1][0] if idx + 1 < len(marks) else len(body)
        section_id = f"sec{len(sections):02d}"
        sections.append(Section(section_id=section_id, title=heading, level=level))

        if heading.strip().lower() == "table of contents":
            continue

        chunk = re.sub(r"^#{1,3}\s+.*$", "", body[start:end], flags=re.M)
        for n, sent in enumerate(split_sentences(chunk)):
            if not sent.strip():
                continue
            sentences.append(
                Sentence(
                    sent_id=f"{section_id}-{n:03d}",
                    section_id=section_id,
                    section_title=heading,
                    text=sent,
                    ref_ids=[int(r) for r in CITATION.findall(sent)],
                )
            )

    return ReportDoc(
        report_id=report_id,
        title=title,
        source_path=str(path),
        prompt=prompt,
        sections=sections,
        sentences=sentences,
        references=parse_references(refs_text),
    )
