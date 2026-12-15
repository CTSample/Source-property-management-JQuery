"""End-to-end over real HTTP on loopback, restart persistence, transactional rollback and concurrency."""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
import urllib.error
from base import AppCase, ROOT, PASSWORD


def post(base, name, body, token=None):
    req = urllib.request.Request(base + "/api/" + name, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    if token:
        req.add_header("X-Session", token)
    try:
        r = urllib.request.urlopen(req, timeout=10)
        return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


class HttpTests(AppCase):
    @classmethod
    def setUpClass(cls):
        super(HttpTests, cls).setUpClass()
        cls.srv = cls.app.make_server(port=0)
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        cls.t = threading.Thread(target=cls.srv.serve_forever)
        cls.t.daemon = True
        cls.t.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        super(HttpTests, cls).tearDownClass()

    def test_bound_to_loopback_only(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")

    def test_health_and_index(self):
        self.assertEqual(urllib.request.urlopen(self.base + "/health").status, 200)
        r = urllib.request.urlopen(self.base + "/")
        html = r.read().decode()
        self.assertIn("jquery-1.7.2.min.js", html)

    def test_security_headers_present(self):
        r = urllib.request.urlopen(self.base + "/")
        for h in ("Content-Security-Policy", "X-Content-Type-Options", "X-Frame-Options", "Cache-Control"):
            self.assertTrue(r.headers.get(h), h)
        self.assertIn("default-src 'self'", r.headers["Content-Security-Policy"])

    def test_static_path_traversal_blocked(self):
        for path in ("/../server/core.py", "/..%2fserver%2fcore.py", "/%2e%2e/server/core.py", "/js/../../config/app.ini", "/lib/../../data/propins.db"):
            try:
                r = urllib.request.urlopen(self.base + path)
                body = r.read().decode("utf-8", "ignore")
                self.assertNotIn("import sqlite3", body, path)
                self.assertNotIn("[database]", body, path)
            except urllib.error.HTTPError as e:
                self.assertIn(e.code, (400, 403, 404), path)

    def test_login_then_query_over_http(self):
        st, b = post(self.base, "auth.login", {"username": "agent1", "password": PASSWORD})
        self.assertEqual(st, 200)
        tok = b["data"]["token"]
        st, b = post(self.base, "customers.search", {"last_name": "a", "limit": 5}, tok)
        self.assertEqual(st, 200)
        self.assertTrue(b["ok"])

    def test_http_without_token_is_401_and_forbidden_is_403(self):
        self.assertEqual(post(self.base, "customers.search", {})[0], 401)
        st, b = post(self.base, "auth.login", {"username": "agent1", "password": PASSWORD})
        self.assertEqual(post(self.base, "admin.users.list", {}, b["data"]["token"])[0], 403)

    def test_malformed_json_is_400_not_500(self):
        req = urllib.request.Request(self.base + "/api/auth.login", data=b"{not json", headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req)
            self.fail("expected an error")
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 400)

    def test_get_on_api_is_rejected(self):
        try:
            urllib.request.urlopen(self.base + "/api/auth.me")
            self.fail("GET should not be accepted")
        except urllib.error.HTTPError as e:
            self.assertIn(e.code, (404, 405))

    def test_oversized_body_rejected(self):
        req = urllib.request.Request(self.base + "/api/auth.login", data=b"x" * (3 * 1024 * 1024), headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req)
            self.fail("expected an error")
        except (urllib.error.HTTPError, urllib.error.URLError, ConnectionError) as e:
            if isinstance(e, urllib.error.HTTPError):
                self.assertIn(e.code, (400, 413))

    def test_full_workflow_quote_bind_pay_claim(self):
        st, b = post(self.base, "auth.login", {"username": "admin", "password": PASSWORD})
        tok = b["data"]["token"]
        cust = {"first_name": "Integration", "last_name": "Tester%d" % int(time.time()), "email": "it@example.test", "phone": "555-0100", "address": "9 Test Way",
                "city": "Tampa", "state": "FL", "zip": "33601", "dob": "1975-04-04"}
        st, b = post(self.base, "customers.save", cust, tok)
        self.assertEqual(st, 200, b)
        cid = b["data"]["customer_id"]
        prop = {"customer_id": cid, "address": "9 Test Way", "city": "Tampa", "state": "FL", "zip": "33601", "year_built": 2005, "construction": "MASONRY",
                "roof_type": "TILE", "sq_ft": 2000, "stories": 1, "protection_class": 3, "dwelling_value": 300000}
        st, b = post(self.base, "properties.save", prop, tok)
        self.assertEqual(st, 200, b)
        pr = b["data"]["property_id"]
        import datetime
        eff = datetime.date.today().isoformat()
        st, b = post(self.base, "policies.quote", {"property_id": pr, "effective": eff, "dwelling_limit": 300000}, tok)
        self.assertEqual(st, 200, b)
        pid = b["data"]["policy_id"]
        if b["data"]["status"] == "QUOTE":
            st, b = post(self.base, "policies.bind", {"policy_id": pid}, tok)
            self.assertEqual(st, 200, b)
            inv = self.scalar("SELECT invoice_id FROM invoices WHERE policy_id=? AND kind='PREMIUM'", (pid,))
            amt = self.scalar("SELECT amount FROM invoices WHERE invoice_id=?", (inv,)) / 100.0
            st, b = post(self.base, "billing.pay", {"invoice_id": inv, "amount": "%.2f" % amt, "method": "EFT", "reference": "IT-1"}, tok)
            self.assertEqual(st, 200, b)
            self.assertEqual(b["data"]["balance"], 0)
            st, b = post(self.base, "claims.create", {"policy_id": pid, "loss_date": eff, "cause": "WIND", "description": "Integration claim", "initial_reserve": "1500.00"}, tok)
            self.assertEqual(st, 200, b)


class AtomicityTests(AppCase):
    def test_bind_failure_rolls_back_everything(self):
        pid = self.scalar("SELECT policy_id FROM policies WHERE status='QUOTE' LIMIT 1")
        if not pid:
            q = self.ok("policies.quote", {"property_id": 5, "effective": "2027-01-10", "dwelling_limit": int(self.scalar("SELECT dwelling_value FROM properties WHERE property_id=5"))})
            pid = q["policy_id"]
            if q["status"] != "QUOTE":
                self.skipTest("quote referred")
        import svc_policy
        orig = svc_policy.cede
        counts = lambda: tuple(self.scalar("SELECT COUNT(*) FROM " + t) for t in ("invoices", "cessions", "commissions", "policy_history"))
        before = counts()

        def broken(*a, **k):
            raise RuntimeError("cession failed")
        svc_policy.cede = broken
        try:
            st, body = self.call("policies.bind", {"policy_id": pid})
            self.assertEqual(st, 500)
        finally:
            svc_policy.cede = orig
        self.assertEqual(counts(), before, "invoice/history rows must roll back with the failed bind")
        self.assertEqual(self.scalar("SELECT status FROM policies WHERE policy_id=?", (pid,)), "QUOTE")
        self.ok("policies.bind", {"policy_id": pid})

    def test_concurrent_payments_never_overpay(self):
        d = self.db()
        inv = dict(d.execute("SELECT invoice_id,amount,paid FROM invoices WHERE status='OPEN' AND kind='PREMIUM' AND paid=0 LIMIT 1 OFFSET 7").fetchone())
        d.close()
        tok = self.login("billing1")
        half = "%.2f" % (inv["amount"] / 100.0 * 0.6)
        results = []

        def go():
            results.append(self.app.dispatch("billing.pay", {"invoice_id": inv["invoice_id"], "amount": half, "method": "CASH"}, tok)[0])
        ts = [threading.Thread(target=go) for _ in range(2)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sorted(results), [200, 400], results)
        self.assertLessEqual(self.scalar("SELECT paid FROM invoices WHERE invoice_id=?", (inv["invoice_id"],)), inv["amount"])


class RestartTests(AppCase):
    def test_data_and_login_survive_process_restart(self):
        pid = self.active_policy(2)
        self.ok("tasks.save", {"title": "Persistence marker", "due_date": "2030-05-05", "kind": "DIARY"}, user="agent1")
        env = dict(os.environ)
        code = ("import sys,json; sys.path.insert(0,%r); import core; core.load_ini(); import app\n"
                "st,b=app.dispatch('auth.login',{'username':'agent1','password':%r},None)\n"
                "t=b['data']['token']; st2,b2=app.dispatch('tasks.list',{'scope':'mine','status':'OPEN'},t)\n"
                "print(json.dumps({'login':st,'titles':[x['title'] for x in b2['data']]}))") % (os.path.join(ROOT, "server"), PASSWORD)
        out = subprocess.check_output([sys.executable, "-I", "-c", code], env=env).decode().strip().splitlines()[-1]
        data = json.loads(out)
        self.assertEqual(data["login"], 200)
        self.assertIn("Persistence marker", data["titles"])
        self.assertTrue(pid)

    def test_seed_counts_meet_requirements(self):
        c = self.counts
        self.assertGreaterEqual(c["customers"], 100)
        self.assertGreaterEqual(c["policies"], 150)
        self.assertGreaterEqual(c["users"], 10)
        related = sum(c[k] for k in ("policy_history", "invoices", "payments", "claims", "claim_reserves", "claim_payments", "claim_activities", "cessions", "commissions", "tasks"))
        self.assertGreaterEqual(related, 500)

    def test_seed_refuses_to_overwrite(self):
        import seed
        with self.assertRaises(SystemExit):
            seed.build(self.core.db_path(), PASSWORD)
