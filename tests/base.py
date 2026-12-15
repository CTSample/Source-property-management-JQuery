"""Shared fixture: every test class gets its own freshly seeded SQLite database and document folder in a temp dir."""
import os
import sys
import shutil
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))

PASSWORD = "Test-Pass-2012!x"      # synthetic, used only inside the temp database


class AppCase(unittest.TestCase):
    """Seeds a database once per class; call self.login(user) to get a session token."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="propins-test-")
        os.environ["PI_DB"] = os.path.join(cls.tmp, "t.db")
        os.environ["PI_DOCS"] = os.path.join(cls.tmp, "docs")
        os.environ["PI_CONFIG"] = os.path.join(cls.tmp, "none.ini")
        os.environ["PI_DEMO_PASSWORD"] = PASSWORD
        import core
        core.load_ini()
        import seed
        cls.counts = seed.build(core.db_path(), PASSWORD)
        import app
        cls.app = app
        cls.core = core
        cls.tokens = {}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # -- helpers
    def login(self, user="admin", password=PASSWORD):
        if user in self.tokens and password == PASSWORD:
            return self.tokens[user]
        status, body = self.app.dispatch("auth.login", {"username": user, "password": password}, None)
        self.assertEqual(status, 200, body)
        if password == PASSWORD:
            self.tokens[user] = body["data"]["token"]
        return body["data"]["token"]

    def call(self, name, params=None, user="admin"):
        return self.app.dispatch(name, params or {}, self.login(user))

    def ok(self, name, params=None, user="admin"):
        status, body = self.call(name, params, user)
        self.assertEqual(status, 200, "%s failed: %s" % (name, body))
        return body["data"]

    def fail(self, name, params=None, user="admin", status=None, code=None):
        st, body = self.call(name, params, user)
        self.assertFalse(body["ok"], "%s unexpectedly succeeded" % name)
        if status:
            self.assertEqual(st, status, body)
        if code:
            self.assertEqual(body["error"]["code"], code, body)
        return body["error"]

    def db(self):
        return self.core.connect()

    def scalar(self, sql, args=()):
        d = self.db()
        try:
            return d.execute(sql, args).fetchone()[0]
        finally:
            d.close()

    def active_policy(self, skip=0):
        d = self.db()
        try:
            r = d.execute("SELECT policy_id FROM policies WHERE status='ACTIVE' ORDER BY policy_id LIMIT 1 OFFSET ?", (skip,)).fetchone()
            return r[0]
        finally:
            d.close()
