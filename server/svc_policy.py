"""Customers, properties, agents, policies, rating, underwriting, reinsurance."""
import datetime
from decimal import Decimal
from core import (api, ApiError, Tx, audit, cfg, cfg_int, cfg_cents, req, opt, intval, oneof, check_email, rows, one,
                  now_ts, today, parse_date, add_months, to_cents, money, dec_round, round_c, like_arg, search_limit,
                  next_number, PHONE_RE, ZIP_RE, STATE_RE)

COVERAGE_LABELS = {"DWELL": "Dwelling (Coverage A)", "CONT": "Personal Property (Coverage C)",
                   "LIAB": "Personal Liability (Coverage E)", "ALE": "Additional Living Expense"}

# legal policy status transitions, enforced by every service that changes a policy status
TRANSITIONS = {
    "QUOTE": {"ACTIVE", "REFERRED", "DECLINED"},
    "REFERRED": {"QUOTE", "DECLINED"},
    "DECLINED": set(),
    "ACTIVE": {"CANCELLED", "EXPIRED", "NONRENEWED"},
    "CANCELLED": {"ACTIVE"},
    "EXPIRED": set(),
    "NONRENEWED": set(),
}


def check_transition(old, new):
    if new not in TRANSITIONS.get(old, set()):
        raise ApiError("INVALID_STATE", "A policy cannot change from %s to %s" % (old, new), 409)


def set_status(ctx, policy, new, action, detail="", premium_delta=0):
    check_transition(policy["status"], new)
    ctx.db.execute("UPDATE policies SET status=? WHERE policy_id=?", (new, policy["policy_id"]))
    history(ctx, policy["policy_id"], action, detail, premium_delta)
    audit(ctx, action, "policy", policy["policy_id"], "OK", "%s -> %s %s" % (policy["status"], new, detail))


def history(ctx, policy_id, action, detail="", delta=0):
    ctx.db.execute("INSERT INTO policy_history(policy_id,ts,username,action,detail,premium_delta) VALUES(?,?,?,?,?,?)",
                   (policy_id, now_ts(), ctx.uname, action, detail, delta))


def get_policy(db, policy_id, must=True):
    pol = one(db, "SELECT * FROM policies WHERE policy_id=?", (policy_id,))
    if not pol and must:
        raise ApiError("NOT_FOUND", "Policy not found", 404)
    return pol


# ---------------------------------------------------------------- customers


def _customer_fields(p):
    c = {
        "first_name": req(p, "first_name", "First name", 50),
        "last_name": req(p, "last_name", "Last name", 50),
        "email": check_email(opt(p, "email", 120)),
        "phone": opt(p, "phone", 20),
        "address": req(p, "address", "Address", 120),
        "city": req(p, "city", "City", 60),
        "state": req(p, "state", "State", 2).upper(),
        "zip": req(p, "zip", "ZIP", 10),
    }
    dob = parse_date(p.get("dob"), "Date of birth")
    if dob > today() or (today() - dob).days < 18 * 365:
        raise ApiError("VALIDATION", "Customer must be at least 18 years old")
    if dob.year < 1900:
        raise ApiError("VALIDATION", "Date of birth is not plausible")
    c["dob"] = dob.isoformat()
    if c["phone"] and not PHONE_RE.match(c["phone"]):
        raise ApiError("VALIDATION", "Phone number is not valid")
    if not STATE_RE.match(c["state"]):
        raise ApiError("VALIDATION", "State must be a two-letter code")
    if not ZIP_RE.match(c["zip"]):
        raise ApiError("VALIDATION", "ZIP must be 5 digits or ZIP+4")
    return c


@api("customers.search", "customer.view")
def customers_search(ctx, p):
    sql = ("SELECT c.customer_id,c.customer_no,c.first_name,c.last_name,c.email,c.phone,c.city,c.state,c.status,"
           "(SELECT COUNT(*) FROM policies x WHERE x.customer_id=c.customer_id AND x.status='ACTIVE') AS active_policies "
           "FROM customers c WHERE 1=1")
    args = []
    for f, col in (("last_name", "c.last_name"), ("first_name", "c.first_name"), ("email", "c.email"),
                   ("customer_no", "c.customer_no"), ("city", "c.city")):
        v = opt(p, f)
        if v:
            sql += " AND %s LIKE ? ESCAPE '\\'" % col
            args.append(like_arg(v))
    if opt(p, "state"):
        sql += " AND c.state=?"
        args.append(p["state"].upper())
    if opt(p, "q"):
        sql += " AND (c.last_name LIKE ? ESCAPE '\\' OR c.first_name LIKE ? ESCAPE '\\' OR c.customer_no LIKE ? ESCAPE '\\')"
        args += [like_arg(p["q"])] * 3
    sql += " ORDER BY c.last_name,c.first_name LIMIT ?"
    args.append(search_limit(ctx.db, p))
    return rows(ctx.db.execute(sql, args))


@api("customers.get", "customer.view")
def customers_get(ctx, p):
    db = ctx.db
    cid = intval(p, "customer_id", "Customer")
    c = one(db, "SELECT * FROM customers WHERE customer_id=?", (cid,))
    if not c:
        raise ApiError("NOT_FOUND", "Customer not found", 404)
    c["properties"] = rows(db.execute("SELECT * FROM properties WHERE customer_id=? ORDER BY property_id", (cid,)))
    c["policies"] = rows(db.execute(
        "SELECT policy_id,policy_no,status,effective,expiration,premium FROM policies WHERE customer_id=? ORDER BY policy_id DESC", (cid,)))
    for x in c["policies"]:
        x["premium"] = money(x["premium"])
    c["history"] = rows(db.execute("SELECT ts,username,action,detail FROM customer_history WHERE customer_id=? ORDER BY id DESC LIMIT 50", (cid,)))
    c["claims"] = rows(db.execute(
        "SELECT cl.claim_id,cl.claim_no,cl.status,cl.loss_date,cl.cause FROM claims cl JOIN policies po ON po.policy_id=cl.policy_id "
        "WHERE po.customer_id=? ORDER BY cl.claim_id DESC", (cid,)))
    return c


@api("customers.duplicates", "customer.view")
def customers_duplicates(ctx, p):
    c = _customer_fields(p)
    return _find_duplicates(ctx.db, c, intval(p, "customer_id", required=False))


def _find_duplicates(db, c, exclude=None):
    out = rows(db.execute(
        "SELECT customer_id,customer_no,first_name,last_name,dob,email FROM customers WHERE customer_id IS NOT ? AND "
        "((LOWER(last_name)=LOWER(?) AND LOWER(first_name)=LOWER(?) AND dob=?) OR (email IS NOT NULL AND email<>'' AND LOWER(email)=LOWER(?)))",
        (exclude, c["last_name"], c["first_name"], c["dob"], c["email"] or "")))
    return out


@api("customers.save", "customer.edit")
def customers_save(ctx, p):
    db = ctx.db
    cid = intval(p, "customer_id", required=False)
    c = _customer_fields(p)
    force = p.get("force") in (True, 1, "1", "true")
    with Tx(db):
        dups = _find_duplicates(db, c, cid)
        if dups and not force:
            raise ApiError("DUPLICATE", "Possible duplicate customer: %s %s (%s). Confirm to save anyway." %
                           (dups[0]["first_name"], dups[0]["last_name"], dups[0]["customer_no"]), 409)
        if cid:
            if not one(db, "SELECT 1 AS x FROM customers WHERE customer_id=?", (cid,)):
                raise ApiError("NOT_FOUND", "Customer not found", 404)
            db.execute("UPDATE customers SET first_name=?,last_name=?,dob=?,email=?,phone=?,address=?,city=?,state=?,zip=? WHERE customer_id=?",
                       (c["first_name"], c["last_name"], c["dob"], c["email"], c["phone"], c["address"], c["city"], c["state"], c["zip"], cid))
            db.execute("INSERT INTO customer_history(customer_id,ts,username,action,detail) VALUES(?,?,?,?,?)",
                       (cid, now_ts(), ctx.uname, "UPDATE", "Customer details edited"))
            audit(ctx, "CUSTOMER_UPDATE", "customer", cid)
            return {"customer_id": cid}
        no = next_number(db, "CUS", "customers", "customer_no")
        cur = db.execute("INSERT INTO customers(customer_no,first_name,last_name,dob,email,phone,address,city,state,zip,created) "
                         "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                         (no, c["first_name"], c["last_name"], c["dob"], c["email"], c["phone"], c["address"], c["city"], c["state"], c["zip"], now_ts()))
        cid = cur.lastrowid
        db.execute("INSERT INTO customer_history(customer_id,ts,username,action,detail) VALUES(?,?,?,?,?)",
                   (cid, now_ts(), ctx.uname, "CREATE", "Customer created " + no))
        audit(ctx, "CUSTOMER_CREATE", "customer", cid, "OK", no)
    return {"customer_id": cid, "customer_no": no}


# ---------------------------------------------------------------- properties


@api("properties.save", "customer.edit")
def properties_save(ctx, p):
    db = ctx.db
    pid = intval(p, "property_id", required=False)
    cid = intval(p, "customer_id", "Customer")
    if not one(db, "SELECT 1 AS x FROM customers WHERE customer_id=?", (cid,)):
        raise ApiError("NOT_FOUND", "Customer not found", 404)
    zipc = req(p, "zip", "ZIP", 10)
    if not ZIP_RE.match(zipc):
        raise ApiError("VALIDATION", "ZIP must be 5 digits or ZIP+4")
    state = req(p, "state", "State", 2).upper()
    if not STATE_RE.match(state):
        raise ApiError("VALIDATION", "State must be a two-letter code")
    vals = {
        "address": req(p, "address", "Address", 120), "city": req(p, "city", "City", 60), "state": state, "zip": zipc,
        "year_built": intval(p, "year_built", "Year built", lo=1800, hi=today().year),
        "construction": oneof(req(p, "construction", "Construction"), ["FRAME", "MASONRY", "BRICK_VENEER", "STEEL", "SUPERIOR"], "Construction"),
        "roof_type": oneof(req(p, "roof_type", "Roof type"), ["ASPHALT", "TILE", "METAL", "WOOD_SHAKE", "FLAT"], "Roof type"),
        "sq_ft": intval(p, "sq_ft", "Square feet", lo=200, hi=50000),
        "stories": intval(p, "stories", "Stories", lo=1, hi=5, required=False, default=1),
        "protection_class": intval(p, "protection_class", "Protection class", lo=1, hi=10),
        "dwelling_value": intval(p, "dwelling_value", "Replacement cost", lo=20000, hi=10000000),
        "prior_claims": intval(p, "prior_claims", "Prior claims", lo=0, hi=50, required=False, default=0),
        "has_alarm": 1 if p.get("has_alarm") in (True, 1, "1", "true", "on") else 0,
    }
    with Tx(db):
        dup = one(db, "SELECT property_id FROM properties WHERE customer_id=? AND LOWER(address)=LOWER(?) AND zip=? AND property_id IS NOT ?",
                  (cid, vals["address"], vals["zip"], pid))
        if dup:
            raise ApiError("DUPLICATE", "This customer already has a property at that address", 409)
        if pid:
            sets = ",".join("%s=?" % k for k in vals)
            db.execute("UPDATE properties SET %s WHERE property_id=?" % sets, list(vals.values()) + [pid])
            audit(ctx, "PROPERTY_UPDATE", "property", pid)
        else:
            cols = ",".join(vals)
            cur = db.execute("INSERT INTO properties(customer_id,%s,created) VALUES(?,%s,?)" % (cols, ",".join("?" * len(vals))),
                             [cid] + list(vals.values()) + [now_ts()])
            pid = cur.lastrowid
            audit(ctx, "PROPERTY_CREATE", "property", pid, "OK", "customer %s" % cid)
        db.execute("INSERT INTO customer_history(customer_id,ts,username,action,detail) VALUES(?,?,?,?,?)",
                   (cid, now_ts(), ctx.uname, "PROPERTY", "Property %s saved" % pid))
    return {"property_id": pid}


@api("properties.get", "customer.view")
def properties_get(ctx, p):
    r = one(ctx.db, "SELECT * FROM properties WHERE property_id=?", (intval(p, "property_id", "Property"),))
    if not r:
        raise ApiError("NOT_FOUND", "Property not found", 404)
    return r


# ---------------------------------------------------------------- agents


@api("agents.list", "customer.view")
def agents_list(ctx, p):
    q = opt(p, "q")
    sql = "SELECT agent_id,agent_code,name,agency,email,phone,commission_pct,active FROM agents WHERE active=1"
    args = []
    if q:
        sql += " AND (name LIKE ? ESCAPE '\\' OR agency LIKE ? ESCAPE '\\' OR agent_code LIKE ? ESCAPE '\\')"
        args = [like_arg(q)] * 3
    return rows(ctx.db.execute(sql + " ORDER BY name LIMIT 100", args))


# ---------------------------------------------------------------- rating


def rate(db, prop, dwelling_limit, contents_limit, liability_limit, deductible):
    """Return (coverage lines, total premium cents, rating worksheet).  Pure arithmetic on Decimal."""
    base = one(db, "SELECT rate_per_1000 FROM rating_base WHERE construction=?", (prop["construction"],))
    if not base:
        raise ApiError("RATING", "No base rate for construction type " + prop["construction"])

    def f(t, k):
        r = one(db, "SELECT factor FROM rating_factors WHERE factor_type=? AND factor_key=?", (t, str(k)))
        return Decimal(str(r["factor"])) if r else Decimal("1.0")

    age = today().year - prop["year_built"]
    age_band = "0-10" if age <= 10 else "11-25" if age <= 25 else "26-50" if age <= 50 else "51+"
    factors = [("Age of home (%s yrs)" % age_band, f("AGE", age_band)),
               ("Roof: " + prop["roof_type"], f("ROOF", prop["roof_type"])),
               ("Protection class %d" % prop["protection_class"], f("PROT", prop["protection_class"])),
               ("Deductible $%d" % deductible, f("DED", deductible)),
               ("State: " + prop["state"], f("STATE", prop["state"])),
               ("Prior claims", f("CLAIMS", min(prop["prior_claims"], 3))),
               ("Burglar/fire alarm", f("ALARM", 1 if prop["has_alarm"] else 0))]
    mult = Decimal("1")
    for _l, v in factors:
        mult *= v
    rate1000 = Decimal(str(base["rate_per_1000"]))
    dwell = dec_round(Decimal(dwelling_limit) / 1000 * rate1000 * mult)
    cont = dec_round(Decimal(contents_limit) / 1000 * rate1000 * Decimal("0.6") * mult)
    liab_tbl = {100000: 4500, 300000: 7500, 500000: 11000}
    if liability_limit not in liab_tbl:
        raise ApiError("VALIDATION", "Liability limit must be 100000, 300000 or 500000")
    liab = liab_tbl[liability_limit]
    ale = dec_round(Decimal(dwelling_limit) * Decimal("0.2") / 1000 * Decimal("0.5"))
    lines = [{"code": "DWELL", "label": COVERAGE_LABELS["DWELL"], "cov_limit": dwelling_limit, "premium": dwell},
             {"code": "CONT", "label": COVERAGE_LABELS["CONT"], "cov_limit": contents_limit, "premium": cont},
             {"code": "LIAB", "label": COVERAGE_LABELS["LIAB"], "cov_limit": liability_limit, "premium": liab},
             {"code": "ALE", "label": COVERAGE_LABELS["ALE"], "cov_limit": int(Decimal(dwelling_limit) * Decimal("0.2")), "premium": ale}]
    total = sum(x["premium"] for x in lines)
    ws = {"base_rate_per_1000": float(rate1000), "factors": [{"label": l, "factor": float(v)} for l, v in factors],
          "combined_factor": float(mult.quantize(Decimal("0.0001")))}
    return lines, total, ws


def referral_reasons(db, prop, dwelling_limit):
    out = []
    if dwelling_limit > cfg_int(db, "uw.referral_tiv"):
        out.append("Dwelling limit %s exceeds referral threshold" % dwelling_limit)
    if prop["year_built"] < cfg_int(db, "uw.referral_year_built"):
        out.append("Home built in %d (before %s)" % (prop["year_built"], cfg(db, "uw.referral_year_built")))
    if prop["prior_claims"] >= cfg_int(db, "uw.referral_prior_claims"):
        out.append("%d prior claims" % prop["prior_claims"])
    if prop["protection_class"] >= cfg_int(db, "uw.referral_protection_class"):
        out.append("Protection class %d" % prop["protection_class"])
    return out


def active_moratorium(db, state, on_date):
    return one(db, "SELECT * FROM moratoriums WHERE active=1 AND state=? AND ? BETWEEN start_date AND end_date",
               (state, on_date.isoformat()))


def _quote_inputs(db, p):
    prop = one(db, "SELECT * FROM properties WHERE property_id=?", (intval(p, "property_id", "Property"),))
    if not prop:
        raise ApiError("NOT_FOUND", "Property not found", 404)
    eff = parse_date(p.get("effective"), "Effective date")
    if eff < today() - datetime.timedelta(days=1):
        raise ApiError("VALIDATION", "Effective date cannot be in the past")
    term = intval(p, "term_months", "Term", required=False, default=12)
    if term not in (6, 12):
        raise ApiError("VALIDATION", "Term must be 6 or 12 months")
    dwell = intval(p, "dwelling_limit", "Dwelling limit", lo=20000, hi=10000000)
    cont = intval(p, "contents_limit", "Contents limit", required=False, default=dwell // 2, lo=0)
    if cont > dwell:
        raise ApiError("VALIDATION", "Contents limit cannot exceed the dwelling limit")
    liab = intval(p, "liability_limit", "Liability limit", required=False, default=300000)
    ded = intval(p, "deductible", "Deductible", required=False, default=1000)
    if ded not in (500, 1000, 2500, 5000):
        raise ApiError("VALIDATION", "Deductible must be 500, 1000, 2500 or 5000")
    if dwell < prop["dwelling_value"] * 0.8:
        raise ApiError("VALIDATION", "Dwelling limit must be at least 80%% of the replacement cost (%d)" % prop["dwelling_value"])
    return prop, eff, term, dwell, cont, liab, ded


@api("policies.rate", "policy.quote")
def policies_rate(ctx, p):
    db = ctx.db
    prop, eff, term, dwell, cont, liab, ded = _quote_inputs(db, p)
    lines, total, ws = rate(db, prop, dwell, cont, liab, ded)
    if term == 6:
        total = round_c(Decimal(total) / 2)
        for ln in lines:
            ln["premium"] = round_c(Decimal(ln["premium"]) / 2)
    fee = cfg_cents(db, "policy.fee")
    reasons = referral_reasons(db, prop, dwell)
    mor = active_moratorium(db, prop["state"], eff)
    return {"coverages": [dict(l, premium=money(l["premium"])) for l in lines], "premium": money(total), "fee": money(fee),
            "total": money(total + fee), "worksheet": ws, "referral_reasons": reasons,
            "moratorium": mor["reason"] if mor else None, "expiration": add_months(eff, term).isoformat()}


# ---------------------------------------------------------------- policy lifecycle


@api("policies.quote", "policy.quote")
def policies_quote(ctx, p):
    db = ctx.db
    prop, eff, term, dwell, cont, liab, ded = _quote_inputs(db, p)
    agent_id = intval(p, "agent_id", required=False)
    if active_moratorium(db, prop["state"], eff):
        audit(ctx, "QUOTE", "property", prop["property_id"], "BLOCKED", "moratorium in " + prop["state"])
        raise ApiError("MORATORIUM", "New business is suspended in %s on that effective date" % prop["state"], 409)
    lines, total, _ws = rate(db, prop, dwell, cont, liab, ded)
    if term == 6:
        total = round_c(Decimal(total) / 2)
        for ln in lines:
            ln["premium"] = round_c(Decimal(ln["premium"]) / 2)
    reasons = referral_reasons(db, prop, dwell)
    fee = cfg_cents(db, "policy.fee")
    with Tx(db):
        no = next_number(db, "POL", "policies", "policy_no")
        cur = db.execute(
            "INSERT INTO policies(policy_no,customer_id,property_id,agent_id,status,effective,expiration,dwelling_limit,contents_limit,"
            "liability_limit,deductible,premium,fee,created,created_by) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (no, prop["customer_id"], prop["property_id"], agent_id, "REFERRED" if reasons else "QUOTE", eff.isoformat(),
             add_months(eff, term).isoformat(), dwell, cont, liab, ded, total, fee, now_ts(), ctx.uname))
        pid = cur.lastrowid
        for ln in lines:
            db.execute("INSERT INTO coverages(policy_id,code,label,cov_limit,premium) VALUES(?,?,?,?,?)",
                       (pid, ln["code"], ln["label"], ln["cov_limit"], ln["premium"]))
        history(ctx, pid, "QUOTE", "Quote created, premium %s" % money(total))
        if reasons:
            db.execute("INSERT INTO referrals(policy_id,reasons,status,created) VALUES(?,?,?,?)", (pid, "; ".join(reasons), "PENDING", now_ts()))
            history(ctx, pid, "REFERRED", "; ".join(reasons))
        audit(ctx, "QUOTE", "policy", pid, "OK", no + (" referred" if reasons else ""))
    return {"policy_id": pid, "policy_no": no, "status": "REFERRED" if reasons else "QUOTE", "premium": money(total),
            "referral_reasons": reasons}


@api("policies.bind", "policy.bind")
def policies_bind(ctx, p):
    db = ctx.db
    pid = intval(p, "policy_id", "Policy")
    with Tx(db):
        pol = get_policy(db, pid)
        if pol["status"] == "REFERRED":
            raise ApiError("INVALID_STATE", "This quote is awaiting underwriting approval and cannot be bound", 409)
        check_transition(pol["status"], "ACTIVE")
        if active_moratorium(db, one(db, "SELECT state FROM properties WHERE property_id=?", (pol["property_id"],))["state"],
                             parse_date(pol["effective"])):
            raise ApiError("MORATORIUM", "A moratorium now applies to this policy's effective date", 409)
        db.execute("UPDATE policies SET status='ACTIVE', bound_ts=? WHERE policy_id=?", (now_ts(), pid))
        history(ctx, pid, "BIND", "Policy bound")
        audit(ctx, "BIND", "policy", pid, "OK", pol["policy_no"])
        inv = pol["premium"] + pol["fee"]
        ino = next_number(db, "INV", "invoices", "invoice_no")
        db.execute("INSERT INTO invoices(invoice_no,policy_id,kind,amount,due_date,status,created) VALUES(?,?,?,?,?,?,?)",
                   (ino, pid, "PREMIUM", inv, pol["effective"], "OPEN", now_ts()))
        audit(ctx, "INVOICE", "invoice", ino, "OK", "premium invoice %s" % money(inv))
        cede(ctx, pol)
        _accrue_commission(ctx, pol, pol["premium"])
    return {"policy_id": pid, "status": "ACTIVE", "invoice_no": ino}


def cede(ctx, pol):
    """Allocate ceded premium to every active treaty whose TIV threshold the policy meets."""
    db = ctx.db
    tiv = pol["dwelling_limit"] + pol["contents_limit"]
    n = 0
    for t in db.execute("SELECT * FROM treaties WHERE active=1 AND min_tiv<=?", (tiv,)).fetchall():
        amt = round_c(Decimal(pol["premium"]) * Decimal(str(t["cession_pct"])) / 100)
        db.execute("INSERT OR IGNORE INTO cessions(policy_id,treaty_id,premium_ceded,created) VALUES(?,?,?,?)",
                   (pol["policy_id"], t["treaty_id"], amt, now_ts()))
        n += 1
    return n


def _accrue_commission(ctx, pol, base, delta_sign=1):
    db = ctx.db
    if not pol["agent_id"]:
        return
    ag = one(db, "SELECT commission_pct FROM agents WHERE agent_id=?", (pol["agent_id"],))
    if not ag:
        return
    amt = round_c(Decimal(base) * Decimal(str(ag["commission_pct"])) / 100) * delta_sign
    period = today().strftime("%Y-%m")
    db.execute("INSERT INTO commissions(agent_id,policy_id,period,premium_base,amount,status,created) VALUES(?,?,?,?,?,?,?) "
               "ON CONFLICT(agent_id,policy_id,period) DO UPDATE SET premium_base=premium_base+excluded.premium_base, amount=amount+excluded.amount",
               (pol["agent_id"], pol["policy_id"], period, base * delta_sign, amt, "ACCRUED", now_ts()))


@api("policies.search", "policy.view")
def policies_search(ctx, p):
    sql = ("SELECT po.policy_id,po.policy_no,po.status,po.effective,po.expiration,po.premium,po.dwelling_limit,"
           "c.customer_id,c.first_name||' '||c.last_name AS customer,pr.address||', '||pr.city AS property "
           "FROM policies po JOIN customers c ON c.customer_id=po.customer_id JOIN properties pr ON pr.property_id=po.property_id WHERE 1=1")
    args = []
    if opt(p, "policy_no"):
        sql += " AND po.policy_no LIKE ? ESCAPE '\\'"
        args.append(like_arg(p["policy_no"]))
    if opt(p, "status"):
        sql += " AND po.status=?"
        args.append(p["status"])
    if opt(p, "customer"):
        sql += " AND (c.last_name LIKE ? ESCAPE '\\' OR c.first_name LIKE ? ESCAPE '\\')"
        args += [like_arg(p["customer"])] * 2
    if opt(p, "customer_id"):
        sql += " AND po.customer_id=?"
        args.append(intval(p, "customer_id"))
    if opt(p, "expiring_before"):
        sql += " AND po.expiration<=?"
        args.append(parse_date(p["expiring_before"]).isoformat())
    sql += " ORDER BY po.policy_id DESC LIMIT ?"
    args.append(search_limit(ctx.db, p))
    out = rows(ctx.db.execute(sql, args))
    for r in out:
        r["premium"] = money(r["premium"])
    return out


@api("policies.get", "policy.view")
def policies_get(ctx, p):
    db = ctx.db
    pol = get_policy(db, intval(p, "policy_id", "Policy"))
    pol["customer"] = one(db, "SELECT customer_id,customer_no,first_name,last_name,email,phone FROM customers WHERE customer_id=?", (pol["customer_id"],))
    pol["property"] = one(db, "SELECT * FROM properties WHERE property_id=?", (pol["property_id"],))
    pol["agent"] = one(db, "SELECT agent_id,agent_code,name FROM agents WHERE agent_id=?", (pol["agent_id"],)) if pol["agent_id"] else None
    pol["coverages"] = rows(db.execute("SELECT code,label,cov_limit,premium FROM coverages WHERE policy_id=? ORDER BY id", (pol["policy_id"],)))
    for c in pol["coverages"]:
        c["premium"] = money(c["premium"])
    pol["history"] = rows(db.execute("SELECT ts,username,action,detail,premium_delta FROM policy_history WHERE policy_id=? ORDER BY id DESC", (pol["policy_id"],)))
    for h in pol["history"]:
        h["premium_delta"] = money(h["premium_delta"])
    pol["claims"] = rows(db.execute("SELECT claim_id,claim_no,status,loss_date,cause,reserve,paid FROM claims WHERE policy_id=? ORDER BY claim_id DESC", (pol["policy_id"],)))
    for c in pol["claims"]:
        c["reserve"], c["paid"] = money(c["reserve"]), money(c["paid"])
    pol["invoices"] = rows(db.execute("SELECT invoice_id,invoice_no,kind,amount,paid,due_date,status FROM invoices WHERE policy_id=? ORDER BY invoice_id", (pol["policy_id"],)))
    for i in pol["invoices"]:
        i["amount"], i["paid"] = money(i["amount"]), money(i["paid"])
    pol["cessions"] = rows(db.execute("SELECT t.name,t.reinsurer,c.premium_ceded FROM cessions c JOIN treaties t ON t.treaty_id=c.treaty_id WHERE c.policy_id=?", (pol["policy_id"],)))
    for c in pol["cessions"]:
        c["premium_ceded"] = money(c["premium_ceded"])
    pol["referral"] = one(db, "SELECT referral_id,reasons,status,note FROM referrals WHERE policy_id=? ORDER BY referral_id DESC", (pol["policy_id"],))
    for k in ("premium", "fee"):
        pol[k] = money(pol[k])
    return pol


@api("policies.endorse", "policy.endorse")
def policies_endorse(ctx, p):
    db = ctx.db
    pid = intval(p, "policy_id", "Policy")
    with Tx(db):
        pol = get_policy(db, pid)
        if pol["status"] != "ACTIVE":
            raise ApiError("INVALID_STATE", "Only active policies can be endorsed", 409)
        eff = parse_date(p.get("effective"), "Endorsement effective date")
        if not (parse_date(pol["effective"]) <= eff < parse_date(pol["expiration"])):
            raise ApiError("VALIDATION", "Endorsement date must fall within the policy term")
        dwell = intval(p, "dwelling_limit", "Dwelling limit", lo=20000, hi=10000000)
        cont = intval(p, "contents_limit", "Contents limit", lo=0)
        liab = intval(p, "liability_limit", "Liability limit")
        ded = intval(p, "deductible", "Deductible")
        if cont > dwell:
            raise ApiError("VALIDATION", "Contents limit cannot exceed the dwelling limit")
        prop = one(db, "SELECT * FROM properties WHERE property_id=?", (pol["property_id"],))
        if dwell < prop["dwelling_value"] * 0.8:
            raise ApiError("VALIDATION", "Dwelling limit must be at least 80% of replacement cost")
        lines, new_annual, _ws = rate(db, prop, dwell, cont, liab, ded)
        term_days = (parse_date(pol["expiration"]) - parse_date(pol["effective"])).days
        old_annual = round_c(Decimal(pol["premium"]) * Decimal(365) / Decimal(term_days))
        remaining = (parse_date(pol["expiration"]) - eff).days
        delta = round_c(Decimal(new_annual - old_annual) * Decimal(remaining) / Decimal(365))
        new_term_premium = pol["premium"] + delta
        db.execute("UPDATE policies SET dwelling_limit=?,contents_limit=?,liability_limit=?,deductible=?,premium=? WHERE policy_id=?",
                   (dwell, cont, liab, ded, new_term_premium, pid))
        db.execute("DELETE FROM coverages WHERE policy_id=?", (pid,))
        for ln in lines:
            db.execute("INSERT INTO coverages(policy_id,code,label,cov_limit,premium) VALUES(?,?,?,?,?)",
                       (pid, ln["code"], ln["label"], ln["cov_limit"], round_c(Decimal(ln["premium"]) * Decimal(term_days) / Decimal(365))))
        history(ctx, pid, "ENDORSE", "Limits changed effective %s" % eff, delta)
        audit(ctx, "ENDORSE", "policy", pid, "OK", "premium change %s" % money(delta))
        inv_no = None
        if delta > 0:
            inv_no = next_number(db, "INV", "invoices", "invoice_no")
            db.execute("INSERT INTO invoices(invoice_no,policy_id,kind,amount,due_date,status,created) VALUES(?,?,?,?,?,?,?)",
                       (inv_no, pid, "ENDORSEMENT", delta, eff.isoformat(), "OPEN", now_ts()))
        elif delta < 0:
            db.execute("INSERT INTO refunds(policy_id,amount,reason,status,requested_by,created) VALUES(?,?,?,?,?,?)",
                       (pid, -delta, "Return premium from endorsement", "PENDING", ctx.uname, now_ts()))
        pol2 = get_policy(db, pid)
        _accrue_commission(ctx, pol2, delta)
    return {"premium_change": money(delta), "new_premium": money(new_term_premium), "invoice_no": inv_no}


@api("policies.cancel", "policy.cancel")
def policies_cancel(ctx, p):
    db = ctx.db
    pid = intval(p, "policy_id", "Policy")
    reason = oneof(req(p, "reason", "Reason"), ["INSURED_REQUEST", "NON_PAYMENT", "UNDERWRITING", "FRAUD", "SOLD_PROPERTY"], "Reason")
    with Tx(db):
        pol = get_policy(db, pid)
        check_transition(pol["status"], "CANCELLED")
        cdate = parse_date(p.get("cancel_date"), "Cancel date")
        if not (parse_date(pol["effective"]) <= cdate <= parse_date(pol["expiration"])):
            raise ApiError("VALIDATION", "Cancel date must fall within the policy term")
        term_days = (parse_date(pol["expiration"]) - parse_date(pol["effective"])).days
        used = (cdate - parse_date(pol["effective"])).days
        method = "FLAT" if cdate == parse_date(pol["effective"]) else ("SHORT_RATE" if reason == "INSURED_REQUEST" else "PRO_RATA")
        earned = round_c(Decimal(pol["premium"]) * Decimal(used) / Decimal(term_days))
        if method == "SHORT_RATE":
            earned = round_c(Decimal(earned) * Decimal("1.10"))
            earned = min(earned, pol["premium"])
        paid_row = one(db, "SELECT COALESCE(SUM(paid),0) AS paid FROM invoices WHERE policy_id=? AND status<>'VOID'", (pid,))
        paid = paid_row["paid"]
        open_inv = rows(db.execute("SELECT invoice_id FROM invoices WHERE policy_id=? AND status='OPEN'", (pid,)))
        owed = paid - earned
        db.execute("UPDATE policies SET cancel_date=?,cancel_reason=?,cancelled_ts=? WHERE policy_id=?",
                   (cdate.isoformat(), reason, now_ts(), pid))
        set_status(ctx, pol, "CANCELLED", "CANCEL", "%s on %s (%s), earned %s" % (reason, cdate, method, money(earned)), -(pol["premium"] - earned))
        for i in open_inv:
            inv = one(db, "SELECT paid FROM invoices WHERE invoice_id=?", (i["invoice_id"],))
            if inv["paid"] == 0:
                db.execute("UPDATE invoices SET status='VOID' WHERE invoice_id=?", (i["invoice_id"],))
        refund_id = None
        if owed > 0:
            cur = db.execute("INSERT INTO refunds(policy_id,amount,reason,status,requested_by,created) VALUES(?,?,?,?,?,?)",
                             (pid, owed, "Return premium on cancellation (%s)" % method, "PENDING", ctx.uname, now_ts()))
            refund_id = cur.lastrowid
    return {"status": "CANCELLED", "method": method, "earned": money(earned), "return_premium": money(max(owed, 0)),
            "balance_due": money(max(-owed, 0)), "refund_id": refund_id}


@api("policies.reinstate", "policy.reinstate")
def policies_reinstate(ctx, p):
    db = ctx.db
    pid = intval(p, "policy_id", "Policy")
    with Tx(db):
        pol = get_policy(db, pid)
        check_transition(pol["status"], "ACTIVE")
        if pol["cancel_reason"] == "FRAUD":
            raise ApiError("INVALID_STATE", "Policies cancelled for fraud cannot be reinstated", 409)
        days = (today() - parse_date(pol["cancel_date"])).days
        if days > cfg_int(db, "policy.reinstate_days"):
            raise ApiError("INVALID_STATE", "Reinstatement window of %s days has passed" % cfg(db, "policy.reinstate_days"), 409)
        if parse_date(pol["expiration"]) < today():
            raise ApiError("INVALID_STATE", "The policy term has already ended", 409)
        db.execute("UPDATE policies SET cancel_date=NULL,cancel_reason=NULL,cancelled_ts=NULL WHERE policy_id=?", (pid,))
        set_status(ctx, pol, "ACTIVE", "REINSTATE", "Reinstated after %d days" % days)
        db.execute("UPDATE refunds SET status='REJECTED', decided_by=?, decided=? WHERE policy_id=? AND status='PENDING' AND reason LIKE 'Return premium on cancellation%'",
                   (ctx.uname, now_ts(), pid))
    return {"status": "ACTIVE"}


def create_renewal(ctx, pol):
    """Create a renewal quote for pol.  Reused by the renewal batch job and the manual renewal screen."""
    db = ctx.db
    if one(db, "SELECT 1 AS x FROM policies WHERE renewal_of=?", (pol["policy_id"],)):
        raise ApiError("DUPLICATE", "A renewal already exists for " + pol["policy_no"], 409)
    prop = one(db, "SELECT * FROM properties WHERE property_id=?", (pol["property_id"],))
    eff = parse_date(pol["expiration"])
    term_days = (parse_date(pol["expiration"]) - parse_date(pol["effective"])).days
    months = 6 if term_days < 250 else 12
    dwell = int(pol["dwelling_limit"] * 1.03)
    lines, total, _ws = rate(db, prop, dwell, pol["contents_limit"], pol["liability_limit"], pol["deductible"])
    if months == 6:
        total = round_c(Decimal(total) / 2)
        for ln in lines:
            ln["premium"] = round_c(Decimal(ln["premium"]) / 2)
    reasons = referral_reasons(db, prop, dwell)
    no = next_number(db, "POL", "policies", "policy_no")
    cur = db.execute(
        "INSERT INTO policies(policy_no,customer_id,property_id,agent_id,status,effective,expiration,dwelling_limit,contents_limit,liability_limit,"
        "deductible,premium,fee,renewal_of,created,created_by) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (no, pol["customer_id"], pol["property_id"], pol["agent_id"], "REFERRED" if reasons else "QUOTE", eff.isoformat(),
         add_months(eff, months).isoformat(), dwell, pol["contents_limit"], pol["liability_limit"], pol["deductible"], total, pol["fee"],
         pol["policy_id"], now_ts(), ctx.uname))
    nid = cur.lastrowid
    for ln in lines:
        db.execute("INSERT INTO coverages(policy_id,code,label,cov_limit,premium) VALUES(?,?,?,?,?)",
                   (nid, ln["code"], ln["label"], ln["cov_limit"], ln["premium"]))
    history(ctx, nid, "RENEWAL_QUOTE", "Renewal of " + pol["policy_no"])
    if reasons:
        db.execute("INSERT INTO referrals(policy_id,reasons,status,created) VALUES(?,?,?,?)", (nid, "; ".join(reasons), "PENDING", now_ts()))
    history(ctx, pol["policy_id"], "RENEWAL_OFFERED", "Renewal quote " + no)
    audit(ctx, "RENEWAL_QUOTE", "policy", nid, "OK", "renewal of " + pol["policy_no"])
    return {"policy_id": nid, "policy_no": no, "premium": total, "referred": bool(reasons)}


@api("policies.renew", "policy.renew")
def policies_renew(ctx, p):
    db = ctx.db
    with Tx(db):
        pol = get_policy(db, intval(p, "policy_id", "Policy"))
        if pol["status"] != "ACTIVE":
            raise ApiError("INVALID_STATE", "Only active policies can be renewed", 409)
        r = create_renewal(ctx, pol)
    return {"policy_id": r["policy_id"], "policy_no": r["policy_no"], "premium": money(r["premium"]), "referred": r["referred"]}


# ---------------------------------------------------------------- underwriting


@api("uw.referrals", "uw.view")
def uw_referrals(ctx, p):
    status = opt(p, "status", default="PENDING")
    sql = ("SELECT r.referral_id,r.policy_id,po.policy_no,r.reasons,r.status,r.created,r.decided_by,r.note,po.dwelling_limit,po.premium,"
           "c.first_name||' '||c.last_name AS customer FROM referrals r JOIN policies po ON po.policy_id=r.policy_id "
           "JOIN customers c ON c.customer_id=po.customer_id WHERE r.status=? ORDER BY r.referral_id LIMIT ?")
    out = rows(ctx.db.execute(sql, (status, search_limit(ctx.db, p))))
    for r in out:
        r["premium"] = money(r["premium"])
    return out


@api("uw.decide", "uw.decide")
def uw_decide(ctx, p):
    db = ctx.db
    rid = intval(p, "referral_id", "Referral")
    decision = oneof(req(p, "decision", "Decision"), ["APPROVED", "DECLINED"], "Decision")
    note = req(p, "note", "Decision note", 500)
    with Tx(db):
        ref = one(db, "SELECT * FROM referrals WHERE referral_id=?", (rid,))
        if not ref:
            raise ApiError("NOT_FOUND", "Referral not found", 404)
        if ref["status"] != "PENDING":
            raise ApiError("INVALID_STATE", "Referral has already been decided", 409)
        pol = get_policy(db, ref["policy_id"])
        db.execute("UPDATE referrals SET status=?,decided_by=?,decided=?,note=? WHERE referral_id=?", (decision, ctx.uname, now_ts(), note, rid))
        if decision == "APPROVED":
            set_status(ctx, pol, "QUOTE", "UW_APPROVED", note)
        else:
            set_status(ctx, pol, "DECLINED", "UW_DECLINED", note)
        audit(ctx, "UW_DECISION", "referral", rid, decision, note)
    return {"decision": decision}


@api("uw.rates.list", "uw.view")
def uw_rates(ctx, p):
    db = ctx.db
    return {"base": rows(db.execute("SELECT construction,rate_per_1000 FROM rating_base ORDER BY construction")),
            "factors": rows(db.execute("SELECT factor_type,factor_key,factor FROM rating_factors ORDER BY factor_type,factor_key"))}


@api("uw.rates.save", "uw.rates")
def uw_rates_save(ctx, p):
    db = ctx.db
    kind = oneof(req(p, "kind", "Kind"), ["BASE", "FACTOR"], "Kind")
    try:
        val = float(req(p, "value", "Value"))
    except ValueError:
        raise ApiError("VALIDATION", "Value must be a number")
    if val <= 0 or val > 100:
        raise ApiError("VALIDATION", "Value must be greater than 0 and no more than 100")
    with Tx(db):
        if kind == "BASE":
            key = req(p, "key", "Construction")
            n = db.execute("UPDATE rating_base SET rate_per_1000=? WHERE construction=?", (val, key)).rowcount
        else:
            if val > 5:
                raise ApiError("VALIDATION", "A rating factor cannot exceed 5.0")
            t, key = req(p, "type", "Factor type"), req(p, "key", "Factor key")
            n = db.execute("UPDATE rating_factors SET factor=? WHERE factor_type=? AND factor_key=?", (val, t, key)).rowcount
        if not n:
            raise ApiError("NOT_FOUND", "Rate row not found", 404)
        audit(ctx, "RATE_CHANGE", "rating", "%s/%s" % (kind, key), "OK", "value=%s" % val)
    return {"saved": True}


@api("uw.moratoriums.list", "uw.view")
def uw_mor_list(ctx, p):
    return rows(ctx.db.execute("SELECT id,state,start_date,end_date,reason,active FROM moratoriums ORDER BY id DESC"))


@api("uw.moratoriums.save", "uw.moratorium")
def uw_mor_save(ctx, p):
    db = ctx.db
    state = req(p, "state", "State", 2).upper()
    if not STATE_RE.match(state):
        raise ApiError("VALIDATION", "State must be a two-letter code")
    s, e = parse_date(p.get("start_date"), "Start date"), parse_date(p.get("end_date"), "End date")
    if e < s:
        raise ApiError("VALIDATION", "End date must not be before the start date")
    reason = req(p, "reason", "Reason", 200)
    mid = intval(p, "id", required=False)
    active = 1 if p.get("active", True) in (True, 1, "1", "true", "on") else 0
    with Tx(db):
        if mid:
            db.execute("UPDATE moratoriums SET state=?,start_date=?,end_date=?,reason=?,active=? WHERE id=?", (state, s.isoformat(), e.isoformat(), reason, active, mid))
        else:
            mid = db.execute("INSERT INTO moratoriums(state,start_date,end_date,reason,active) VALUES(?,?,?,?,?)",
                             (state, s.isoformat(), e.isoformat(), reason, active)).lastrowid
        audit(ctx, "MORATORIUM", "moratorium", mid, "OK", "%s %s..%s" % (state, s, e))
    return {"id": mid}


@api("reins.treaties", "uw.view")
def reins_treaties(ctx, p):
    out = rows(ctx.db.execute(
        "SELECT t.treaty_id,t.name,t.reinsurer,t.cession_pct,t.min_tiv,t.active,COUNT(c.cession_id) AS policies,COALESCE(SUM(c.premium_ceded),0) AS ceded "
        "FROM treaties t LEFT JOIN cessions c ON c.treaty_id=t.treaty_id GROUP BY t.treaty_id ORDER BY t.name"))
    for r in out:
        r["ceded"] = money(r["ceded"])
    return out


@api("reins.cessions", "uw.view")
def reins_cessions(ctx, p):
    sql = ("SELECT c.cession_id,po.policy_no,t.name AS treaty,t.reinsurer,c.premium_ceded,c.created FROM cessions c "
           "JOIN policies po ON po.policy_id=c.policy_id JOIN treaties t ON t.treaty_id=c.treaty_id WHERE 1=1")
    args = []
    if opt(p, "treaty_id"):
        sql += " AND c.treaty_id=?"
        args.append(intval(p, "treaty_id"))
    sql += " ORDER BY c.cession_id DESC LIMIT ?"
    args.append(search_limit(ctx.db, p))
    out = rows(ctx.db.execute(sql, args))
    for r in out:
        r["premium_ceded"] = money(r["premium_ceded"])
    return out
