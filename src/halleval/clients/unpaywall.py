from __future__ import annotations

from .http import get_json

API = "https://api.unpaywall.org/v2"
EMAIL = "bangarhemant71@gmail.com"


def oa_pdf_url(doi: str) -> str | None:
    data = get_json(f"{API}/{doi}", {"email": EMAIL})
    loc = (data or {}).get("best_oa_location") or {}
    return loc.get("url_for_pdf") or loc.get("url")
