# job-agent

A simple AI-powered agent that pulls open jobs from Greenhouse, Lever, and Ashby
job boards, scores them against my resume using Claude, and emails me a daily
digest of the best matches.

Built as a learning project for my first AI agent. Architecture mirrors the
ingest → score → store pattern from my `strava-pipeline` project.

## Architecture

```
job-agent/
├── ingest/          # Pulls postings from ATS APIs (no scraping)
│   ├── greenhouse.py
│   ├── lever.py
│   └── ashby.py
├── score/           # Sends each job to Claude for fit-scoring
│   └── scorer.py
├── store/           # SQLite persistence + dedupe
│   └── db.py
├── notify/          # Daily email digest
│   └── email_digest.py
├── data/
│   ├── companies.json   # Target companies (seed + your additions)
│   └── resume.md        # Your resume in markdown
├── main.py          # CLI entry point
└── .env             # ANTHROPIC_API_KEY, SMTP creds
```

## Quick start

```bash
# 1. Setup
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # then fill in your keys

# 2. Add your resume
# Drop your resume in data/resume.md (markdown)

# 3. Run it
python main.py refresh        # Pull new jobs from all sources
python main.py score          # Score un-scored jobs with Claude
python main.py top --min 75   # Show top matches in CLI
python main.py digest         # Send today's digest email

# Or chain them
python main.py run            # refresh + score + digest
```

## How it works

1. **Ingest**: For each company in `data/companies.json`, hit the appropriate
   ATS endpoint (Greenhouse/Lever/Ashby — all have free, public, no-auth job
   board APIs).
2. **Score**: For each new posting, send `(job_description, resume, preferences)`
   to Claude. Claude returns a structured JSON verdict: score 0-100, fit
   summary, concerns, suggested cover-letter angle.
3. **Store**: Upsert into SQLite. Dedupe on `(source, external_id)`. Track
   which postings I've seen, applied to, or dismissed.
4. **Notify**: Email digest each morning with the top N un-seen matches.

## Roadmap

- [x] v1: APIs only (Greenhouse, Lever, Ashby) + email digest
- [ ] v2: Cron via GitHub Actions
- [ ] v3: Web UI (FastAPI + simple frontend) to mark applied / dismissed
- [ ] v4: Add YC Work at a Startup, Workday (the painful one)
- [ ] v5: Auto-draft tailored cover letter per top match
