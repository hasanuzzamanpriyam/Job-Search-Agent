# Contributing to Job-Search Agent

Thanks for helping job seekers spend less time searching and more time
applying well. This project was planned and tested by a working backend
engineer during his own job search, so contributions that solve a real
job-seeker problem are especially welcome — code or not.

## Ways to contribute

- **Job seekers (no code needed):** open an issue telling us which portal,
  feature, or annoyance would save you the most time. Real circulars that
  scored wrong are gold — paste the job description and your resume skills
  (remove personal details) and say what the score should have been.
- **Developers:** pick an issue, or propose one of the roadmap items
  (Google OAuth "Connect Gmail", multi-user hosting, stricter scoring for
  sparse circulars, more job sources). Small, focused pull requests merge
  fastest.
- **New job sources:** welcome if they use a public API/feed or an official
  key-based service. See the ground rules below before writing a scraper.

## Ground rules (non-negotiable)

1. **Approval-gated, always.** No code path may send an email, submit a form,
   or apply on a user's behalf without an explicit preview-and-approve step
   showing recipient, subject, body, and attachment.
2. **Honest matching.** Never claim a skill the resume does not evidence.
   Scores stay explainable: breakdown, matched evidence, and gaps. A match
   percentage is an estimate, never a hiring promise.
3. **Respect job boards.** Public APIs/feeds and ready-made search links
   only. Cache politely (results are cached 6 hours), link back to the
   original circular, and never scrape a site whose terms forbid it —
   Bdjobs, LinkedIn, Facebook and similar portals are linked, not scraped.
4. **No secrets in the repo.** API keys and passwords live in `.env`
   (see `.env.example`); personal profiles and data are gitignored. If you
   ever commit a secret by accident, tell the maintainer immediately so it
   can be rotated.
5. **User's own account.** Mail is sent from the user's own email account so
   replies reach them. Never route applications through a shared account.

## Development setup

No dependencies — Python 3.10+ standard library only. That is a feature:
anyone can clone and run it. Please do not add pip dependencies without
discussing it in an issue first.

```bash
git clone https://github.com/hasanuzzamanpriyam/Job-Search-Agent.git
cd Job-Search-Agent
cp .env.example .env        # optional: add your own API keys
python3 app.py --open       # http://127.0.0.1:8765
```

Or `docker compose up --build`.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

All tests must pass before a pull request merges (CI runs them on every
push). Add tests when you change:

- a job source (response normalization into the shared job schema),
- scoring, matching, or location-eligibility logic,
- draft templates, salary conversion, or the approval outbox,
- tracker/Gmail-sync status transitions.

## Pull requests

- One change per PR, with a clear title and a short "why" in the description.
- Keep each job source behind the same normalized job schema in `agent.py`.
- Update `README.md` when behavior or configuration changes, and
  `.env.example` when you add a setting.
- Match the existing code style: small functions, comments that explain
  *why*, no cleverness for its own sake. This codebase is also a learning
  project — readable beats terse.

## Questions

Open an issue. If you are unsure whether an idea fits the ground rules,
ask before building it — especially anything touching sending, scraping,
or scoring honesty.
