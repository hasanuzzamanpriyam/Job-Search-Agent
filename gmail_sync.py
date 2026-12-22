"""Auto-sync tracker statuses from the user's own mailbox (read-only IMAP).

Why: the user often sends/schedules application mails directly in Gmail.
Without sync, the tracker keeps saying "Draft - unsent" / "Scheduled" and he
must fix statuses by hand. With IMAP configured (same Gmail App Password as
SMTP), the agent checks Sent + Drafts + Scheduled folders, matches messages
to tracker rows by recipient address (from notes) or company name, and moves
statuses forward automatically: sent -> Applied, scheduled -> Scheduled,
still in drafts -> Draft - unsent. It never moves a status backwards and
never touches Interview/Offer/Rejected/Closed rows.

Config (.env): IMAP_HOST (default imap.gmail.com), IMAP_USER / IMAP_PASS
(fall back to SMTP_USER / SMTP_PASS).
"""
from __future__ import annotations

import email
import imaplib
import os
import re
from email.header import decode_header

FORWARD_ONLY = {"Draft - unsent": 0, "Scheduled - verify": 1, "Scheduled": 1,
                "Applied": 2, "Receipt confirmed": 3}
TERMINAL = {"Interview", "Offer", "Rejected", "Closed"}
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def imap_configured() -> bool:
    user = os.environ.get("IMAP_USER") or os.environ.get("SMTP_USER")
    pw = os.environ.get("IMAP_PASS") or os.environ.get("SMTP_PASS")
    return bool(user and pw)


def _decode(value: str) -> str:
    parts = []
    for chunk, enc in decode_header(value or ""):
        parts.append(chunk.decode(enc or "utf-8", "replace")
                     if isinstance(chunk, bytes) else chunk)
    return "".join(parts)


def match_status(app: dict, sent: list[dict], scheduled: list[dict],
                 drafts: list[dict]) -> str | None:
    """Pure matcher: given mailbox headers, decide the new status or None."""
    if app["status"] in TERMINAL:
        return None
    notes_emails = {e.lower() for e in EMAIL_RE.findall(app.get("notes") or "")}
    company = (app.get("company") or "").lower()

    def hits(msgs):
        for m in msgs:
            to = (m.get("to") or "").lower()
            subj = (m.get("subject") or "").lower()
            if notes_emails & set(EMAIL_RE.findall(to)):
                return True
            if company and len(company) > 3 and company in subj:
                return True
        return False

    target = None
    if hits(sent):
        target = "Applied"
    elif hits(scheduled):
        target = "Scheduled"
    elif hits(drafts):
        target = "Draft - unsent"
    if target is None:
        return None
    if FORWARD_ONLY.get(target, 0) > FORWARD_ONLY.get(app["status"], 0):
        return target
    if app["status"] == "Scheduled - verify" and target == "Scheduled":
        return target
    return None


def _fetch_headers(conn: imaplib.IMAP4_SSL, folder: str, limit: int = 200):
    try:
        status, _ = conn.select(f'"{folder}"', readonly=True)
        if status != "OK":
            return []
    except Exception:
        return []
    status, data = conn.search(None, "ALL")
    if status != "OK" or not data or not data[0]:
        return []
    ids = data[0].split()[-limit:]
    out = []
    for mid in ids:
        status, parts = conn.fetch(
            mid, "(BODY.PEEK[HEADER.FIELDS (TO SUBJECT DATE)])")
        if status != "OK":
            continue
        for part in parts:
            if isinstance(part, tuple):
                msg = email.message_from_bytes(part[1])
                out.append({"to": _decode(msg.get("To", "")),
                            "subject": _decode(msg.get("Subject", "")),
                            "date": msg.get("Date", "")})
    return out


def sync_tracker(store) -> dict:
    """Read mailbox folders and update tracker statuses. Returns a report."""
    if not imap_configured():
        return {"configured": False, "updated": [],
                "note": "Set IMAP_USER/IMAP_PASS (or SMTP_USER/SMTP_PASS) in .env"}
    host = os.environ.get("IMAP_HOST", "imap.gmail.com")
    user = os.environ.get("IMAP_USER") or os.environ["SMTP_USER"]
    pw = os.environ.get("IMAP_PASS") or os.environ["SMTP_PASS"]
    with imaplib.IMAP4_SSL(host, 993, timeout=30) as conn:
        conn.login(user, pw)
        sent = _fetch_headers(conn, "[Gmail]/Sent Mail") or _fetch_headers(conn, "Sent")
        scheduled = _fetch_headers(conn, "[Gmail]/Scheduled")
        drafts = _fetch_headers(conn, "[Gmail]/Drafts") or _fetch_headers(conn, "Drafts")
    updated = []
    for app in store.list_applications():
        new = match_status(app, sent, scheduled, drafts)
        if new and new != app["status"]:
            store.update_status(app["id"], new)
            updated.append({"company": app["company"],
                            "from": app["status"], "to": new})
    return {"configured": True, "updated": updated,
            "checked": {"sent": len(sent), "scheduled": len(scheduled),
                        "drafts": len(drafts)}}
