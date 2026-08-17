from __future__ import annotations

import time

import httpx

_UA = "halleval/0.1 (research eval; mailto:bangarhemant71@gmail.com)"
_client = httpx.Client(timeout=30.0, headers={"User-Agent": _UA}, follow_redirects=True)


def get_json(url: str, params: dict | None = None, retries: int = 3) -> dict | None:
    """GET returning parsed JSON, or None on 404. Backs off on 429/5xx."""
    for attempt in range(retries):
        try:
            r = _client.get(url, params=params)
        except httpx.HTTPError:
            time.sleep(2 ** attempt)
            continue
        if r.status_code == 404:
            return None
        if r.status_code in (429, 500, 502, 503, 504):
            time.sleep(2 ** attempt)
            continue
        r.raise_for_status()
        try:
            return r.json()
        except ValueError:
            return None
    return None


def get_text(url: str) -> str | None:
    try:
        r = _client.get(url)
    except httpx.HTTPError:
        return None
    return r.text if r.status_code == 200 else None
