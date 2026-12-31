# -*- coding: utf-8 -*-
"""数据库连接、建表与初始化演示数据。

金额一律以“分”为单位的整数存储（amount_fen），杜绝浮点误差。
"""
import os
import sys
import sqlite3
import hashlib
import secrets
import datetime

APP_DIR = os.path.dirname(os.path.abspath(__file__))
_env_data = os.environ.get('BPSP_DATA_DIR')
if _env_data:
    ROOT = os.path.dirname(APP_DIR)
    DATA_DIR = os.path.abspath(_env_data)
    os.makedirs(DATA_DIR, exist_ok=True)
elif getattr(sys, 'frozen', False):
    # 便携版：默认数据存放在 EXE 同级 data 目录，整个文件夹可整体拷贝
    BASE = os.path.dirname(os.path.abspath(sys.executable))
    ROOT = BASE
    try:
        os.makedirs(os.path.join(BASE, 'data'), exist_ok=True)
        probe = os.path.join(BASE, 'data', '.write_test')
        with open(probe, 'w') as f:
            f.write('ok')
        os.remove(probe)
        DATA_DIR = os.path.join(BASE, 'data')
    except Exception:
        DATA_DIR = os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), 'BPSP便携版', 'data')
        os.makedirs(DATA_DIR, exist_ok=True)
else:
    ROOT = os.path.dirname(APP_DIR)
    DATA_DIR = os.path.join(ROOT, 'data')
DB_PATH = os.path.join(DATA_DIR, 'bpsp.db')

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

-- 组织
CREATE TABLE IF NOT EXISTS institutions (
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  type TEXT NOT NULL,              -- 总行/分行/支行
  parent_id INTEGER,
  region TEXT,
  status TEXT NOT NULL DEFAULT 'OPEN',
  manager TEXT,
  created_at TEXT NOT NULL
);

-- 用户与角色
CREATE TABLE IF NOT EXISTS roles (
  code TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  scope TEXT NOT NULL,             -- STUDENT/TEACHER/ADMIN
  permissions TEXT NOT NULL        -- 逗号分隔权限码
);

CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  salt TEXT NOT NULL,
  real_name TEXT NOT NULL,
  role TEXT NOT NULL,
  teller_no TEXT,
  branch_id INTEGER,
  status TEXT NOT NULL DEFAULT 'ENABLED',
  must_change_pw INTEGER NOT NULL DEFAULT 1,
  failed_count INTEGER NOT NULL DEFAULT 0,
  locked_until TEXT,
  created_at TEXT NOT NULL
);

-- 客户
CREATE TABLE IF NOT EXISTS customers (
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  type TEXT NOT NULL,              -- PERSONAL/ENTERPRISE
  name TEXT NOT NULL,
  cert_type TEXT,
  cert_no TEXT,
  birth_date TEXT,
  phone TEXT,
  address TEXT,
  occupation TEXT,
  level TEXT,
  risk_level TEXT,
  status TEXT NOT NULL DEFAULT 'NORMAL',
  legal_person TEXT,
  reg_capital_fen INTEGER,
  industry TEXT,
  reg_address TEXT,
  contact TEXT,
  created_by INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS customer_status_log (
  id INTEGER PRIMARY KEY,
  customer_id INTEGER NOT NULL,
  old_status TEXT,
  new_status TEXT,
  reason TEXT,
  operator_id INTEGER,
  created_at TEXT NOT NULL
);

-- 账户
CREATE TABLE IF NOT EXISTS accounts (
  id INTEGER PRIMARY KEY,
  account_no TEXT UNIQUE NOT NULL,
  customer_id INTEGER NOT NULL,
  branch_id INTEGER NOT NULL,
  type TEXT NOT NULL,              -- DEMAND_TIME/FIXED_TIME/...
  category TEXT NOT NULL,          -- PERSONAL/CORPORATE
  currency TEXT NOT NULL DEFAULT 'CNY',
  balance_fen INTEGER NOT NULL DEFAULT 0,
  frozen_fen INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'NORMAL',
  interest_rate REAL NOT NULL DEFAULT 0,
  term_months INTEGER,
  open_date TEXT,
  due_date TEXT,
  opened_by INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS account_status_log (
  id INTEGER PRIMARY KEY,
  account_id INTEGER NOT NULL,
  old_status TEXT,
  new_status TEXT,
  reason TEXT,
  operator_id INTEGER,
  created_at TEXT NOT NULL
);

-- 银行卡
CREATE TABLE IF NOT EXISTS bank_cards (
  id INTEGER PRIMARY KEY,
  card_no TEXT UNIQUE NOT NULL,
  account_id INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'NORMAL',   -- NORMAL/LOST/FROZEN/CANCELLED
  pwd_hash TEXT NOT NULL,
  fail_count INTEGER NOT NULL DEFAULT 0,
  daily_limit_fen INTEGER NOT NULL DEFAULT 2000000,
  created_at TEXT NOT NULL
);

-- 交易
CREATE TABLE IF NOT EXISTS transactions (
  id INTEGER PRIMARY KEY,
  txn_no TEXT UNIQUE NOT NULL,
  type TEXT NOT NULL,             -- DEPOSIT/WITHDRAW/TRANSFER/TRANSFER_IN/FEE/LOAN_DISBURSE...
  status TEXT NOT NULL,           -- SUBMITTED/POSTED/REVERSED/FAILED
  branch_id INTEGER NOT NULL,
  teller_id INTEGER NOT NULL,
  customer_id INTEGER,
  account_id INTEGER,
  counter_account_id INTEGER,
  amount_fen INTEGER NOT NULL,
  fee_fen INTEGER NOT NULL DEFAULT 0,
  currency TEXT NOT NULL DEFAULT 'CNY',
  memo TEXT,
  idem_key TEXT UNIQUE,
  business_date TEXT NOT NULL,
  channel TEXT NOT NULL DEFAULT 'COUNTER',   -- COUNTER 柜面 / ONLINE 网银 / MOBILE 手机银行
  supervisor_id INTEGER,
  related_txn_id INTEGER,
  created_at TEXT NOT NULL,
  posted_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_txn_acc ON transactions(account_id);
CREATE INDEX IF NOT EXISTS idx_txn_date ON transactions(business_date);

-- 现金箱
CREATE TABLE IF NOT EXISTS cashboxes (
  id INTEGER PRIMARY KEY,
  teller_id INTEGER NOT NULL,
  branch_id INTEGER NOT NULL,
  business_date TEXT NOT NULL,
  balance_fen INTEGER NOT NULL DEFAULT 0,
  limit_fen INTEGER NOT NULL DEFAULT 50000000,
  status TEXT NOT NULL DEFAULT 'OPEN',   -- OPEN/CLOSED
  created_at TEXT NOT NULL,
  UNIQUE(teller_id, business_date)
);

CREATE TABLE IF NOT EXISTS cashbox_movements (
  id INTEGER PRIMARY KEY,
  cashbox_id INTEGER NOT NULL,
  txn_id INTEGER,
  direction TEXT NOT NULL,          -- IN/OUT
  amount_fen INTEGER NOT NULL,
  balance_after_fen INTEGER NOT NULL,
  reason TEXT,
  operator_id INTEGER,
  created_at TEXT NOT NULL
);

-- 凭证
CREATE TABLE IF NOT EXISTS voucher_types (
  code TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  prefix TEXT NOT NULL,
  price_fen INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS vouchers (
  id INTEGER PRIMARY KEY,
  voucher_no TEXT UNIQUE NOT NULL,
  type_code TEXT NOT NULL,
  status TEXT NOT NULL,           -- STOCK/ISSUED/USED/VOID/LOST/NOTIFIED/CANCELLED
  branch_id INTEGER NOT NULL,
  holder_id INTEGER,
  used_by INTEGER,
  txn_id INTEGER,
  batch_no TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_voucher_status ON vouchers(status, type_code);

-- 会计
CREATE TABLE IF NOT EXISTS accounting_subjects (
  code TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  category TEXT NOT NULL,          -- ASSET/LIABILITY/EQUITY/INCOME/EXPENSE/OFF_BALANCE
  direction TEXT NOT NULL,         -- DEBIT/CREDIT
  parent_code TEXT,
  is_leaf INTEGER NOT NULL DEFAULT 1,
  enabled INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS journal_entries (
  id INTEGER PRIMARY KEY,
  voucher_no TEXT UNIQUE NOT NULL,
  txn_id INTEGER,
  business_date TEXT NOT NULL,
  summary TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'POSTED',  -- DRAFT/POSTED/REVERSED
  amount_fen INTEGER NOT NULL,
  created_by INTEGER,
  posted_at TEXT,
  reversed_by_entry_id INTEGER
);

CREATE TABLE IF NOT EXISTS journal_lines (
  id INTEGER PRIMARY KEY,
  entry_id INTEGER NOT NULL,
  subject_code TEXT NOT NULL,
  direction TEXT NOT NULL,          -- DEBIT/CREDIT
  amount_fen INTEGER NOT NULL,
  summary TEXT
);

CREATE INDEX IF NOT EXISTS idx_line_entry ON journal_lines(entry_id);
CREATE INDEX IF NOT EXISTS idx_line_subject ON journal_lines(subject_code);

-- 业务日
CREATE TABLE IF NOT EXISTS business_days (
  id INTEGER PRIMARY KEY,
  branch_id INTEGER NOT NULL,
  business_date TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'CLOSED',   -- CLOSED/OPEN/CLOSED_DAYEND
  opened_by INTEGER,
  opened_at TEXT,
  closed_at TEXT,
  UNIQUE(branch_id, business_date)
);

-- 参数
CREATE TABLE IF NOT EXISTS params (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  description TEXT,
  version INTEGER NOT NULL DEFAULT 1,
  effective_date TEXT,
  updated_by INTEGER,
  updated_at TEXT
);

-- 审计
CREATE TABLE IF NOT EXISTS audit_logs (
  id INTEGER PRIMARY KEY,
  user_id INTEGER,
  username TEXT,
  role TEXT,
  branch_id INTEGER,
  action TEXT NOT NULL,
  target TEXT,
  detail TEXT,
  ip TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_user ON audit_logs(user_id, created_at);

CREATE TABLE IF NOT EXISTS operation_logs (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL,
  action TEXT NOT NULL,          -- 业务动作码，用于评分
  target_type TEXT,
  target_id INTEGER,
  result TEXT,                   -- OK/DENIED/ERROR
  detail TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_op_user ON operation_logs(user_id, created_at);

-- 教学
CREATE TABLE IF NOT EXISTS courses (
  id INTEGER PRIMARY KEY, code TEXT UNIQUE, name TEXT, description TEXT
);

CREATE TABLE IF NOT EXISTS classes (
  id INTEGER PRIMARY KEY, code TEXT UNIQUE, name TEXT, course_id INTEGER,
  teacher_id INTEGER, term TEXT, created_at TEXT
);

-- v1.4 期初余额 / 报表快照 / 风险预警 / 教学环境
CREATE TABLE IF NOT EXISTS opening_balances (
  id INTEGER PRIMARY KEY,
  subject_code TEXT UNIQUE NOT NULL,
  amount_fen INTEGER NOT NULL DEFAULT 0,
  updated_by INTEGER,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS report_snapshots (
  id INTEGER PRIMARY KEY,
  snap_no TEXT UNIQUE NOT NULL,
  kind TEXT NOT NULL,
  label TEXT,
  period_from TEXT,
  period_to TEXT,
  payload TEXT,
  created_by INTEGER,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS risk_rules (
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  rule_type TEXT NOT NULL,
  threshold_fen INTEGER NOT NULL DEFAULT 0,
  window_hours INTEGER NOT NULL DEFAULT 0,
  subject_scope TEXT DEFAULT 'CASH',
  enabled INTEGER NOT NULL DEFAULT 1,
  note TEXT,
  level TEXT DEFAULT 'MIDDLE'
);
CREATE TABLE IF NOT EXISTS risk_alerts (
  id INTEGER PRIMARY KEY,
  alert_no TEXT UNIQUE NOT NULL,
  rule_code TEXT NOT NULL,
  rule_name TEXT,
  level TEXT NOT NULL DEFAULT 'MIDDLE',
  customer_id INTEGER,
  account_id INTEGER,
  txn_id INTEGER,
  amount_fen INTEGER NOT NULL DEFAULT 0,
  detail TEXT,
  status TEXT NOT NULL DEFAULT 'NEW',
  handler_id INTEGER,
  handle_note TEXT,
  handled_at TEXT,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS tenants (
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  db_path TEXT NOT NULL,
  class_code TEXT,
  status TEXT NOT NULL DEFAULT 'ENABLED',
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS enrollments (
  id INTEGER PRIMARY KEY, class_id INTEGER, student_id INTEGER,
  UNIQUE(class_id, student_id)
);

CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  course TEXT,
  role TEXT,
  objective TEXT,
  steps TEXT NOT NULL,             -- JSON: [{code,title,weight}]
  total_points REAL NOT NULL DEFAULT 100,
  deadline TEXT,
  allow_retry INTEGER NOT NULL DEFAULT 1,
  published INTEGER NOT NULL DEFAULT 1,
  created_by INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS task_assignments (
  id INTEGER PRIMARY KEY,
  task_id INTEGER NOT NULL,
  student_id INTEGER NOT NULL,
  class_id INTEGER,
  status TEXT NOT NULL DEFAULT 'PENDING',   -- PENDING/IN_PROGRESS/SUBMITTED/SCORED
  score REAL,
  auto_score REAL,
  manual_adjust REAL NOT NULL DEFAULT 0,
  started_at TEXT,
  finished_at TEXT,
  teacher_comment TEXT,
  UNIQUE(task_id, student_id)
);

CREATE TABLE IF NOT EXISTS task_step_logs (
  id INTEGER PRIMARY KEY,
  assignment_id INTEGER NOT NULL,
  step_code TEXT NOT NULL,
  ok INTEGER NOT NULL,
  detail TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS score_details (
  id INTEGER PRIMARY KEY,
  assignment_id INTEGER NOT NULL,
  dimension TEXT NOT NULL,
  weight REAL NOT NULL,
  points REAL NOT NULL,
  note TEXT
);

-- 上市银行
CREATE TABLE IF NOT EXISTS listed_banks (
  code TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  category TEXT,
  province TEXT,
  city TEXT,
  company_attr TEXT,
  list_date TEXT,
  exchange TEXT,
  board TEXT
);

CREATE TABLE IF NOT EXISTS metric_definitions (
  code TEXT PRIMARY KEY,
  cn_name TEXT NOT NULL,
  en_name TEXT,
  category TEXT,
  unit TEXT,
  data_type TEXT,
  formula TEXT,
  direction TEXT,           -- POSITIVE/NEGATIVE/NEUTRAL
  source_column TEXT,
  scale TEXT,               -- 系数：原值 * scale = 标准值
  note TEXT,
  missing_rule TEXT
);

CREATE TABLE IF NOT EXISTS bank_yearly_metrics (
  id INTEGER PRIMARY KEY,
  bank_code TEXT NOT NULL,
  year INTEGER NOT NULL,
  metric_code TEXT NOT NULL,
  value REAL,               -- NULL 表示缺失，绝不写 0
  version TEXT NOT NULL,           -- 最近一次写入的数据版本
  UNIQUE(bank_code, year, metric_code)
);
CREATE INDEX IF NOT EXISTS idx_bym ON bank_yearly_metrics(metric_code, year);

CREATE TABLE IF NOT EXISTS data_import_batches (
  id INTEGER PRIMARY KEY,
  file_name TEXT, file_hash TEXT, sheet TEXT, rows_total INTEGER, rows_ok INTEGER,
  rows_rejected INTEGER, missing_cells INTEGER, version TEXT,
  imported_by INTEGER, imported_at TEXT, report TEXT
);

-- ============================ v1.1 贷款业务（参考 Apache Fineract 贷款模块） ===
CREATE TABLE IF NOT EXISTS loan_products (
  code TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  category TEXT NOT NULL,           -- PERSONAL/CORPORATE
  rate REAL NOT NULL,               -- 年利率
  term_months INTEGER NOT NULL,
  method TEXT NOT NULL,             -- EQUAL_PAYMENT 等额本息 / EQUAL_PRINCIPAL 等额本金 / INTEREST_ONLY 按月付息到期还本
  penalty_rate REAL NOT NULL DEFAULT 0.0005,  -- 日罚息率
  min_amount_fen INTEGER NOT NULL DEFAULT 100000,
  max_amount_fen INTEGER NOT NULL DEFAULT 100000000,
  enabled INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS loans (
  id INTEGER PRIMARY KEY,
  loan_no TEXT UNIQUE NOT NULL,
  customer_id INTEGER NOT NULL,
  account_id INTEGER NOT NULL,      -- 放款入账 / 还款扣款账户
  product_code TEXT NOT NULL,
  principal_fen INTEGER NOT NULL,
  balance_fen INTEGER NOT NULL,     -- 剩余本金
  rate REAL NOT NULL,
  term_months INTEGER NOT NULL,
  method TEXT NOT NULL,
  status TEXT NOT NULL,             -- APPLIED/APPROVED/ACTIVE/OVERDUE/SETTLED/REJECTED
  branch_id INTEGER NOT NULL,
  officer_id INTEGER,
  approver_id INTEGER,
  purpose TEXT,
  start_date TEXT,                  -- 放款日
  maturity_date TEXT,
  next_due_date TEXT,
  paid_principal_fen INTEGER NOT NULL DEFAULT 0,
  paid_interest_fen INTEGER NOT NULL DEFAULT 0,
  penalty_fen INTEGER NOT NULL DEFAULT 0,
  overdue_days INTEGER NOT NULL DEFAULT 0,
  classification TEXT NOT NULL DEFAULT 'NORMAL',   -- NORMAL/SPECIAL/SUBSTANDARD/DOUBTFUL/LOSS
  provision_fen INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_loans_status ON loans(status, branch_id);

CREATE TABLE IF NOT EXISTS loan_schedules (
  id INTEGER PRIMARY KEY,
  loan_id INTEGER NOT NULL,
  period INTEGER NOT NULL,
  due_date TEXT NOT NULL,
  principal_fen INTEGER NOT NULL,
  interest_fen INTEGER NOT NULL,
  paid_fen INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'UNPAID',   -- UNPAID/PARTIAL/PAID/OVERDUE
  UNIQUE(loan_id, period)
);

CREATE TABLE IF NOT EXISTS loan_repayments (
  id INTEGER PRIMARY KEY,
  loan_id INTEGER NOT NULL,
  txn_id INTEGER,
  period INTEGER,
  principal_fen INTEGER NOT NULL,
  interest_fen INTEGER NOT NULL,
  penalty_fen INTEGER NOT NULL DEFAULT 0,
  total_fen INTEGER NOT NULL,
  paid_at TEXT NOT NULL,
  operator_id INTEGER
);

-- ============================ v1.1 存款结息（参考 Fineract Savings 利息过账） ===
CREATE TABLE IF NOT EXISTS interest_accruals (
  id INTEGER PRIMARY KEY,
  business_date TEXT NOT NULL,
  account_id INTEGER NOT NULL,
  amount_fen INTEGER NOT NULL,
  rate REAL NOT NULL,
  days INTEGER NOT NULL,
  kind TEXT NOT NULL,               -- DEMAND 活期结息 / FIXED 定期到期结息
  txn_id INTEGER,
  created_at TEXT NOT NULL
);

-- ============================ v1.1 反洗钱（大额/可疑交易） ===
CREATE TABLE IF NOT EXISTS aml_reports (
  id INTEGER PRIMARY KEY,
  report_no TEXT UNIQUE NOT NULL,
  txn_id INTEGER,
  kind TEXT NOT NULL,               -- LARGE 大额 / SUSPICIOUS 可疑
  customer_id INTEGER,
  account_id INTEGER,
  amount_fen INTEGER NOT NULL,
  reason TEXT,
  status TEXT NOT NULL DEFAULT 'REPORTED',   -- REPORTED/REVIEWED/ESCALATED
  created_by INTEGER,
  created_at TEXT NOT NULL
);

-- ============================ v1.1 对账中心 ===
CREATE TABLE IF NOT EXISTS recon_results (
  id INTEGER PRIMARY KEY,
  business_date TEXT NOT NULL,
  branch_id INTEGER NOT NULL,
  kind TEXT NOT NULL,               -- CASH 现金箱对账 / DEPOSIT 存款总分核对
  book_fen INTEGER NOT NULL,
  actual_fen INTEGER NOT NULL,
  diff_fen INTEGER NOT NULL,
  status TEXT NOT NULL,             -- MATCHED/DIFF
  detail TEXT,
  created_at TEXT NOT NULL
);

-- ============================ v1.2 票据业务（银行承兑汇票，表外业务） ===
CREATE TABLE IF NOT EXISTS bills (
  id INTEGER PRIMARY KEY,
  bill_no TEXT UNIQUE NOT NULL,
  kind TEXT NOT NULL DEFAULT 'ACCEPTANCE',   -- ACCEPTANCE 银行承兑汇票
  drawer_customer_id INTEGER NOT NULL,
  drawer_account_id INTEGER NOT NULL,
  payee_name TEXT NOT NULL,
  payee_account_no TEXT,
  amount_fen INTEGER NOT NULL,
  margin_fen INTEGER NOT NULL DEFAULT 0,
  fee_fen INTEGER NOT NULL DEFAULT 0,
  issue_date TEXT NOT NULL,
  due_date TEXT NOT NULL,
  status TEXT NOT NULL,             -- ISSUED 已申请/ACCEPTED 已承兑/DISCOUNTED 已贴现/PAID 已付款/REJECTED 已拒付
  branch_id INTEGER NOT NULL,
  operator_id INTEGER,
  approver_id INTEGER,
  discount_customer_id INTEGER,
  discount_interest_fen INTEGER NOT NULL DEFAULT 0,
  discounted_at TEXT,
  paid_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_bills_status ON bills(status, branch_id);

CREATE TABLE IF NOT EXISTS bill_events (
  id INTEGER PRIMARY KEY,
  bill_id INTEGER NOT NULL,
  action TEXT NOT NULL,             -- ISSUE/ACCEPT/DISCOUNT/PAY/REJECT
  amount_fen INTEGER NOT NULL DEFAULT 0,
  detail TEXT,
  operator_id INTEGER,
  created_at TEXT NOT NULL
);

-- ============================ v1.2 贷记卡（信用卡） ===
CREATE TABLE IF NOT EXISTS credit_cards (
  id INTEGER PRIMARY KEY,
  card_no TEXT UNIQUE NOT NULL,
  customer_id INTEGER NOT NULL,
  linked_account_id INTEGER,
  limit_fen INTEGER NOT NULL,
  used_fen INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL,             -- APPLIED/ACTIVE/FROZEN/CANCELLED/REJECTED
  bill_day INTEGER NOT NULL DEFAULT 5,
  due_day INTEGER NOT NULL DEFAULT 25,
  approver_id INTEGER,
  created_at TEXT NOT NULL,
  activated_at TEXT
);

CREATE TABLE IF NOT EXISTS credit_card_txns (
  id INTEGER PRIMARY KEY,
  card_id INTEGER NOT NULL,
  type TEXT NOT NULL,               -- CONSUME 消费/REPAY 还款/FEE 费用/CASH 取现
  amount_fen INTEGER NOT NULL,
  interest_fen INTEGER NOT NULL DEFAULT 0,
  merchant_account_id INTEGER,
  txn_id INTEGER,
  operator_id INTEGER,
  created_at TEXT NOT NULL
);

-- ============================ v1.2 代理业务（代发工资/代扣） ===
CREATE TABLE IF NOT EXISTS agent_batches (
  id INTEGER PRIMARY KEY,
  batch_no TEXT UNIQUE NOT NULL,
  kind TEXT NOT NULL,               -- PAYROLL 代发工资 / UTILITY 代收代扣
  corp_account_id INTEGER NOT NULL,
  total_fen INTEGER NOT NULL,
  count INTEGER NOT NULL,
  fee_fen INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL,             -- POSTED
  operator_id INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_items (
  id INTEGER PRIMARY KEY,
  batch_id INTEGER NOT NULL,
  account_id INTEGER,
  account_no TEXT NOT NULL,
  amount_fen INTEGER NOT NULL,
  status TEXT NOT NULL,             -- OK/FAIL
  note TEXT,
  txn_id INTEGER
);

-- ============================ v1.2 现金尾箱交接 ===
CREATE TABLE IF NOT EXISTS cash_handovers (
  id INTEGER PRIMARY KEY,
  business_date TEXT NOT NULL,
  branch_id INTEGER NOT NULL,
  from_teller_id INTEGER NOT NULL,
  to_teller_id INTEGER NOT NULL,
  amount_fen INTEGER NOT NULL,
  status TEXT NOT NULL,             -- PENDING/CONFIRMED/REJECTED
  reason TEXT,
  created_at TEXT NOT NULL,
  confirmed_at TEXT
);

-- ============================ v1.2 大额业务授权 ===
CREATE TABLE IF NOT EXISTS authorizations (
  id INTEGER PRIMARY KEY,
  biz_type TEXT NOT NULL,           -- DEPOSIT/WITHDRAW/TRANSFER/BILL
  ref_no TEXT,
  amount_fen INTEGER NOT NULL,
  teller_id INTEGER NOT NULL,
  supervisor_id INTEGER NOT NULL,
  supervisor_name TEXT,
  created_at TEXT NOT NULL
);

-- ============================ v1.2 客户 KYC 复核 ===
CREATE TABLE IF NOT EXISTS kyc_reviews (
  id INTEGER PRIMARY KEY,
  customer_id INTEGER NOT NULL,
  old_level TEXT,
  new_level TEXT,
  conclusion TEXT,
  reviewer_id INTEGER,
  next_review_date TEXT,
  created_at TEXT NOT NULL
);

-- ============================ v1.2 教学设置（实训/测评模式） ===
CREATE TABLE IF NOT EXISTS teaching_settings (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  mode TEXT NOT NULL DEFAULT 'PRACTICE',   -- PRACTICE 实训模式 / TEST 测评模式
  note TEXT,
  updated_by INTEGER,
  updated_at TEXT
);

-- 支付结算（v1.3）
CREATE TABLE IF NOT EXISTS settlements (
  id INTEGER PRIMARY KEY,
  settle_no TEXT UNIQUE NOT NULL,
  kind TEXT NOT NULL,              -- CHEQUE_CASH/CHEQUE_TRANS/BANK_DRAFT/PROMISSORY/REMITTANCE/ENTRUST
  direction TEXT NOT NULL DEFAULT 'OUT',  -- OUT 本行开出 / IN 本行受理
  drawer_account_id INTEGER,
  drawer_name TEXT,
  payee_name TEXT,
  payee_account_id INTEGER,
  payee_bank TEXT,
  amount_fen INTEGER NOT NULL,
  fee_fen INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'ISSUED',  -- ISSUED/PRESENTED/CLEARED/RETURNED/VOID
  issue_date TEXT NOT NULL,
  due_date TEXT,
  remark TEXT,
  operator_id INTEGER,
  branch_id INTEGER,
  txn_id INTEGER,
  created_at TEXT NOT NULL,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS clearing_batches (
  id INTEGER PRIMARY KEY,
  batch_no TEXT UNIQUE NOT NULL,
  business_date TEXT NOT NULL,
  branch_id INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'OPEN',   -- OPEN/CLEARED
  present_debit_fen INTEGER NOT NULL DEFAULT 0,
  present_credit_fen INTEGER NOT NULL DEFAULT 0,
  inward_debit_fen INTEGER NOT NULL DEFAULT 0,
  inward_credit_fen INTEGER NOT NULL DEFAULT 0,
  net_fen INTEGER NOT NULL DEFAULT 0,    -- 正数=应收（净借记），负数=应付
  created_by INTEGER,
  created_at TEXT NOT NULL,
  cleared_at TEXT
);

CREATE TABLE IF NOT EXISTS clearing_items (
  id INTEGER PRIMARY KEY,
  batch_id INTEGER NOT NULL,
  direction TEXT NOT NULL,          -- PRESENT 提出 / INWARD 提入
  side TEXT NOT NULL,               -- DEBIT 借方 / CREDIT 贷方
  settle_id INTEGER,
  amount_fen INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'PENDING',  -- PENDING/ACCEPTED/RETURNED
  reason TEXT,
  created_at TEXT NOT NULL
);

-- 单位定期存款 / 大额存单（v1.3）
CREATE TABLE IF NOT EXISTS term_deposits (
  id INTEGER PRIMARY KEY,
  cert_no TEXT UNIQUE NOT NULL,
  account_id INTEGER NOT NULL,
  customer_id INTEGER NOT NULL,
  product TEXT NOT NULL DEFAULT 'CORP_TERM',  -- CORP_TERM 单位定期 / CD 大额存单
  principal_fen INTEGER NOT NULL,
  rate REAL NOT NULL,
  term_months INTEGER NOT NULL,
  start_date TEXT NOT NULL,
  due_date TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'ACTIVE',   -- ACTIVE/PARTIAL/CLOSED
  withdrawn_fen INTEGER NOT NULL DEFAULT 0,
  interest_fen INTEGER NOT NULL DEFAULT 0,
  created_by INTEGER,
  created_at TEXT NOT NULL,
  closed_at TEXT
);

-- 代理收付（v1.3）
CREATE TABLE IF NOT EXISTS debit_agreements (
  id INTEGER PRIMARY KEY,
  agreement_no TEXT UNIQUE NOT NULL,
  customer_id INTEGER NOT NULL,
  account_id INTEGER NOT NULL,
  payee_name TEXT NOT NULL,
  biz_type TEXT NOT NULL,          -- WATER/ELEC/TEL/TUITION/OTHER
  amount_fen INTEGER NOT NULL,
  cycle TEXT NOT NULL DEFAULT 'MONTHLY',
  status TEXT NOT NULL DEFAULT 'ACTIVE',  -- ACTIVE/CANCELLED
  created_by INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS debit_batches (
  id INTEGER PRIMARY KEY,
  batch_no TEXT UNIQUE NOT NULL,
  business_date TEXT NOT NULL,
  biz_type TEXT NOT NULL,
  count INTEGER NOT NULL DEFAULT 0,
  ok_count INTEGER NOT NULL DEFAULT 0,
  total_fen INTEGER NOT NULL DEFAULT 0,
  fee_fen INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'DONE',
  created_by INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS debit_items (
  id INTEGER PRIMARY KEY,
  batch_id INTEGER NOT NULL,
  agreement_id INTEGER,
  account_id INTEGER NOT NULL,
  amount_fen INTEGER NOT NULL,
  status TEXT NOT NULL,             -- OK/FAIL
  reason TEXT,
  created_at TEXT NOT NULL
);

-- 考勤（v1.3）
CREATE TABLE IF NOT EXISTS attendance (
  id INTEGER PRIMARY KEY,
  class_id INTEGER NOT NULL,
  student_id INTEGER NOT NULL,
  attend_date TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'PRESENT',  -- PRESENT/LATE/ABSENT/LEAVE
  note TEXT,
  recorded_by INTEGER,
  created_at TEXT NOT NULL,
  UNIQUE(class_id, student_id, attend_date)
);

-- 题库与在线测验（v1.3）
CREATE TABLE IF NOT EXISTS questions (
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  type TEXT NOT NULL,               -- SINGLE/MULTI/JUDGE
  stem TEXT NOT NULL,
  options TEXT,                     -- JSON 数组
  answer TEXT NOT NULL,             -- SINGLE:A / MULTI:AB / JUDGE:T|F / 主观题为参考答案
  score REAL NOT NULL DEFAULT 5,
  tags TEXT,
  difficulty TEXT NOT NULL DEFAULT 'NORMAL',  -- v2.4 难度 EASY/NORMAL/HARD
  analysis TEXT,                    -- v2.4 答案解析
  enabled INTEGER NOT NULL DEFAULT 1,
  created_by INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quizzes (
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  title TEXT NOT NULL,
  class_id INTEGER,
  duration_min INTEGER NOT NULL DEFAULT 20,
  status TEXT NOT NULL DEFAULT 'DRAFT',   -- DRAFT/PUBLISHED/CLOSED
  start_at TEXT,
  end_at TEXT,
  pass_score REAL NOT NULL DEFAULT 60,    -- v2.4 本卷及格线（百分比）
  shuffle INTEGER NOT NULL DEFAULT 0,     -- v2.4 题目顺序乱序
  show_analysis INTEGER NOT NULL DEFAULT 1,  -- v2.4 考后是否公布解析
  allow_makeup INTEGER NOT NULL DEFAULT 1,   -- v2.4 是否允许教师安排补考
  exam_mode TEXT NOT NULL DEFAULT 'ONLINE',  -- v2.4 ONLINE 在线 / UPLOADED 上传整卷 / OFFLINE 线下考试
  paper_file_id INTEGER,                  -- v2.4 关联整卷文件
  created_by INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quiz_questions (
  id INTEGER PRIMARY KEY,
  quiz_id INTEGER NOT NULL,
  question_id INTEGER NOT NULL,
  seq INTEGER NOT NULL,
  score REAL NOT NULL DEFAULT 5,
  UNIQUE(quiz_id, question_id)
);

CREATE TABLE IF NOT EXISTS quiz_attempts (
  id INTEGER PRIMARY KEY,
  quiz_id INTEGER NOT NULL,
  student_id INTEGER NOT NULL,
  started_at TEXT NOT NULL,
  submitted_at TEXT,
  score REAL,
  total REAL,
  status TEXT NOT NULL DEFAULT 'OPEN',   -- OPEN/DOING/MAKEUP/SUBMITTED
  grade_status TEXT NOT NULL DEFAULT 'DONE',  -- v2.4 DONE 已终评 / PENDING 含待批主观题
  UNIQUE(quiz_id, student_id)
);

CREATE TABLE IF NOT EXISTS quiz_answers (
  id INTEGER PRIMARY KEY,
  attempt_id INTEGER NOT NULL,
  question_id INTEGER NOT NULL,
  answer TEXT,
  correct INTEGER NOT NULL DEFAULT 0,
  score REAL NOT NULL DEFAULT 0,
  grade_status TEXT NOT NULL DEFAULT 'AUTO',  -- v2.4 AUTO 客观自动 / PENDING 待教师批 / GRADED 已批
  grader_id INTEGER,                          -- v2.4 批阅教师
  teacher_comment TEXT                        -- v2.4 教师评语
);

-- 竞赛（v1.3）
CREATE TABLE IF NOT EXISTS contests (
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  title TEXT NOT NULL,
  class_id INTEGER,
  mode TEXT NOT NULL DEFAULT 'TASK',   -- TASK 任务积分 / QUIZ 测验分
  status TEXT NOT NULL DEFAULT 'OPEN',
  start_at TEXT,
  end_at TEXT,
  created_by INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS contest_entries (
  id INTEGER PRIMARY KEY,
  contest_id INTEGER NOT NULL,
  student_id INTEGER NOT NULL,
  score REAL NOT NULL DEFAULT 0,
  rank INTEGER,
  created_at TEXT NOT NULL,
  UNIQUE(contest_id, student_id)
);

-- v2.4 教师上传的整卷文件（Word/PDF/图片/Excel 等；文件本体在 data/uploads/exam_papers）
CREATE TABLE IF NOT EXISTS exam_paper_files (
  id INTEGER PRIMARY KEY,
  quiz_id INTEGER,
  original_name TEXT NOT NULL,
  stored_path TEXT NOT NULL,
  ext TEXT,
  size_bytes INTEGER DEFAULT 0,
  mime TEXT,
  uploaded_by INTEGER,
  created_at TEXT NOT NULL
);
"""


def connect(path=None):
    if path:
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        conn = sqlite3.connect(path, timeout=15, isolation_level=None)
    else:
        os.makedirs(DATA_DIR, exist_ok=True)
        conn = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    _auto_migrate(conn, path or DB_PATH)
    return conn


# v2.4：每个数据库文件在同一进程内只自动迁移一次（覆盖主库与租户库；迁移本身幂等）
_MIGRATED_PATHS = set()


def _auto_migrate(conn, path):
    try:
        rp = os.path.abspath(path)
        if rp in _MIGRATED_PATHS:
            return
        # 全新库在 init_db 执行 SCHEMA 前 questions 尚不存在，此时跳过，交由 init_db 显式迁移
        ready = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='questions'").fetchone()
        if not ready:
            return
        from .migrate_v24 import migrate_v24
        migrate_v24(conn)
        from .migrate_v25 import migrate_v25
        migrate_v25(conn)
        _MIGRATED_PATHS.add(rp)
    except Exception as _e:
        print('v2.4/v2.5 自动迁移跳过：%s' % _e)


def now():
    return datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('utf-8'), 120000)
    return digest.hex(), salt


ROLES = {
    'TELLER': ('普通柜员', 'STUDENT', 'teller.cashbox,teller.deposit,teller.withdraw,teller.transfer,'
                                 'customer.view,customer.create,account.view,account.open,account.edit,card.manage,'
                                 'voucher.use,voucher.query,txn.view,journal.view,report.view,task.view,'
                                 'dayend.count,dayend.close,dayend.view,loan.view,loan.repay,aml.report,bill.view,bill.issue,credit.view,credit.consume,credit.repay,agent.view,kyc.view,cash.handover,settle.view,settle.issue,clearing.view,term.view,debit.view,quiz.view,contest.view,attendance.view'),
    'TELLER_SUPER': ('综合柜员', 'STUDENT', 'teller.*,voucher.*,cashbox.*,dayend.*,txn.*,journal.*,'
                                            'customer.*,account.*,task.view,card.*,loan.*,aml.*,recon.*,interest.*,bill.*,credit.*,agent.*,kyc.*,auth.approve,cash.handover,voucher.void,settle.*,clearing.*,term.*,debit.*,gl.manage'),
    'ACCOUNTANT': ('会计记账员', 'STUDENT', 'journal.*,voucher.query,txn.view,account.view,task.view,report.view,'
                                           'interest.accrue,loan.view'),
    'ACCOUNTANT_CHIEF': ('会计主管', 'STUDENT', 'journal.*,journal.reverse,approval.*,report.*,txn.view,task.view,'
                                               'loan.view,loan.approve,loan.provision,interest.accrue,aml.view,recon.*,bill.approve,bill.view,credit.approve,credit.view,kyc.review,auth.approve,teach.mode,settle.approve,settle.view,clearing.clear,term.view,term.close,gl.*'),
    'LOAN_OFFICER': ('客户经理', 'STUDENT', 'customer.view,account.view,task.view,loan.apply,loan.view,'
                                          'loan.repay,aml.report'),
    'RISK_MANAGER': ('风险经理', 'STUDENT', 'risk.*,report.view,task.view,market.view,loan.view,loan.classify,'
                                          'loan.provision,aml.*,recon.*,credit.view,bill.view,kyc.review,settle.view'),
    'BRANCH_MANAGER': ('支行行长', 'STUDENT', 'report.*,txn.view,market.view,task.view,dayend.view,loan.view,'
                                            'aml.view,recon.view'),
    'TEACHER': ('教师', 'TEACHER', 'teacher.*,task.*,class.*,score.*,report.*,market.*,day.open,txn.view,'
                                  'account.view,customer.view,journal.view,user.view,loan.*,aml.*,recon.*,interest.*,'
                                  'bill.*,credit.*,agent.*,kyc.*,auth.approve,teach.mode,cash.handover,settle.*,clearing.*,term.*,debit.*,attendance.*,quiz.*,contest.*,gl.manage,tenant.view'),
    'ADMIN': ('系统管理员', 'ADMIN', '*'),
}

SUBJECTS = [
    ('1001', '库存现金', 'ASSET', 'DEBIT', None, 1),
    ('1002', '存放中央银行款项', 'ASSET', 'DEBIT', None, 1),
    ('1101', '贷款', 'ASSET', 'DEBIT', None, 1),
    ('110101', '个人贷款', 'ASSET', 'DEBIT', '1101', 1),
    ('110102', '企业贷款', 'ASSET', 'DEBIT', '1101', 1),
    ('110103', '逾期贷款', 'ASSET', 'DEBIT', '1101', 1),
    ('110104', '贴现资产', 'ASSET', 'DEBIT', '1101', 1),
    ('110201', '信用卡透支', 'ASSET', 'DEBIT', None, 1),
    ('1102', '贷款损失准备', 'ASSET', 'CREDIT', None, 1),
    ('2011', '吸收存款', 'LIABILITY', 'CREDIT', None, 0),
    ('201101', '活期存款', 'LIABILITY', 'CREDIT', '2011', 1),
    ('201102', '定期存款', 'LIABILITY', 'CREDIT', '2011', 1),
    ('201103', '单位活期存款', 'LIABILITY', 'CREDIT', '2011', 1),
    ('201104', '单位定期存款', 'LIABILITY', 'CREDIT', '2011', 1),
    ('201105', '保证金存款', 'LIABILITY', 'CREDIT', '2011', 1),
    ('2012', '应付利息', 'LIABILITY', 'CREDIT', None, 1),
    ('3011', '实收资本', 'EQUITY', 'CREDIT', None, 1),
    ('3021', '资本公积', 'EQUITY', 'CREDIT', None, 1),
    ('3031', '盈余公积', 'EQUITY', 'CREDIT', None, 1),
    ('3041', '未分配利润', 'EQUITY', 'CREDIT', None, 1),
    ('6011', '利息收入', 'INCOME', 'CREDIT', None, 1),
    ('6021', '手续费及佣金收入', 'INCOME', 'CREDIT', None, 1),
    ('6031', '其他业务收入', 'INCOME', 'CREDIT', None, 1),
    ('6511', '利息支出', 'EXPENSE', 'DEBIT', None, 1),
    ('6521', '业务及管理费', 'EXPENSE', 'DEBIT', None, 1),
    ('6531', '信用减值损失', 'EXPENSE', 'DEBIT', None, 1),
    ('1011', '清算资金往来', 'ASSET', 'DEBIT', None, 1),
    ('2015', '应解汇款及临时存款', 'LIABILITY', 'CREDIT', None, 1),
    ('2016', '开出本票', 'LIABILITY', 'CREDIT', None, 1),
    ('2017', '开出银行汇票', 'LIABILITY', 'CREDIT', None, 1),
    ('2021', '代理业务负债', 'LIABILITY', 'CREDIT', None, 1),
    ('9011', '重要空白凭证', 'OFF_BALANCE', 'DEBIT', None, 1),
    ('9012', '抵押品', 'OFF_BALANCE', 'DEBIT', None, 1),
    ('9013', '银行承兑汇票', 'OFF_BALANCE', 'DEBIT', None, 1),
]

PARAMS = [
    ('demand_rate', '0.0035', '个人活期年利率（教学参数）'),
    ('fixed_1y_rate', '0.0165', '定期一年年利率（教学参数）'),
    ('fixed_3y_rate', '0.0215', '定期三年年利率（教学参数）'),
    ('early_withdraw_rate', '0.0035', '定期提前支取按活期计息（教学参数）'),
    ('corp_demand_rate', '0.0035', '单位活期年利率（教学参数）'),
    ('fee_transfer_same', '0', '本行同行转账手续费（元/笔）'),
    ('fee_transfer_cross', '2.00', '跨行转账手续费（元/笔）'),
    ('cashbox_limit', '500000.00', '柜员现金箱限额（元）'),
    ('large_amount_threshold', '50000.00', '大额交易教学预警阈值（元）'),
    ('dayend_min_rate', '0.95', '日终现金盘点容差'),
    ('loan_penalty_daily', '0.0005', '贷款逾期日罚息率（按剩余本金）'),
    ('loan_max_amount_personal', '500000.00', '个人贷款单笔上限（元）'),
    ('provision_normal', '0.01', '正常类贷款拨备率'),
    ('provision_special', '0.02', '关注类贷款拨备率'),
    ('provision_substandard', '0.25', '次级类贷款拨备率'),
    ('provision_doubtful', '0.50', '可疑类贷款拨备率'),
    ('provision_loss', '1.00', '损失类贷款拨备率'),
    ('aml_large_threshold', '50000.00', '大额交易报告阈值（元）'),
    ('aml_suspicious_threshold', '200000.00', '可疑交易报告阈值（元）'),
    ('interest_round_min_fen', '1', '结息最小入账金额（分），不足不入账'),
    ('bill_margin_rate', '0.30', '银行承兑汇票保证金比例'),
    ('bill_accept_fee_rate', '0.0005', '银行承兑汇票承兑手续费率（按票面）'),
    ('bill_discount_rate', '0.0300', '票据贴现年利率'),
    ('credit_limit_max', '50000.00', '贷记卡最高授信额度（元）'),
    ('credit_min_pay_rate', '0.10', '贷记卡最低还款比例'),
    ('credit_overdue_rate', '0.0005', '贷记卡逾期日利率'),
    ('channel_online_limit', '50000.00', '网银单日累计限额（元）'),
    ('channel_mobile_limit', '20000.00', '手机银行单日累计限额（元）'),
    ('large_cash_auth_threshold', '50000.00', '大额现金业务主管授权阈值（元）'),
    ('agent_batch_max', '200', '代发批次最大笔数'),
    ('cheque_fee', '2.00', '支票工本/手续费（元/笔）'),
    ('draft_fee', '5.00', '银行本票、汇票手续费（元/笔）'),
    ('remittance_fee', '2.00', '汇兑手续费（元/笔）'),
    ('entrust_fee', '1.00', '委托收款手续费（元/笔）'),
    ('corp_term_1y_rate', '0.0150', '单位定期一年利率'),
    ('corp_term_3y_rate', '0.0215', '单位定期三年利率'),
    ('cd_rate', '0.0225', '大额存单一年利率'),
    ('cd_min_amount', '200000.00', '大额存单起存金额（元）'),
    ('debit_fee', '0.50', '代扣代收手续费（元/笔）'),
    ('quiz_pass_score', '60', '在线测验及格分'),
]


V13_QUESTIONS = [
    ('Q001', 'SINGLE', '银行承兑汇票的承兑人是？', '["出票人","承兑银行","收款人","持票人"]', 'B', 5, '票据'),
    ('Q002', 'SINGLE', '单位定期存款提前支取部分按（ ）计息。', '["原定期利率","活期利率","挂牌利率","协定利率"]', 'B', 5, '存款'),
    ('Q003', 'MULTI', '下列属于重要空白凭证的有？', '["现金支票","转账支票","银行本票","贷款借据"]', 'ABC', 8, '凭证'),
    ('Q004', 'MULTI', '大额现金业务授权要求包括？', '["主管账号密码","禁止经办自审","授权留痕","无需复核"]', 'ABC', 8, '内控'),
    ('Q005', 'JUDGE', '同城票据交换的清算差额为正数表示本行应收。', '["正确","错误"]', 'T', 5, '结算'),
    ('Q006', 'JUDGE', '基本存款账户可以办理现金支取，一般存款账户不能办理现金支取。', '["正确","错误"]', 'T', 6, '账户'),
    ('Q007', 'SINGLE', '委托收款结算方式适用于（ ）。', '["同城特约","异地单位间","个人消费","跨境结算"]', 'B', 5, '结算'),
    ('Q008', 'SINGLE', '大额存单起存金额（教学参数）为？', '["10 万元","20 万元","30 万元","50 万元"]', 'B', 5, '存款'),
]

V13_STUDENTS = [('stu2201001', '张思远'), ('stu2201002', '李佳琪'), ('stu2201003', '王浩然'),
                ('stu2201004', '刘雨欣'), ('stu2201005', '陈子墨'), ('stu2201006', '赵一诺')]


def _seed_v13_questions(cur, ts):
    """示例题库（v1.3）。按 code 幂等，可安全用于老库升级。"""
    import json as _json
    for code, typ, stem, opts, ans, score, tags in V13_QUESTIONS:
        cur.execute('INSERT OR IGNORE INTO questions(code,type,stem,options,answer,score,tags,enabled,created_by,created_at) '
                    'VALUES(?,?,?,?,?,?,?,1,?,?)',
                    (code, typ, stem, _json.dumps(opts, ensure_ascii=False), ans, score, tags, 7, ts))


def _seed_v13_class(cur, ts):
    """预置“金融2201班”与 6 名演示学生（v1.3），幂等。"""
    row = cur.execute('SELECT id FROM classes ORDER BY id LIMIT 1').fetchone()
    if row:
        cls = row[0]
    else:
        c1 = cur.execute("SELECT id FROM courses WHERE code='C01'").fetchone()
        if c1:
            c1 = c1[0]
        else:
            cur.execute("INSERT INTO courses(code,name,description) VALUES('C01','商业银行柜面业务实训','柜面核心业务操作')")
            c1 = cur.lastrowid
        t1 = cur.execute("SELECT id FROM users WHERE username='teacher'").fetchone()
        cur.execute('INSERT INTO classes(code,name,course_id,teacher_id,term,created_at) VALUES(?,?,?,?,?,?)',
                    ('CL-2026-01', '金融2201班', c1, t1[0] if t1 else None, '2026-2027-1', ts))
        cls = cur.lastrowid
    for sno, sname in V13_STUDENTS:
        r = cur.execute('SELECT id FROM users WHERE username=?', (sno,)).fetchone()
        if r:
            uid = r[0]
        else:
            h_, salt_ = hash_password('Bank@123')
            cur.execute('INSERT INTO users(username,password_hash,salt,real_name,role,teller_no,branch_id,status,'
                        'must_change_pw,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                        (sno, h_, salt_, sname, 'TELLER', 'S' + sno[-4:], 5, 'ENABLED', 1, ts))
            uid = cur.lastrowid
        cur.execute('INSERT OR IGNORE INTO enrollments(class_id,student_id) VALUES(?,?)', (cls, uid))


def seed(conn):
    cur = conn.cursor()
    for code, (name, scope, perms) in ROLES.items():
        cur.execute('INSERT OR REPLACE INTO roles(code,name,scope,permissions) VALUES(?,?,?,?)',
                    (code, name, scope, perms))
    for s in SUBJECTS:
        cur.execute('INSERT OR REPLACE INTO accounting_subjects(code,name,category,direction,parent_code,is_leaf) '
                    'VALUES(?,?,?,?,?,?)', s)
    PARAMS.extend([
        ('gl_locked', '0', '期初余额是否锁定（1=锁定后禁止修改）'),
        ('gl_opening_date', '2024-01-01', '总账期初基准日（该日之前的账务计入期初余额）'),
        ('risk_cash_single', '50000.00', '单笔现金交易预警阈值（元）'),
        ('risk_cash_daily', '200000.00', '同一客户单日现金累计预警阈值（元）'),
        ('risk_txn_hourly', '20', '同一账户 1 小时交易笔数预警阈值'),
        ('login_max_fail', '5', '连续登录失败达到该次数即临时锁定'),
        ('session_timeout_min', '120', '登录会话空闲超时（分钟）'),
    ])
    for k, v, d in PARAMS:
        cur.execute('INSERT OR IGNORE INTO params(key,value,description,effective_date,updated_at) VALUES(?,?,?,?,?)',
                    (k, v, d, '2020-01-01', now()))
    for code, name, prefix, price in [
        ('CASH_PAY_IN', '现金缴款单', 'CJ', 0),
        ('CHQ_CASH', '现金支票', 'XZ', 5),
        ('CHQ_TRANS', '转账支票', 'ZZ', 5),
        ('DEP_SLIP', '个人存款凭条', 'CK', 0),
        ('WD_SLIP', '个人取款凭条', 'QK', 0),
        ('TRF_VOUCHER', '转账凭证', 'ZF', 0),
        ('OPEN_APP', '开户申请书', 'KH', 0),
        ('LOSS_APP', '挂失申请书', 'GS', 0),
        ('LOAN_NOTE', '贷款借据', 'JJ', 0),
        ('RECEIPT', '业务回单', 'HT', 0),
        ('ACC_VOUCHER', '会计记账凭证', 'PZ', 0),
    ]:
        cur.execute('INSERT OR IGNORE INTO voucher_types(code,name,prefix,price_fen) VALUES(?,?,?,?)',
                    (code, name, prefix, price))

    for p in [
        ('PL-PERSONAL-CONSUMER', '个人消费贷款', 'PERSONAL', 0.0600, 12, 'EQUAL_PAYMENT', 0.0005, 100000, 50000000),
        ('PL-PERSONAL-BIZ', '个人经营贷款', 'PERSONAL', 0.0550, 24, 'EQUAL_PRINCIPAL', 0.0005, 500000, 200000000),
        ('PL-CORP-FLOW', '企业流动资金贷款', 'CORPORATE', 0.0450, 12, 'INTEREST_ONLY', 0.0005, 1000000, 500000000),
    ]:
        cur.execute('INSERT OR REPLACE INTO loan_products(code,name,category,rate,term_months,method,penalty_rate,'
                    'min_amount_fen,max_amount_fen,enabled) VALUES(?,?,?,?,?,?,?,?,?,1)', p)

    if cur.execute('SELECT COUNT(*) FROM institutions').fetchone()[0] > 0:
        return

    ts = now()
    # 组织：总行 - 3 分行 - 3 支行
    cur.execute("INSERT INTO institutions(code,name,type,parent_id,region,status,manager,created_at) VALUES(?,?,?,?,?,?,?,?)",
                ('HQ', '星河模拟银行总行（教学模拟）', '总行', None, '西安', 'OPEN', '行长 张教', ts))
    hq = cur.lastrowid
    branches = {}
    for code, name, region in [('BR-E', '东部分行', '上海'), ('BR-W', '西部分行', '西安'), ('BR-S', '南部分行', '广州')]:
        cur.execute("INSERT INTO institutions(code,name,type,parent_id,region,status,manager,created_at) VALUES(?,?,?,?,?,?,?,?)",
                    (code, name, '分行', hq, region, 'OPEN', '分行长', ts))
        branches[code] = cur.lastrowid
    outlets = [
        ('BK-001', '中心支行', 'BR-W', '西安'),
        ('BK-002', '大学城支行', 'BR-W', '西安'),
        ('BK-003', '科技园支行', 'BR-E', '上海'),
    ]
    outlet_ids = {}
    for code, name, parent, region in outlets:
        cur.execute("INSERT INTO institutions(code,name,type,parent_id,region,status,manager,created_at) VALUES(?,?,?,?,?,?,?,?)",
                    (code, name, '支行', branches[parent], region, 'OPEN', '网点主任', ts))
        outlet_ids[code] = cur.lastrowid

    # 用户
    def add_user(username, pw, name, role, teller_no, branch_id):
        h, salt = hash_password(pw)
        cur.execute('INSERT INTO users(username,password_hash,salt,real_name,role,teller_no,branch_id,status,'
                    'must_change_pw,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                    (username, h, salt, name, role, teller_no, branch_id, 'ENABLED', 1, ts))
        return cur.lastrowid

    b1 = outlet_ids['BK-001']
    b2 = outlet_ids['BK-002']
    add_user('teller01', 'Bank@123', '李柜员', 'TELLER', 'T1001', b1)
    add_user('teller02', 'Bank@123', '王综合', 'TELLER_SUPER', 'T1002', b1)
    add_user('account01', 'Bank@123', '赵会计', 'ACCOUNTANT', 'T2001', b1)
    add_user('chief01', 'Bank@123', '钱主管', 'ACCOUNTANT_CHIEF', 'T2002', b1)
    add_user('loan01', 'Bank@123', '孙经理', 'LOAN_OFFICER', 'T3001', b2)
    add_user('risk01', 'Bank@123', '周风险', 'RISK_MANAGER', 'T4001', b1)
    add_user('teacher', 'Teach@123', '陈老师', 'TEACHER', None, b1)
    add_user('admin', 'Admin@123', '系统管理员', 'ADMIN', None, hq)

    # 演示客户 30 名个人
    surnames = '赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏'
    given = ['伟', '芳', '娜', '秀英', '敏', '静', '丽', '强', '磊', '洋', '艳', '勇', '军', '杰', '娟',
             '涛', '明', '超', '秀兰', '霞', '平', '刚', '桂英', '文', '辉']
    personal_ids = []
    for i in range(30):
        name = surnames[i] + given[i % len(given)]
        code = 'C%06d' % (i + 1)
        cert = '6101%s%04d' % ('%02d' % (i + 1), 1000 + i)
        cur.execute('INSERT INTO customers(code,type,name,cert_type,cert_no,birth_date,phone,address,occupation,'
                    'level,risk_level,status,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (code, 'PERSONAL', name, '模拟居民身份证', cert, '19%02d-0%d-1%d' % (70 + i % 20, i % 9 + 1, i % 8 + 1),
                     '1390000%04d' % i, '模拟地址-%s市教学路%d号' % ('西安', i + 1), ['教师', '职员', '个体', '学生', '医生'][i % 5],
                     ['普通', '金卡', '白金'][i % 3], ['低', '中', '高'][i % 3], 'NORMAL', None, ts))
        personal_ids.append(cur.lastrowid)

    # 10 家企业
    enterprises = [
        ('西安星河科技有限公司', '信息技术', 5000), ('陕西秦风建设集团', '建筑业', 20000),
        ('西安大唐商贸有限公司', '批发零售', 1000), ('陕西绿源农业股份公司', '农业', 3000),
        ('西安云谷数据服务公司', '信息技术', 800), ('陕西金穗物流有限公司', '交通运输', 1500),
        ('西安博雅医疗器械公司', '制造业', 1200), ('陕西恒泰能源有限公司', '能源', 30000),
        ('西安文泰教育科技公司', '教育', 600), ('陕西海通食品有限公司', '食品加工', 2000),
    ]
    for i, (nm, ind, cap) in enumerate(enterprises):
        cur.execute('INSERT INTO customers(code,type,name,cert_type,cert_no,birth_date,phone,address,occupation,'
                    'level,risk_level,status,legal_person,reg_capital_fen,industry,reg_address,contact,created_by,created_at) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    ('E%06d' % (i + 1), 'ENTERPRISE', nm, '模拟统一社会信用代码',
                     '91610100MA%06dX' % (1000 + i), None, '029-8888%04d' % i, '模拟地址-西安高新区科技路%d号' % (i + 1),
                     ind, '普通', ['低', '中'][i % 2], 'NORMAL', surnames[i] + '总', cap * 100000,
                     ind, '西安高新区科技路%d号' % (i + 1), '联系人%d' % (i + 1), None, ts))

    # 账户：50 个人活期 + 20 企业
    def add_account(customer_id, branch, atype, category, balance_fen, rate, term=None, open_date='2024-01-05'):
        no = '62%016d' % (cur.execute('SELECT COALESCE(MAX(id),0)+1 FROM accounts').fetchone()[0] + 1000)
        due = None
        if term:
            due = (datetime.date.fromisoformat(open_date) + datetime.timedelta(days=30 * term)).isoformat()
        cur.execute('INSERT INTO accounts(account_no,customer_id,branch_id,type,category,balance_fen,status,'
                    'interest_rate,term_months,open_date,due_date,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (no, customer_id, branch, atype, category, balance_fen, 'NORMAL', rate, term, open_date, due, ts))
        return cur.lastrowid, no

    accounts = []
    for i, cid in enumerate(personal_ids):
        for k in range(2 if i < 15 else 0):
            acc_id, no = add_account(cid, b1 if i % 2 == 0 else b2, 'DEMAND_TIME', 'PERSONAL',
                                     100000 + i * 50000, 0.0035)
            accounts.append((acc_id, no, cid))
    for i in range(20):
        cid = personal_ids[i % 30]
        acc_id, no = add_account(cid, b1, 'FIXED_TIME', 'PERSONAL', 2000000, 0.0165, term=12)
        accounts.append((acc_id, no, cid))
    ent_ids = [r[0] for r in cur.execute("SELECT id FROM customers WHERE type='ENTERPRISE'").fetchall()]
    for i, cid in enumerate(ent_ids):
        for k in range(2):
            acc_id, no = add_account(cid, b1, 'CORP_DEMAND' if k == 0 else 'CORP_FIXED', 'CORPORATE',
                                     5000000 + i * 1000000, 0.0035 if k == 0 else 0.0165,
                                     term=None if k == 0 else 12, open_date='2024-02-01')
            accounts.append((acc_id, no, cid))
    # v1.3：种子对公活期账户默认作为基本存款账户（可办理现金收付），并登记印鉴号
    # 银行卡 20 张
    cur.execute("UPDATE accounts SET account_class='BASIC', seal_no='JY-'||account_no "
                "WHERE category='CORPORATE' AND type='CORP_DEMAND' AND seal_no IS NULL")
    for i, (acc_id, no, cid) in enumerate(accounts[:20]):
        h, salt = hash_password('111111')
        cur.execute('INSERT INTO bank_cards(card_no,account_id,status,pwd_hash,fail_count,daily_limit_fen,created_at) '
                    'VALUES(?,?,?,?,?,?,?)',
                    ('6217%012d' % (100000 + i), acc_id, 'NORMAL', '%s$%s' % (h, salt), 0, 2000000, ts))

    # 凭证库存
    for vtype, cnt in [('CASH_PAY_IN', 200), ('DEP_SLIP', 200), ('WD_SLIP', 200), ('TRF_VOUCHER', 200),
                       ('CHQ_CASH', 100), ('CHQ_TRANS', 100), ('RECEIPT', 300), ('ACC_VOUCHER', 500)]:
        prefix = cur.execute('SELECT prefix FROM voucher_types WHERE code=?', (vtype,)).fetchone()[0]
        for i in range(cnt):
            cur.execute('INSERT INTO vouchers(voucher_no,type_code,status,branch_id,batch_no,created_at) '
                        'VALUES(?,?,?,?,?,?)',
                        ('%s%08d' % (prefix, i + 1), vtype, 'STOCK', b1, 'INIT-001', ts))

    # 课程/班级
    cur.execute("INSERT INTO courses(code,name,description) VALUES('C01','商业银行柜面业务实训','柜面核心业务操作')")
    c1 = cur.lastrowid
    cur.execute("INSERT INTO courses(code,name,description) VALUES('C02','上市银行财务分析','42家上市银行面板数据分析')")
    c2 = cur.lastrowid
    cur.execute("INSERT INTO classes(code,name,course_id,teacher_id,term,created_at) VALUES(?,?,?,?,?,?)",
                ('CL-2026-01', '金融2201班', c1, 7, '2026-2027-1', ts))
    cls = cur.lastrowid
    # v1.3：班级内预置 6 名“学生”（角色 TELLER，密码与演示账号一致），不占用演示柜员身份
    stu_ids = []
    for sno, sname in [('stu2201001', '张思远'), ('stu2201002', '李佳琪'), ('stu2201003', '王浩然'),
                       ('stu2201004', '刘雨欣'), ('stu2201005', '陈子墨'), ('stu2201006', '赵一诺')]:
        exists = cur.execute('SELECT id FROM users WHERE username=?', (sno,)).fetchone()
        if exists:
            stu_ids.append(exists[0])
            continue
        h_, salt_ = hash_password('Bank@123')
        cur.execute('INSERT INTO users(username,password_hash,salt,real_name,role,teller_no,branch_id,status,'
                    'must_change_pw,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                    (sno, h_, salt_, sname, 'TELLER', 'S' + sno[-4:], 5, 'ENABLED', 1, ts))
        stu_ids.append(cur.lastrowid)
    for uid in stu_ids:
        cur.execute('INSERT OR IGNORE INTO enrollments(class_id,student_id) VALUES(?,?)', (cls, uid))

    _seed_v13_questions(cur, ts)

    # 账户初始余额对应的“期初”会计：给一个平衡的开账分录
    total = cur.execute('SELECT COALESCE(SUM(balance_fen),0) FROM accounts').fetchone()[0]
    cur.execute('INSERT INTO journal_entries(voucher_no,txn_id,business_date,summary,status,amount_fen,created_by,posted_at) '
                'VALUES(?,?,?,?,?,?,?,?)', ('PZ-KH-0001', None, '2024-01-01', '教学模拟期初建账', 'POSTED', total, 1, ts))
    eid = cur.lastrowid
    for code, direction, amt in [('1002', 'DEBIT', total // 2), ('1001', 'DEBIT', total - total // 2),
                                 ('201101', 'CREDIT', total)]:
        cur.execute('INSERT INTO journal_lines(entry_id,subject_code,direction,amount_fen,summary) VALUES(?,?,?,?,?)',
                    (eid, code, direction, amt, '期初余额'))

    # 任务模板（对应需求书 §21）
    import json
    task_defs = [
        ('E01', '柜员签到与营业准备', '商业银行柜面业务实训', 'TELLER',
         '完成柜员签到、现金箱领用与凭证领用，理解营业前准备规范',
         [('CHECK_IN', '柜员签到', 30), ('CASHBOX_TAKE', '领用现金箱', 35), ('VOUCHER_TAKE', '领用凭证', 35)]),
        ('E02', '个人客户开户', '商业银行柜面业务实训', 'TELLER',
         '完成客户身份核验、个人活期账户开立与资料录入',
         [('CUSTOMER_CREATE', '新建/核验客户', 40), ('ACCOUNT_OPEN', '开立活期账户', 40), ('CARD_APPLY', '办理借记卡', 20)]),
        ('E03', '个人活期存款', '商业银行柜面业务实训', 'TELLER',
         '完成一笔现金存款并核对余额、流水、凭证与会计分录',
         [('CUSTOMER_QUERY', '查询客户与账户', 20), ('DEPOSIT', '办理现金存款', 50), ('VOUCHER_USE', '使用存款凭条', 30)]),
        ('E04', '个人现金取款', '商业银行柜面业务实训', 'TELLER',
         '完成身份核验、余额检查与现金付出，理解现金箱联动',
         [('CUSTOMER_QUERY', '查询客户与账户', 20), ('WITHDRAW', '办理现金取款', 50), ('VOUCHER_USE', '使用取款凭条', 30)]),
        ('E05', '个人账户转账', '商业银行柜面业务实训', 'TELLER',
         '完成本行账户转账并核对双方余额与会计处理',
         [('TRANSFER', '办理转账', 70), ('VOUCHER_USE', '生成转账凭证', 30)]),
        ('E06', '卡挂失与解挂', '商业银行柜面业务实训', 'TELLER',
         '办理借记卡挂失、换卡解挂并核对卡片状态',
         [('CARD_LOSS', '卡片挂失', 50), ('CARD_REPLACE', '换卡/解挂', 50)]),
        ('E07', '柜员日终轧账', '商业银行柜面业务实训', 'TELLER_SUPER',
         '完成现金盘点、凭证核对与日终结账',
         [('CASH_COUNT', '现金盘点', 40), ('DAYEND', '日终结账', 60)]),
        ('E08', '上市银行同业比较', '上市银行财务分析', 'RISK_MANAGER',
         '使用平台数据分析功能，比较不同类别银行2025年ROA与不良率',
         [('MARKET_RANK', '查看指标排名', 50), ('MARKET_EXPORT', '导出分析数据', 50)]),
        ('E09', '贷款申请与四眼审批', '商业银行柜面业务实训', 'LOAN_OFFICER',
         '客户经理受理贷款申请，会计主管按四眼原则审批，理解经办与审批分离',
         [('LOAN_APPLY', '贷款申请', 50), ('LOAN_APPROVE', '审批通过', 50)]),
        ('E10', '贷款放款与还款', '商业银行柜面业务实训', 'TELLER_SUPER',
         '完成贷款放款、还款计划核对与首期还款，核对会计分录与余额',
         [('LOAN_DISBURSE', '贷款放款', 50), ('LOAN_REPAY', '归还首期', 50)]),
        ('E11', '大额可疑交易核查', '商业银行柜面业务实训', 'RISK_MANAGER',
         '对大额现金业务自动生成的报告进行核查并上报，理解反洗钱流程',
         [('AML_REVIEW', '核查报告', 60), ('AML_EXPORT', '导出报告', 40)]),
        ('E12', '票据承兑与贴现', '商业银行柜面业务实训', 'TELLER_SUPER',
         '办理银行承兑汇票的开票、承兑（收保证金与手续费）与贴现，理解表外业务',
         [('BILL_ISSUE', '开票申请', 40), ('BILL_ACCEPT', '承兑收保证金', 30), ('BILL_DISCOUNT', '贴现', 30)]),
        ('E13', '贷记卡发卡与用卡', '商业银行柜面业务实训', 'TELLER',
         '受理贷记卡申请、审批激活、消费与还款，理解额度与最低还款',
         [('CARD_CREDIT_APPLY', '信用卡申请', 40), ('CARD_CREDIT_CONSUME', '刷卡消费', 40),
          ('CARD_CREDIT_REPAY', '归还欠款', 20)]),
        ('E14', '代发工资与凭证管理', '商业银行柜面业务实训', 'TELLER_SUPER',
         '办理企业代发工资批量业务，并完成凭证作废与缴回，理解代理业务与凭证管理',
         [('AGENT_PAYROLL', '代发工资', 60), ('VOUCHER_VOID', '凭证作废', 40)]),
    ]
    for code, name, course, role, obj, steps in task_defs:
        cur.execute('INSERT OR IGNORE INTO tasks(code,name,course,role,objective,steps,total_points,published,'
                    'created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                    (code, name, course, role, obj, json.dumps(
                        [{'code': c, 'title': t, 'weight': w} for c, t, w in steps], ensure_ascii=False),
                     100, 1, 7, ts))

    cur.execute('INSERT OR IGNORE INTO teaching_settings(id, mode, note, updated_at) VALUES(1,?,?,?)',
                ('PRACTICE', '默认实训模式：可查看操作提示', ts))

    # 业务日
    today = datetime.date.today().isoformat()
    cur.execute('INSERT OR IGNORE INTO business_days(branch_id,business_date,status,opened_by,opened_at) VALUES(?,?,?,?,?)',
                (b1, today, 'CLOSED', None, None))


def _ensure_columns(conn):
    def _cols(t):
        return [r[1] for r in conn.execute('PRAGMA table_info(%s)' % t)]
    if 'risk_rules' in [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]:
        if 'level' not in _cols('risk_rules'):
            conn.execute("ALTER TABLE risk_rules ADD COLUMN level TEXT DEFAULT 'MIDDLE'")
    """给旧库补列（v1.3）：对公账户属性、印鉴号。"""
    cols = [r[1] for r in conn.execute('PRAGMA table_info(accounts)')]
    if 'account_class' not in cols:
        conn.execute("ALTER TABLE accounts ADD COLUMN account_class TEXT DEFAULT 'GENERAL'")
    if 'seal_no' not in cols:
        conn.execute('ALTER TABLE accounts ADD COLUMN seal_no TEXT')
    conn.execute("UPDATE accounts SET account_class='BASIC' WHERE category='CORPORATE' AND "
                 "type='CORP_DEMAND' AND (account_class IS NULL OR account_class='GENERAL')")


def init_db(force=False, path=None):
    target = path or DB_PATH
    if force and os.path.exists(target):
        for p in (target, target + '-wal', target + '-shm'):
            if os.path.exists(p):
                os.remove(p)
    # 便携 EXE 首次运行：直接复制内置初始化模板库，避免现场从零种子化耗时
    if not force and path is None and not os.path.exists(target):
        try:
            import shutil
            seed_tpl = os.path.join(getattr(sys, '_MEIPASS', ''), 'portable_seed', 'bpsp.db')
            if getattr(sys, 'frozen', False) and os.path.isfile(seed_tpl):
                shutil.copyfile(seed_tpl, target)
        except Exception:
            pass
    conn = connect(target)
    # 建库阶段关闭 fsync（一次性批量写入，不追求逐条落盘），显著缩短初始化时间
    try:
        conn.execute('PRAGMA synchronous=OFF')
        conn.execute('PRAGMA journal_mode=WAL')
    except Exception:
        pass
    conn.executescript(SCHEMA)
    _ensure_columns(conn)
    seed(conn)
    # v1.4 风险规则：默认三条（幂等）
    try:
        cur = conn.cursor()
        for code, name, rtype, th, wh, note, level in [
            ('CASH_SINGLE', '单笔大额现金', 'CASH_SINGLE', 5000000, 0, '单笔现金存取 ≥ 5 万元', 'HIGH'),
            ('CASH_DAILY', '同一客户单日现金累计', 'CASH_DAILY', 20000000, 24, '同一客户单日现金累计 ≥ 20 万元', 'MIDDLE'),
            ('TXN_BURST', '同一账户短时高频交易', 'TXN_BURST', 20, 1, '1 小时内交易笔数 ≥ 20 笔', 'MIDDLE'),
        ]:
            cur.execute('INSERT OR IGNORE INTO risk_rules(code,name,rule_type,threshold_fen,window_hours,'
                        'subject_scope,enabled,note,level) VALUES(?,?,?,?,?,?,?,?,?)',
                        (code, name, rtype, th, wh, 'CASH', 1, note, level))
        conn.commit()
    except Exception as exc:
        print('v1.4 风险规则补种失败：%s' % exc)
    try:
        conn.commit()
        conn.execute('PRAGMA synchronous=NORMAL')
    except Exception:
        pass
    # v1.3 老库升级补种：题库与班级（幂等）
    try:
        cur = conn.cursor()
        _seed_v13_questions(cur, now())
        _seed_v13_class(cur, now())
        conn.commit()
    except Exception as exc:
        print('v1.3 补种失败：%s' % exc)
    try:
        from . import market
        market.seed_panel(conn)
    except Exception as exc:  # 内置数据缺失不应阻断平台启动
        import traceback
        print('内置上市银行数据加载失败：%s' % exc)
        try:
            with open(os.path.join(DATA_DIR, 'seed_error.log'), 'w', encoding='utf-8') as f:
                f.write(traceback.format_exc())
        except Exception:
            pass
    try:
        from .voucher_mgmt import migrate_v15
        migrate_v15(conn)
    except Exception as exc:
        import traceback
        print('v1.5 凭证管理迁移失败：%s' % exc)
        traceback.print_exc()
    try:
        from .ux_v16 import migrate_v16
        migrate_v16(conn)
    except Exception as exc:
        import traceback
        print('v1.6 师生流程体验迁移失败：%s' % exc)
        traceback.print_exc()
    try:
        from .v17 import migrate_v17
        migrate_v17(conn)
        conn.commit()
    except Exception as exc:
        import traceback
        print('v1.7 教学化扩展迁移失败：%s' % exc)
        traceback.print_exc()
    try:
        from .v18 import migrate_v18
        migrate_v18(conn)
        conn.commit()
    except Exception as exc:
        import traceback
        print('v1.8 行业全景与情景扩展迁移失败：%s' % exc)
        traceback.print_exc()
    try:
        from .v19 import migrate_v19
        migrate_v19(conn)
        conn.commit()
    except Exception as exc:
        import traceback
        print('v1.9 学习中心/开课包/成绩册扩展迁移失败：%s' % exc)
        traceback.print_exc()
    try:
        from .v20 import migrate_v20
        migrate_v20(conn)
        conn.commit()
    except Exception as exc:
        import traceback
        print('v2.0 企业营销/OCR题库/全员活动策划扩展迁移失败：%s' % exc)
        traceback.print_exc()
    try:
        from .migrate_v21 import migrate_v21
        migrate_v21(conn)
        conn.commit()
    except Exception as exc:
        import traceback
        print('v2.1 双角色体验修复（凭证库存补齐等）迁移失败：%s' % exc)
        traceback.print_exc()
    try:
        from .migrate_v24 import migrate_v24
        migrate_v24(conn)
        conn.commit()
        _MIGRATED_PATHS.add(os.path.abspath(target))
    except Exception as exc:
        import traceback
        print('v2.4 考试与题库增强迁移失败：%s' % exc)
        traceback.print_exc()
    try:
        from .migrate_v25 import migrate_v25
        migrate_v25(conn)
        conn.commit()
        _MIGRATED_PATHS.add(os.path.abspath(target))
    except Exception as exc:
        import traceback
        print('v2.5 多机同步迁移失败：%s' % exc)
        traceback.print_exc()
    conn.close()


if __name__ == '__main__':
    init_db(force=True)
    print('数据库已初始化:', DB_PATH)
