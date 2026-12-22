"""SQLite tracker for applications.

Seeded once with Priyam's real pipeline as of 22 Dec 2026 so the planner
has something true to work with on first run. After that, the database is
yours: add applications from the UI and update statuses as replies come in.
"""

from __future__ import annotations

import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB = os.path.join(BASE_DIR, "data", "job_search.db")

STATUSES = [
    "Draft - unsent",
    "Scheduled",
    "Scheduled - verify",
    "Applied",
    "Receipt confirmed",
    "Interview",
    "Offer",
    "Rejected",
    "Closed",
]

# company, role, status, event_date, follow_up_date, deadline, notes
SEED = [
    ("Barikoi", "Backend Software Engineer", "Applied", "2026-12-20", "2026-12-27", None,
     "Application sent to hello@barikoi.com. Watching for a reply."),
    ("DataCrata", "Backend Software Engineer", "Applied", "2026-12-20", "2026-12-27", None,
     "Application sent to connect@datacrata.com. Watching for a reply."),
    ("CentralReach", "AI Integration Engineer", "Receipt confirmed", "2026-12-20", "2027-01-03", None,
     "Automated confirmation received; they said no word within two weeks likely means no matching opportunity."),
    ("Bondstein", "Senior Software Engineer (Backend)", "Scheduled - verify", "2026-12-22", "2026-12-29", None,
     "Mail was scheduled for 22 Dec 09:30. Note: the role was no longer listed on their careers page when checked."),
    ("BDdevs Tech", "Laravel Developer", "Scheduled - verify", "2026-12-22", "2026-12-29", None,
     "Mail was scheduled for 22 Dec 09:35, but the official route is their online form - submit the form too."),
    ("SR Aurora Tech", "Senior Full Stack Developer (Fintech/Payment Gateway)", "Scheduled - verify",
     "2026-12-22", "2026-12-29", None,
     "Mail was scheduled for 22 Dec 09:35, but they said applications are only considered via the official Google Form."),
    ("Perky Rabbit", "FullStack Software Development Engineer (PHP)", "Scheduled", "2026-12-28", "2027-01-04",
     "2027-01-11", "Mail scheduled for 28 Dec 08:00 with 35,000 BDT expected salary in the subject."),
    ("Sohojware", "Laravel/PHP Developer", "Draft - unsent", "2026-12-22", "2026-12-24", None,
     "Unsent Gmail draft with CV attached. Official route is CV upload on their careers page; you may have applied before."),
    ("SyncroTech IT", "Contractual Web Developer", "Draft - unsent", "2026-12-22", "2026-12-27", "2026-12-29",
     "Unsent Gmail draft with CV attached, referencing your earlier application on 2026-11-04."),
]


class Store:
    def __init__(self, db_path: str = DEFAULT_DB):
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()
        self._seed_if_empty()

    def _init_schema(self):
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company TEXT NOT NULL,
                role TEXT NOT NULL,
                status TEXT NOT NULL,
                event_date TEXT,
                follow_up_date TEXT,
                deadline TEXT,
                notes TEXT,
                score INTEGER
            )"""
        )
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS outbox (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company TEXT, role TEXT, job_url TEXT, score INTEGER,
                recipient_email TEXT, subject TEXT, body TEXT,
                attachment_name TEXT, attachment_path TEXT,
                status TEXT DEFAULT 'awaiting_approval',
                scheduled_at TEXT, sent_at TEXT, error TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        self.conn.commit()

    def _seed_if_empty(self):
        count = self.conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0]
        if count:
            return
        self.conn.executemany(
            "INSERT INTO applications (company, role, status, event_date, follow_up_date, deadline, notes)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            SEED,
        )
        self.conn.commit()

    def list_applications(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM applications ORDER BY COALESCE(deadline, follow_up_date, event_date), id"
        ).fetchall()
        return [dict(r) for r in rows]

    def add_application(self, company, role, status="Draft - unsent",
                        event_date=None, follow_up_date=None, deadline=None,
                        notes="", score=None) -> dict:
        cur = self.conn.execute(
            "INSERT INTO applications (company, role, status, event_date, follow_up_date, deadline, notes, score)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (company, role, status, event_date, follow_up_date, deadline, notes, score),
        )
        self.conn.commit()
        row = self.conn.execute(
            "SELECT * FROM applications WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
        return dict(row)

    def update_status(self, app_id: int, status: str) -> dict | None:
        if status not in STATUSES:
            raise ValueError(f"Unknown status: {status}")
        self.conn.execute(
            "UPDATE applications SET status = ? WHERE id = ?", (status, app_id)
        )
        self.conn.commit()
        row = self.conn.execute(
            "SELECT * FROM applications WHERE id = ?", (app_id,)
        ).fetchone()
        return dict(row) if row else None


    # -- approval-gated outbox -------------------------------------------
    def create_outbox(self, company, role, job_url, score, recipient_email,
                      subject, body, attachment_name=None, attachment_path=None) -> dict:
        cur = self.conn.execute(
            "INSERT INTO outbox (company, role, job_url, score, recipient_email,"
            " subject, body, attachment_name, attachment_path)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (company, role, job_url, score, recipient_email, subject, body,
             attachment_name, attachment_path),
        )
        self.conn.commit()
        return self.get_outbox(cur.lastrowid)

    def get_outbox(self, item_id: int) -> dict | None:
        row = self.conn.execute("SELECT * FROM outbox WHERE id = ?", (item_id,)).fetchone()
        return dict(row) if row else None

    def list_outbox(self) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM outbox ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]

    def update_outbox(self, item_id: int, **fields) -> dict | None:
        allowed = {"recipient_email", "subject", "body", "status",
                   "scheduled_at", "sent_at", "error", "attachment_name", "attachment_path"}
        sets = {k: v for k, v in fields.items() if k in allowed}
        if sets:
            clause = ", ".join(f"{k} = ?" for k in sets)
            self.conn.execute(f"UPDATE outbox SET {clause} WHERE id = ?",
                              (*sets.values(), item_id))
            self.conn.commit()
        return self.get_outbox(item_id)

    def due_scheduled(self, now_iso: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM outbox WHERE status = 'scheduled' AND scheduled_at <= ?",
            (now_iso,),
        ).fetchall()
        return [dict(r) for r in rows]
