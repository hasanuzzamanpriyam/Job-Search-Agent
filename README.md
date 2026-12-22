# Job-Search Agent

**An open-source AI job-search agent for Bangladesh and remote job seekers.**

Upload your resume once. The agent gathers job circulars from national and
international portals, scores every job against your resume with a transparent
match percentage, drafts a tailored application email per job with your resume
attached, and — only after you preview and approve — sends it now or on a
schedule. It tracks your whole pipeline and tells you what to do each day.

> **Why this exists:** job hunting in Bangladesh means hours every day across
> Bdjobs, Chakri.com, Skill.jobs, LinkedIn, Facebook, and a dozen remote
> boards — reading circulars, guessing whether you fit, rewriting the same
> email, and forgetting who you applied to. This agent does the gathering,
> filtering, scoring, and drafting. You keep the judgement: nothing is ever
> sent without your preview and approval.

Built by [Hasanuzzaman Priyam](https://github.com/hasanuzzamanpriyam) — his
planning, requirements, and real job-search testing, executed and iterated in
pair-programming sessions with an AI assistant. Every feature below exists
because a real job search needed it.

## What it does

1. **Finds live jobs, national + international**
   - International (remote): Remotive, Remote OK, Jobicy, Arbeitnow,
     Working Nomads, We Work Remotely (RSS), Himalayas, and company career
     boards via public ATS feeds (Greenhouse / Lever / Ashby, configurable
     in `agent.py` → `ATS_BOARDS`).
   - National (Bangladesh): Bdjobs via the SearchApi Bdjobs engine and
     Bangladesh-region jobs via the Jooble API (both need your own free API
     key in `.env`), plus ready-made search links for LinkedIn, Facebook,
     Bdjobs, Chakri.com, Skill.jobs, Indeed, and Glassdoor — portals without
     a public API are linked, never scraped.
   - Market selector: *National + International*, *National (Bangladesh)*,
     or *International (remote)*. National jobs sort first so they are never
     buried. Results cache for 6 hours to respect board limits and always
     link back to the original circular.

2. **Matches any resume, honestly**
   - Upload a **PDF or DOCX** resume (or paste text). The agent extracts your
     name, title, years of experience, and skills, and uses that file as the
     email attachment.
   - Every job gets a **transparent 100-point score**: skills match (55),
     experience fit (20), role fit (15), location eligibility (10) — with the
     breakdown, matched evidence, and gaps shown. Only skills actually in
     your resume count; gap skills are never claimed. Location-restricted
     jobs (e.g. "US only") are flagged, not hidden.

3. **Drafts a tailored email per job**
   - Editable template with placeholders (`{company}`, `{role}`,
     `{matched_skills}`, `{salary_line}`, …). Highlights are picked by what
     the job asks for — payments, APIs/performance, ERP/POS, AI/LLM.
   - **Salary in your currency, converted for theirs:** enter your expected
     salary in your own currency (e.g. 40,000 BDT/month); if the job is in
     another country, the draft shows the converted amount in that country's
     currency, with a live-rate preview before you approve.

4. **Approval-gated sending — you stay in control**
   - Click **Preview & approve email** to see the exact recipient, subject,
     body, and resume attachment. Then **Approve & send now**, or
     **Approve & schedule** for a date/time you choose; a background
     scheduler sends it when due (while the agent is running).
   - Sending uses **your own** email account (SMTP settings in `.env`; Gmail
     needs an App Password). Replies land in your inbox, not ours.

5. **Tracker that syncs itself**
   - SQLite application tracker + daily planner (deadlines, unsent drafts,
     scheduled mails to verify, follow-ups due).
   - **Gmail sync:** every 5 minutes the agent read-only checks your Sent,
     Scheduled, and Drafts folders and moves tracker statuses forward
     automatically — sent becomes *Applied*, scheduled stays *Scheduled*.
     Apply from Gmail yourself and the tracker still stays true; no manual
     status fixing. Statuses never move backwards, and
     Interview/Offer/Rejected are never touched.

6. **Chat + API**
   - Ask the chat panel: *"find jobs for me"*, *"what should I do today?"*,
     *"show my tracker"*, or paste a job description to analyze.
   - JSON REST API (`/api/find-jobs`, `/api/analyze`, `/api/outbox`,
     `/api/applications`, `/api/sync-gmail`, …) with optional API-key auth and
     CORS, so a Laravel site, Flutter/React Native app, or website widget can
     use the agent as a microservice.

## Run it

No dependencies — Python 3.10+ standard library only.

```bash
git clone https://github.com/hasanuzzamanpriyam/Job-Search-Agent.git
cd Job-Search-Agent
python3 app.py --open        # Windows: python app.py --open
```

Then open http://127.0.0.1:8765. It binds to `127.0.0.1`, so only your own
machine can reach it.

Or with Docker:

```bash
cp .env.example .env         # then fill in your keys (see below)
docker compose up --build
```

Try it instantly: upload your resume, click **Find jobs for me**, then
**Analyze & draft** on a job you like.

## Configuration (`.env`)

Copy `.env.example` to `.env`. Everything is optional; features switch on as
you add keys. **Never commit `.env`** — it is gitignored.

| Variable | What it enables |
|---|---|
| `SEARCHAPI_API_KEY` | Direct Bdjobs results (national jobs) |
| `JOOBLE_API_KEY` (+ `JOOBLE_DOMAIN`) | Bangladesh-region jobs via Jooble |
| `SMTP_HOST/PORT/USER/PASS/FROM` | Sending approved emails from your account (Gmail: App Password) |
| `IMAP_HOST/USER/PASS` | Tracker auto-sync from your mailbox (falls back to SMTP user/pass) |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Optional AI polish of email drafts |
| `AGENT_API_KEY`, `AGENT_ALLOWED_ORIGINS` | Protect the API before exposing beyond localhost |

Your personal `profile.json` is also gitignored; a fresh clone falls back to
`profile.example.json`, and uploading a resume overrides it per request.

## How it works

| File | Role |
|---|---|
| `agent.py` | The brain: job sources, resume parsing, scoring rubric, draft templates, salary conversion, planner, chat router |
| `app.py` | Local web server + JSON API + background scheduler (scheduled sends, Gmail sync) |
| `store.py` | SQLite tracker and approval outbox |
| `mailer.py` | Approval-gated SMTP sending with resume attachment |
| `gmail_sync.py` | Read-only IMAP sync of tracker statuses from Sent/Scheduled/Drafts |
| `api_auth.py` | Optional API-key auth and CORS for other apps |
| `static/` | The web UI (no build step) |
| `tests/` | Unit tests — run `python3 -m unittest discover -s tests` |

Design rules that will not change: **approval-gated sending** (nothing emails
without a human preview), **honest matching** (no invented skills or
experience), and **respect for job boards** (public APIs/feeds and links only,
polite caching, always link back — no scraping against terms).

## Roadmap

- **Google OAuth ("Connect Gmail")** so regular users never touch App
  Passwords — one click, permission granted, done. Developers can keep using
  SMTP/IMAP or the API.
- Multi-user hosted version: accounts, per-user resumes/profiles, PostgreSQL,
  HTTPS, rate limiting, privacy/data-deletion flows.
- Stricter scoring for sparse circulars, better resume parsing, more trusted
  company ATS boards and national sources.

## Contributing

Issues and pull requests are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).
If you are a job seeker rather than a developer, the most valuable contribution
is telling us which portal or feature would save you the most time.

## License

[MIT](LICENSE) © 2026 Hasanuzzaman Priyam. Use it, fork it, build on it.
