"""
Greenhouse job board ingest.

Public API, no auth required:
  https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true

The `content=true` query param gives us the full HTML job description, which
we'll strip later for Claude to read.
"""
from __future__ import annotations

import logging
import re
from html import unescape
from typing import Iterator

import requests

log = logging.getLogger(__name__)

BASE = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"


def _strip_html(html: str) -> str:
    """Cheap HTML -> text. Good enough for job descriptions; not bulletproof."""
    text = re.sub(r"<br\s*/?>", "\n", html, flags=re.IGNORECASE)
    text = re.sub(r"</p>", "\n\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = unescape(text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def fetch_jobs(slug: str) -> Iterator[dict]:
    """Yield normalized job dicts for a single Greenhouse company slug."""
    url = BASE.format(slug=slug)
    try:
        resp = requests.get(url, params={"content": "true"}, timeout=15)
        resp.raise_for_status()
    except requests.RequestException as e:
        log.warning("greenhouse fetch failed for %s: %s", slug, e)
        return

    payload = resp.json()
    for job in payload.get("jobs", []):
        yield {
            "source": "greenhouse",
            "external_id": str(job["id"]),
            "company": slug,
            "title": job.get("title", ""),
            "location": (job.get("location") or {}).get("name", ""),
            "url": job.get("absolute_url", ""),
            "description": _strip_html(job.get("content", "")),
            "updated_at": job.get("updated_at", ""),
        }
