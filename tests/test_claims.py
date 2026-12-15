"""Claims: FNOL rules, status workflow, reserves, payments, subrogation, fraud scoring."""
import datetime
from base import AppCase


class ClaimTests(AppCase):
    def pol(self, skip=0):
        pid = self.active_policy(skip)
        return self.ok("policies.get", {"policy_id": pid})

    def new_claim(self, skip=0, cause="WIND", reserve="5000.00", days_ago=0):
        pol = self.pol(skip)
        loss = max(datetime.date.today() - datetime.timedelta(days=days_ago), datetime.date.fromisoformat(pol["effective"]))
        if loss > datetime.date.today():
            self.skipTest("policy not yet in force")
        for c in (cause, "HAIL", "WATER", "THEFT", "VANDALISM", "LIGHTNING", "FIRE"):
            st, body = self.call("claims.create", {"policy_id": pol["policy_id"], "loss_date": loss.isoformat(), "cause": c,
                                                   "description": "Test loss", "initial_reserve": reserve}, "adj1")
            if st == 200:
                return body["data"]
            self.assertEqual(body["error"]["code"], "DUPLICATE")
        self.fail_test("no free cause")

    def test_create_requires_in_force_policy_and_date(self):
        pid = self.active_policy(20)
        self.fail("claims.create", {"policy_id": pid, "loss_date": "1999-01-01", "cause": "FIRE", "description": "x"}, user="adj1", status=409, code="NOT_COVERED")
        future = (datetime.date.today() + datetime.timedelta(days=5)).isoformat()
        self.fail("claims.create", {"policy_id": pid, "loss_date": future, "cause": "FIRE", "description": "x"}, user="adj1", status=400)

    def test_unknown_cause_rejected(self):
        self.fail("claims.create", {"policy_id": self.active_policy(21), "loss_date": datetime.date.today().isoformat(), "cause": "ALIENS", "description": "x"}, user="adj1", status=400)

    def test_duplicate_loss_rejected(self):
        c = self.new_claim(22, "WIND")
        cl = self.ok("claims.get", {"claim_id": c["claim_id"]})
        self.fail("claims.create", {"policy_id": cl["policy"]["policy_id"], "loss_date": cl["loss_date"], "cause": cl["cause"], "description": "dup"}, user="adj1", status=409, code="DUPLICATE")

    def test_create_writes_activity_and_reserve(self):
        c = self.new_claim(23, reserve="2500.50")
        cl = self.ok("claims.get", {"claim_id": c["claim_id"]})
        self.assertEqual(cl["status"], "OPEN")
        self.assertEqual(cl["reserve"], 2500.50)
        self.assertTrue(any(a["kind"] == "FNOL" for a in cl["activities"]))
        self.assertEqual(len(cl["reserves"]), 1)

    def test_invalid_status_transition(self):
        c = self.new_claim(24)
        self.fail("claims.setStatus", {"claim_id": c["claim_id"], "status": "CLOSED"}, user="claimsmgr", status=409)
        self.fail("claims.setStatus", {"claim_id": c["claim_id"], "status": "SETTLED"}, user="claimsmgr", status=409)

    def test_workflow_to_payment_and_close(self):
        c = self.new_claim(25, reserve="3000.00")
        cid = c["claim_id"]
        self.ok("claims.setStatus", {"claim_id": cid, "status": "INVESTIGATING"}, user="claimsmgr")
        self.ok("claims.setStatus", {"claim_id": cid, "status": "APPROVED", "note": "Covered"}, user="claimsmgr")
        r = self.ok("claims.pay", {"claim_id": cid, "payee": "Insured", "pay_type": "INDEMNITY", "amount": "1200.25"}, user="claimsmgr")
        self.assertEqual(r["paid"], 1200.25)
        self.assertEqual(r["remaining_reserve"], 1799.75)
        self.ok("claims.setStatus", {"claim_id": cid, "status": "SETTLED"}, user="claimsmgr")
        self.ok("claims.setStatus", {"claim_id": cid, "status": "CLOSED"}, user="claimsmgr")
        cl = self.ok("claims.get", {"claim_id": cid})
        self.assertEqual(cl["status"], "CLOSED")
        self.assertEqual(self.scalar("SELECT paid FROM claims WHERE claim_id=?", (cid,)), 120025)

    def test_payment_must_be_positive_and_within_reserve(self):
        c = self.new_claim(26, reserve="1000.00")
        cid = c["claim_id"]
        self.ok("claims.setStatus", {"claim_id": cid, "status": "APPROVED", "note": "ok"}, user="claimsmgr")
        for amount in ("0", "0.00", "-5.00", "abc"):
            self.fail("claims.pay", {"claim_id": cid, "payee": "A", "pay_type": "INDEMNITY", "amount": amount}, user="claimsmgr", status=400)
        self.fail("claims.pay", {"claim_id": cid, "payee": "A", "pay_type": "INDEMNITY", "amount": "1000.01"}, user="claimsmgr", status=400)
        self.ok("claims.pay", {"claim_id": cid, "payee": "A", "pay_type": "INDEMNITY", "amount": "1000.00"}, user="claimsmgr")
        self.fail("claims.pay", {"claim_id": cid, "payee": "A", "pay_type": "INDEMNITY", "amount": "0.01"}, user="claimsmgr", status=400)

    def test_payment_not_allowed_on_open_claim(self):
        c = self.new_claim(27)
        self.fail("claims.pay", {"claim_id": c["claim_id"], "payee": "A", "pay_type": "EXPENSE", "amount": "10.00"}, user="claimsmgr", status=409)

    def test_failed_payment_leaves_no_partial_rows(self):
        c = self.new_claim(28, reserve="500.00")
        cid = c["claim_id"]
        self.ok("claims.setStatus", {"claim_id": cid, "status": "APPROVED", "note": "ok"}, user="claimsmgr")
        before = (self.scalar("SELECT COUNT(*) FROM claim_payments"), self.scalar("SELECT COUNT(*) FROM audit_log"))
        self.fail("claims.pay", {"claim_id": cid, "payee": "A", "pay_type": "INDEMNITY", "amount": "9999.00"}, user="claimsmgr", status=400)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM claim_payments"), before[0])
        self.assertEqual(self.scalar("SELECT paid FROM claims WHERE claim_id=?", (cid,)), 0)

    def test_reserve_change_is_recorded(self):
        c = self.new_claim(29, reserve="1000.00")
        self.ok("claims.reserve", {"claim_id": c["claim_id"], "new_total": "2500.00", "reason": "Estimate received"}, user="claimsmgr")
        cl = self.ok("claims.get", {"claim_id": c["claim_id"]})
        self.assertEqual(cl["reserve"], 2500.0)
        self.assertEqual(cl["reserves"][-1]["change"], 1500.0)
        self.fail("claims.reserve", {"claim_id": c["claim_id"], "new_total": "100.00", "reason": ""}, user="claimsmgr", status=400)

    def test_reserve_cannot_drop_below_paid(self):
        c = self.new_claim(30, reserve="1000.00")
        cid = c["claim_id"]
        self.ok("claims.setStatus", {"claim_id": cid, "status": "APPROVED", "note": "ok"}, user="claimsmgr")
        self.ok("claims.pay", {"claim_id": cid, "payee": "A", "pay_type": "INDEMNITY", "amount": "800.00"}, user="claimsmgr")
        self.fail("claims.reserve", {"claim_id": cid, "new_total": "500.00", "reason": "reduce"}, user="claimsmgr", status=400)

    def test_assignment_only_to_adjusters(self):
        c = self.new_claim(31)
        uid = self.scalar("SELECT user_id FROM users WHERE username='billing1'")
        self.fail("claims.assign", {"claim_id": c["claim_id"], "user_id": uid}, user="claimsmgr", status=400)
        adj = self.scalar("SELECT user_id FROM users WHERE username='adj2'")
        self.ok("claims.assign", {"claim_id": c["claim_id"], "user_id": adj}, user="claimsmgr")
        queue = self.ok("claims.myQueue", {}, user="adj2")
        self.assertIn(c["claim_id"], [q["claim_id"] for q in queue])

    def test_subrogation_cannot_exceed_paid_or_recovery(self):
        c = self.new_claim(32, reserve="1000.00")
        cid = c["claim_id"]
        self.fail("claims.subrogate", {"claim_id": cid, "target": "Neighbour", "sought": "100.00"}, user="claimsmgr", status=400)
        self.ok("claims.setStatus", {"claim_id": cid, "status": "APPROVED", "note": "ok"}, user="claimsmgr")
        self.ok("claims.pay", {"claim_id": cid, "payee": "A", "pay_type": "INDEMNITY", "amount": "600.00"}, user="claimsmgr")
        s = self.ok("claims.subrogate", {"claim_id": cid, "target": "Neighbour", "sought": "600.00"}, user="claimsmgr")
        self.ok("claims.subrogate", {"claim_id": cid, "id": s["id"], "recovered": "250.00"}, user="claimsmgr")
        self.fail("claims.subrogate", {"claim_id": cid, "id": s["id"], "recovered": "400.00"}, user="claimsmgr", status=400)
        self.assertEqual(self.ok("claims.get", {"claim_id": cid})["recovered"], 250.0)

    def test_fraud_score_flags_early_large_claims(self):
        import svc_claims
        d = self.db()
        try:
            pol = dict(d.execute("SELECT * FROM policies WHERE status='ACTIVE' LIMIT 1").fetchone())
            claim = {"loss_date": pol["effective"], "reported": pol["effective"], "reserve": pol["dwelling_limit"] * 100, "cause": "FIRE", "policy_id": pol["policy_id"], "claim_id": -1, "description": "x"}
            hi, _ = svc_claims.fraud_score(d, claim, pol)[:2] if isinstance(svc_claims.fraud_score(d, claim, pol), tuple) else (svc_claims.fraud_score(d, claim, pol), "")
            claim["loss_date"] = (datetime.date.fromisoformat(pol["effective"]) + datetime.timedelta(days=200)).isoformat()
            claim["reserve"] = 100000
            lo = svc_claims.fraud_score(d, claim, pol)
            lo = lo[0] if isinstance(lo, tuple) else lo
            self.assertGreater(hi, lo)
        finally:
            d.close()

    def test_search_filters(self):
        rows = self.ok("claims.search", {"status": "OPEN", "limit": 5})
        self.assertTrue(all(r["status"] == "OPEN" for r in rows))
        none = self.ok("claims.search", {"claim_no": "ZZZ-NOPE"})
        self.assertEqual(none, [])
