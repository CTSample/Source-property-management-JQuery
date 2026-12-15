"""Input validation helpers and API-level validation of money, dates and identifiers."""
import datetime
from base import AppCase


class ValidationTests(AppCase):
    def test_to_cents_exact(self):
        c = self.core.to_cents
        self.assertEqual(c("10.05", "x"), 1005)
        self.assertEqual(c("0.10", "x"), 10)
        self.assertEqual(c(1250, "x"), 125000)
        self.assertEqual(c("1,250.00".replace(",", ""), "x"), 125000)

    def test_to_cents_rejects_bad_values(self):
        c = self.core.to_cents
        for bad in ("abc", "-5.00", "1.234", "", "NaN", "1e3"):
            with self.assertRaises(self.core.ApiError, msg=bad):
                c(bad, "x", allow_zero=True) if bad != "" else c(bad, "x")

    def test_to_cents_zero_policy(self):
        with self.assertRaises(self.core.ApiError):
            self.core.to_cents("0.00", "Amount", allow_zero=False)
        self.assertEqual(self.core.to_cents("0.00", "Amount"), 0)

    def test_money_roundtrip(self):
        for cents in (0, 1, 99, 100, 123456789):
            self.assertEqual(self.core.to_cents("%.2f" % self.core.money(cents), "x"), cents)

    def test_floating_point_trap(self):
        # 0.1 + 0.2 style errors must not occur because arithmetic is on integer cents
        total = self.core.to_cents("0.10", "x") + self.core.to_cents("0.20", "x")
        self.assertEqual(total, 30)

    def test_parse_date(self):
        self.assertEqual(self.core.parse_date("2026-02-28", "d"), datetime.date(2026, 2, 28))
        for bad in ("2026-02-30", "28/02/2026", "", None, "2026-13-01"):
            with self.assertRaises(self.core.ApiError, msg=str(bad)):
                self.core.parse_date(bad, "Date")

    def test_add_months_clamps_month_end(self):
        self.assertEqual(self.core.add_months(datetime.date(2026, 1, 31), 1), datetime.date(2026, 2, 28))
        self.assertEqual(self.core.add_months(datetime.date(2024, 1, 31), 1), datetime.date(2024, 2, 29))
        self.assertEqual(self.core.add_months(datetime.date(2026, 3, 15), 12), datetime.date(2027, 3, 15))

    def test_required_and_length(self):
        with self.assertRaises(self.core.ApiError):
            self.core.req({}, "name", "Name")
        with self.assertRaises(self.core.ApiError):
            self.core.req({"name": "x" * 300}, "name", "Name", 50)
        self.assertEqual(self.core.req({"name": "  Bob "}, "name", "Name"), "Bob")

    def test_oneof(self):
        self.assertEqual(self.core.oneof("A", ["A", "B"], "x"), "A")
        with self.assertRaises(self.core.ApiError):
            self.core.oneof("C", ["A", "B"], "x")

    def test_intval_bounds(self):
        with self.assertRaises(self.core.ApiError):
            self.core.intval({"n": "5"}, "n", "N", lo=10)
        with self.assertRaises(self.core.ApiError):
            self.core.intval({"n": "abc"}, "n", "N")
        self.assertEqual(self.core.intval({"n": "7"}, "n", "N"), 7)

    def test_like_arg_escapes_wildcards(self):
        v = self.core.like_arg("50%_off")
        self.assertIn("\\%", v)
        self.assertIn("\\_", v)

    def test_search_limit_is_capped(self):
        d = self.db()
        try:
            self.assertLessEqual(self.core.search_limit(d, {"limit": 999999}), 500)
        finally:
            d.close()

    def test_sql_injection_text_is_harmless(self):
        rows = self.ok("customers.search", {"last_name": "x' OR '1'='1"})
        self.assertEqual(rows, [])
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM customers"), 120)

    def test_customer_validation_messages(self):
        base = {"first_name": "Test", "last_name": "Person", "address": "1 Main St", "city": "Tampa", "state": "FL", "zip": "33601", "dob": "1980-05-05"}
        for patch, frag in (({"dob": "2020-01-01"}, "18"), ({"email": "not-an-email"}, "email"), ({"first_name": ""}, "First name"), ({"dob": "1980-02-31"}, "Date")):
            p = dict(base); p.update(patch)
            err = self.fail("customers.save", p, status=400)
            self.assertIn(frag.lower(), err["message"].lower())
