"""
job-agent CLI

Commands:
  refresh         Pull jobs from all configured ATS sources
  score           Run Claude on jobs that haven't been scored yet
  top             Print top matches
  digest          Email today's digest of top matches
  run             refresh + score + digest, in that order
  mark            Mark a job as applied / dismissed / seen
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from dotenv import load_dotenv

from ingest import ashby, greenhouse, lever
from notify import email_digest
from score import scorer
from store import db

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)
log = logging.getLogger("job-agent")

INGESTORS = {
    "greenhouse": greenhouse.fetch_jobs,
    "lever": lever.fetch_jobs,
    "ashby": ashby.fetch_jobs,
}


def cmd_refresh(args) -> None:
    db.init_db()
    companies_path = Path(__file__).parent / "data" / "companies.json"
    config = json.loads(companies_path.read_text())

    total_seen = 0
    total_new = 0
    for source, slugs in config.items():
        if source.startswith("_"):
            continue
        fetcher = INGESTORS.get(source)
        if not fetcher:
            log.warning("Unknown source in companies.json: %s", source)
            continue
        for slug in slugs:
            count = 0
            new = 0
            for job in fetcher(slug):
                _, is_new = db.upsert_job(job)
                count += 1
                if is_new:
                    new += 1
            total_seen += count
            total_new += new
            log.info("  %s/%s: %d postings (%d new)", source, slug, count, new)

    log.info("Refresh complete: %d total, %d new", total_seen, total_new)


def cmd_score(args) -> None:
    db.init_db()
    pending = db.jobs_needing_score()
    log.info("Scoring %d jobs", len(pending))
    if args.limit:
        pending = pending[: args.limit]

    for i, row in enumerate(pending, 1):
        job = dict(row)
        log.info("[%d/%d] %s — %s", i, len(pending), job["company"], job["title"])
        try:
            result = scorer.score_job(job)
            db.save_score(job["id"], result)
            log.info("    score=%d  %s", result["score"], result["fit_summary"][:80])
        except Exception as e:
            log.exception("Scoring failed for job %d: %s", job["id"], e)


def cmd_top(args) -> None:
    rows = db.top_matches(min_score=args.min, limit=args.limit)
    if not rows:
        print(f"No matches above {args.min}.")
        return
    for r in rows:
        marker = "  " if r["state"] == "new" else "* "
        print(f"{marker}[{r['score']}] {r['company']:<14} {r['title']}")
        print(f"     {r['location'] or '-'}  ·  {r['url']}")
        if r["fit_summary"]:
            print(f"     {r['fit_summary']}")
        print()


def cmd_digest(args) -> None:
    sent = email_digest.send_digest(min_score=args.min, limit=args.limit)
    print(f"Digest sent with {sent} matches.")


def cmd_run(args) -> None:
    cmd_refresh(args)
    cmd_score(args)
    cmd_digest(args)


def cmd_mark(args) -> None:
    db.set_state(args.job_id, args.state)
    print(f"Job {args.job_id} marked as '{args.state}'.")


def main() -> int:
    load_dotenv()

    parser = argparse.ArgumentParser(prog="job-agent")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("refresh", help="Pull new postings from all ATS sources")

    sp = sub.add_parser("score", help="Run Claude on un-scored jobs")
    sp.add_argument("--limit", type=int, default=None,
                    help="Cap number of jobs to score this run")

    sp = sub.add_parser("top", help="Show top-scoring matches")
    sp.add_argument("--min", type=int, default=70, help="Minimum score (default 70)")
    sp.add_argument("--limit", type=int, default=20)

    sp = sub.add_parser("digest", help="Send the email digest")
    sp.add_argument("--min", type=int, default=70)
    sp.add_argument("--limit", type=int, default=10)

    sp = sub.add_parser("run", help="refresh + score + digest")
    sp.add_argument("--limit", type=int, default=None)
    sp.add_argument("--min", type=int, default=70)

    sp = sub.add_parser("mark", help="Update a job's status")
    sp.add_argument("job_id", type=int)
    sp.add_argument("state", choices=["new", "seen", "applied", "dismissed"])

    args = parser.parse_args()
    {
        "refresh": cmd_refresh,
        "score": cmd_score,
        "top": cmd_top,
        "digest": cmd_digest,
        "run": cmd_run,
        "mark": cmd_mark,
    }[args.cmd](args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
