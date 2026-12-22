"""Approval-gated email sending.

The agent never sends on its own. A draft sits in the outbox until the user
opens the preview (recipient, subject, body, resume attachment) and clicks
Approve & Send, or schedules it for a chosen time. Sending uses the user's
own SMTP account from .env - no credentials are stored in code.
"""

from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage


def smtp_configured() -> bool:
    return bool(os.environ.get("SMTP_HOST") and os.environ.get("SMTP_USER")
                and os.environ.get("SMTP_PASS"))


def build_message(item: dict) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER", "")
    msg["To"] = item["recipient_email"]
    msg["Subject"] = item["subject"]
    msg.set_content(item["body"])
    path = item.get("attachment_path")
    if path and os.path.isfile(path):
        with open(path, "rb") as fh:
            data = fh.read()
        ext = os.path.splitext(path)[1].lower()
        subtype = {".pdf": "pdf", ".doc": "msword",
                   ".docx": "vnd.openxmlformats-officedocument.wordprocessingml.document"}.get(ext, "octet-stream")
        msg.add_attachment(data, maintype="application", subtype=subtype,
                           filename=item.get("attachment_name") or os.path.basename(path))
    return msg


def send_item(item: dict) -> None:
    if not smtp_configured():
        raise RuntimeError(
            "SMTP is not configured. Copy .env.example to .env and set SMTP_HOST, "
            "SMTP_PORT, SMTP_USER, SMTP_PASS (use an app password for Gmail), then restart."
        )
    host = os.environ["SMTP_HOST"]
    port = int(os.environ.get("SMTP_PORT", "587"))
    with smtplib.SMTP(host, port, timeout=30) as server:
        server.starttls()
        server.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"])
        server.send_message(build_message(item))
