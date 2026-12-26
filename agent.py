"""Core brain of the job-search agent.

The agent is deliberately split into small "tools" so each part can be
understood, tested, and replaced on its own:

- analyze_job()       -> score a job description against the profile
- draft_application() -> write a tailored application draft (never sends)
- plan_today()        -> turn the tracker into a prioritized action list
- handle_message()    -> the agent router: reads a request, picks tools,
                         runs them, and reports which tools it used

Everything works offline with deterministic rules. If GEMINI_API_KEY and
GEMINI_MODEL are set, enhance_draft_with_gemini() can polish a draft with
an LLM, under a strict "do not invent experience" instruction.
"""

from __future__ import annotations

import html as html_lib
import json
import os
import re
import time
import urllib.request
from datetime import date

# ---------------------------------------------------------------------------
# Skill taxonomy
# ---------------------------------------------------------------------------
# evidence=None means: "watch for this in job descriptions, but it is not
# evidenced in Priyam's profile" -> it counts as a gap, never as a claim.

SKILLS = [
    # name, regex aliases, weight, evidence from profile/resume/projects
    ("PHP", r"\bphp\b", 3, "3 years of commercial PHP development"),
    ("Laravel", r"\blaravel\b", 3, "Primary framework: ERP/POS, LMS, and API work in Laravel"),
    ("CodeIgniter", r"\bcodeigniter\b", 2, "Commercial CodeIgniter experience (e.g. CRM work)"),
    ("REST APIs", r"\brest(?:ful)?\s*apis?\b|\bapi\s+(?:development|integration|design)\b", 3,
     "Designed and integrated REST APIs; cut API response time 35% at MediSeba"),
    ("MySQL", r"\bmysql\b", 3, "MySQL schema design and query optimisation in production systems"),
    ("PostgreSQL", r"\bpostgres(?:ql)?\b", 2, "PostgreSQL used alongside MySQL in backend work"),
    ("ERP systems", r"\berp\b", 2, "Built ERP modules for business operations"),
    ("POS / Inventory", r"\bpos\b|\bpoint\s+of\s+sale\b|\binventory\b", 2,
     "Built an Inventory/POS system (Laravel + MySQL + REST API)"),
    ("Payment gateways", r"\bpayment\s+gateway|\bbkash\b|\bnagad\b|\bstripe\b|\bpaypal\b|\bsslcommerz\b", 3,
     "PayTic gateway at TIC Limited: bKash, Nagad, Stripe, PayPal among 9 processors"),
    ("LLM / AI integration", r"\bllm\b|\bopenai\b|\bgemini\b|\bgenerative\s+ai\b|\bai\s+integration\b", 2,
     "OpenAI LLM integration and an AI document-intelligence system using Gemini"),
    ("JavaScript", r"\bjavascript\b", 1, "JavaScript used across full-stack PHP projects"),
    ("TypeScript", r"\btypescript\b", 1, "TypeScript in the AI document-intelligence project"),
    ("Livewire", r"\blivewire\b", 1, "Livewire in the Learnly LMS project"),
    ("Filament", r"\bfilament\b", 1, "Filament admin panels in the Learnly LMS project"),
    ("Git", r"\bgit\b|\bgithub\b", 1, "Daily Git/GitHub workflow"),
    ("HTML/CSS", r"\bhtml\b|\bcss\b", 1, "HTML/CSS in full-stack delivery"),
    ("Testing", r"\bphpunit\b|\bunit\s+tests?\b|\bautomated\s+tests?\b", 1,
     "Tests included in the Learnly LMS project"),
    # --- watched skills: not evidenced in the profile (gaps) ---
    ("Node.js", r"\bnode\.?js\b|\bexpress(?:\.js)?\b", 3, None),
    ("Python", r"\bpython\b|\bfastapi\b|\bdjango\b", 2, None),
    ("Docker", r"\bdocker\b|\bcontainers?\b", 2, None),
    ("Kubernetes", r"\bkubernetes\b|\bk8s\b", 2, None),
    ("AWS / Cloud", r"\baws\b|\bamazon\s+web\s+services\b|\bazure\b|\bgcp\b|\bcloud\s+(?:infrastructure|deployment|services)\b", 2, None),
    ("React", r"\breact(?:\.js)?\b", 2, None),
    ("Vue.js", r"\bvue(?:\.js)?\b", 2, None),
    ("Redis", r"\bredis\b", 1, None),
    ("MongoDB", r"\bmongodb\b|\bno-?sql\b", 1, None),
    ("GraphQL", r"\bgraphql\b", 1, None),
    ("Microservices", r"\bmicroservices?\b", 2, None),
    ("CI/CD", r"\bci\s*/\s*cd\b|\bcontinuous\s+(?:integration|deployment)\b", 1, None),
    ("Message queues", r"\brabbitmq\b|\bkafka\b|\bmessage\s+queues?\b", 1, None),
    # --- general / non-technical skills (any profession) ---
    ("Accounting", r"\baccounting\b|\baccounts?\b|\bbookkeeping\b|\btally\b|\bquickbooks\b", 3, None),
    ("Finance", r"\bfinance\b|\bfinancial\b|\bbudgeting\b|\baudit\b|\btax\b|\bvat\b", 2, None),
    ("Excel / Sheets", r"\bexcel\b|\bgoogle\s+sheets\b|\bspreadsheet", 2, None),
    ("MS Office", r"\bms\s+office\b|\bmicrosoft\s+office\b|\bms\s+word\b|\bpowerpoint\b", 1, None),
    ("Sales", r"\bsales\b|\bselling\b|\btarget\s+achievement\b", 3, None),
    ("Marketing", r"\bmarketing\b|\bdigital\s+marketing\b|\bseo\b|\bsocial\s+media\b", 3, None),
    ("Customer service", r"\bcustomer\s+(?:service|support|care)\b|\bcall\s+cent(?:er|re)\b", 3, None),
    ("HR / Recruitment", r"\bhuman\s+resources?\b|\bhr\b|\brecruit(?:ment|ing)?\b|\bpayroll\b", 3, None),
    ("Administration", r"\badministrat(?:ion|ive)\b|\boffice\s+management\b|\bdata\s+entry\b", 2, None),
    ("Teaching", r"\bteaching\b|\bteacher\b|\btutor\b|\blesson\s+plan", 3, None),
    ("Nursing / Healthcare", r"\bnursing\b|\bnurse\b|\bpatient\s+care\b|\bhospital\b|\bclinical\b|community\s+health|public\s+health|health\s+worker|tb\s+control|immunization|maternal\s+health", 3, None),
    ("Pharmacy", r"\bpharmacy\b|\bpharmacist\b|\bdispensing\b", 3, None),
    ("Garments / Textile", r"\bgarments?\b|\btextile\b|\bmerchandising\b|\bquality\s+control\b|\bqc\b", 3, None),
    ("Supply chain / Logistics", r"\bsupply\s+chain\b|\blogistics\b|\bprocurement\b|\bwarehouse\b|\binventory\s+management\b", 3, None),
    ("Banking", r"\bbanking\b|\bbank\b|\bloan\b|\bcredit\b|\bcash\s+handling\b", 2, None),
    ("Graphic design", r"\bgraphic\s+design\b|\bphotoshop\b|\billustrator\b|\bfigma\b|\bcanva\b", 3, None),
    ("Content writing", r"\bcontent\s+writ(?:ing|er)\b|\bcopywriting\b|\bblogging\b", 3, None),
    ("Communication", r"\bcommunication\b|\binterpersonal\b", 1, None),
    ("Team leadership", r"\bteam\s+lead\b|\bsupervis(?:ion|or)\b|\bleadership\b", 1, None),
    ("Driving", r"\bdriving\s+licen[cs]e\b|\bdriver\b", 2, None),
]

# Profession categories: title keywords drive search queries + relevance,
# so a non-technical resume searches its own field, not software jobs.
PROFESSIONS = [
    ("Software / IT", r"software|developer|programmer|backend|full[\s-]?stack|web\s+developer|it\s+officer|system\s+admin",
     ["software developer", "web developer"]),
    ("Accounting / Finance", r"accountant|accounts?\s+(?:officer|executive|manager)|finance|auditor|bookkeeper",
     ["accountant", "accounts officer", "finance executive"]),
    ("Sales / Marketing", r"sales|marketing|business\s+development|brand|seo|digital\s+marketer",
     ["sales executive", "marketing executive", "business development"]),
    ("HR / Admin", r"human\s+resources?|\bhr\b|recruiter|admin(?:istrative)?\s+(?:officer|executive|assistant)|office\s+assistant|data\s+entry",
     ["hr officer", "admin officer", "data entry operator"]),
    ("Customer Service", r"customer\s+(?:service|support|care)|call\s+cent(?:er|re)|receptionist|front\s+desk",
     ["customer service", "call center", "receptionist"]),
    ("Teaching / Education", r"teacher|tutor|lecturer|instructor|education",
     ["teacher", "lecturer", "tutor"]),
    ("Healthcare", r"nurse|nursing|pharmacist|medical|healthcare|health\s+worker|community\s+health|public\s+health|tb\s+control|lab\s+technologist|physiotherap",
     ["community health worker", "health worker", "field officer health"]),
    ("Garments / Textile", r"garments?|textile|merchandiser|quality\s+(?:control|assurance)|production\s+(?:officer|manager)",
     ["merchandiser", "quality control", "production officer"]),
    ("Supply Chain / Logistics", r"supply\s+chain|logistics|procurement|warehouse|store\s+keeper|inventory",
     ["supply chain", "logistics officer", "store keeper"]),
    ("Banking / Finance", r"banking|bank|treasury|financial\s+(?:operations|institution)|finance\s+(?:officer|executive|manager)|liability|credit\s+officer|microfinance|ngo|field\s+officer",
     ["finance executive", "banking officer", "business development executive"]),
    ("Travel / Ticketing", r"reservation|ticketing|travel\s+(?:consultant|agency)|tourism|airline",
     ["reservation officer", "ticketing executive", "travel consultant"]),
    ("Design / Creative", r"graphic\s+design|ui\s*/\s*ux|video\s+editor|content\s+writer|copywriter",
     ["graphic designer", "content writer", "video editor"]),
    ("Engineering (non-IT)", r"civil\s+engineer|electrical\s+engineer|mechanical\s+engineer|site\s+engineer|sub[\s-]?assistant\s+engineer",
     ["civil engineer", "electrical engineer", "mechanical engineer"]),
]


def detect_profession(text: str) -> tuple[str, list[str]]:
    """Best-matching profession category + search terms for a resume/profile."""
    best_name, best_terms, best_hits = "General", [], 0
    for name, pattern, terms in PROFESSIONS:
        hits = len(re.findall(pattern, text or "", re.IGNORECASE))
        if hits > best_hits:
            best_name, best_terms, best_hits = name, terms, hits
    return best_name, best_terms


def profile_search_terms(profile: dict) -> list[str]:
    """Search queries for THIS user: resume profession first, never hardcoded
    to software. Falls back to their title / top skills."""
    if profile.get("search_terms"):
        return profile["search_terms"]
    text = " ".join([profile.get("title", ""), " ".join(profile_skill_evidence(profile))])
    _name, terms = detect_profession(text)
    if terms:
        return terms
    title = (profile.get("title") or "").strip()
    return [title] if title else ["officer", "executive"]


def _mentioned(pattern: str, text: str) -> bool:
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


def _required_years(text: str) -> int | None:
    """Pull the largest 'N+ years' style requirement out of a JD."""
    years = [int(n) for n in re.findall(r"(\d+)\s*\+?\s*(?:years?|yrs?)\b", text, flags=re.IGNORECASE)]
    return max(years) if years else None


# ---------------------------------------------------------------------------
# Tool 1: analyze a job description
# ---------------------------------------------------------------------------

def profile_skill_evidence(profile: dict) -> dict:
    """Skill -> evidence for THIS user. A resume-built profile carries its own
    map; the default profile falls back to the taxonomy evidence."""
    if profile.get("skill_evidence") is not None:
        return profile["skill_evidence"]
    return {name: ev for name, _pat, _w, ev in SKILLS if ev}


def analyze_job(company: str, role: str, jd: str, profile: dict,
                location: str = "") -> dict:
    """Score a job against a profile with a transparent 100-point rubric:
    skills 55 + experience 20 + role fit 15 + location 10... capped by gaps.
    The breakdown is returned so the percentage is always explainable."""
    text = f"{role}\n{jd}"
    evidence_map = profile_skill_evidence(profile)
    matched, gaps = [], []
    matched_weight = total_weight = 0

    for name, pattern, weight, _ev in SKILLS:
        if not _mentioned(pattern, text):
            continue
        total_weight += weight
        if name in evidence_map:
            matched_weight += weight
            matched.append({"skill": name, "evidence": evidence_map[name], "weight": weight})
        else:
            gaps.append({"skill": name, "weight": weight})

    # Skills: 55 points, weighted by how core each mentioned skill is.
    if total_weight:
        skills_pts = matched_weight / total_weight * 55
        skills_reason = f"{len(matched)} of {len(matched) + len(gaps)} mentioned skills evidenced"
    else:
        skills_pts = 27.5
        skills_reason = "JD mentions no known skills - neutral half marks, needs a human read"

    # Experience: 20 points.
    required = _required_years(jd)
    yours = int(profile.get("years_experience", 0))
    if required is None:
        exp_pts, exp_fit = 12, "not stated"
    elif required <= yours:
        exp_pts, exp_fit = 20, "meets requirement"
    elif required == yours + 1:
        exp_pts, exp_fit = 12, "1 year short"
    elif required == yours + 2:
        exp_pts, exp_fit = 6, "2 years short"
    else:
        exp_pts, exp_fit = 0, f"{required - yours} years short"

    # Role fit: 15 points from the title.
    role_l = role.lower()
    prof_name, _terms = detect_profession(
        " ".join([profile.get("title", ""), profile.get("profession", ""),
                  " ".join(evidence_map)]))
    prof_pattern = next((p for n, p, _t in PROFESSIONS if n == prof_name), None)
    if prof_pattern and re.search(prof_pattern, role, re.IGNORECASE):
        role_pts, role_reason = 15, f"title matches your field ({prof_name})"
    elif any(w in role_l for w in ("officer", "executive", "manager", "assistant", "coordinator")):
        role_pts, role_reason = 8, "general professional title"
    else:
        role_pts, role_reason = 4, "title outside your target roles"
    if "senior" in role_l and yours < 5:
        role_pts = max(0, role_pts - 3)
        role_reason += "; senior title vs your experience"

    # Location eligibility: 10 points.
    loc_l = (location or "").lower()
    if not loc_l:
        loc_pts, loc_reason = 6, "location not stated - verify before applying"
    elif any(h in loc_l for h in ELIGIBLE_HINTS) or "bangladesh" in loc_l:
        loc_pts, loc_reason = 10, f"open to your location ({location})"
    else:
        loc_pts, loc_reason = 2, f"restricted location ({location}) - likely excludes you"

    breakdown = [
        {"label": "Skills match", "score": round(skills_pts, 1), "max": 55, "reason": skills_reason},
        {"label": "Experience fit", "score": exp_pts, "max": 20,
         "reason": f"JD asks {required or '-'} yrs, you have {yours} ({exp_fit})"},
        {"label": "Role fit", "score": role_pts, "max": 15, "reason": role_reason},
        {"label": "Location eligibility", "score": loc_pts, "max": 10, "reason": loc_reason},
    ]
    score = skills_pts + exp_pts + role_pts + loc_pts
    if gaps:  # a role with real gaps should never read as a perfect match
        score = min(score, 94)
    score = max(0, min(100, round(score)))

    red_flags = []
    if re.search(r"\bunpaid\b|\binternship\b", jd, re.IGNORECASE) and "senior" in role_l:
        red_flags.append("Senior title but unpaid/internship wording - check carefully.")
    if required and required >= 6:
        red_flags.append(f"Asks for {required}+ years; expect a hard experience screen.")
    if gaps and sum(g["weight"] for g in gaps) >= 6:
        red_flags.append("Several core requirements are not evidenced in your profile yet.")

    if score >= 75:
        verdict = "Strong match"
    elif score >= 55:
        verdict = "Good match"
    elif score >= 40:
        verdict = "Stretch"
    else:
        verdict = "Weak match"

    matched.sort(key=lambda m: -m["weight"])
    gaps.sort(key=lambda g: -g["weight"])

    if verdict in ("Strong match", "Good match"):
        recommendation = ("Worth applying. Lead with your strongest matched evidence "
                          "and keep the draft specific to this role.")
    elif verdict == "Stretch":
        recommendation = ("Apply only if the role genuinely excites you. Be honest about "
                          "the gaps and show adjacent proof (projects, learning in progress).")
    else:
        recommendation = ("Probably skip, or apply knowing it is a long shot. Your time is "
                          "better spent on roles gated on your evidenced skills.")
    if gaps:
        recommendation += " Gaps to address honestly: " + ", ".join(g["skill"] for g in gaps[:4]) + "."

    return {
        "company": company, "role": role, "score": score, "verdict": verdict,
        "breakdown": breakdown,
        "matched": matched, "gaps": gaps,
        "experience": {"required_years": required, "your_years": yours, "fit": exp_fit},
        "red_flags": red_flags, "recommendation": recommendation,
    }


def profile_from_resume(resume_text: str, fallback: dict) -> dict:
    """Build a matchable profile from any user's pasted resume text.
    Only skills actually mentioned in the resume count as evidence."""
    text = resume_text or ""
    evidence = {}
    for name, pattern, _w, _ev in SKILLS:
        if _mentioned(pattern, text):
            evidence[name] = f"Mentioned in resume ({name})"
    years = [int(n) for n in re.findall(r"(\d+)\s*\+?\s*(?:years?|yrs?)\b", text, re.IGNORECASE)]
    email = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text)
    lines = [ln.strip(" -•\t") for ln in text.splitlines() if ln.strip()]
    name = lines[0] if lines and len(lines[0]) <= 40 and "@" not in lines[0] else fallback.get("name", "Candidate")
    profession, terms = detect_profession(text)
    title = next((ln for ln in lines[:8]
                  if len(ln) <= 60 and any(re.search(p, ln, re.IGNORECASE)
                                           for _n, p, _t in PROFESSIONS)),
                 profession if profession != "General" else "Candidate")
    highlights = [ln for ln in lines
                  if 40 <= len(ln) <= 220 and re.search(
                      r"built|developed|designed|integrat|improv|reduc|led|managed|achieved|increased|handled|%|\bapi\b", ln, re.IGNORECASE)][:4]
    return {
        **fallback,
        "name": name, "title": title,
        "email": email.group(0) if email else fallback.get("email", ""),
        "years_experience": max(years) if years else fallback.get("years_experience", 0),
        "skill_evidence": evidence,
        "profession": profession, "search_terms": terms,
        "highlights": highlights,
        "from_resume": True,
    }


# ---------------------------------------------------------------------------
# Tool 2: draft an application (draft only - this agent never sends)
# ---------------------------------------------------------------------------

def _pick_highlights(jd: str, profile: dict) -> list[str]:
    jd_l = jd.lower()
    picks = []
    rules = [
        (("payment", "bkash", "stripe", "fintech", "gateway"), 0),
        (("api", "performance", "maps", "integration"), 1),
        (("erp", "pos", "inventory", "crm"), 2),
        (("ai", "llm", "openai", "gemini", "document"), 3),
    ]
    highlights = profile.get("highlights", [])
    for keywords, idx in rules:
        if idx < len(highlights) and any(k in jd_l for k in keywords):
            picks.append(highlights[idx])
    for h in highlights:  # always end up with at least two concrete proofs
        if len(picks) >= 2:
            break
        if h not in picks:
            picks.append(h)
    return picks[:3]


DEFAULT_TEMPLATE = """Dear Hiring Team,

I am writing to apply for the {role} position at {company}. I am a {title} based in {location} with {years} years of commercial experience. {skills_sentence}

Relevant highlights:
{highlights}

Portfolio: {portfolio}
GitHub: {github}

Notice period: {notice_period}.
{salary_line}
I would welcome the opportunity to discuss how my experience fits your team. My CV is attached for your review.

Best regards,
{name}
{title} | {location}
{email}

[Draft only - review, attach your CV, and send it yourself.]"""


_FX_CACHE = {}

def convert_salary(amount: float, from_currency: str, to_currency: str) -> dict:
    """Convert a monthly salary between currencies using live ECB rates
    (frankfurter.app, free, no key). Falls back to approximate rates offline."""
    frm, to = from_currency.upper(), to_currency.upper()
    if frm == to:
        return {"amount": amount, "from": frm, "to": to, "converted": amount,
                "rate": 1.0, "source": "same currency"}
    key = (frm, to)
    rate = _FX_CACHE.get(key)
    source = "live rate (ECB via frankfurter.app)"
    if rate is None:
        try:
            data = _get_json(f"https://api.frankfurter.app/latest?from={frm}&to={to}")
            rate = float(data["rates"][to])
            _FX_CACHE[key] = rate
        except Exception:
            approx = {("BDT","USD"):0.0082,("USD","BDT"):122.0,("BDT","EUR"):0.0075,
                      ("EUR","BDT"):133.0,("BDT","GBP"):0.0064,("GBP","BDT"):156.0,
                      ("BDT","INR"):0.70,("INR","BDT"):1.43}
            rate = approx.get(key)
            source = "approximate offline rate - verify before sending"
            if rate is None:
                raise ValueError(f"No exchange rate available for {frm} -> {to}")
    return {"amount": amount, "from": frm, "to": to,
            "converted": round(amount * rate, 2), "rate": rate, "source": source}

def draft_application(company: str, role: str, jd: str, analysis: dict,
                      profile: dict, expected_salary: str = "",
                      template: str | None = None) -> dict:
    top_skills = [m["skill"] for m in analysis["matched"][:5]]
    skills_sentence = (
        "My core skills - " + ", ".join(top_skills) + " - maps directly to what this role asks for."
        if top_skills else
        "My experience matches the requirements described in the circular."
    )
    highlights = "\n".join(f"- {h}" for h in _pick_highlights(jd, profile))

    salary_line = f"Expected salary: {expected_salary}.\n" if expected_salary.strip() else ""
    subject = f"Application for {role} - {profile['name']}"
    values = {
        "company": company, "role": role, "name": profile["name"],
        "title": profile["title"], "location": profile["location"],
        "years": profile["years_experience"], "email": profile["email"],
        "portfolio": profile.get("portfolio", ""), "github": profile.get("github", ""),
        "notice_period": profile.get("notice_period", ""),
        "skills_sentence": skills_sentence, "highlights": highlights,
        "salary_line": salary_line,
        "matched_skills": ", ".join(top_skills),
        "score": analysis.get("score", ""),
    }
    body = template or DEFAULT_TEMPLATE
    for key, value in values.items():
        body = body.replace("{" + key + "}", str(value))
    return {"subject": subject, "body": body}


def enhance_draft_with_gemini(draft_body: str, jd: str) -> str:
    """Optional LLM polish. Requires GEMINI_API_KEY + GEMINI_MODEL in env."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    model = os.environ.get("GEMINI_MODEL", "").strip()
    if not api_key or not model:
        raise RuntimeError(
            "Gemini is not configured. Copy .env.example to .env and set "
            "GEMINI_API_KEY and GEMINI_MODEL, then restart the agent."
        )
    prompt = (
        "Rewrite this job application email to be sharper and more specific to "
        "the job description. Rules: do not invent experience, skills, dates, "
        "or numbers that are not in the draft; keep it under 220 words; keep "
        "the subject line out; return only the email body.\n\n"
        f"JOB DESCRIPTION:\n{jd[:6000]}\n\nDRAFT:\n{draft_body}"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode()
    req = urllib.request.Request(
        url, data=payload,
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode())
    return data["candidates"][0]["content"]["parts"][0]["text"].strip()


# ---------------------------------------------------------------------------
# Tool 3: plan today from the tracker
# ---------------------------------------------------------------------------

def plan_today(applications: list[dict], today: date | None = None) -> list[dict]:
    today = today or date.today()
    actions = []

    def add(priority: int, app: dict, action: str, why: str):
        actions.append({"priority": priority, "company": app["company"],
                        "role": app["role"], "action": action, "why": why})

    for app in applications:
        status = app["status"].lower()
        notes = (app.get("notes") or "").lower()
        deadline = app.get("deadline")
        follow_up = app.get("follow_up_date")

        if deadline:
            days = (date.fromisoformat(deadline) - today).days
            if 0 <= days <= 7 and "draft" in status:
                add(1, app, f"Review and send the {app['company']} draft",
                    f"Deadline {deadline} is in {days} day(s).")
                continue
        if "form" in notes and "verify" in status:
            add(1, app, f"Submit the official form for {app['company']}",
                "The scheduled email alone may not count as an application.")
            continue
        if "draft" in status:
            add(2, app, f"Review the unsent {app['company']} draft",
                "It is ready in your drafts; only your check and send are missing.")
            continue
        if "verify" in status:
            add(2, app, f"Verify the scheduled {app['company']} mail went out",
                "Its scheduled time has passed; confirm it in Sent.")
            continue
        if follow_up and date.fromisoformat(follow_up) <= today and "applied" in status:
            add(3, app, f"Consider a polite follow-up to {app['company']}",
                f"Follow-up date {follow_up} has arrived and no reply is recorded.")
            continue
        if status == "scheduled":
            add(4, app, f"{app['company']} application is scheduled",
                f"Scheduled for {app.get('event_date') or 'a future date'}; no action today.")

    actions.sort(key=lambda a: a["priority"])
    return actions[:6]


# ---------------------------------------------------------------------------
# Tool 4: find live jobs from public job-board APIs, then score them
# ---------------------------------------------------------------------------
# Sources are the boards' own free, keyless public APIs. Both ask for
# attribution with a link back to the listing, so every result carries its
# source name and original URL. Remotive asks for at most ~4 fetches a day,
# so responses are cached on disk for 6 hours.

JOB_SOURCES = [
    # (source, url, region) - region: "international" | "national"
    ("Remotive", "https://remotive.com/api/remote-jobs?category=software-dev&limit=100", "international"),
    ("Remotive", "https://remotive.com/api/remote-jobs?search=laravel&limit=50", "international"),
    ("Remote OK", "https://remoteok.com/api?tags=php", "international"),
    ("Remote OK", "https://remoteok.com/api?tags=laravel", "international"),
    ("Jobicy", "https://jobicy.com/api/v2/remote-jobs?count=50&industry=dev", "international"),
    ("Arbeitnow", "https://www.arbeitnow.com/api/job-board-api", "international"),
    ("Working Nomads", "https://www.workingnomads.com/api/exposed_jobs/", "international"),
    ("We Work Remotely", "https://weworkremotely.com/categories/remote-back-end-programming-jobs.rss", "international"),
    ("We Work Remotely", "https://weworkremotely.com/categories/remote-full-stack-programming-jobs.rss", "international"),
    ("Himalayas", "https://himalayas.app/jobs/api?limit=100", "international"),
]

# Trusted company career boards via public ATS feeds. Add companies you care
# about: {"platform": "greenhouse|lever|ashby", "slug": "<board slug>",
# "company": "<display name>"} - the slug is the last part of the careers URL.
ATS_BOARDS = [
    {"platform": "ashby", "slug": "helpscout", "company": "Help Scout"},
]
CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "job_cache.json")
CACHE_TTL_SECONDS = 6 * 60 * 60
RELEVANT = re.compile(r"\b(php|laravel|backend|back-end|full[\s-]?stack)\b", re.IGNORECASE)
ELIGIBLE_HINTS = ("worldwide", "anywhere", "asia", "apac", "bangladesh", "global",
                  "dhaka", "rajshahi", "chattogram", "chittagong", "khulna", "sylhet")


def _strip_html(text: str) -> str:
    return html_lib.unescape(re.sub(r"<[^>]+>", " ", text or "")).strip()


def _normalize(source: str, raw: dict) -> dict | None:
    if source in ("Remotive", "Arbeitnow"):
        title, company = raw.get("title"), raw.get("company_name")
        url = raw.get("url")
        location = raw.get("candidate_required_location") or raw.get("location") or ""
        description = _strip_html(raw.get("description") or "")
        posted = (raw.get("publication_date") or "")[:10]
        if raw.get("tags"):
            description = " ".join(raw["tags"]) + ". " + description
    elif source == "Jobicy":
        title = raw.get("jobTitle") or raw.get("title")
        company = raw.get("companyName") or raw.get("company_name")
        url = raw.get("url")
        location = raw.get("jobGeo") or raw.get("location") or ""
        description = _strip_html(raw.get("jobDescription") or raw.get("description") or "")
        posted = str(raw.get("pubDate") or "")[:10]
    elif source == "Himalayas":
        title = raw.get("title")
        company = raw.get("companyName")
        url = raw.get("applicationLink") or raw.get("guid")
        restrictions = raw.get("locationRestrictions") or []
        location = ", ".join(restrictions) if restrictions else "Worldwide"
        description = _strip_html(raw.get("description") or raw.get("excerpt") or "")
        posted = ""
    elif source == "Working Nomads":
        title = raw.get("title")
        company = raw.get("company_name") or raw.get("company")
        url, location = raw.get("url"), raw.get("location") or ""
        description = _strip_html(raw.get("description") or "")
        posted = str(raw.get("pub_date") or "")[:10]
        if raw.get("tags"):
            description = str(raw["tags"]) + ". " + description
    elif source == "The Muse":
        title = raw.get("name")
        company = (raw.get("company") or {}).get("name")
        url = (raw.get("refs") or {}).get("landing_page")
        location = ", ".join(loc.get("name", "") for loc in raw.get("locations") or [])
        description = _strip_html(raw.get("contents") or "")
        posted = str(raw.get("publication_date") or "")[:10]
    else:  # Remote OK: first array element is a legal notice, not a job
        title, company = raw.get("position"), raw.get("company")
        url, location = raw.get("url"), raw.get("location") or ""
        description = _strip_html(raw.get("description") or "")
        posted = (raw.get("date") or "")[:10]
        tags = " ".join(raw.get("tags") or [])
        description = f"{tags}. {description}"
    if not title or not company or not url:
        return None
    return {"title": title.strip(), "company": company.strip(), "url": url,
            "location": location.strip(), "description": description,
            "posted": posted, "source": source}


def _parse_rss(xml_text: str, source: str) -> list[dict]:
    """Parse a job RSS feed (We Work Remotely format: 'Company: Role' titles)."""
    import xml.etree.ElementTree as ET
    jobs = []
    for item in ET.fromstring(xml_text).iter("item"):
        def field(tag):
            el = item.find(tag)
            return (el.text or "").strip() if el is not None and el.text else ""
        raw_title, link = field("title"), field("link")
        company, _, title = raw_title.partition(":")
        if not title:
            company, title = "Unknown", raw_title
        description = _strip_html(field("description"))
        if field("skills"):
            description = field("skills") + ". " + description
        if title.strip() and link:
            jobs.append({"title": title.strip(), "company": company.strip(),
                         "url": link, "location": field("region"),
                         "description": description,
                         "posted": field("pubDate")[:16], "source": source})
    return jobs


def _fetch_source(source: str, url: str) -> list[dict]:
    req = urllib.request.Request(
        url, headers={"User-Agent": "PriyamJobSearchAgent/1.0 (personal job search)"}
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        body = resp.read().decode(errors="replace")
    if url.endswith(".rss"):
        return _parse_rss(body, source)
    data = json.loads(body)
    if isinstance(data, dict):
        rows = data.get("jobs") or data.get("data") or data.get("results") or []
    else:
        rows = data
    return [j for j in (_normalize(source, r) for r in rows) if j]


def _fetch_ats_board(board: dict) -> list[dict]:
    """Fetch one company's own careers board via its public ATS feed -
    the most trusted source there is: the employer itself."""
    platform, slug, company = board["platform"], board["slug"], board["company"]
    urls = {
        "greenhouse": f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
        "lever": f"https://api.lever.co/v0/postings/{slug}?mode=json",
        "ashby": f"https://api.ashbyhq.com/posting-api/job-board/{slug}",
    }
    req = urllib.request.Request(
        urls[platform], headers={"User-Agent": "PriyamJobSearchAgent/1.0 (personal job search)"}
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = json.loads(resp.read().decode())
    jobs = []
    for raw in (data.get("jobs") if isinstance(data, dict) else data) or []:
        if platform == "greenhouse":
            title, url = raw.get("title"), raw.get("absolute_url")
            location = (raw.get("location") or {}).get("name", "")
            description = _strip_html(html_lib.unescape(raw.get("content") or ""))
            posted = str(raw.get("first_published") or "")[:10]
        elif platform == "lever":
            title, url = raw.get("text"), raw.get("hostedUrl")
            location = (raw.get("categories") or {}).get("location", "")
            description = _strip_html(raw.get("descriptionPlain") or raw.get("description") or "")
            posted = ""
        else:  # ashby
            title, url = raw.get("title"), raw.get("jobUrl") or raw.get("applyUrl")
            location = raw.get("location") or ("Remote" if raw.get("isRemote") else "")
            description = _strip_html(raw.get("descriptionHtml") or "")
            posted = str(raw.get("publishedAt") or "")[:10]
        if title and url:
            jobs.append({"title": title.strip(), "company": company, "url": url,
                         "location": location, "description": description,
                         "posted": posted, "source": f"{company} careers ({platform})"})
    return jobs


def _load_cache() -> dict | None:
    try:
        with open(CACHE_PATH, encoding="utf-8") as fh:
            cache = json.load(fh)
        if time.time() - cache["fetched_at"] < CACHE_TTL_SECONDS:
            return cache
    except (OSError, ValueError, KeyError):
        pass
    return None


def _fetch_jooble_bd(terms: list[str] | None = None) -> list[dict]:
    """Jooble aggregates Bangladesh portals (incl. Bdjobs listings).
    Needs a free API key: set JOOBLE_API_KEY in .env."""
    key = os.environ.get("JOOBLE_API_KEY", "").strip()
    if not key:
        return []
    jobs = []
    # Jooble often returns nothing for location="Bangladesh" (no BD domain),
    # so also search Dhaka and keyword-only with Bangladesh in the query.
    terms = terms or ["software developer"]
    searches = [(t, "Dhaka") for t in terms[:2]] + [(t + " Bangladesh", "") for t in terms[:2]] + [(terms[0], "Bangladesh")]
    for keywords, location in searches:
        payload = json.dumps({"keywords": keywords, "location": location}).encode()
        # A key is issued for one Jooble domain; try the configured one,
        # then the global and India domains (BD listings surface via both).
        domains = []
        for d in (os.environ.get("JOOBLE_DOMAIN", "").strip(),
                  "jooble.org", "in.jooble.org"):
            if d and d not in domains:
                domains.append(d)
        data, last_exc = None, None
        for domain in domains:
            req = urllib.request.Request(
                f"https://{domain}/api/{key}", data=payload,
                headers={"Content-Type": "application/json",
                         "User-Agent": "PriyamJobSearchAgent/1.0 (personal job search)"})
            try:
                with urllib.request.urlopen(req, timeout=25) as resp:
                    data = json.loads(resp.read().decode())
                break
            except Exception as exc:
                last_exc = exc
        if data is None:
            raise last_exc
        for raw in data.get("jobs") or []:
            if raw.get("title") and raw.get("link"):
                jobs.append({"title": raw["title"].strip(),
                             "company": (raw.get("company") or "Unknown").strip(),
                             "url": raw["link"], "location": raw.get("location") or "Bangladesh",
                             "description": _strip_html(raw.get("snippet") or ""),
                             "posted": str(raw.get("updated") or "")[:10],
                             "source": "Jooble (BD portals)"})
    return jobs


def _fetch_bdjobs_searchapi(terms: list[str] | None = None) -> list[dict]:
    """Bdjobs has no public API. SearchApi offers a Bdjobs engine;
    set SEARCHAPI_API_KEY in .env to enable it."""
    key = os.environ.get("SEARCHAPI_API_KEY", "").strip()
    if not key:
        return []
    jobs = []
    for query in (terms or ["software developer"])[:2]:
        url = ("https://www.searchapi.io/api/v1/search?engine=bdjobs_jobs&q="
               + urllib.parse.quote(query))
        req = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {key}",
            "User-Agent": "PriyamJobSearchAgent/1.0 (personal job search)"})
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode())
        for raw in data.get("jobs") or []:
            title = raw.get("title")
            link = raw.get("link") or raw.get("url")
            if title and link:
                # SearchApi's Bdjobs engine names the employer company_name;
                # enrich the description with the structured fields it returns
                # so scoring/drafts see experience, salary and deadline.
                extra = " ".join(str(raw.get(k)) for k in
                                 ("experience", "education", "salary", "category")
                                 if raw.get(k))
                desc = _strip_html(raw.get("description") or title)
                jobs.append({"title": title.strip(),
                             "company": (raw.get("company_name") or raw.get("company")
                                         or raw.get("employer") or "Unknown"),
                             "url": link, "location": raw.get("location") or "Bangladesh",
                             "description": (desc + " " + extra).strip(),
                             "posted": str(raw.get("published_at") or raw.get("posted") or ""),
                             "source": "Bdjobs (via SearchApi)"})
    return jobs


def portal_search_links(profile: dict) -> list[dict]:
    """LinkedIn, Facebook, Bdjobs and friends offer no public job API, so
    instead of scraping against their terms the agent builds ready-made
    searches for the user's stack. Click, scan, paste the JD into the
    analyzer - scoring and drafting work exactly the same."""
    keyword = profile_search_terms(profile)[0]
    q = urllib.parse.quote(keyword)
    return [
        {"name": "LinkedIn Jobs (Bangladesh)", "region": "national",
         "url": f"https://www.linkedin.com/jobs/search/?keywords={q}&location=Bangladesh"},
        {"name": "LinkedIn Jobs (Remote, worldwide)", "region": "international",
         "url": f"https://www.linkedin.com/jobs/search/?keywords={q}&f_WT=2"},
        {"name": "Facebook Jobs search", "region": "national",
         "url": f"https://www.facebook.com/jobs/search/?q={q}"},
        {"name": "Bdjobs", "region": "national",
         "url": f"https://bdjobs.com/h/jobs?lang=en&txtsearch={urllib.parse.quote(keyword)}"},
        {"name": "Chakri.com", "region": "national",
         "url": f"https://www.chakri.com/search?query={q}"},
        {"name": "Skill.jobs", "region": "national",
         "url": f"https://skill.jobs/search?query={q}"},
        {"name": "Indeed (Bangladesh)", "region": "national",
         "url": f"https://bd.indeed.com/jobs?q={q}"},
        {"name": "Glassdoor", "region": "international",
         "url": f"https://www.glassdoor.com/Job/jobs.htm?sc.keyword={q}"},
    ]


def find_jobs(profile: dict, limit: int = 10, force_refresh: bool = False,
              min_score: int = 0, eligible_only: bool = False, scope: str = "all",
              template: str | None = None, expected_salary: str = "") -> dict:
    """Fetch live listings, keep profession-relevant ones, score each
    against the profile, and return the best matches with source links."""
    terms = profile_search_terms(profile)
    cache = None if force_refresh else _load_cache()
    if cache and cache.get("terms") != terms:
        cache = None  # cached listings were fetched for another profession
    errors = []
    if cache:
        jobs, fetched_at, from_cache = cache["jobs"], cache["fetched_at"], True
    else:
        jobs, fetched_at, from_cache = [], time.time(), False
        sources = list(JOB_SOURCES)
        for t in terms[:2]:
            sources.append(("Remotive", "https://remotive.com/api/remote-jobs?search=" + urllib.parse.quote(t) + "&limit=50", "international"))
        for source, url, region in sources:
            if scope != "all" and region != scope:
                continue
            try:
                for job in _fetch_source(source, url):
                    job["region"] = region
                    jobs.append(job)
            except Exception as exc:  # one board down should not kill the search
                errors.append(f"{source}: {exc}")
        if scope in ("all", "national"):
            for fetcher, label in ((_fetch_jooble_bd, "Jooble (BD)"),
                                   (_fetch_bdjobs_searchapi, "Bdjobs (SearchApi)")):
                try:
                    for job in fetcher(terms):
                        job["region"] = "national"
                        jobs.append(job)
                except Exception as exc:
                    errors.append(f"{label}: {exc}")
            if not os.environ.get("JOOBLE_API_KEY") and not os.environ.get("SEARCHAPI_API_KEY"):
                errors.append("National portals: add a free JOOBLE_API_KEY (or SEARCHAPI_API_KEY "
                              "for Bdjobs) to .env - Bdjobs/Chakri/Skill.jobs have no public API. "
                              "Portal search links below work right now.")
        if scope in ("all", "international"):
            for board in ATS_BOARDS:
                try:
                    for job in _fetch_ats_board(board):
                        job["region"] = "international"
                        jobs.append(job)
                except Exception as exc:
                    errors.append(f"{board['company']} careers: {exc}")
        if jobs:
            os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
            with open(CACHE_PATH, "w", encoding="utf-8") as fh:
                json.dump({"fetched_at": fetched_at, "jobs": jobs, "terms": terms}, fh)
        elif errors:
            raise RuntimeError(
                "Could not reach the job boards (" + "; ".join(errors) +
                "). Check your internet connection and try again."
            )

    seen, scored = set(), []
    for job in jobs:
        if scope != "all" and job.get("region", "international") != scope:
            continue
        key = (job["company"].lower(), job["title"].lower())
        head = f"{job['title']} {job['description'][:600]}"
        if key in seen:
            continue
        analysis = analyze_job(job["company"], job["title"], job["description"],
                               profile, location=job["location"])
        prof_name, _t = detect_profession(
            " ".join([profile.get("title", ""), profile.get("profession", ""),
                      " ".join(profile_skill_evidence(profile))]))
        prof_pattern = next((p for n, p, _x in PROFESSIONS if n == prof_name), None)
        title_in_field = bool(prof_pattern and re.search(prof_pattern, job["title"], re.IGNORECASE))
        # A fintech's "QA Automation Engineer" mentions banking/sales in the
        # description, but it is still a software job - title wins.
        tech_title = re.search(r"software|developer|programmer|engineer|engineering|qa\b|devops|data\s+scientist|machine\s+learning",
                               job["title"], re.IGNORECASE)
        if tech_title and prof_name not in ("Software / IT", "Engineering (non-IT)"):
            continue
        generic = {"Communication", "Team leadership", "MS Office", "Excel / Sheets", "Git", "HTML/CSS"}
        core_matched = [m for m in analysis["matched"] if m["skill"] not in generic]
        if not title_in_field and (len(core_matched) < 2 or analysis["score"] < 45):
            continue
        seen.add(key)
        location_l = job["location"].lower()
        eligible = (not location_l) or any(h in location_l for h in ELIGIBLE_HINTS)
        if analysis["score"] < min_score or (eligible_only and not eligible):
            continue
        draft = draft_application(job["company"], job["title"], job["description"],
                                  analysis, profile, expected_salary=expected_salary,
                                  template=template)
        scored.append({
            **job,
            "score": analysis["score"],
            "verdict": analysis["verdict"],
            "breakdown": analysis["breakdown"],
            "draft_subject": draft["subject"],
            "draft_body": draft["body"],
            "matched": [m["skill"] for m in analysis["matched"][:5]],
            "gaps": [g["skill"] for g in analysis["gaps"][:4]],
            "location_note": "Likely open to you" if eligible
                             else f"Check location restriction: {job['location']}",
            "eligible": eligible,
        })
    scored.sort(key=lambda j: (j.get("region") == "national",
                               j["eligible"] and j["score"] >= 40, j["score"]), reverse=True)
    return {"portal_links": portal_search_links(profile),
            "jobs": scored[:limit], "total_scanned": len(jobs),
            "relevant": len(scored), "from_cache": from_cache,
            "profession": prof_name, "search_terms": terms,
            "fetched_at": fetched_at, "errors": errors}


# ---------------------------------------------------------------------------
# Agent router: pick tools from a natural-language request
# ---------------------------------------------------------------------------

def handle_message(message: str, applications: list[dict], profile: dict,
                   job_finder=None) -> dict:
    msg = message.strip()
    low = msg.lower()
    tools: list[str] = []

    if any(k in low for k in ("find job", "search job", "find me job", "new job", "job opening")):
        tools += ["finder.find_jobs", "analyzer.analyze_job"]
        finder = job_finder or (lambda: find_jobs(profile))
        try:
            result = finder()
        except RuntimeError as exc:
            return {"reply": str(exc), "tools_used": tools}
        if not result["jobs"]:
            return {"reply": "I searched the live boards but found no relevant "
                             "roles worth showing right now. Try again later - new roles "
                             "land through the day.",
                    "tools_used": tools, "jobs": []}
        lines = [
            f"{i}. {j['title']} at {j['company']} - {j['score']}/100 ({j['verdict']}), "
            f"{j['location_note']}. Via {j['source']}: {j['url']}"
            for i, j in enumerate(result["jobs"][:5], 1)
        ]
        reply = (f"I scanned {result['total_scanned']} live listings and scored the "
                 f"{result['relevant']} relevant ones. Top matches:\n"
                 + "\n".join(lines)
                 + "\nOpen the Find Jobs panel to analyze one and draft an application. "
                   "I will not apply for you - drafts only.")
        return {"reply": reply, "tools_used": tools, "jobs": result["jobs"]}

    if any(k in low for k in ("today", "plan", "what should i do", "next step", "priorit")):
        tools += ["tracker.list", "planner.plan_today"]
        actions = plan_today(applications)
        if not actions:
            reply = "Nothing urgent in the tracker. Good day to find one new strong-match role and draft it."
        else:
            lines = [f"{i}. {a['action']} - {a['why']}" for i, a in enumerate(actions, 1)]
            reply = "Here is your prioritized plan:\n" + "\n".join(lines)
        return {"reply": reply, "tools_used": tools, "actions": actions}

    if any(k in low for k in ("tracker", "applications", "status", "pipeline")):
        tools += ["tracker.list"]
        counts: dict[str, int] = {}
        for app in applications:
            counts[app["status"]] = counts.get(app["status"], 0) + 1
        summary = ", ".join(f"{n} x {s}" for s, n in sorted(counts.items()))
        lines = [f"- {a['company']} ({a['role']}): {a['status']}" for a in applications]
        return {"reply": f"Pipeline: {summary}.\n" + "\n".join(lines),
                "tools_used": tools}

    if low.startswith("analyze") or len(msg) > 300:
        jd = re.sub(r"^analyze[:\s]*", "", msg, flags=re.IGNORECASE)
        tools += ["analyzer.analyze_job"]
        analysis = analyze_job("the company", "the role", jd, profile)
        matched = ", ".join(m["skill"] for m in analysis["matched"]) or "none detected"
        gaps = ", ".join(g["skill"] for g in analysis["gaps"]) or "none detected"
        reply = (
            f"Match score: {analysis['score']}/100 ({analysis['verdict']}).\n"
            f"Matched: {matched}.\nGaps: {gaps}.\n{analysis['recommendation']}\n"
            "Paste it into the analyzer panel with the company and role to get a tailored draft."
        )
        return {"reply": reply, "tools_used": tools, "analysis": analysis}

    tools += ["router.help"]
    return {
        "reply": (
            "I can run these tools for you:\n"
            "1. Ask \"find jobs for me\" and I will search live job boards and score the matches.\n"
            "2. Ask \"what should I do today?\" for a prioritized plan from your tracker.\n"
            "3. Ask \"show my tracker\" for the application pipeline.\n"
            "4. Paste a job description (or start with \"analyze:\") for a match score and gaps.\n"
            "For a tailored draft, use the analyzer panel on the left. I only draft - I never send applications."
        ),
        "tools_used": tools,
    }


# ---------------------------------------------------------------------------
# Resume file text extraction (PDF / DOCX, standard library only)
# ---------------------------------------------------------------------------

def extract_resume_text(filename: str, data: bytes) -> str:
    """Extract plain text from an uploaded resume so matching can use the
    file directly - no manual copy-paste needed. DOCX is a zip of XML;
    PDF text is pulled from its (usually zlib-compressed) content streams.
    Scanned/image-only PDFs have no text layer and will return little."""
    name = (filename or "").lower()
    if name.endswith(".docx"):
        import io
        import zipfile
        import xml.etree.ElementTree as ET
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            xml = zf.read("word/document.xml")
        root = ET.fromstring(xml)
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        lines = []
        for para in root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"):
            text = "".join(node.text or "" for node in para.iter(
                "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"))
            if text.strip():
                lines.append(text.strip())
        return "\n".join(lines)
    if name.endswith(".pdf"):
        import zlib
        chunks = []
        for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.DOTALL):
            raw = match.group(1)
            try:
                raw = zlib.decompress(raw)
            except zlib.error:
                pass
            # Text-showing operators: (text) Tj and [(a) 10 (b)] TJ
            for s in re.findall(rb"\((?:[^()\\]|\\.)*\)\s*Tj", raw):
                chunks.append(s[1:s.rfind(b")")])
            for arr in re.findall(rb"\[(.*?)\]\s*TJ", raw, re.DOTALL):
                parts = re.findall(rb"\((?:[^()\\]|\\.)*\)", arr)
                chunks.append(b"".join(p_[1:-1] for p_ in parts))
        text = b"\n".join(chunks).decode("latin-1", errors="replace")
        text = text.replace("\\(", "(").replace("\\)", ")").replace("\\\\", "\\")
        return "\n".join(ln.strip() for ln in text.splitlines() if ln.strip())
    if name.endswith(".txt"):
        return data.decode("utf-8", errors="replace")
    raise ValueError("Use a PDF, DOCX, or TXT resume for matching. "
                     "Old .doc files: save as DOCX or PDF first.")
