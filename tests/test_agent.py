import json
import os
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import agent
from store import Store

_root = os.path.join(os.path.dirname(__file__), "..")
_profile_path = os.path.join(_root, "profile.json")
if not os.path.exists(_profile_path):  # fresh clone: personal profile is gitignored
    _profile_path = os.path.join(_root, "profile.example.json")
with open(_profile_path, encoding="utf-8") as fh:
    PROFILE = json.load(fh)

LARAVEL_JD = """Laravel Developer, 3+ years of PHP and Laravel. Build REST APIs,
ERP and POS modules, integrate payment gateways (bKash, Stripe) with MySQL.
Git and JavaScript required. Docker is a plus."""

NODE_JD = """Senior Backend Engineer, 6+ years. Node.js, Express, Kubernetes,
AWS, microservices, Kafka and MongoDB in production."""


class AnalyzeTests(unittest.TestCase):
    def test_strong_laravel_match(self):
        result = agent.analyze_job("Example", "Laravel Developer", LARAVEL_JD, PROFILE)
        self.assertGreaterEqual(result["score"], 70)
        matched = {m["skill"] for m in result["matched"]}
        self.assertTrue({"PHP", "Laravel", "Payment gateways"} <= matched)
        self.assertIn("Docker", {g["skill"] for g in result["gaps"]})

    def test_weak_node_match_scores_lower(self):
        strong = agent.analyze_job("Example", "Laravel Developer", LARAVEL_JD, PROFILE)
        weak = agent.analyze_job("Example", "Senior Backend Engineer", NODE_JD, PROFILE)
        self.assertLess(weak["score"], strong["score"])
        self.assertEqual(weak["experience"]["fit"], "3 years short")

    def test_draft_is_honest_and_draft_only(self):
        analysis = agent.analyze_job("Example", "Laravel Developer", LARAVEL_JD, PROFILE)
        draft = agent.draft_application(
            "Example", "Laravel Developer", LARAVEL_JD, analysis, PROFILE,
            expected_salary="35,000 BDT/month",
        )
        self.assertIn("Example", draft["body"])
        self.assertIn("Notice period: Immediate", draft["body"])
        self.assertIn("Draft only", draft["body"])
        self.assertNotIn("Docker", draft["body"])  # never claim a gap skill


class PlannerTests(unittest.TestCase):
    def test_plan_prioritizes_forms_and_deadlines(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "test.db"))
            apps = store.list_applications()
            self.assertEqual(len(apps), 9)  # seeded pipeline
            actions = agent.plan_today(apps, today=date(2026, 12, 22))
            top = " ".join(a["action"] for a in actions[:3])
            self.assertTrue("form" in top.lower() or "SyncroTech" in top)

    def test_store_add_and_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "test.db"))
            app = store.add_application("NewCo", "Laravel Developer", score=88)
            updated = store.update_status(app["id"], "Applied")
            self.assertEqual(updated["status"], "Applied")


class FinderTests(unittest.TestCase):
    def test_normalize_remotive_and_remoteok(self):
        job = agent._normalize("Remotive", {
            "title": "Laravel Developer", "company_name": "Acme",
            "url": "https://remotive.com/remote-jobs/1",
            "candidate_required_location": "Worldwide",
            "description": "<p>PHP &amp; Laravel</p>",
            "publication_date": "2026-12-22T00:00:00",
        })
        self.assertEqual(job["company"], "Acme")
        self.assertIn("PHP & Laravel", job["description"])
        # Remote OK legal notice element has no position/company -> skipped
        self.assertIsNone(agent._normalize("Remote OK", {"legal": "terms"}))

    def test_find_jobs_message_uses_finder_tool(self):
        fake = lambda: {  # noqa: E731 - injected finder, no network in tests
            "jobs": [{"title": "Laravel Developer", "company": "Acme", "score": 90,
                      "verdict": "Strong match", "location_note": "Likely open to you",
                      "source": "Remotive", "url": "https://remotive.com/remote-jobs/1"}],
            "total_scanned": 100, "relevant": 3,
        }
        result = agent.handle_message("find jobs for me", [], PROFILE, job_finder=fake)
        self.assertIn("finder.find_jobs", result["tools_used"])
        self.assertIn("Acme", result["reply"])


class RouterTests(unittest.TestCase):
    def test_today_question_uses_planner_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "test.db"))
            result = agent.handle_message(
                "What should I do today?", store.list_applications(), PROFILE
            )
            self.assertIn("planner.plan_today", result["tools_used"])
            self.assertTrue(result["actions"])


if __name__ == "__main__":
    unittest.main()


class ResumeMatchTests(unittest.TestCase):
    def test_profile_from_resume_only_counts_mentioned_skills(self):
        resume = """Jane Doe
Backend Developer
jane@example.com
4 years of experience with PHP, Laravel, MySQL and REST APIs.
Built a payment gateway integration reducing checkout errors by 20%."""
        profile = agent.profile_from_resume(resume, PROFILE)
        self.assertEqual(profile["years_experience"], 4)
        self.assertIn("Laravel", profile["skill_evidence"])
        self.assertNotIn("Docker", profile["skill_evidence"])
        result = agent.analyze_job("Acme", "Laravel Developer", LARAVEL_JD, profile,
                                   location="Worldwide")
        self.assertGreaterEqual(result["score"], 70)
        self.assertEqual(len(result["breakdown"]), 4)
        self.assertAlmostEqual(
            sum(b["score"] for b in result["breakdown"]), result["score"], delta=6)

    def test_custom_template_draft(self):
        analysis = agent.analyze_job("Acme", "Laravel Developer", LARAVEL_JD, PROFILE)
        draft = agent.draft_application(
            "Acme", "Laravel Developer", LARAVEL_JD, analysis, PROFILE,
            template="Hi {company}, I am {name}, match {score}%, skills {matched_skills}.")
        self.assertIn("Hi Acme", draft["body"])
        self.assertIn("Laravel", draft["body"])

    def test_rss_parse(self):
        xml = """<rss><channel><item>
          <title>Acme Inc: Laravel Developer</title>
          <link>https://example.com/job/1</link>
          <region>Anywhere in the World</region>
          <skills>php, laravel</skills>
          <description>&lt;p&gt;Build APIs&lt;/p&gt;</description>
          <pubDate>Mon, 22 Dec 2026 00:00:00 +0000</pubDate>
        </item></channel></rss>"""
        jobs = agent._parse_rss(xml, "We Work Remotely")
        self.assertEqual(jobs[0]["company"], "Acme Inc")
        self.assertEqual(jobs[0]["title"], "Laravel Developer")


class OutboxTests(unittest.TestCase):
    def test_outbox_schedule_and_message_attachment(self):
        import mailer
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "test.db"))
            cv = os.path.join(tmp, "cv.pdf")
            with open(cv, "wb") as fh:
                fh.write(b"%PDF-fake")
            item = store.create_outbox("Acme", "Laravel Developer", "https://x", 88,
                                       "hr@acme.com", "Application", "Body text",
                                       "cv.pdf", cv)
            self.assertEqual(item["status"], "awaiting_approval")
            store.update_outbox(item["id"], status="scheduled",
                                scheduled_at="2026-12-23T09:00:00")
            due = store.due_scheduled("2026-12-23T10:00:00")
            self.assertEqual(len(due), 1)
            msg = mailer.build_message(store.get_outbox(item["id"]))
            self.assertEqual(msg["To"], "hr@acme.com")
            attachments = [p.get_filename() for p in msg.iter_attachments()]
            self.assertEqual(attachments, ["cv.pdf"])


class ResumeExtractTests(unittest.TestCase):
    def test_docx_extraction(self):
        import io, zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("word/document.xml",
                        '<?xml version="1.0"?><w:document xmlns:w="http://schemas.'
                        'openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                        "<w:p><w:r><w:t>Jane Doe - Laravel Developer, 4 years PHP</w:t></w:r></w:p>"
                        "</w:body></w:document>")
        text = agent.extract_resume_text("cv.docx", buf.getvalue())
        self.assertIn("Laravel Developer", text)

    def test_pdf_extraction(self):
        import zlib
        stream = zlib.compress(b"BT (Jane Doe Laravel Developer 4 years) Tj ET")
        pdf = b"%%PDF-1.4\n1 0 obj<</Length %d>>stream\n%s\nendstream endobj" % (len(stream), stream)
        text = agent.extract_resume_text("cv.pdf", pdf)
        self.assertIn("Laravel Developer", text)


class GmailSyncTests(unittest.TestCase):
    def test_sent_mail_moves_draft_to_applied(self):
        import gmail_sync
        app = {"company": "Sohojware", "status": "Draft - unsent",
               "notes": "draft to info@sohojware.com"}
        sent = [{"to": "info@sohojware.com", "subject": "Application"}]
        self.assertEqual(gmail_sync.match_status(app, sent, [], []), "Applied")

    def test_never_moves_backwards_or_terminal(self):
        import gmail_sync
        app = {"company": "Barikoi", "status": "Interview", "notes": ""}
        sent = [{"to": "x@y.com", "subject": "Barikoi application"}]
        self.assertIsNone(gmail_sync.match_status(app, sent, [], []))


class NonTechnicalResumeTests(unittest.TestCase):
    RESUME = ("Fatema Rahman\nAccounts Officer\n3 years experience in "
              "accounting, Tally, Excel, VAT and audit.\nManaged accounts "
              "and payroll, increased accuracy 20%.")

    def test_profession_and_search_terms_from_resume(self):
        import agent
        p = agent.profile_from_resume(self.RESUME, {"title": "Software Engineer"})
        self.assertEqual(p["profession"], "Accounting / Finance")
        self.assertIn("accountant", p["search_terms"])
        self.assertNotIn("laravel developer", p["search_terms"])

    def test_accounts_job_scores_high_software_job_low(self):
        import agent
        p = agent.profile_from_resume(self.RESUME, {})
        good = agent.analyze_job("ABC", "Accounts Officer",
                                 "Accounting Tally Excel VAT", p, location="Dhaka")
        bad = agent.analyze_job("Tech", "Laravel Developer",
                                "PHP Laravel MySQL", p, location="Dhaka")
        self.assertGreater(good["score"], 75)
        self.assertLess(bad["score"], 40)
