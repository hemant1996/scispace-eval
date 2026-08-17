from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from .crossref import WorkRecord
from .http import get_text

NS = {"a": "http://www.w3.org/2005/Atom"}
ARXIV_ID = re.compile(r"arxiv\.org/(?:abs|pdf)/([\w.\-/]+?)(?:v\d+)?$", re.I)


def by_url(url: str) -> WorkRecord | None:
    m = ARXIV_ID.search((url or "").rstrip("/"))
    if not m:
        return None
    xml = get_text(f"http://export.arxiv.org/api/query?id_list={m.group(1)}")
    if not xml:
        return None
    try:
        entry = ET.fromstring(xml).find("a:entry", NS)
    except ET.ParseError:
        return None
    if entry is None or entry.find("a:title", NS) is None:
        return None
    published = (entry.findtext("a:published", "", NS) or "")[:4]
    return WorkRecord(
        title=" ".join((entry.findtext("a:title", "", NS) or "").split()),
        authors=[e.findtext("a:name", "", NS) for e in entry.findall("a:author", NS)],
        year=int(published) if published.isdigit() else None,
        venue="arXiv",
        doi=None,
        abstract=" ".join((entry.findtext("a:summary", "", NS) or "").split()),
        oa_url=url,
        source="arxiv",
    )


# adapter so arxiv can sit in the same client list as crossref/openalex
def by_doi(doi: str) -> WorkRecord | None:
    return None


def by_title(title: str) -> WorkRecord | None:
    return None
