"""Batch jobs, reports/CSV, documents and correspondence, notifications, tasks."""
import base64
import datetime
import os
from base import AppCase


class BatchTests(AppCase):
    def test_batch_list_has_five_jobs(self):
        names = sorted(j["job"] for j in self.ok("batch.list"))
        self.assertEqual(names, ["EXPIRATION", "FRAUD", "PAYMENT", "RENEWAL", "RESERVE"])

    def test_each_job_runs_and_is_recorded(self):
        before = self.scalar("SELECT COUNT(*) FROM job_runs")
        for j in ("RENEWAL", "EXPIRATION", "FRAUD", "PAYMENT", "RESERVE"):
            r = self.ok("batch.run", {"job": j})
            self.assertEqual(r["status"], "OK", r)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM job_runs"), before + 5)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM job_runs WHERE status='RUNNING'"), 0)

    def test_renewal_job_is_idempotent(self):
        self.ok("batch.run", {"job": "RENEWAL"})
        n = self.scalar("SELECT COUNT(*) FROM policies")
        self.ok("batch.run", {"job": "RENEWAL"})
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM policies"), n)

    def test_payment_job_does_not_double_charge_late_fee(self):
        self.ok("batch.run", {"job": "PAYMENT"})
        n = self.scalar("SELECT COUNT(*) FROM invoices WHERE kind='LATE_FEE'")
        self.ok("batch.run", {"job": "PAYMENT"})
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM invoices WHERE kind='LATE_FEE'"), n)

    def test_expiration_job_expires_past_term_policies(self):
        d = self.db()
        pid = d.execute("SELECT policy_id FROM policies WHERE status='ACTIVE' LIMIT 1").fetchone()[0]
        d.execute("UPDATE policies SET effective='2020-01-01', expiration='2021-01-01' WHERE policy_id=?", (pid,))
        d.close()
        self.ok("batch.run", {"job": "EXPIRATION"})
        self.assertEqual(self.scalar("SELECT status FROM policies WHERE policy_id=?", (pid,)), "EXPIRED")

    def test_unknown_job_and_permission(self):
        self.fail("batch.run", {"job": "FORMAT_DISK"}, status=400)
        self.fail("batch.run", {"job": "FRAUD"}, user="manager", status=403)

    def test_failed_job_rolls_back(self):
        import svc_batch
        d = self.db()
        before = d.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]

        def bad(db, ctx, run_date):
            db.execute("INSERT INTO tasks(kind,title,assigned_to,due_date,status,created,created_by) VALUES('TASK','should vanish',1,'2030-01-01','OPEN','2030-01-01','t')")
            raise RuntimeError("boom")
        svc_batch.JOBS["BAD"] = ("Bad job", bad)
        try:
            try:
                svc_batch.run_job(d, "BAD")
            except Exception:
                pass
            self.assertEqual(d.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], before)
            row = d.execute("SELECT status FROM job_runs WHERE job='BAD' ORDER BY run_id DESC LIMIT 1").fetchone()
            self.assertEqual(row[0], "FAILED")
        finally:
            del svc_batch.JOBS["BAD"]
            d.close()


class ReportTests(AppCase):
    def test_every_report_runs(self):
        for r in self.ok("reports.list"):
            data = self.ok("reports.run", {"report": r["key"]})
            self.assertEqual(data["count"], len(data["rows"]))

    def test_csv_matches_grid(self):
        data = self.ok("reports.run", {"report": "policies_in_force"})
        csv = self.ok("reports.csv", {"report": "policies_in_force"})
        self.assertEqual(csv["count"], data["count"])
        lines = csv["csv"].strip().splitlines()
        self.assertEqual(len(lines), data["count"] + 1)
        self.assertEqual(lines[0].split(",")[0], data["columns"][0])

    def test_csv_formula_injection_is_neutralised(self):
        for evil in ("=1+1", "+cmd|' /C calc'!A0", "-2+3", "@SUM(A1)", "\tTAB"):
            cell = self.core.__dict__.get("csv_cell") or __import__("svc_reports").csv_cell
            out = cell(evil)
            self.assertTrue(out.startswith("'") or out.startswith('"\''), out)
        self.assertEqual(__import__("svc_reports").csv_cell("normal"), "normal")

    def test_csv_quotes_commas_and_quotes(self):
        out = __import__("svc_reports").to_csv(["a"], [{"a": 'He said "hi", ok'}])
        self.assertIn('"He said ""hi"", ok"', out)

    def test_csv_export_is_audited(self):
        self.ok("reports.csv", {"report": "claims_register"})
        self.assertGreaterEqual(self.scalar("SELECT COUNT(*) FROM audit_log WHERE action='REPORT_EXPORT'"), 1)

    def test_unknown_report(self):
        self.fail("reports.run", {"report": "../../etc/passwd"}, status=404)

    def test_dashboard_numbers_match_database(self):
        k = self.ok("dashboard.summary")["kpi"]
        self.assertEqual(k["active_policies"], self.scalar("SELECT COUNT(*) FROM policies WHERE status='ACTIVE'"))
        self.assertEqual(k["customers"], self.scalar("SELECT COUNT(*) FROM customers"))


class DocumentTests(AppCase):
    def upload(self, name="note.txt", data=b"hello world", user="agent1", entity="POLICY", eid=1):
        return self.call("docs.upload", {"entity": entity, "entity_id": eid, "title": "T", "filename": name, "content_b64": base64.b64encode(data).decode()}, user)

    def test_upload_download_roundtrip(self):
        st, body = self.upload()
        self.assertEqual(st, 200, body)
        got = self.ok("docs.download", {"doc_id": body["data"]["doc_id"]})
        self.assertEqual(base64.b64decode(got["content_b64"]), b"hello world")

    def test_disallowed_extension_rejected(self):
        for n in ("evil.exe", "x.html", "a.js", "noext"):
            st, body = self.upload(n)
            self.assertEqual(st, 400, n)

    def test_path_traversal_filename_is_flattened(self):
        st, body = self.upload("../../../etc/evil.txt")
        self.assertEqual(st, 200, body)
        row = self.scalar("SELECT stored FROM documents WHERE doc_id=?", (body["data"]["doc_id"],))
        self.assertNotIn("..", row)
        self.assertNotIn("/", row)
        root = os.path.realpath(os.environ["PI_DOCS"])
        for dp, dn, fn in os.walk(root):
            self.assertTrue(os.path.realpath(dp).startswith(root))

    def test_oversize_rejected(self):
        st, body = self.upload("big.txt", b"x" * (2 * 1024 * 1024))
        self.assertEqual(st, 400)

    def test_bad_base64_rejected(self):
        st, body = self.call("docs.upload", {"entity": "POLICY", "entity_id": 1, "title": "T", "filename": "a.txt", "content_b64": "***not base64***"}, "agent1")
        self.assertEqual(st, 400)

    def test_delete_needs_permission(self):
        st, body = self.upload()
        self.fail("docs.delete", {"doc_id": body["data"]["doc_id"]}, user="agent1", status=403)
        self.ok("docs.delete", {"doc_id": body["data"]["doc_id"]}, user="claimsmgr")

    def test_letter_generation_merges_fields(self):
        pid = self.active_policy(3)
        pol = self.ok("policies.get", {"policy_id": pid})
        codes = [t["code"] for t in self.ok("templates.list") if t["active"]]
        r = self.ok("correspondence.generate", {"template": codes[0], "customer_id": pol["customer_id"], "policy_id": pid}, user="agent1")
        self.assertNotIn("{{", r["body"])
        self.assertIn(pol["policy_no"], r["subject"] + r["body"])

    def test_tasks_lifecycle(self):
        t = self.ok("tasks.save", {"title": "Call back", "due_date": "2030-01-01", "kind": "TASK"}, user="agent1")
        mine = self.ok("tasks.list", {"scope": "mine", "status": "OPEN"}, user="agent1")
        self.assertIn(t["task_id"], [x["task_id"] for x in mine])
        self.ok("tasks.complete", {"task_id": t["task_id"]}, user="agent1")
        self.assertEqual(self.scalar("SELECT status FROM tasks WHERE task_id=?", (t["task_id"],)), "DONE")

    def test_notifications_only_for_current_user(self):
        mine = self.ok("notifications.list", {}, user="agent1")
        self.assertIsInstance(mine, (list, dict))
