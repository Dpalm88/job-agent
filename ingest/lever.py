"""
Lever job board ingest.

Public API, no auth required:
  https://api.lever.co/v0/postings/{slug}?mode=json

Lever returns description fields as plain-ish text already, plus structured
`lists` (responsibilities, qualifications). We concat them.
"""
from __future__ import annotations

import logging
import re
from html import unescape
from typing import Iterator

import requests

log = logging.getLogger(__name__)

BASE = "https://api.lever.co/v0/postings/{slug}"


def _strip_html(html: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", html, flags=re.IGNORECASE)
    text = re.sub(r"</p>", "\n\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<li>", "- ", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = unescape(text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _flatten_lists(lists: list[dict]) -> str:
    parts = []
    for section in lists or []:
        title = section.get("text", "")
        body = _strip_html(section.get("content", ""))
        parts.append(f"### {title}\n{body}")
    return "\n\n".join(parts)


def fetch_jobs(slug: str) -> Iterator[dict]:
    url = BASE.format(slug=slug)
    try:
        resp = requests.get(url, params={"mode": "json"}, timeout=15)
        resp.raise_for_status()
    except requests.RequestException as e:
        log.warning("lever fetch failed for %s: %s", slug, e)
        return

    for job in resp.json():
        description = "\n\n".join(
            filter(None, [
                _strip_html(job.get("descriptionPlain") or job.get("description", "")),
                _flatten_lists(job.get("lists", [])),
                _strip_html(job.get("additionalPlain") or job.get("additional", "")),
            ])
        )
        loc = (job.get("categories") or {}).get("location", "")
        yield {
            "source": "lever",
            "external_id": job["id"],
            "company": slug,
            "title": job.get("text", ""),
            "location": loc,
            "url": job.get("hostedUrl", ""),
            "description": description,
            "updated_at": str(job.get("createdAt", "")),
        }
