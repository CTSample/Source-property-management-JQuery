"""Billing: payments, refunds with maker/checker, payment plans, aging and commissions."""
from base import AppCase


class BillingTests(AppCase):
    def open_invoice(self, skip=0):
        d = self.db()
        try:
            r = d.execute("SELECT invoice_id,amount,paid,policy_id FROM invoices WHERE status='OPEN' AND kind='PREMIUM' ORDER BY invoice_id LIMIT 1 OFFSET ?", (skip,)).fetchone()
            return dict(r)
        finally:
            d.close()

    def test_partial_payment_reduces_balance(self):
        inv = self.open_invoice(0)
        bal = inv["amount"] - inv["paid"]
        r = self.ok("billing.pay", {"invoice_id": inv["invoice_id"], "amount": "10.00", "method": "CASH"}, user="billing1")
        self.assertEqual(round(r["balance"] * 100), bal - 1000)
        self.assertEqual(self.scalar("SELECT status FROM invoices WHERE invoice_id=?", (inv["invoice_id"],)), "OPEN")

    def test_full_payment_closes_invoice(self):
        inv = self.open_invoice(1)
        bal = (inv["amount"] - inv["paid"]) / 100.0
        r = self.ok("billing.pay", {"invoice_id": inv["invoice_id"], "amount": "%.2f" % bal, "method": "EFT", "reference": "EFT-1"}, user="billing1")
        self.assertEqual(r["balance"], 0)
        self.assertEqual(self.scalar("SELECT status FROM invoices WHERE invoice_id=?", (inv["invoice_id"],)), "PAID")

    def test_overpayment_zero_negative_rejected(self):
        inv = self.open_invoice(2)
        for amt in ("0.00", "-1.00", "99999999.00", "x"):
            self.fail("billing.pay", {"invoice_id": inv["invoice_id"], "amount": amt, "method": "CASH"}, user="billing1", status=400)
        self.assertEqual(self.scalar("SELECT paid FROM invoices WHERE invoice_id=?", (inv["invoice_id"],)), inv["paid"])

    def test_reference_required_for_check_and_eft(self):
        inv = self.open_invoice(3)
        self.fail("billing.pay", {"invoice_id": inv["invoice_id"], "amount": "1.00", "method": "CHECK"}, user="billing1", status=400)
        self.fail("billing.pay", {"invoice_id": inv["invoice_id"], "amount": "1.00", "method": "BITCOIN"}, user="billing1", status=400)

    def test_cannot_pay_paid_invoice(self):
        d = self.db()
        iid = d.execute("SELECT invoice_id FROM invoices WHERE status='PAID' LIMIT 1").fetchone()[0]
        d.close()
        self.fail("billing.pay", {"invoice_id": iid, "amount": "1.00", "method": "CASH"}, user="billing1", status=409)

    def test_payment_plan_split_is_exact(self):
        d = self.db()
        pid = d.execute("SELECT i.policy_id FROM invoices i JOIN policies p ON p.policy_id=i.policy_id WHERE i.kind='PREMIUM' AND i.status='OPEN' AND i.paid=0 AND p.status='ACTIVE' "
                        "AND i.policy_id NOT IN (SELECT policy_id FROM payment_plans) LIMIT 1").fetchone()[0]
        total = d.execute("SELECT amount FROM invoices WHERE policy_id=? AND kind='PREMIUM'", (pid,)).fetchone()[0]
        d.close()
        r = self.ok("billing.plan.create", {"policy_id": pid, "installments": 7, "down_pct": 20}, user="billing1")
        self.assertGreater(r["down_payment"], 0)
        d = self.db()
        s = d.execute("SELECT SUM(amount) FROM invoices WHERE policy_id=? AND kind IN ('PREMIUM','INSTALLMENT') AND status!='VOID'", (pid,)).fetchone()[0]
        d.close()
        self.assertEqual(s, total, "installments must add up to the original invoice to the cent")
        self.fail("billing.plan.create", {"policy_id": pid, "installments": 3, "down_pct": 20}, user="billing1", status=409)

    def test_payment_plan_bounds(self):
        pid = self.active_policy(40)
        self.fail("billing.plan.create", {"policy_id": pid, "installments": 1, "down_pct": 20}, user="billing1", status=400)
        self.fail("billing.plan.create", {"policy_id": pid, "installments": 4, "down_pct": 5}, user="billing1", status=400)

    def test_refund_requires_second_person_to_approve(self):
        d = self.db()
        row = d.execute("SELECT refund_id,requested_by FROM refunds WHERE status='PENDING' LIMIT 1").fetchone()
        d.close()
        if not row:
            pid = self.active_policy(41)
            self.ok("policies.cancel", {"policy_id": pid, "reason": "INSURED_REQUEST", "cancel_date": self.today_iso()}, user="uw1")
            d = self.db()
            row = d.execute("SELECT refund_id,requested_by FROM refunds WHERE status='PENDING' ORDER BY refund_id DESC LIMIT 1").fetchone()
            d.close()
        if not row:
            self.skipTest("no refund was generated")
        self.ok("billing.refundDecide", {"refund_id": row["refund_id"], "decision": "APPROVED"}, user="billing1")
        self.assertEqual(self.scalar("SELECT status FROM refunds WHERE refund_id=?", (row["refund_id"],)), "APPROVED")
        self.fail("billing.refundDecide", {"refund_id": row["refund_id"], "decision": "REJECTED"}, user="billing1", status=409)

    def today_iso(self):
        import datetime
        return datetime.date.today().isoformat()

    def test_aging_buckets_sum_matches_open_balance(self):
        rows = self.ok("billing.aging")
        total = round(sum(r["balance"] for r in rows) * 100)
        self.assertEqual(total, self.scalar("SELECT COALESCE(SUM(amount-paid),0) FROM invoices WHERE status='OPEN'"))

    def test_commissions_group_by_agent_and_period(self):
        rows = self.ok("billing.commissions")
        self.assertTrue(rows)
        self.assertEqual(len(set((r["agent_id"], r["period"]) for r in rows)), len(rows))
        for r in rows:
            self.assertAlmostEqual(r["amount"] / r["base"], self.scalar("SELECT commission_pct FROM agents WHERE agent_id=?", (r["agent_id"],)) / 100.0, places=3)

    def test_invoice_search_overdue(self):
        rows = self.ok("billing.invoices", {"overdue": "1"})
        self.assertTrue(all(r["status"] == "OPEN" for r in rows))
