"""Create and seed the SQLite database with SYNTHETIC data only.

    python server/seed.py            create data/propins.db (refuses to overwrite an existing database)
    python server/seed.py --reset    delete the configured database file first, then create it again

Demo password: taken from the PI_DEMO_PASSWORD environment variable, otherwise generated and written once to
data/demo-credentials.txt (git-ignored).  No password is stored in source code.
"""
import datetime
import os
import random
import secrets
import sys
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core
from core import (connect, hash_password, check_password_policy, now_ts, today, dec_round, DEFAULT_CONFIG, abspath, db_path, ROOT)
import svc_policy

FIRST = ["James", "Mary", "Robert", "Patricia", "John", "Jennifer", "Michael", "Linda", "David", "Elizabeth", "William", "Barbara",
         "Richard", "Susan", "Joseph", "Jessica", "Thomas", "Sarah", "Charles", "Karen", "Daniel", "Nancy", "Matthew", "Lisa",
         "Anthony", "Betty", "Mark", "Sandra", "Paul", "Ashley", "Steven", "Emily", "Andrew", "Donna", "Kenneth", "Carol"]
LAST = ["Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller", "Davis", "Rodriguez", "Martinez", "Hernandez", "Lopez",
        "Gonzalez", "Wilson", "Anderson", "Thomas", "Taylor", "Moore", "Jackson", "Martin", "Lee", "Perez", "Thompson", "White",
        "Harris", "Sanchez", "Clark", "Ramirez", "Lewis", "Robinson", "Walker", "Young", "Allen", "King", "Wright", "Scott"]
STREETS = ["Oak", "Maple", "Cedar", "Elm", "Pine", "Lake", "Hill", "Park", "River", "Sunset", "Willow", "Birch", "Spring", "Meadow"]
SUFFIX = ["St", "Ave", "Rd", "Ln", "Dr", "Ct", "Way"]
PLACES = [("Austin", "TX", "78701"), ("Houston", "TX", "77002"), ("Miami", "FL", "33101"), ("Tampa", "FL", "33602"),
          ("Denver", "CO", "80202"), ("Columbus", "OH", "43215"), ("Charlotte", "NC", "28202"), ("Atlanta", "GA", "30303"),
          ("Sacramento", "CA", "95814"), ("Chicago", "IL", "60601"), ("Buffalo", "NY", "14202"), ("Omaha", "NE", "68102")]

ROLES = {"ADMIN": "Administrator", "AGENT": "Agent / Customer service", "UNDERWRITER": "Underwriter", "ADJUSTER": "Claims adjuster",
         "CLAIMS_MGR": "Claims manager", "BILLING": "Billing clerk", "MANAGER": "Management (read only)"}

PERMS = [
    ("dashboard.view", "View the dashboard"), ("customer.view", "View customers and properties"), ("customer.edit", "Create and edit customers"),
    ("policy.view", "View policies"), ("policy.quote", "Rate and create quotes"), ("policy.bind", "Bind policies"),
    ("policy.endorse", "Endorse policies"), ("policy.cancel", "Cancel policies"), ("policy.reinstate", "Reinstate policies"),
    ("policy.renew", "Create renewals"), ("uw.view", "View underwriting data"), ("uw.decide", "Decide referrals"),
    ("uw.rates", "Edit rating tables"), ("uw.moratorium", "Manage moratoriums"),
    ("claim.view", "View claims"), ("claim.create", "Create claims"), ("claim.edit", "Edit claims and change status"),
    ("claim.reserve", "Change reserves"), ("claim.pay", "Issue claim payments"), ("claim.approve", "Approve large or SIU claims"),
    ("claim.subro", "Manage subrogation"), ("billing.view", "View billing"), ("billing.pay", "Post payments"),
    ("billing.refund", "Decide refunds"), ("billing.refund.large", "Approve large refunds"), ("billing.plan", "Create payment plans"),
    ("doc.view", "View documents and correspondence"), ("doc.upload", "Upload documents"), ("doc.delete", "Delete documents"),
    ("doc.template", "Edit templates"), ("doc.generate", "Generate correspondence"), ("task.view", "View tasks"),
    ("task.edit", "Create and complete tasks"), ("task.all", "Work with other users' tasks"), ("report.view", "Run reports"),
    ("batch.view", "View batch jobs"), ("batch.run", "Run batch jobs"), ("admin.users", "Manage users"), ("admin.roles", "Manage roles"),
    ("admin.config", "System configuration"), ("admin.lookups", "Manage lookup lists"), ("admin.audit", "View audit and error logs"),
]

_COMMON = ["dashboard.view", "customer.view", "policy.view", "claim.view", "billing.view", "doc.view", "task.view", "task.edit", "report.view", "uw.view"]
ROLE_PERMS = {
    "AGENT": _COMMON + ["customer.edit", "policy.quote", "policy.bind", "policy.endorse", "policy.renew", "doc.upload", "doc.generate", "claim.create"],
    "UNDERWRITER": _COMMON + ["policy.quote", "policy.bind", "policy.endorse", "policy.cancel", "policy.reinstate", "policy.renew", "uw.decide", "uw.rates", "uw.moratorium", "customer.edit", "task.all"],
    "ADJUSTER": _COMMON + ["claim.create", "claim.edit", "claim.reserve", "claim.pay", "claim.subro", "doc.upload", "doc.generate"],
    "CLAIMS_MGR": _COMMON + ["claim.create", "claim.edit", "claim.reserve", "claim.pay", "claim.approve", "claim.subro", "doc.upload", "doc.delete", "doc.generate", "task.all", "batch.view"],
    "BILLING": _COMMON + ["billing.pay", "billing.refund", "billing.plan", "doc.generate", "batch.view"],
    "MANAGER": _COMMON + ["batch.view", "task.all"],
}

USERS = [("admin", "System Administrator", "ADMIN"), ("agent1", "Alice Agent", "AGENT"), ("agent2", "Aaron Agent", "AGENT"),
         ("uw1", "Uma Underwriter", "UNDERWRITER"), ("uw2", "Umar Underwriter", "UNDERWRITER"), ("adj1", "Ada Adjuster", "ADJUSTER"),
         ("adj2", "Alan Adjuster", "ADJUSTER"), ("claimsmgr", "Carl Claims-Manager", "CLAIMS_MGR"), ("billing1", "Bella Billing", "BILLING"),
         ("manager", "Mia Manager", "MANAGER")]

LOOKUPS = {"CAUSE": ["FIRE", "WIND", "HAIL", "WATER", "THEFT", "VANDALISM", "LIGHTNING", "LIABILITY", "OTHER"],
           "CONSTRUCTION": ["FRAME", "MASONRY", "BRICK_VENEER", "STEEL", "SUPERIOR"],
           "ROOF": ["ASPHALT", "TILE", "METAL", "WOOD_SHAKE", "FLAT"],
           "CANCEL_REASON": ["INSURED_REQUEST", "NON_PAYMENT", "UNDERWRITING", "FRAUD", "SOLD_PROPERTY"],
           "PAY_METHOD": ["CHECK", "EFT", "CARD", "CASH"]}

BASE = {"FRAME": 3.9, "MASONRY": 3.2, "BRICK_VENEER": 3.4, "STEEL": 3.0, "SUPERIOR": 2.8}
FACTORS = ([("AGE", "0-10", 0.85), ("AGE", "11-25", 1.0), ("AGE", "26-50", 1.12), ("AGE", "51+", 1.3)] +
           [("ROOF", "ASPHALT", 1.0), ("ROOF", "TILE", 0.95), ("ROOF", "METAL", 0.9), ("ROOF", "WOOD_SHAKE", 1.35), ("ROOF", "FLAT", 1.15)] +
           [("PROT", str(i), round(0.85 + i * 0.05, 2)) for i in range(1, 11)] +
           [("DED", "500", 1.15), ("DED", "1000", 1.0), ("DED", "2500", 0.88), ("DED", "5000", 0.78)] +
           [("STATE", s, f) for s, f in [("TX", 1.25), ("FL", 1.6), ("CO", 1.1), ("OH", 0.9), ("NC", 1.0), ("GA", 1.05), ("CA", 1.2),
                                          ("IL", 0.95), ("NY", 1.0), ("NE", 1.1)]] +
           [("CLAIMS", "0", 0.95), ("CLAIMS", "1", 1.1), ("CLAIMS", "2", 1.3), ("CLAIMS", "3", 1.6)] +
           [("ALARM", "0", 1.0), ("ALARM", "1", 0.93)])

TEMPLATES = [
    ("RENEWAL_OFFER", "Renewal offer for {{policy_no}}", "Dear {{first_name}} {{last_name}},\n\nYour policy {{policy_no}} expires on {{expiration}}. "
     "We have prepared a renewal quote.\n\nSincerely,\nPropIns Demo Insurance"),
    ("CANCEL_NOTICE", "Notice of cancellation for {{policy_no}}", "Dear {{first_name}} {{last_name}},\n\nPolicy {{policy_no}} will be cancelled for "
     "non-payment unless payment is received.\n\nSincerely,\nPropIns Demo Insurance"),
    ("WELCOME", "Welcome to PropIns, {{first_name}}", "Dear {{first_name}},\n\nThank you for insuring with us. Your customer number is {{customer_no}}.\n"),
    ("CLAIM_ACK", "We received your claim", "Dear {{first_name}} {{last_name}},\n\nWe have received your claim on {{today}} and an adjuster will contact you.\n"),
]


def password_for_demo():
    pw = os.environ.get("PI_DEMO_PASSWORD")
    generated = False
    if not pw:
        pw = "Pi-" + secrets.token_urlsafe(9) + "7x"
        generated = True
    check_password_policy(pw)
    return pw, generated


def create_schema(db):
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql"), encoding="utf-8") as fh:
        db.executescript(fh.read())


def seed_reference(db, password):
    db.execute("BEGIN IMMEDIATE")
    for code, name in ROLES.items():
        db.execute("INSERT INTO roles(role_code,name) VALUES(?,?)", (code, name))
    for perm, desc in PERMS:
        db.execute("INSERT INTO permissions(perm,description) VALUES(?,?)", (perm, desc))
    for perm, _d in PERMS:
        db.execute("INSERT INTO role_permissions(role_code,perm) VALUES('ADMIN',?)", (perm,))
    for role, plist in ROLE_PERMS.items():
        for perm in sorted(set(plist)):
            db.execute("INSERT INTO role_permissions(role_code,perm) VALUES(?,?)", (role, perm))
    for uname, full, role in USERS:
        salt, h, it = hash_password(password)
        db.execute("INSERT INTO users(username,full_name,email,role_code,salt,pw_hash,iterations,created) VALUES(?,?,?,?,?,?,?,?)",
                   (uname, full, uname + "@example.test", role, salt, h, it, now_ts()))
    for k, v, d in DEFAULT_CONFIG:
        db.execute("INSERT INTO system_config(cfg_key,cfg_value,description) VALUES(?,?,?)", (k, v, d))
    for cat, codes in LOOKUPS.items():
        for c in codes:
            db.execute("INSERT INTO lookups(category,code,label) VALUES(?,?,?)", (cat, c, c.replace("_", " ").title()))
    for c, v in BASE.items():
        db.execute("INSERT INTO rating_base(construction,rate_per_1000) VALUES(?,?)", (c, v))
    for t, k, f in FACTORS:
        db.execute("INSERT INTO rating_factors(factor_type,factor_key,factor) VALUES(?,?,?)", (t, k, f))
    for code, name, body in TEMPLATES:
        db.execute("INSERT INTO templates(code,name,body) VALUES(?,?,?)", (code, name, body))
    db.execute("INSERT INTO treaties(name,reinsurer,cession_pct,min_tiv) VALUES('Quota Share 20%','Example Re Ltd (synthetic)',20,0)")
    db.execute("INSERT INTO treaties(name,reinsurer,cession_pct,min_tiv) VALUES('Large Risk Surplus','Sample Global Re (synthetic)',35,600000)")
    start = today() + datetime.timedelta(days=15)
    db.execute("INSERT INTO moratoriums(state,start_date,end_date,reason,active) VALUES('HI',?,?,?,1)",
               (start.isoformat(), (start + datetime.timedelta(days=45)).isoformat(), "Hurricane watch - synthetic example"))
    for i in range(1, 9):
        db.execute("INSERT INTO agents(agent_code,name,agency,email,phone,commission_pct) VALUES(?,?,?,?,?,?)",
                   ("AG%03d" % i, "%s %s" % (random.choice(FIRST), random.choice(LAST)), "%s Insurance Group" % random.choice(STREETS),
                    "agent%d@example.test" % i, "555-01%02d" % i, random.choice([8, 10, 12, 15])))
    db.execute("COMMIT")


def seed_business(db, n_customers=120, n_policies=165):
    db.execute("BEGIN IMMEDIATE")
    t = today()
    agents = [r[0] for r in db.execute("SELECT agent_id FROM agents")]
    users = {r["username"]: r["user_id"] for r in db.execute("SELECT user_id,username FROM users")}
    cust_ids, prop_ids = [], []
    for i in range(1, n_customers + 1):
        city, st, zipc = random.choice(PLACES)
        fn, ln = random.choice(FIRST), random.choice(LAST)
        dob = datetime.date(random.randint(1950, 2000), random.randint(1, 12), random.randint(1, 28))
        cid = db.execute("INSERT INTO customers(customer_no,first_name,last_name,dob,email,phone,address,city,state,zip,created) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                         ("CUS-%d-%06d" % (t.year, i), fn, ln, dob.isoformat(), "%s.%s%d@example.test" % (fn.lower(), ln.lower(), i),
                          "555-%04d" % (1000 + i), "%d %s %s" % (random.randint(10, 9999), random.choice(STREETS), random.choice(SUFFIX)),
                          city, st, zipc, now_ts())).lastrowid
        cust_ids.append(cid)
        db.execute("INSERT INTO customer_history(customer_id,ts,username,action,detail) VALUES(?,?,?,?,?)", (cid, now_ts(), "seed", "CREATE", "Seeded customer"))
    for cid in cust_ids:
        c = db.execute("SELECT * FROM customers WHERE customer_id=?", (cid,)).fetchone()
        for k in range(1 if random.random() < 0.75 else 2):
            val = random.randrange(150000, 900000, 5000)
            prop_ids.append(db.execute(
                "INSERT INTO properties(customer_id,address,city,state,zip,year_built,construction,roof_type,sq_ft,stories,protection_class,dwelling_value,prior_claims,has_alarm,created) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (cid, c["address"] if k == 0 else "%d %s %s" % (random.randint(10, 9999), random.choice(STREETS), random.choice(SUFFIX)), c["city"], c["state"], c["zip"],
                 random.choice([random.randint(1925, 1949)] + [random.randint(1951, 2022)] * 8), random.choice(list(BASE)),
                 random.choice(["ASPHALT"] * 5 + ["TILE", "METAL", "WOOD_SHAKE", "FLAT"]), random.randint(800, 4200), random.randint(1, 3),
                 random.choice([2, 3, 4, 4, 5, 5, 6, 7, 8, 9, 10]), val, random.choice([0, 0, 0, 0, 1, 1, 2, 3]), random.choice([0, 1]), now_ts())).lastrowid)
    ctx = core.Ctx(db, user={"user_id": users["admin"], "username": "seed", "role_code": "ADMIN", "full_name": "Seed"}, system=True)
    policies = []
    for i in range(n_policies):
        pr = db.execute("SELECT * FROM properties WHERE property_id=?", (prop_ids[i % len(prop_ids)],)).fetchone()
        kind = random.choices(["ACTIVE", "ACTIVE_SOON", "CANCELLED", "EXPIRED", "QUOTE", "REFERRED"], [60, 12, 6, 6, 8, 8])[0]
        term = 12
        if kind == "ACTIVE":
            eff = t - datetime.timedelta(days=random.randint(5, 270))
        elif kind == "ACTIVE_SOON":
            eff = t - datetime.timedelta(days=random.randint(310, 350))
        elif kind == "EXPIRED":
            eff = t - datetime.timedelta(days=random.randint(400, 700))
        elif kind == "CANCELLED":
            eff = t - datetime.timedelta(days=random.randint(60, 200))
        else:
            eff = t + datetime.timedelta(days=random.randint(5, 40))
        if kind == "REFERRED":
            pass
        dwell = max(int(pr["dwelling_value"]), 20000)
        cont = dwell // 2
        liab = random.choice([100000, 300000, 500000])
        ded = random.choice([500, 1000, 2500, 5000])
        lines, total, _ws = svc_policy.rate(db, pr, dwell, cont, liab, ded)
        status = {"ACTIVE_SOON": "ACTIVE"}.get(kind, kind)
        no = "POL-%d-%06d" % (t.year, i + 1)
        exp = svc_policy.add_months(eff, term)
        pid = db.execute(
            "INSERT INTO policies(policy_no,customer_id,property_id,agent_id,status,effective,expiration,dwelling_limit,contents_limit,liability_limit,deductible,premium,fee,bound_ts,created,created_by) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (no, pr["customer_id"], pr["property_id"], random.choice(agents), status, eff.isoformat(), exp.isoformat(), dwell, cont, liab, ded, total, 2500,
             (eff.isoformat() + " 09:00:00") if status in ("ACTIVE", "CANCELLED", "EXPIRED") else None, now_ts(), "seed")).lastrowid
        for ln in lines:
            db.execute("INSERT INTO coverages(policy_id,code,label,cov_limit,premium) VALUES(?,?,?,?,?)", (pid, ln["code"], ln["label"], ln["cov_limit"], ln["premium"]))
        svc_policy.history(ctx, pid, "QUOTE", "Seeded quote", 0)
        pol = db.execute("SELECT * FROM policies WHERE policy_id=?", (pid,)).fetchone()
        if kind == "REFERRED":
            db.execute("INSERT INTO referrals(policy_id,reasons,status,created) VALUES(?,?,?,?)", (pid, "Seeded referral: high value or older home", "PENDING", now_ts()))
        if status in ("ACTIVE", "CANCELLED", "EXPIRED"):
            svc_policy.history(ctx, pid, "BIND", "Seeded bind")
            svc_policy.cede(ctx, pol)
            svc_policy._accrue_commission(ctx, pol, pol["premium"])
            ino = "INV-%d-%06d" % (t.year, pid)
            amt = total + 2500
            pay_roll = random.random()
            paid = amt if pay_roll < 0.8 else 0
            db.execute("INSERT INTO invoices(invoice_no,policy_id,kind,amount,paid,due_date,status,created) VALUES(?,?,?,?,?,?,?,?)",
                       (ino, pid, "PREMIUM", amt, paid, eff.isoformat(), "PAID" if paid else "OPEN", now_ts()))
            iid = db.execute("SELECT invoice_id FROM invoices WHERE invoice_no=?", (ino,)).fetchone()[0]
            if paid:
                db.execute("INSERT INTO payments(invoice_id,policy_id,ts,username,amount,method,reference) VALUES(?,?,?,?,?,?,?)",
                           (iid, pid, now_ts(), "seed", paid, random.choice(["CHECK", "EFT", "CARD"]), "SEED%06d" % pid))
        if status == "CANCELLED":
            cd = eff + datetime.timedelta(days=random.randint(20, 100))
            db.execute("UPDATE policies SET cancel_date=?,cancel_reason='NON_PAYMENT',cancelled_ts=? WHERE policy_id=?", (cd.isoformat(), now_ts(), pid))
            svc_policy.history(ctx, pid, "CANCEL", "Seeded cancellation")
        if status == "EXPIRED":
            svc_policy.history(ctx, pid, "EXPIRE", "Seeded expiration")
        policies.append((pid, status, eff))
    # claims
    adjusters = [users["adj1"], users["adj2"]]
    causes = ["FIRE", "WIND", "HAIL", "WATER", "THEFT", "VANDALISM", "LIGHTNING"]
    n_claims = 0
    for pid, status, eff in policies:
        if status not in ("ACTIVE", "CANCELLED", "EXPIRED") or random.random() > 0.38:
            continue
        pol = db.execute("SELECT * FROM policies WHERE policy_id=?", (pid,)).fetchone()
        end = min(t, parse(pol["cancel_date"]) if pol["cancel_date"] else parse(pol["expiration"]))
        span = (end - eff).days
        if span < 2:
            continue
        loss = eff + datetime.timedelta(days=random.randint(1, span))
        cause = random.choice(causes)
        n_claims += 1
        st = random.choices(["OPEN", "INVESTIGATING", "APPROVED", "SETTLED", "CLOSED", "DENIED"], [20, 15, 15, 20, 20, 10])[0]
        reserve = random.randrange(150000, 4000000, 5000)
        paid = 0
        if st in ("SETTLED", "CLOSED"):
            paid = reserve if st == "CLOSED" else int(reserve * random.choice([0.4, 0.6, 0.8]) // 5000 * 5000)
        cid = db.execute("INSERT INTO claims(claim_no,policy_id,loss_date,reported,cause,description,status,adjuster_id,reserve,paid,created_by) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                         ("CLM-%d-%06d" % (t.year, n_claims), pid, loss.isoformat(), min(t, loss + datetime.timedelta(days=random.randint(0, 20))).isoformat(), cause,
                          "Synthetic %s loss at insured premises" % cause.lower(), st, random.choice(adjusters), reserve, paid, "seed")).lastrowid
        db.execute("INSERT INTO claim_reserves(claim_id,ts,username,change,new_total,reason) VALUES(?,?,?,?,?,?)", (cid, now_ts(), "seed", reserve, reserve, "Initial reserve"))
        db.execute("INSERT INTO claim_activities(claim_id,ts,username,kind,note) VALUES(?,?,?,?,?)", (cid, now_ts(), "seed", "FNOL", "First notice of loss recorded"))
        if paid:
            db.execute("INSERT INTO claim_payments(claim_id,ts,username,payee,pay_type,amount,note) VALUES(?,?,?,?,?,?,?)",
                       (cid, now_ts(), "seed", "Insured", "INDEMNITY", paid, "Seeded payment"))
        if random.random() < 0.3:
            db.execute("INSERT INTO claim_activities(claim_id,ts,username,kind,note) VALUES(?,?,?,?,?)", (cid, now_ts(), "seed", "INSPECTION", "Field inspection completed"))
    # tasks and notifications
    for i in range(30):
        pid = random.choice(policies)[0]
        db.execute("INSERT INTO tasks(kind,title,notes,assigned_to,due_date,status,entity,entity_id,created,created_by) VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (random.choice(["TASK", "DIARY"]), random.choice(["Call insured", "Review file", "Order inspection", "Follow up on documents"]), "Seeded task",
                    random.choice(list(users.values())), (t + datetime.timedelta(days=random.randint(-10, 20))).isoformat(), "OPEN", "POLICY", pid, now_ts(), "seed"))
    for uid in users.values():
        db.execute("INSERT INTO notifications(user_id,ts,subject,body) VALUES(?,?,?,?)", (uid, now_ts(), "Welcome to PropIns (synthetic demo)", "All data in this system is fictional."))
    db.execute("COMMIT")


def parse(s):
    return datetime.date.fromisoformat(s)


def counts(db):
    out = {}
    for tname in ("users", "customers", "properties", "policies", "coverages", "policy_history", "invoices", "payments", "claims", "claim_reserves",
                  "claim_payments", "claim_activities", "cessions", "commissions", "tasks", "notifications", "referrals"):
        out[tname] = db.execute("SELECT COUNT(*) FROM %s" % tname).fetchone()[0]
    return out


def build(path=None, password=None, seed=20120315):
    """Create a fresh database at path and seed it.  Returns the connection counts."""
    random.seed(seed)
    path = path or db_path()
    if os.path.exists(path):
        raise SystemExit("Refusing to overwrite existing database: " + path + " (use --reset to recreate it)")
    db = connect(path)
    create_schema(db)
    seed_reference(db, password)
    seed_business(db)
    c = counts(db)
    db.close()
    return c


def main(argv):
    core.load_ini()
    path = db_path()
    if "--reset" in argv and os.path.exists(path):
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(path + suffix):
                os.remove(path + suffix)
    password, generated = password_for_demo()
    c = build(path, password)
    if generated:
        cred = os.path.join(os.path.dirname(path), "demo-credentials.txt")
        with open(cred, "w") as fh:
            fh.write("All demo users (admin, agent1, agent2, uw1, uw2, adj1, adj2, claimsmgr, billing1, manager) share this synthetic password:\n%s\n" % password)
        print("Generated demo password written to " + cred)
    print("Database created: %s" % path)
    print("Row counts: " + ", ".join("%s=%d" % kv for kv in c.items()))
    related = sum(c[k] for k in ("policy_history", "invoices", "payments", "claims", "claim_reserves", "claim_payments", "claim_activities", "cessions", "commissions", "tasks"))
    print("Related operational records (history, invoices, payments, claims, reserves, cessions, ...): %d" % related)


if __name__ == "__main__":
    main(sys.argv[1:])
