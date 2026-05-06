"""
Ashby job board ingest.

Public API, no auth required:
  https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true

Ashby returns a clean structure with `descriptionHtml` per job.
"""
from __future__ import annotations

import logging
import re
from html import unescape
from typing import Iterator

import requests

log = logging.getLogger(__name__)

BASE = "https://api.ashbyhq.com/posting-api/job-board/{slug}"


def _strip_html(html: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", html, flags=re.IGNORECASE)
    text = re.sub(r"</p>", "\n\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<li>", "- ", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = unescape(text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def fetch_jobs(slug: str) -> Iterator[dict]:
    url = BASE.format(slug=slug)
    try:
        resp = requests.get(url, params={"includeCompensation": "true"}, timeout=15)
        resp.raise_for_status()
    except requests.RequestException as e:
        log.warning("ashby fetch failed for %s: %s", slug, e)
        return

    for job in resp.json().get("jobs", []):
        yield {
            "source": "ashby",
            "external_id": job["id"],
            "company": slug,
            "title": job.get("title", ""),
            "location": job.get("location", ""),
            "url": job.get("jobUrl", ""),
            "description": _strip_html(job.get("descriptionHtml", "")),
            "updated_at": job.get("publishedAt", ""),
        }
