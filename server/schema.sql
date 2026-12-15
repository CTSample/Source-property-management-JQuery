-- Property Insurance Management - SQLite schema (synthetic, non-production). All money in integer cents.
PRAGMA foreign_keys=ON;

CREATE TABLE roles (
  role_code TEXT PRIMARY KEY,
  name TEXT NOT NULL
);
CREATE TABLE permissions (
  perm TEXT PRIMARY KEY,
  description TEXT NOT NULL
);
CREATE TABLE role_permissions (
  role_code TEXT NOT NULL REFERENCES roles(role_code),
  perm TEXT NOT NULL REFERENCES permissions(perm),
  PRIMARY KEY (role_code, perm)
);
CREATE TABLE users (
  user_id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE COLLATE NOCASE,
  full_name TEXT NOT NULL,
  email TEXT,
  role_code TEXT NOT NULL REFERENCES roles(role_code),
  salt TEXT NOT NULL,
  pw_hash TEXT NOT NULL,
  iterations INTEGER NOT NULL,
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  failed_count INTEGER NOT NULL DEFAULT 0,
  locked_until TEXT,
  must_change INTEGER NOT NULL DEFAULT 0,
  last_login TEXT,
  created TEXT NOT NULL
);
CREATE TABLE sessions (
  token TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(user_id),
  created TEXT NOT NULL,
  last_seen TEXT NOT NULL,
  ip TEXT
);
CREATE TABLE system_config (
  cfg_key TEXT PRIMARY KEY,
  cfg_value TEXT NOT NULL,
  description TEXT
);
CREATE TABLE lookups (
  category TEXT NOT NULL,
  code TEXT NOT NULL,
  label TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (category, code)
);

CREATE TABLE agents (
  agent_id INTEGER PRIMARY KEY AUTOINCREMENT,
  agent_code TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  agency TEXT,
  email TEXT,
  phone TEXT,
  commission_pct REAL NOT NULL CHECK (commission_pct >= 0 AND commission_pct <= 30),
  active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE customers (
  customer_id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_no TEXT NOT NULL UNIQUE,
  first_name TEXT NOT NULL,
  last_name TEXT NOT NULL,
  dob TEXT NOT NULL,
  email TEXT,
  phone TEXT,
  address TEXT NOT NULL,
  city TEXT NOT NULL,
  state TEXT NOT NULL CHECK (length(state)=2),
  zip TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','INACTIVE')),
  created TEXT NOT NULL
);
CREATE INDEX ix_customers_name ON customers(last_name, first_name);
CREATE INDEX ix_customers_email ON customers(email);
CREATE TABLE customer_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
  ts TEXT NOT NULL, username TEXT, action TEXT NOT NULL, detail TEXT
);
CREATE TABLE properties (
  property_id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
  address TEXT NOT NULL,
  city TEXT NOT NULL,
  state TEXT NOT NULL,
  zip TEXT NOT NULL,
  year_built INTEGER NOT NULL CHECK (year_built BETWEEN 1800 AND 2100),
  construction TEXT NOT NULL,
  roof_type TEXT NOT NULL,
  sq_ft INTEGER NOT NULL CHECK (sq_ft > 0),
  stories INTEGER NOT NULL DEFAULT 1,
  protection_class INTEGER NOT NULL CHECK (protection_class BETWEEN 1 AND 10),
  dwelling_value INTEGER NOT NULL CHECK (dwelling_value > 0),
  prior_claims INTEGER NOT NULL DEFAULT 0,
  has_alarm INTEGER NOT NULL DEFAULT 0,
  created TEXT NOT NULL,
  UNIQUE (customer_id, address, zip)
);

CREATE TABLE policies (
  policy_id INTEGER PRIMARY KEY AUTOINCREMENT,
  policy_no TEXT NOT NULL UNIQUE,
  customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
  property_id INTEGER NOT NULL REFERENCES properties(property_id),
  agent_id INTEGER REFERENCES agents(agent_id),
  status TEXT NOT NULL CHECK (status IN ('QUOTE','REFERRED','DECLINED','ACTIVE','CANCELLED','EXPIRED','NONRENEWED')),
  effective TEXT NOT NULL,
  expiration TEXT NOT NULL,
  dwelling_limit INTEGER NOT NULL CHECK (dwelling_limit > 0),
  contents_limit INTEGER NOT NULL DEFAULT 0 CHECK (contents_limit >= 0),
  liability_limit INTEGER NOT NULL,
  deductible INTEGER NOT NULL,
  premium INTEGER NOT NULL CHECK (premium >= 0),
  fee INTEGER NOT NULL DEFAULT 0,
  renewal_of INTEGER REFERENCES policies(policy_id),
  cancel_date TEXT, cancel_reason TEXT, cancelled_ts TEXT,
  bound_ts TEXT, created TEXT NOT NULL, created_by TEXT,
  CHECK (expiration > effective)
);
CREATE INDEX ix_policies_cust ON policies(customer_id);
CREATE INDEX ix_policies_status ON policies(status, expiration);
CREATE TABLE coverages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  policy_id INTEGER NOT NULL REFERENCES policies(policy_id),
  code TEXT NOT NULL, label TEXT NOT NULL,
  cov_limit INTEGER NOT NULL, premium INTEGER NOT NULL,
  UNIQUE (policy_id, code)
);
CREATE TABLE policy_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  policy_id INTEGER NOT NULL REFERENCES policies(policy_id),
  ts TEXT NOT NULL, username TEXT, action TEXT NOT NULL, detail TEXT,
  premium_delta INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE rating_base (
  construction TEXT PRIMARY KEY,
  rate_per_1000 REAL NOT NULL CHECK (rate_per_1000 > 0)
);
CREATE TABLE rating_factors (
  factor_type TEXT NOT NULL,
  factor_key TEXT NOT NULL,
  factor REAL NOT NULL CHECK (factor > 0),
  PRIMARY KEY (factor_type, factor_key)
);
CREATE TABLE moratoriums (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  state TEXT NOT NULL, start_date TEXT NOT NULL, end_date TEXT NOT NULL,
  reason TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1,
  CHECK (end_date >= start_date)
);
CREATE TABLE referrals (
  referral_id INTEGER PRIMARY KEY AUTOINCREMENT,
  policy_id INTEGER NOT NULL REFERENCES policies(policy_id),
  reasons TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('PENDING','APPROVED','DECLINED')),
  created TEXT NOT NULL, decided_by TEXT, decided TEXT, note TEXT
);
CREATE TABLE treaties (
  treaty_id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  reinsurer TEXT NOT NULL,
  cession_pct REAL NOT NULL CHECK (cession_pct > 0 AND cession_pct <= 100),
  min_tiv INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE cessions (
  cession_id INTEGER PRIMARY KEY AUTOINCREMENT,
  policy_id INTEGER NOT NULL REFERENCES policies(policy_id),
  treaty_id INTEGER NOT NULL REFERENCES treaties(treaty_id),
  premium_ceded INTEGER NOT NULL, created TEXT NOT NULL,
  UNIQUE (policy_id, treaty_id)
);

CREATE TABLE claims (
  claim_id INTEGER PRIMARY KEY AUTOINCREMENT,
  claim_no TEXT NOT NULL UNIQUE,
  policy_id INTEGER NOT NULL REFERENCES policies(policy_id),
  loss_date TEXT NOT NULL, reported TEXT NOT NULL,
  cause TEXT NOT NULL, description TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('OPEN','INVESTIGATING','APPROVED','DENIED','SETTLED','CLOSED','REOPENED')),
  adjuster_id INTEGER REFERENCES users(user_id),
  reserve INTEGER NOT NULL DEFAULT 0 CHECK (reserve >= 0),
  paid INTEGER NOT NULL DEFAULT 0 CHECK (paid >= 0),
  recovered INTEGER NOT NULL DEFAULT 0 CHECK (recovered >= 0),
  fraud_score INTEGER NOT NULL DEFAULT 0,
  siu INTEGER NOT NULL DEFAULT 0,
  fraud_note TEXT,
  closed_ts TEXT, created_by TEXT
);
CREATE INDEX ix_claims_policy ON claims(policy_id);
CREATE INDEX ix_claims_status ON claims(status);
CREATE TABLE claim_reserves (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  claim_id INTEGER NOT NULL REFERENCES claims(claim_id),
  ts TEXT NOT NULL, username TEXT, change INTEGER NOT NULL, new_total INTEGER NOT NULL, reason TEXT
);
CREATE TABLE claim_payments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  claim_id INTEGER NOT NULL REFERENCES claims(claim_id),
  ts TEXT NOT NULL, username TEXT, payee TEXT NOT NULL,
  pay_type TEXT NOT NULL CHECK (pay_type IN ('INDEMNITY','EXPENSE','ALE')),
  amount INTEGER NOT NULL CHECK (amount > 0), note TEXT
);
CREATE TABLE claim_activities (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  claim_id INTEGER NOT NULL REFERENCES claims(claim_id),
  ts TEXT NOT NULL, username TEXT, kind TEXT NOT NULL, note TEXT NOT NULL
);
CREATE TABLE subrogations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  claim_id INTEGER NOT NULL REFERENCES claims(claim_id),
  target TEXT NOT NULL, sought INTEGER NOT NULL CHECK (sought > 0),
  recovered INTEGER NOT NULL DEFAULT 0 CHECK (recovered >= 0),
  status TEXT NOT NULL CHECK (status IN ('OPEN','PARTIAL','RECOVERED','CLOSED')),
  created TEXT NOT NULL
);

CREATE TABLE invoices (
  invoice_id INTEGER PRIMARY KEY AUTOINCREMENT,
  invoice_no TEXT NOT NULL UNIQUE,
  policy_id INTEGER NOT NULL REFERENCES policies(policy_id),
  kind TEXT NOT NULL CHECK (kind IN ('PREMIUM','INSTALLMENT','LATE_FEE','ENDORSEMENT')),
  amount INTEGER NOT NULL CHECK (amount > 0),
  paid INTEGER NOT NULL DEFAULT 0 CHECK (paid >= 0),
  due_date TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('OPEN','PAID','VOID')),
  created TEXT NOT NULL,
  CHECK (paid <= amount)
);
CREATE INDEX ix_invoices_policy ON invoices(policy_id);
CREATE TABLE payments (
  payment_id INTEGER PRIMARY KEY AUTOINCREMENT,
  invoice_id INTEGER NOT NULL REFERENCES invoices(invoice_id),
  policy_id INTEGER NOT NULL REFERENCES policies(policy_id),
  ts TEXT NOT NULL, username TEXT,
  amount INTEGER NOT NULL CHECK (amount > 0),
  method TEXT NOT NULL CHECK (method IN ('CHECK','EFT','CARD','CASH')),
  reference TEXT
);
CREATE TABLE refunds (
  refund_id INTEGER PRIMARY KEY AUTOINCREMENT,
  policy_id INTEGER NOT NULL REFERENCES policies(policy_id),
  amount INTEGER NOT NULL CHECK (amount > 0),
  reason TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('PENDING','APPROVED','REJECTED','PAID')),
  requested_by TEXT, decided_by TEXT, created TEXT NOT NULL, decided TEXT
);
CREATE TABLE payment_plans (
  plan_id INTEGER PRIMARY KEY AUTOINCREMENT,
  policy_id INTEGER NOT NULL UNIQUE REFERENCES policies(policy_id),
  installments INTEGER NOT NULL CHECK (installments BETWEEN 2 AND 12),
  down_pct INTEGER NOT NULL CHECK (down_pct BETWEEN 10 AND 100),
  autopay INTEGER NOT NULL DEFAULT 0,
  created TEXT NOT NULL
);
CREATE TABLE commissions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  agent_id INTEGER NOT NULL REFERENCES agents(agent_id),
  policy_id INTEGER NOT NULL REFERENCES policies(policy_id),
  period TEXT NOT NULL, premium_base INTEGER NOT NULL, amount INTEGER NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('ACCRUED','PAID')),
  created TEXT NOT NULL,
  UNIQUE (agent_id, policy_id, period)
);

CREATE TABLE documents (
  doc_id INTEGER PRIMARY KEY AUTOINCREMENT,
  entity TEXT NOT NULL CHECK (entity IN ('CUSTOMER','POLICY','CLAIM')),
  entity_id INTEGER NOT NULL,
  title TEXT NOT NULL, filename TEXT NOT NULL, stored TEXT NOT NULL,
  size INTEGER NOT NULL, ts TEXT NOT NULL, username TEXT
);
CREATE TABLE templates (
  template_id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT NOT NULL UNIQUE, name TEXT NOT NULL, body TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE correspondence (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
  policy_id INTEGER, claim_id INTEGER,
  template_code TEXT, subject TEXT NOT NULL, body TEXT NOT NULL,
  ts TEXT NOT NULL, username TEXT
);
CREATE TABLE tasks (
  task_id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL CHECK (kind IN ('TASK','DIARY')),
  title TEXT NOT NULL, notes TEXT,
  assigned_to INTEGER REFERENCES users(user_id),
  due_date TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('OPEN','DONE','CANCELLED')),
  entity TEXT, entity_id INTEGER,
  created TEXT NOT NULL, created_by TEXT, completed TEXT
);
CREATE INDEX ix_tasks_assignee ON tasks(assigned_to, status);
CREATE TABLE notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER REFERENCES users(user_id),
  ts TEXT NOT NULL, subject TEXT NOT NULL, body TEXT, read INTEGER NOT NULL DEFAULT 0,
  entity TEXT, entity_id INTEGER
);

CREATE TABLE audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL, user_id INTEGER, username TEXT,
  action TEXT NOT NULL, entity TEXT, entity_id TEXT,
  outcome TEXT NOT NULL, detail TEXT, correlation TEXT
);
CREATE INDEX ix_audit_ts ON audit_log(ts);
CREATE INDEX ix_audit_entity ON audit_log(entity, entity_id);
CREATE TABLE error_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL, source TEXT, message TEXT, correlation TEXT, user_name TEXT
);
CREATE TABLE job_runs (
  run_id INTEGER PRIMARY KEY AUTOINCREMENT,
  job TEXT NOT NULL, started TEXT NOT NULL, finished TEXT,
  status TEXT NOT NULL CHECK (status IN ('RUNNING','OK','FAILED')),
  affected INTEGER NOT NULL DEFAULT 0, message TEXT, run_date TEXT
);
CREATE INDEX ix_jobruns_job ON job_runs(job, started);
