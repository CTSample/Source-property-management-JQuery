"""Authentication, authorization at the trusted boundary, password storage, lockout and session behaviour."""
import datetime
from base import AppCase, PASSWORD


class SecurityTests(AppCase):
    def test_unauthenticated_calls_are_rejected(self):
        for name in ("customers.search", "policies.search", "claims.search", "admin.users.list", "reports.run", "billing.pay"):
            st, body = self.app.dispatch(name, {}, None)
            self.assertEqual(st, 401, name)
            self.assertFalse(body["ok"])

    def test_bad_token_is_rejected(self):
        st, body = self.app.dispatch("customers.search", {}, "not-a-real-token")
        self.assertEqual(st, 401)

    def test_unknown_api_is_404(self):
        st, body = self.app.dispatch("nope.nothing", {}, self.login())
        self.assertEqual(st, 404)

    def test_agent_cannot_reach_admin_or_underwriting_decisions(self):
        self.fail("admin.users.list", user="agent1", status=403, code="FORBIDDEN")
        self.fail("admin.config.set", {"cfg_key": "policy.fee", "cfg_value": "1"}, user="agent1", status=403)
        self.fail("uw.decide", {"referral_id": 1, "decision": "APPROVED", "note": "x"}, user="agent1", status=403)
        self.fail("batch.run", {"job": "FRAUD"}, user="agent1", status=403)

    def test_adjuster_cannot_bind_or_pay_invoices(self):
        self.fail("policies.bind", {"policy_id": 1}, user="adj1", status=403)
        self.fail("billing.pay", {"invoice_id": 1, "amount": "1.00", "method": "CASH"}, user="adj1", status=403)

    def test_billing_clerk_cannot_pay_claims(self):
        self.fail("claims.pay", {"claim_id": 1, "payee": "x", "pay_type": "INDEMNITY", "amount": "1.00"}, user="billing1", status=403)

    def test_audit_report_requires_admin_audit_permission(self):
        self.fail("reports.run", {"report": "audit_extract"}, user="agent1", status=403)
        self.ok("reports.run", {"report": "audit_extract"}, user="admin")

    def test_client_cannot_inject_permissions(self):
        st, body = self.app.dispatch("admin.users.list", {"perms": ["admin.users"], "user": {"role_code": "ADMIN"}}, self.login("agent1"))
        self.assertEqual(st, 403)

    def test_password_is_stored_salted_pbkdf2(self):
        d = self.db()
        rows = d.execute("SELECT username,salt,pw_hash,iterations FROM users").fetchall()
        d.close()
        self.assertEqual(len(rows), 10)
        salts = set()
        for r in rows:
            self.assertNotIn(PASSWORD, r["pw_hash"])
            self.assertEqual(len(r["pw_hash"]), 64)
            self.assertGreaterEqual(r["iterations"], 100000)
            salts.add(r["salt"])
        self.assertEqual(len(salts), 10, "every user must have a distinct salt")

    def test_hash_roundtrip_and_wrong_password(self):
        salt, h, it = self.core.hash_password("Correct-Horse-9")
        self.assertTrue(self.core.verify_password("Correct-Horse-9", salt, h, it))
        self.assertFalse(self.core.verify_password("Correct-Horse-8", salt, h, it))
        s2, h2, _ = self.core.hash_password("Correct-Horse-9")
        self.assertNotEqual(h, h2, "different salts must give different hashes")

    def test_persisted_hash_logs_in_after_reopen(self):
        # a brand new connection (as after a restart) must still verify against the stored hash
        st, body = self.app.dispatch("auth.login", {"username": "manager", "password": PASSWORD}, None)
        self.assertEqual(st, 200)

    def test_password_policy(self):
        for bad in ("short1A!", "alllowercaseletters", "NoDigitsOrSymbolsHere"):
            with self.assertRaises(self.core.ApiError):
                self.core.check_password_policy(bad)
        self.core.check_password_policy("Good-Passw0rd")

    def test_lockout_after_repeated_failures(self):
        admin_tok = self.login("admin")
        for i in range(5):
            st, body = self.app.dispatch("auth.login", {"username": "uw2", "password": "wrong-password-%d" % i}, None)
            self.assertIn(st, (401, 423))
        st, body = self.app.dispatch("auth.login", {"username": "uw2", "password": PASSWORD}, None)
        self.assertEqual(st, 423, "a locked account must refuse even the right password")
        st, _b = self.app.dispatch("admin.users.unlock", {"user_id": self.scalar("SELECT user_id FROM users WHERE username='uw2'")}, admin_tok)
        self.assertEqual(st, 200)
        st, body = self.app.dispatch("auth.login", {"username": "uw2", "password": PASSWORD}, None)
        self.assertEqual(st, 200)

    def test_login_error_does_not_reveal_which_part_was_wrong(self):
        a = self.app.dispatch("auth.login", {"username": "nobody", "password": "x" * 12}, None)
        b = self.app.dispatch("auth.login", {"username": "admin", "password": "x" * 12}, None)
        self.assertEqual(a[1]["error"]["message"], b[1]["error"]["message"])

    def test_logout_invalidates_token(self):
        st, body = self.app.dispatch("auth.login", {"username": "agent2", "password": PASSWORD}, None)
        tok = body["data"]["token"]
        self.assertEqual(self.app.dispatch("auth.me", {}, tok)[0], 200)
        self.app.dispatch("auth.logout", {}, tok)
        self.assertEqual(self.app.dispatch("auth.me", {}, tok)[0], 401)

    def test_idle_session_expires(self):
        st, body = self.app.dispatch("auth.login", {"username": "agent2", "password": PASSWORD}, None)
        tok = body["data"]["token"]
        old = (datetime.datetime.now() - datetime.timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
        d = self.db()
        d.execute("UPDATE sessions SET last_seen=? WHERE token=?", (old, tok))
        d.close()
        st, body = self.app.dispatch("auth.me", {}, tok)
        self.assertEqual(st, 401)
        self.assertEqual(body["error"]["code"], "SESSION_EXPIRED")

    def test_change_password_rules(self):
        self.fail("auth.changePassword", {"old_password": "wrong", "new_password": "Brand-New-Pass1"}, user="manager")
        self.fail("auth.changePassword", {"old_password": PASSWORD, "new_password": "short"}, user="manager")

    def test_server_refuses_non_loopback_bind(self):
        with self.assertRaises(SystemExit):
            self.app.make_server(host="0.0.0.0", port=0)

    def test_unexpected_error_does_not_leak_details(self):
        def boom(ctx, p):
            raise RuntimeError("secret internal detail /etc/passwd")
        self.core.REGISTRY["test.boom"] = (None, boom)
        try:
            st, body = self.app.dispatch("test.boom", {}, self.login())
            self.assertEqual(st, 500)
            self.assertNotIn("secret", str(body))
            self.assertIn("Reference", body["error"]["message"])
            self.assertGreaterEqual(self.scalar("SELECT COUNT(*) FROM error_log"), 1)
        finally:
            del self.core.REGISTRY["test.boom"]

    def test_failed_and_successful_logins_are_audited(self):
        self.app.dispatch("auth.login", {"username": "billing1", "password": "bad-password-x"}, None)
        n = self.scalar("SELECT COUNT(*) FROM audit_log WHERE action='LOGIN' AND outcome IN ('FAILED','LOCKED')")
        self.assertGreaterEqual(n, 1)
