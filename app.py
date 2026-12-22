"""Run the job-search agent:  python3 app.py --open

Standard library only - no pip install needed. Binds to 127.0.0.1 so it is
only reachable from your own machine. It drafts applications; it has no
code path that sends email or submits a form.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import threading
import time
from datetime import datetime
import os
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import agent as agent_core
import gmail_sync
import mailer
from api_auth import cors_origin, is_authorized, parse_allowed_origins
from store import STATUSES, Store

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")


def load_env_file():
    """Tiny .env loader so GEMINI_API_KEY can live outside the code."""
    path = os.path.join(BASE_DIR, ".env")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


load_env_file()

_profile_path = os.path.join(BASE_DIR, "profile.json")
if not os.path.exists(_profile_path):  # fresh clone: use the generic example
    _profile_path = os.path.join(BASE_DIR, "profile.example.json")
with open(_profile_path, encoding="utf-8") as fh:
    PROFILE = json.load(fh)

STORE = Store()


def resolve_profile(data: dict) -> dict:
    """Any user's pasted resume becomes their matching profile for this request."""
    resume = (data.get("resume_text") or "").strip()
    if len(resume) >= 80:
        return agent_core.profile_from_resume(resume, PROFILE)
    return PROFILE


def try_send(item: dict) -> dict:
    """Send an approved outbox item; record outcome either way."""
    try:
        mailer.send_item(item)
        return STORE.update_outbox(item["id"], status="sent",
                                   sent_at=datetime.now().isoformat(timespec="seconds"),
                                   error=None)
    except Exception as exc:
        return STORE.update_outbox(item["id"], status="approved_send_failed",
                                   error=str(exc))


def scheduler_loop():
    """Send approved-and-scheduled mails when due; sync tracker from Gmail."""
    ticks = 0
    while True:
        time.sleep(30)
        ticks += 1
        now = datetime.now().isoformat(timespec="seconds")
        for item in STORE.due_scheduled(now):
            try_send(item)
        if ticks % 10 == 0:  # every ~5 minutes
            try:
                gmail_sync.sync_tracker(STORE)
            except Exception:
                pass  # mailbox sync must never kill the scheduler

# Optional integration settings (see api_auth.py). Empty key = local dev
# mode with no auth; set AGENT_API_KEY before exposing beyond localhost.
API_KEY = os.environ.get("AGENT_API_KEY", "")
ALLOWED_ORIGINS = parse_allowed_origins(os.environ.get("AGENT_ALLOWED_ORIGINS", ""))


class Handler(BaseHTTPRequestHandler):
    # -- helpers ---------------------------------------------------------
    def _send_cors_headers(self):
        origin = cors_origin(self.headers.get("Origin"), ALLOWED_ORIGINS)
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")

    def _send_json(self, payload, status=200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self._send_cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _require_auth(self, path):
        """True if the request may proceed; sends 401 and returns False if not.

        /api/health stays public so other apps can check the agent is up
        without holding the key; it reveals nothing personal.
        """
        if path == "/api/health" or is_authorized(self.headers, API_KEY):
            return True
        self._send_json(
            {"error": "Unauthorized: send your key as X-API-Key header"}, 401)
        return False

    def do_OPTIONS(self):
        # Browser preflight for cross-origin calls from another web app.
        self.send_response(204)
        self._send_cors_headers()
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header(
            "Access-Control-Allow-Headers", "Content-Type, X-API-Key, Authorization")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        return json.loads(self.rfile.read(length).decode() or "{}")

    def log_message(self, *args):  # keep the terminal quiet
        pass

    # -- routes ----------------------------------------------------------
    def do_GET(self):
        path = urlparse(self.path).path
        if path.startswith("/api/") and not self._require_auth(path):
            return
        if path == "/api/health":
            return self._send_json({
                "status": "ok", "service": "job-search-agent",
                "auth_required": bool(API_KEY),
            })
        if path == "/api/profile":
            return self._send_json({"profile": PROFILE, "statuses": STATUSES})
        if path == "/api/applications":
            return self._send_json({"applications": STORE.list_applications(),
                                    "gmail_sync_configured": gmail_sync.imap_configured()})
        if path == "/api/outbox":
            return self._send_json({"items": STORE.list_outbox(),
                                    "smtp_configured": mailer.smtp_configured()})
        if path == "/api/plan":
            apps = STORE.list_applications()
            return self._send_json({"actions": agent_core.plan_today(apps)})
        return self._serve_static(path)

    def do_POST(self):
        path = urlparse(self.path).path
        if path.startswith("/api/") and not self._require_auth(path):
            return
        try:
            data = self._read_json()
            if path == "/api/sync-gmail":
                try:
                    return self._send_json(gmail_sync.sync_tracker(STORE))
                except Exception as exc:
                    return self._send_json({"error": str(exc)}, 400)
            if path == "/api/convert-salary":
                try:
                    result = agent_core.convert_salary(
                        float(data.get("amount") or 0),
                        data.get("from_currency") or "BDT",
                        data.get("to_currency") or "BDT")
                except Exception as exc:
                    return self._send_json({"error": str(exc)}, 400)
                return self._send_json(result)
            if path == "/api/analyze":
                company = (data.get("company") or "").strip() or "the company"
                role = (data.get("role") or "").strip() or "the role"
                jd = data.get("jd") or ""
                profile = resolve_profile(data)
                analysis = agent_core.analyze_job(company, role, jd, profile,
                                                  location=data.get("location") or "")
                draft = agent_core.draft_application(
                    company, role, jd, analysis, profile,
                    expected_salary=data.get("expected_salary") or "",
                    template=(data.get("template") or "").strip() or None,
                )
                return self._send_json({
                    "analysis": analysis,
                    "draft": draft,
                    "tools_used": ["analyzer.analyze_job", "drafter.draft_application"],
                })
            if path == "/api/find-jobs":
                result = agent_core.find_jobs(
                    resolve_profile(data),
                    force_refresh=bool(data.get("force_refresh")),
                    min_score=int(data.get("min_score") or 0),
                    eligible_only=bool(data.get("eligible_only")),
                    scope=data.get("scope") or "all",
                    template=(data.get("template") or "").strip() or None,
                    expected_salary=data.get("expected_salary") or "",
                )
                result["tools_used"] = ["finder.find_jobs", "analyzer.analyze_job"]
                return self._send_json(result)
            if path == "/api/resume-extract":
                raw = base64.b64decode(data.get("content_base64") or "")
                if len(raw) > 5 * 1024 * 1024:
                    return self._send_json({"error": "Resume file is over 5 MB"}, 400)
                try:
                    text = agent_core.extract_resume_text(data.get("name") or "", raw)
                except Exception as exc:
                    return self._send_json({"error": f"Could not read that resume: {exc}"}, 400)
                if len(text.strip()) < 80:
                    return self._send_json(
                        {"error": "Almost no text found in that file - it may be a scanned "
                                  "image PDF. Paste the resume text instead.", "text": text}, 400)
                profile = agent_core.profile_from_resume(text, PROFILE)
                return self._send_json({
                    "text": text,
                    "detected": {"name": profile["name"], "title": profile["title"],
                                 "years_experience": profile["years_experience"],
                                 "skills": sorted(profile["skill_evidence"])},
                })
            if path == "/api/outbox":
                item = STORE.create_outbox(
                    company=data.get("company") or "", role=data.get("role") or "",
                    job_url=data.get("job_url") or "", score=data.get("score"),
                    recipient_email=(data.get("recipient_email") or "").strip(),
                    subject=data.get("subject") or "", body=data.get("body") or "",
                )
                # Optional resume attachment (base64 from the browser).
                att = data.get("attachment") or {}
                if att.get("content_base64") and att.get("name"):
                    raw = base64.b64decode(att["content_base64"])
                    if len(raw) > 5 * 1024 * 1024:
                        return self._send_json({"error": "Resume file is over 5 MB"}, 400)
                    safe = re.sub(r"[^A-Za-z0-9._-]", "_", att["name"])
                    if not safe.lower().endswith((".pdf", ".doc", ".docx")):
                        return self._send_json({"error": "Resume must be PDF, DOC, or DOCX"}, 400)
                    folder = os.path.join(BASE_DIR, "data", "attachments")
                    os.makedirs(folder, exist_ok=True)
                    path_file = os.path.join(folder, f"{item['id']}_{safe}")
                    with open(path_file, "wb") as fh:
                        fh.write(raw)
                    item = STORE.update_outbox(item["id"], attachment_name=safe,
                                               attachment_path=path_file)
                item["smtp_configured"] = mailer.smtp_configured()
                return self._send_json({"item": item})
            if path.startswith("/api/outbox/") and path.endswith("/approve"):
                item_id = int(path.split("/")[3])
                item = STORE.get_outbox(item_id)
                if item is None:
                    return self._send_json({"error": "Outbox item not found"}, 404)
                recipient = (data.get("recipient_email") or item["recipient_email"] or "").strip()
                if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", recipient):
                    return self._send_json(
                        {"error": "Enter a valid recipient email before approving"}, 400)
                action = data.get("action")
                if action == "schedule":
                    when = (data.get("scheduled_at") or "").strip()
                    if not when:
                        return self._send_json({"error": "Pick a date and time to schedule"}, 400)
                    item = STORE.update_outbox(item_id, recipient_email=recipient,
                                               status="scheduled", scheduled_at=when)
                    return self._send_json({"item": item})
                if action == "send_now":
                    item = STORE.update_outbox(item_id, recipient_email=recipient,
                                               status="approved")
                    item = try_send(item)
                    return self._send_json({"item": item})
                return self._send_json({"error": "Unknown approval action"}, 400)
            if path == "/api/chat":
                result = agent_core.handle_message(
                    data.get("message") or "", STORE.list_applications(), PROFILE
                )
                return self._send_json(result)
            if path == "/api/applications":
                app = STORE.add_application(
                    company=(data.get("company") or "").strip(),
                    role=(data.get("role") or "").strip(),
                    status=data.get("status") or "Draft - unsent",
                    notes=data.get("notes") or "Draft created by job-search agent; review before sending.",
                    score=data.get("score"),
                )
                return self._send_json({"application": app})
            if path.startswith("/api/applications/") and path.endswith("/status"):
                app_id = int(path.split("/")[3])
                app = STORE.update_status(app_id, data.get("status") or "")
                if app is None:
                    return self._send_json({"error": "Application not found"}, 404)
                return self._send_json({"application": app})
            if path == "/api/enhance":
                improved = agent_core.enhance_draft_with_gemini(
                    data.get("draft") or "", data.get("jd") or ""
                )
                return self._send_json({"draft": improved,
                                        "tools_used": ["llm.gemini_enhance"]})
            return self._send_json({"error": "Unknown route"}, 404)
        except Exception as exc:  # surface a readable error to the UI
            return self._send_json({"error": str(exc)}, 400)

    def _serve_static(self, path):
        if path == "/":
            path = "/index.html"
        full = os.path.normpath(os.path.join(STATIC_DIR, path.lstrip("/")))
        if not full.startswith(STATIC_DIR) or not os.path.isfile(full):
            return self._send_json({"error": "Not found"}, 404)
        types = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}
        ext = os.path.splitext(full)[1]
        with open(full, "rb") as fh:
            body = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", types.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description="Priyam's job-search agent")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8765")))
    parser.add_argument(
        "--host", default=os.environ.get("HOST", "127.0.0.1"),
        help="Bind address. Default 127.0.0.1 (this machine only). "
             "Use 0.0.0.0 for LAN/mobile testing - set AGENT_API_KEY first.")
    parser.add_argument("--open", action="store_true", help="Open the UI in your browser")
    args = parser.parse_args()

    if args.host not in ("127.0.0.1", "localhost") and not API_KEY:
        print("WARNING: binding beyond localhost without AGENT_API_KEY - "
              "anyone who can reach this port can read your profile and "
              "tracker. Set AGENT_API_KEY in .env first.")
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    url = f"http://127.0.0.1:{args.port}"
    print(f"Job-search agent running at {url}  (Ctrl+C to stop)")
    print("Approval-gated sending: nothing is emailed until you preview and approve it.")
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
