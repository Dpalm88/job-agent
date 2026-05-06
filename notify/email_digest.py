"""
Email digest of top-scoring jobs.

Uses plain SMTP (works fine with Gmail app passwords). Sends an HTML email
listing the top N un-notified matches above the score threshold, then marks
them as notified so we don't repeat ourselves tomorrow.
"""
from __future__ import annotations

import logging
import os
import smtplib
from datetime import date
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from store import db

log = logging.getLogger(__name__)


def _row_to_html(row) -> str:
    score_color = "#16a34a" if row["score"] >= 80 else "#ca8a04" if row["score"] >= 70 else "#6b7280"
    return f"""
    <div style="border-left:4px solid {score_color};padding:12px 16px;margin:12px 0;background:#f9fafb;font-family:-apple-system,BlinkMacSystemFont,sans-serif;">
      <div style="font-size:14px;color:#6b7280;">
        <strong style="color:{score_color};font-size:18px;">{row['score']}</strong>
        &nbsp;·&nbsp; {row['company']} &nbsp;·&nbsp; {row['location'] or 'location n/a'}
      </div>
      <div style="font-size:16px;font-weight:600;margin:4px 0;">
        <a href="{row['url']}" style="color:#111827;text-decoration:none;">{row['title']}</a>
      </div>
      <div style="font-size:14px;color:#374151;margin-top:6px;">{row['fit_summary'] or ''}</div>
      {f'<div style="font-size:13px;color:#6b7280;margin-top:4px;"><em>Concerns:</em> {row["concerns"]}</div>' if row['concerns'] and row['concerns'].lower() != 'none' else ''}
      {f'<div style="font-size:13px;color:#374151;margin-top:4px;"><strong>Angle:</strong> {row["why_apply"]}</div>' if row['why_apply'] and row['why_apply'].lower() != 'skip' else ''}
    </div>
    """


def build_digest_html(rows: list) -> str:
    if not rows:
        body = "<p>No new matches above threshold today. The agent ran clean.</p>"
    else:
        body = "".join(_row_to_html(r) for r in rows)
    today = date.today().isoformat()
    return f"""
    <html><body style="max-width:680px;margin:0 auto;padding:20px;">
      <h2 style="font-family:-apple-system,sans-serif;color:#111827;">Job digest — {today}</h2>
      <p style="color:#6b7280;font-size:14px;">
        {len(rows)} match{'es' if len(rows) != 1 else ''} above threshold.
      </p>
      {body}
      <p style="color:#9ca3af;font-size:12px;margin-top:32px;">
        Sent by job-agent. Reply with feedback or just dismiss in the CLI.
      </p>
    </body></html>
    """


def send_digest(min_score: int = 70, limit: int = 10) -> int:
    """Send the digest. Returns number of jobs included."""
    rows = db.top_matches(min_score=min_score, limit=limit, only_unnotified=True)

    host = os.environ["SMTP_HOST"]
    port = int(os.environ.get("SMTP_PORT", "587"))
    user = os.environ["SMTP_USER"]
    password = os.environ["SMTP_PASS"]
    to_addr = os.environ["DIGEST_TO"]

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"Job digest — {len(rows)} match{'es' if len(rows) != 1 else ''} ({date.today().isoformat()})"
    msg["From"] = user
    msg["To"] = to_addr
    msg.attach(MIMEText(build_digest_html(rows), "html"))

    with smtplib.SMTP(host, port) as server:
        server.starttls()
        server.login(user, password)
        server.send_message(msg)

    db.mark_notified([r["id"] for r in rows])
    log.info("Digest sent with %d matches", len(rows))
    return len(rows)
