"""
Claude-powered job scorer.

Sends each job description + your resume + your preferences to Claude and
asks for a structured fit-assessment in JSON.

This is the "AI" in our AI agent: Claude makes a judgment call (does this
match Dave?) on each posting. Bounded scope, structured output, easy to debug.
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path

from anthropic import Anthropic

log = logging.getLogger(__name__)

MODEL = "claude-sonnet-4-5"  # fast + cheap; bump to opus for higher quality
MAX_DESCRIPTION_CHARS = 8000  # Truncate very long postings to control cost

SYSTEM_PROMPT = """You are an expert technical recruiter helping evaluate job
fit for Dave, a Technical Support Engineer who is actively job-searching.

You will receive Dave's resume, his stated preferences, and a single job
posting. Your job is to assess fit and return a STRICT JSON object.

Scoring rubric (0-100):
  90-100  Exceptional fit — title, scope, and seniority all match strongly
  75-89   Strong fit — worth applying, minor gaps
  60-74   Plausible fit — some stretch, may be worth tailored cover letter
  40-59   Weak fit — significant gaps in role type, level, or domain
  0-39    Poor fit — wrong role, wrong level, wrong location, or otherwise off

Be honest and a little stingy. Inflated scores waste Dave's time. A "75" should
mean something.

Return ONLY a JSON object with this exact schema:
{
  "score": <int 0-100>,
  "fit_summary": "<1-2 sentences on why this score>",
  "concerns": "<specific gaps or red flags, or 'none'>",
  "why_apply": "<the single strongest angle for the cover letter, or 'skip'>"
}

No prose outside the JSON. No markdown code fences. Just the JSON object."""


def _load_resume() -> str:
    path = Path(__file__).resolve().parent.parent / "data" / "resume.md"
    return path.read_text(encoding="utf-8")


def _build_user_prompt(job: dict, resume: str) -> str:
    desc = job["description"][:MAX_DESCRIPTION_CHARS]
    if len(job["description"]) > MAX_DESCRIPTION_CHARS:
        desc += "\n\n[...description truncated...]"
    return f"""<resume>
{resume}
</resume>

<preferences>
- Targeting: TSE, Support Engineer, TAM, Solutions Engineer roles
- Strongly prefers diagnostic depth, RCA writing, partner-facing collaboration
- Avoids high-pressure Sev1 on-call firefighting roles
- Long-term interest: IAM / identity specialization
- Location: Portland OR / remote OK; in-office only if Pacific Northwest
- Avoids true junior roles; mid-level or above
</preferences>

<job_posting>
Company: {job['company']}
Title: {job['title']}
Location: {job['location']}
URL: {job['url']}

{desc}
</job_posting>

Score this posting. Return JSON only."""


def _extract_json(text: str) -> dict:
    """Best-effort JSON extraction in case the model wraps it in fences."""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE)
    return json.loads(text)


def score_job(job: dict, client: Anthropic | None = None) -> dict:
    """
    Returns a dict shaped like:
      {score: int, fit_summary: str, concerns: str, why_apply: str}
    """
    client = client or Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    resume = _load_resume()

    msg = client.messages.create(
        model=MODEL,
        max_tokens=600,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": _build_user_prompt(job, resume)}],
    )

    raw = msg.content[0].text
    try:
        data = _extract_json(raw)
    except json.JSONDecodeError as e:
        log.warning("Bad JSON from model for %s: %s", job["title"], e)
        return {
            "score": 0,
            "fit_summary": "Failed to parse model response.",
            "concerns": f"JSON parse error: {e}",
            "why_apply": "skip",
            "_raw": raw,
        }

    # Defensive normalization
    data["score"] = int(max(0, min(100, data.get("score", 0))))
    for key in ("fit_summary", "concerns", "why_apply"):
        data.setdefault(key, "")
    return data
