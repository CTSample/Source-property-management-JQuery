"""Rating, quote/bind, endorsement, cancellation, reinstatement, renewal and status transitions."""
import datetime
from base import AppCase


class PolicyTests(AppCase):
    def prop(self, offset=0):
        d = self.db()
        try:
            return dict(d.execute("SELECT * FROM properties ORDER BY property_id LIMIT 1 OFFSET ?", (offset,)).fetchone())
        finally:
            d.close()

    def quote(self, offset=0, **kw):
        p = self.prop(offset)
        q = {"property_id": p["property_id"], "effective": (datetime.date.today() + datetime.timedelta(days=10)).isoformat(),
             "dwelling_limit": max(int(p["dwelling_value"]), 100000), "term_months": 12}
        q.update(kw)
        return q

    def test_state_machine_table(self):
        import svc_policy as sp
        sp.check_transition("QUOTE", "ACTIVE")
        for old, new in (("EXPIRED", "ACTIVE"), ("DECLINED", "ACTIVE"), ("QUOTE", "CANCELLED"), ("ACTIVE", "QUOTE"), ("NONRENEWED", "ACTIVE")):
            with self.assertRaises(self.core.ApiError, msg="%s->%s" % (old, new)):
                sp.check_transition(old, new)

    def test_rate_coverage_lines_sum_to_premium(self):
        r = self.ok("policies.rate", self.quote())
        self.assertGreater(r["premium"], 0)
        cents = sum(round(l["premium"] * 100) for l in r["coverages"])
        self.assertEqual(cents, round(r["premium"] * 100))
        self.assertEqual(round(r["total"] * 100), round((r["premium"] + r["fee"]) * 100))

    def test_rate_is_deterministic(self):
        a = self.ok("policies.rate", self.quote())
        b = self.ok("policies.rate", self.quote())
        self.assertEqual(a["premium"], b["premium"])

    def test_higher_limit_costs_more(self):
        lo = self.ok("policies.rate", self.quote(dwelling_limit=300000, contents_limit=100000))
        hi = self.ok("policies.rate", self.quote(dwelling_limit=450000, contents_limit=100000))
        self.assertGreater(hi["premium"], lo["premium"])

    def test_six_month_term_is_about_half(self):
        full = self.ok("policies.rate", self.quote())["premium"]
        half = self.ok("policies.rate", self.quote(term_months=6))["premium"]
        self.assertAlmostEqual(half * 2, full, delta=1.0)

    def test_dwelling_limit_floor_vs_replacement_cost(self):
        p = self.prop()
        err = self.fail("policies.rate", self.quote(dwelling_limit=int(p["dwelling_value"] * 0.5)), status=400)
        self.assertIn("80%", err["message"])

    def test_quote_then_bind_creates_invoice_and_cession(self):
        q = self.ok("policies.quote", self.quote(1))
        if q["status"] == "REFERRED":
            self.fail("policies.bind", {"policy_id": q["policy_id"]}, status=409)
            return
        before = self.scalar("SELECT COUNT(*) FROM invoices")
        b = self.ok("policies.bind", {"policy_id": q["policy_id"]})
        self.assertEqual(b["status"], "ACTIVE")
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM invoices"), before + 1)
        amount = self.scalar("SELECT amount FROM invoices WHERE invoice_no=?", (b["invoice_no"],))
        prem = self.scalar("SELECT premium+fee FROM policies WHERE policy_id=?", (q["policy_id"],))
        self.assertEqual(amount, prem)

    def test_bind_twice_is_rejected(self):
        q = self.ok("policies.quote", self.quote(2))
        if q["status"] != "QUOTE":
            self.skipTest("quote was referred")
        self.ok("policies.bind", {"policy_id": q["policy_id"]})
        self.fail("policies.bind", {"policy_id": q["policy_id"]}, status=409)

    def test_large_risk_is_referred_and_cannot_bind(self):
        p = self.prop(3)
        q = self.ok("policies.quote", self.quote(3, dwelling_limit=max(int(p["dwelling_value"]), 1400000)))
        self.assertEqual(q["status"], "REFERRED")
        self.assertTrue(q["referral_reasons"])
        self.fail("policies.bind", {"policy_id": q["policy_id"]}, status=409)

    def test_referral_approval_unlocks_bind(self):
        pid = self.scalar("SELECT policy_id FROM referrals WHERE status='PENDING' ORDER BY referral_id LIMIT 1")
        rid = self.scalar("SELECT referral_id FROM referrals WHERE policy_id=?", (pid,))
        self.fail("uw.decide", {"referral_id": rid, "decision": "APPROVED", "note": ""}, user="uw1", status=400)
        self.ok("uw.decide", {"referral_id": rid, "decision": "APPROVED", "note": "Reviewed roof inspection"}, user="uw1")
        self.fail("uw.decide", {"referral_id": rid, "decision": "DECLINED", "note": "again"}, user="uw1", status=409)
        self.assertIn(self.scalar("SELECT status FROM policies WHERE policy_id=?", (pid,)), ("QUOTE", "ACTIVE"))

    def test_endorsement_prorata_and_history(self):
        pid = self.active_policy(5)
        pol = self.ok("policies.get", {"policy_id": pid})
        eff = max(datetime.date.today(), datetime.date.fromisoformat(pol["effective"]))
        if eff >= datetime.date.fromisoformat(pol["expiration"]):
            self.skipTest("policy is at the end of its term")
        hist_before = self.scalar("SELECT COUNT(*) FROM policy_history WHERE policy_id=?", (pid,))
        res = self.ok("policies.endorse", {"policy_id": pid, "effective": eff.isoformat(), "dwelling_limit": pol["dwelling_limit"] + 50000,
                                           "contents_limit": pol["contents_limit"], "liability_limit": pol["liability_limit"], "deductible": pol["deductible"]})
        self.assertGreater(res["premium_change"], 0)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM policy_history WHERE policy_id=?", (pid,)), hist_before + 1)

    def test_endorsement_outside_term_rejected(self):
        pid = self.active_policy(6)
        pol = self.ok("policies.get", {"policy_id": pid})
        self.fail("policies.endorse", {"policy_id": pid, "effective": "1999-01-01", "dwelling_limit": pol["dwelling_limit"], "contents_limit": 0,
                                       "liability_limit": 100000, "deductible": 1000}, status=400)

    def test_cancel_returns_premium_and_sets_status(self):
        pid = self.active_policy(7)
        r = self.ok("policies.cancel", {"policy_id": pid, "reason": "INSURED_REQUEST", "cancel_date": datetime.date.today().isoformat()})
        self.assertEqual(r["status"], "CANCELLED")
        self.assertGreaterEqual(r["return_premium"], 0)
        self.assertEqual(self.scalar("SELECT status FROM policies WHERE policy_id=?", (pid,)), "CANCELLED")

    def test_cancel_requires_reason_from_list(self):
        self.fail("policies.cancel", {"policy_id": self.active_policy(8), "reason": "BORED", "cancel_date": datetime.date.today().isoformat()}, status=400)

    def test_cancelled_cannot_be_cancelled_again(self):
        pid = self.active_policy(9)
        self.ok("policies.cancel", {"policy_id": pid, "reason": "UNDERWRITING", "cancel_date": datetime.date.today().isoformat()})
        self.fail("policies.cancel", {"policy_id": pid, "reason": "UNDERWRITING", "cancel_date": datetime.date.today().isoformat()}, status=409)

    def test_reinstate_inside_window_and_not_after_fraud(self):
        pid = self.active_policy(10)
        self.ok("policies.cancel", {"policy_id": pid, "reason": "NON_PAYMENT", "cancel_date": datetime.date.today().isoformat()})
        self.ok("policies.reinstate", {"policy_id": pid, "note": "Payment received"}, user="uw1")
        pid2 = self.active_policy(11)
        self.ok("policies.cancel", {"policy_id": pid2, "reason": "FRAUD", "cancel_date": datetime.date.today().isoformat()})
        self.fail("policies.reinstate", {"policy_id": pid2, "note": "x"}, user="uw1", status=409)

    def test_renewal_is_not_duplicated(self):
        pid = self.active_policy(12)
        r = self.ok("policies.renew", {"policy_id": pid}, user="agent1")
        self.assertTrue(r["policy_no"])
        self.fail("policies.renew", {"policy_id": pid}, user="agent1", status=409)

    def test_moratorium_blocks_new_business(self):
        d = self.db()
        row = d.execute("SELECT p.property_id,m.start_date FROM properties p JOIN moratoriums m ON m.state=p.state AND m.active=1 LIMIT 1").fetchone()
        if not row:
            d.execute("INSERT INTO moratoriums(state,start_date,end_date,reason,active) VALUES('FL','2000-01-01','2999-12-31','test',1)")
            row = d.execute("SELECT property_id,'2026-12-20' AS start_date FROM properties WHERE state='FL' LIMIT 1").fetchone()
        d.close()
        p = self.ok("properties.get", {"property_id": row["property_id"]}) if False else None
        self.fail("policies.quote", {"property_id": row["property_id"], "effective": row["start_date"], "dwelling_limit": 900000}, status=409)

    def test_duplicate_customer_requires_confirmation(self):
        c = self.ok("customers.get", {"customer_id": 1})
        payload = {k: c[k] for k in ("first_name", "last_name", "address", "city", "state", "zip", "dob") if k in c}
        self.fail("customers.save", payload, status=409, code="DUPLICATE")
        r = self.ok("customers.save", dict(payload, force=True))
        self.assertTrue(r["customer_id"])

    def test_policy_search_filters(self):
        rows = self.ok("policies.search", {"status": "ACTIVE", "limit": 10})
        self.assertTrue(rows)
        self.assertTrue(all(r["status"] == "ACTIVE" for r in rows))
        one = self.ok("policies.search", {"policy_no": rows[0]["policy_no"]})
        self.assertEqual(len(one), 1)
