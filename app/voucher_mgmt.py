# -*- coding: utf-8 -*-
"""v1.5 凭证管理增量模块。

覆盖：存折/存单管理、支票出售及六种后续状态机、银行卡与密码安全、重空表外与盘点勾稽。
全部金额以分（整数）存储；业务库未接入任何真实支付或清算通道。
"""
import datetime
import json
import re
import sqlite3
from contextlib import contextmanager

from . import db
from .core import (BizError, money, yuan, audit, oplog, can, require, branch_day,
                   require_open_day, require_cashbox, cashbox_move, next_no, txn_no,
                   param, today, post_entry, get_account)
from . import ops as _ops

VERSION = '1.5.0'
MEDIA_TYPES = {'PASSBOOK': '存折', 'DEPOSIT_CERT': '定期存单', 'SAVING_CERT': '储蓄存单'}
CHQ_TYPES = {'CHQ_CASH': '现金支票', 'CHQ_TRANS': '转账支票'}
MEDIA_VT = {'PASSBOOK': 'PASSBOOK', 'DEPOSIT_CERT': 'DEP_CERT', 'SAVING_CERT': 'DEP_CERT'}
MANAGED_VT = ('CHQ_CASH', 'CHQ_TRANS', 'PASSBOOK', 'DEP_CERT', 'DEBIT_CARD')

MEDIA_STATUS = {'NORMAL': '正常', 'LOST': '挂失中', 'VOID': '已作废'}
MEDIA_ACTION_LABEL = {
    'LOSS': '存折/存单挂失', 'UNLOSS_KEEP': '解挂保留原介质',
    'UNLOSS_REPLACE': '解挂换发新介质', 'CHANGE_CERT': '定期/储蓄存单换存单',
}
CHQ_ACTION_LABEL = {
    'SELL': '支票领用出售', 'SELL_CANCEL': '取消支票出售', 'LOSS': '支票挂失止付',
    'UNLOSS': '支票解除挂失', 'VERIFY': '支票核销（销号）', 'VERIFY_CANCEL': '取消核销（核销撤销）',
}
CARD_ACTION_LABEL = {
    'CHANGE': '换借记卡（换卡号）', 'LOSS': '银行卡挂失', 'UNLOSS_KEEP': '银行卡不换号解挂',
    'UNLOSS_REPLACE': '银行卡挂失补卡（解挂并换卡）', 'PWD_CHANGE': '修改交易密码',
    'PWD_RESET': '密码挂失重置', 'ACTIVATE': '银行卡激活', 'CLOSE': '银行卡销卡',
}
VERIFY_REASONS = {
    'PAYMENT': '正常兑付销号', 'RETURN_VOID': '客户缴回未用作废', 'ACCOUNT_CLOSE': '销户缴回注销',
    'COURT_VOID': '法院裁定失效注销', 'OTHER_VOID': '其他经审批作废',
}
HOLDING_STATUS = {'SOLD': '在外未销', 'LOST_HOLD': '挂失止付中', 'VERIFIED': '已核销', 'RETURNED_VOID': '已退回/注销'}

V15_SCHEMA = """
CREATE TABLE IF NOT EXISTS account_media (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id INTEGER NOT NULL,
  media_type TEXT NOT NULL,
  media_no TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'NORMAL',
  issue_date TEXT,
  value_date TEXT,
  rate REAL,
  term_months INTEGER,
  due_date TEXT,
  loss_no TEXT,
  loss_reason TEXT,
  replaced_by_no TEXT,
  pledged INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_am_account ON account_media(account_id, status);
CREATE INDEX IF NOT EXISTS idx_am_loss ON account_media(loss_no);

CREATE TABLE IF NOT EXISTS voucher_customer_holdings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  voucher_no TEXT NOT NULL,
  voucher_type TEXT NOT NULL,
  account_id INTEGER NOT NULL,
  customer_id INTEGER,
  status TEXT NOT NULL DEFAULT 'SOLD',
  prev_status TEXT,
  cancelled_sale INTEGER NOT NULL DEFAULT 0,
  sale_txn_id INTEGER,
  verified_txn_id INTEGER,
  verify_reason TEXT,
  verify_reason_text TEXT,
  ref_biz_no TEXT,
  loss_no TEXT,
  loss_date TEXT,
  face_amount_fen INTEGER NOT NULL DEFAULT 0,
  payee_name TEXT,
  issue_date TEXT,
  judicial_stop INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_vch_no ON voucher_customer_holdings(voucher_no);
CREATE INDEX IF NOT EXISTS idx_vch_acc ON voucher_customer_holdings(account_id, status);
CREATE INDEX IF NOT EXISTS idx_vch_status ON voucher_customer_holdings(voucher_type, status);
CREATE INDEX IF NOT EXISTS idx_vch_loss ON voucher_customer_holdings(loss_no);
CREATE INDEX IF NOT EXISTS idx_vch_sale ON voucher_customer_holdings(sale_txn_id);
CREATE INDEX IF NOT EXISTS idx_vch_ver ON voucher_customer_holdings(verified_txn_id);

CREATE TABLE IF NOT EXISTS off_balance_entries (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  business_date TEXT NOT NULL,
  direction TEXT NOT NULL,
  voucher_type TEXT NOT NULL,
  voucher_name TEXT,
  qty INTEGER NOT NULL,
  unit_price_fen INTEGER NOT NULL DEFAULT 100,
  amount_fen INTEGER NOT NULL,
  teller_id INTEGER,
  branch_id INTEGER,
  ref_txn_id INTEGER,
  ref_type TEXT,
  book TEXT NOT NULL DEFAULT 'TELLER',
  memo TEXT,
  operator_name TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ob_type ON off_balance_entries(voucher_type, direction);
CREATE INDEX IF NOT EXISTS idx_ob_date ON off_balance_entries(business_date);

CREATE TABLE IF NOT EXISTS voucher_loss_records (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  biz_kind TEXT NOT NULL,
  loss_no TEXT NOT NULL,
  account_id INTEGER,
  media_id INTEGER,
  card_id INTEGER,
  voucher_no TEXT,
  media_type TEXT,
  status TEXT NOT NULL DEFAULT 'ACTIVE',
  reason TEXT,
  apply_date TEXT,
  business_date TEXT,
  fee_fen INTEGER NOT NULL DEFAULT 0,
  fee_method TEXT,
  fee_txn_id INTEGER,
  solved_at TEXT,
  solved_txn_id INTEGER,
  channel TEXT DEFAULT 'COUNTER',
  judicial_hold INTEGER NOT NULL DEFAULT 0,
  extra_json TEXT,
  operator_id INTEGER,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_vloss_no ON voucher_loss_records(loss_no);
CREATE INDEX IF NOT EXISTS idx_vloss_card ON voucher_loss_records(card_id, status);
CREATE INDEX IF NOT EXISTS idx_vloss_acc ON voucher_loss_records(account_id, status);

CREATE TABLE IF NOT EXISTS voucher_action_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  action TEXT NOT NULL,
  biz_type TEXT NOT NULL,
  txn_id INTEGER UNIQUE,
  original_txn_id INTEGER,
  account_id INTEGER,
  card_id INTEGER,
  operator_id INTEGER,
  supervisor_id INTEGER,
  business_date TEXT,
  status TEXT NOT NULL DEFAULT 'POSTED',
  detail_json TEXT,
  receipt_json TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_val_action ON voucher_action_logs(action, status);
CREATE INDEX IF NOT EXISTS idx_val_acc ON voucher_action_logs(account_id, id);

CREATE INDEX IF NOT EXISTS idx_cards_pwdlocked ON bank_cards(pwd_locked);
"""

DEFAULT_PARAMS = [
    ('vch_chq_book_qty', '25', '每本支票份数（整数）'),
    ('vch_chq_allow_odd_qty', '0', '是否允许非整本/非标准份数出售（0否1是）'),
    ('vch_chq_cost_per_book', '1.00', '支票工本费单价（元/本）'),
    ('vch_chq_fee_per_book', '1.00', '支票手续费单价（元/本）'),
    ('vch_chq_max_books', '20', '单次出售支票最大本数'),
    ('vch_loss_fee', '10.00', '存折存单挂失手续费默认值（元）'),
    ('vch_cheque_loss_fee', '10.00', '支票挂失手续费默认值（元）'),
    ('vch_media_replace_cost', '5.00', '解挂换发介质工本费（元）'),
    ('vch_cert_change_cost', '2.00', '存单换存单工本费（元）'),
    ('vch_card_change_cost', '10.00', '换借记卡工本费（元）'),
    ('vch_card_loss_fee', '5.00', '银行卡挂失手续费默认值（元）'),
    ('vch_unloss_fee', '0.00', '解挂手续费默认值（元）'),
    ('vch_verify_fee', '0.00', '支票核销手续费（默认0）'),
    ('vch_verify_cancel_fee', '0.00', '取消核销手续费（默认0）'),
    ('vch_loss_replace_days', '0', '挂失后换发等待天数（默认0便于课堂演示，可改为7）'),
    ('vch_card_replace_days', '0', '银行卡挂失补卡等待天数（默认0）'),
    ('vch_password_max_fail', '3', '交易密码连续错误锁定次数'),
    ('vch_off_balance_unit_fen', '100', '重要空白凭证据实假定单价（分/份，默认1元）'),
    ('vch_allow_special_preopen', '0', '特殊审批允许预开户出售支票（默认0严禁）'),
    ('vch_personal_cash_chq', '1', '课程允许个人支票账户购买现金支票（0否1是）'),
    ('vch_cheque_present_days', '10', '支票提示付款期限（天）'),
    ('vch_card_keep_no', '0', '换卡是否允许保号模式（默认0换卡号）'),
    ('vch_allow_cross_day_cancel', '0', '允许跨日取消出售/取消核销（仍需主管授权）'),
]


# ---------------------------------------------------------------- 基础工具
@contextmanager
def _tx(conn):
    outer = conn.in_transaction
    if not outer:
        conn.execute('BEGIN IMMEDIATE')
    try:
        yield
        if not outer:
            conn.execute('COMMIT')
    except Exception:
        if not outer:
            try:
                conn.execute('ROLLBACK')
            except Exception:
                pass
        raise


def _p_int(conn, key, default):
    try:
        return int(float(param(conn, key, str(default))))
    except Exception:
        return int(default)


def _p_fen(conn, key, default_yuan):
    try:
        return int(round(float(param(conn, key, str(default_yuan))) * 100))
    except Exception:
        return int(round(float(default_yuan) * 100))


def _truth(v):
    if isinstance(v, str):
        return v.lower() in ('1', 'true', 'yes', 'on', '是')
    return bool(v)


def _ud(u):
    return dict(u) if u is not None else {}


def _is_teacher(user):
    return _ud(user).get('scope') == 'TEACHER' or _ud(user).get('role') == 'TEACHER'


def _require_view(conn, user):
    if not (_is_teacher(user) or can(conn, user, 'voucher.query') or can(conn, user, 'account.view') or _ud(user).get('role') == 'ADMIN'):
        raise BizError('当前角色无权查看凭证管理台账', 'PERM_DENIED', 403)


def _require_operate(conn, user):
    if _is_teacher(user):
        raise BizError('教师角色在凭证管理中为只读查看，不能提交柜面业务', 'READONLY_ROLE', 403)
    if _ud(user).get('role') in ('ADMIN', 'TELLER', 'TELLER_SUPER', 'ACCOUNTANT', 'ACCOUNTANT_CHIEF'):
        return
    if can(conn, user, 'account.edit') or can(conn, user, 'card.manage') or can(conn, user, 'teller.deposit'):
        return
    raise BizError('当前角色无柜面凭证业务经办权限', 'PERM_DENIED', 403)


def _mask_no(no):
    s = str(no or '')
    if len(s) <= 8:
        return s[:2] + '****' + s[-2:] if len(s) > 4 else '****'
    return s[:4] + ' **** **** ' + s[-4:]


def _mask_cert(no):
    s = str(no or '')
    if len(s) < 7:
        return '****'
    return s[:4] + '*' * max(4, len(s) - 8) + s[-4:]


def _bd(conn, user):
    bid = _ud(user).get('branch_id')
    if bid:
        try:
            bd, status = branch_day(conn, bid)
            return bd or today(), status
        except Exception:
            pass
    return today(), 'CLOSED'


def _dep_subject(a):
    return '201103' if a['category'] == 'CORPORATE' else '201101'


def _check_idem(conn, data, required=False):
    key = (data.get('idem_key') or data.get('request_no') or '').strip()
    if required and not key:
        raise BizError('缺少幂等键 idem_key：请刷新页面重新发起，防止重复提交', 'IDEM_REQUIRED')
    if not key:
        key = 'VM-%s-%s' % (datetime.datetime.now().strftime('%Y%m%d%H%M%S%f'), id(data) % 100000)
    old = conn.execute('SELECT id, txn_no FROM transactions WHERE idem_key=?', (key,)).fetchone()
    if old:
        log = conn.execute('SELECT receipt_json FROM voucher_action_logs WHERE txn_id=?', (old['id'],)).fetchone()
        if log and log['receipt_json']:
            r = json.loads(log['receipt_json'])
            r['idempotent_replay'] = True
            return key, r
        return key, {'ok': True, 'txn_id': old['id'], 'txn_no': old['txn_no'], 'idempotent_replay': True}
    return key, None


def _verify_supervisor(conn, user, data, biz_type, amount_fen=0):
    """敏感逆向交易强制主管授权：授权人必须有权限且不等于经办柜员。"""
    uname = (data.get('supervisor_username') or '').strip()
    pwd = data.get('supervisor_password') or ''
    if not uname or not pwd:
        raise BizError('敏感逆向业务须主管现场授权：请填写主管账号和密码（授权人不能是经办人本人）', 'AUTH_REQUIRED')
    sup = conn.execute('SELECT * FROM users WHERE username=?', (uname,)).fetchone()
    if not sup or sup['status'] != 'ENABLED':
        raise BizError('授权主管不存在或已停用', 'AUTH_INVALID')
    h, _ = db.hash_password(pwd, sup['salt'])
    if h != sup['password_hash']:
        raise BizError('主管密码不正确', 'AUTH_INVALID')
    if sup['id'] == user['id']:
        raise BizError('授权人不能与经办柜员为同一人（双人复核原则）', 'AUTH_SELF')
    proles = conn.execute('SELECT permissions FROM roles WHERE code=?', (sup['role'],)).fetchone()
    p = (proles['permissions'] if proles else '') or ''
    if not (p == '*' or 'auth.approve' in p.split(',') or 'head.*' in p.split(',') or sup['role'] == 'ADMIN'):
        raise BizError('该账号无主管授权权限（需会计主管及以上）', 'AUTH_DENIED')
    cur = conn.execute('INSERT INTO authorizations(biz_type,ref_no,amount_fen,teller_id,supervisor_id,'
                       'supervisor_name,created_at) VALUES(?,?,?,?,?,?,?)',
                       (biz_type, data.get('idem_key') or '', amount_fen, user['id'], sup['id'],
                        sup['real_name'], db.now()))
    audit(conn, user, 'AUTH_GRANT', '%s:%s' % (biz_type, cur.lastrowid),
          '主管 %s 授权逆向凭证业务 %s' % (sup['real_name'], biz_type))
    return sup


def _fee_spec(conn, data, default_fen):
    if data.get('fee_fen') not in (None, ''):
        fee = int(data['fee_fen'])
    elif data.get('fee') not in (None, ''):
        fee = money(data.get('fee'), '费用金额')
    else:
        fee = int(default_fen)
    if fee < 0:
        raise BizError('费用金额不能为负数')
    cost_fen = 0
    if data.get('cost_fen') not in (None, ''):
        cost_fen = int(data['cost_fen'])
    elif data.get('cost') not in (None, ''):
        cost_fen = money(data.get('cost'), '工本费')
    if cost_fen < 0:
        raise BizError('工本费不能为负数')
    method = (data.get('fee_method') or 'ACCOUNT').upper()
    if method not in ('ACCOUNT', 'CASH'):
        raise BizError('收费方式只能是 ACCOUNT（扣客户账）或 CASH（收现金）')
    return cost_fen, fee, cost_fen + fee, method


def _flat_fee(conn, data, default_fen):
    if data.get('fee_fen') not in (None, ''):
        f = int(data['fee_fen'])
    elif data.get('fee') not in (None, ''):
        f = money(data.get('fee'), '费用金额')
    else:
        f = int(default_fen)
    if _truth(data.get('fee_waived')):
        f = 0
    if f < 0:
        raise BizError('费用金额不能为负数')
    method = (data.get('fee_method') or 'ACCOUNT').upper()
    if method not in ('ACCOUNT', 'CASH'):
        raise BizError('收费方式只能是 ACCOUNT（扣客户账）或 CASH（收现金）')
    return f, method


def _charge_fee(conn, user, a, bd, total_fee, method, biz_type, memo):
    """收取工本费/手续费，返回 (会计分录列表, 现金箱id)。fee=0 时不产生空分录。"""
    if total_fee <= 0:
        return [], None
    cb_id = None
    if method == 'ACCOUNT':
        if a['status'] in ('CLOSED', 'DORMANT'):
            raise BizError('账户当前状态（%s）不能扣收费用，可改选现金收费' % a['status'], 'ACC_STATUS')
        if a['balance_fen'] - a['frozen_fen'] < total_fee:
            raise BizError('账户可用余额不足（可用 %s 元，需扣费用 %s 元）；余额为零时可改选现金缴费'
                           % (yuan(a['balance_fen'] - a['frozen_fen']), yuan(total_fee)), 'INSUFFICIENT')
        conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (total_fee, a['id']))
        lines = [(_dep_subject(a), 'DEBIT', total_fee), ('6021', 'CREDIT', total_fee)]
    else:
        cb = require_cashbox(conn, user, bd)
        cb_id = cb['id']
        lines = [('1001', 'DEBIT', total_fee), ('6021', 'CREDIT', total_fee)]
    return lines, cb_id


def _apply_cashbox(conn, user, cb_id, tid, direction, amount_fen, memo):
    if cb_id and amount_fen > 0:
        cb = conn.execute('SELECT * FROM cashboxes WHERE id=?', (cb_id,)).fetchone()
        if cb:
            cashbox_move(conn, user, cb, tid, direction, amount_fen, memo)


def _refund_fee(conn, user, a, bd, total_fee, method, memo):
    """逆向退回费用；现金退款校验现金箱充足。"""
    if total_fee <= 0:
        return [], None
    cb_id = None
    if method == 'ACCOUNT':
        conn.execute('UPDATE accounts SET balance_fen=balance_fen+? WHERE id=?', (total_fee, a['id']))
        lines = [('6021', 'DEBIT', total_fee), (_dep_subject(a), 'CREDIT', total_fee)]
    else:
        cb = require_cashbox(conn, user, bd)
        if cb['balance_fen'] < total_fee:
            raise BizError('现金箱可用现金不足以退回原收费用（需 %s 元）' % yuan(total_fee), 'CASHBOX_INSUFFICIENT')
        cb_id = cb['id']
        lines = [('6021', 'DEBIT', total_fee), ('1001', 'CREDIT', total_fee)]
    return lines, cb_id


def _new_txn(conn, user, bd, ttype, a, amount_fen, fee_fen, memo, idem_key, lines=None,
             related_txn_id=None, supervisor_id=None, principal_ref=None):
    no = txn_no(conn)
    branch_id = _ud(user).get('branch_id') or a['branch_id']
    cur = conn.execute(
        'INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,customer_id,account_id,amount_fen,'
        'fee_fen,business_date,memo,idem_key,channel,supervisor_id,related_txn_id,created_at,posted_at) '
        'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (no, ttype, 'POSTED', branch_id, user['id'], a['customer_id'] if a else None,
         a['id'] if a else None, amount_fen or 0, fee_fen or 0, bd, memo, idem_key, 'COUNTER',
         supervisor_id, related_txn_id, db.now(), db.now()))
    tid = cur.lastrowid
    eid = None
    if lines:
        entry_no, eid = post_entry(conn, user, tid, bd, memo, lines)
        entry_no_out = entry_no
    else:
        entry_no_out = None
    return tid, no, eid, entry_no_out


def _ob_add(conn, user, bd, direction, vtype, qty, ref_txn_id, ref_type, memo, book='TELLER'):
    qty = int(qty)
    if qty <= 0:
        return None
    unit = _p_int(conn, 'vch_off_balance_unit_fen', 100)
    name = conn.execute('SELECT name FROM voucher_types WHERE code=?', (vtype,)).fetchone()
    cur = conn.execute(
        'INSERT INTO off_balance_entries(business_date,direction,voucher_type,voucher_name,qty,unit_price_fen,'
        'amount_fen,teller_id,branch_id,ref_txn_id,ref_type,book,memo,operator_name,created_at) '
        'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (bd, direction, vtype, (name['name'] if name else vtype), qty, unit, qty * unit,
         user['id'], _ud(user).get('branch_id'), ref_txn_id, ref_type, book, memo, _ud(user).get('real_name'), db.now()))
    return {'id': cur.lastrowid, 'direction': direction, 'direction_label': '收入' if direction == 'IN' else '付出',
            'voucher_type': vtype, 'voucher_name': name['name'] if name else vtype, 'qty': qty,
            'unit_price_fen': unit, 'amount_fen': qty * unit, 'book': book, 'memo': memo}


def _save_log(conn, action, biz_type, tid, a, user, bd, detail, receipt, card_id=None, sup_id=None, orig_id=None):
    conn.execute(
        'INSERT INTO voucher_action_logs(action,biz_type,txn_id,original_txn_id,account_id,card_id,operator_id,'
        'supervisor_id,business_date,status,detail_json,receipt_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (action, biz_type, tid, orig_id, a['id'] if a else None, card_id, user['id'], sup_id, bd, 'POSTED',
         json.dumps(detail, ensure_ascii=False), json.dumps(receipt, ensure_ascii=False), db.now()))
    audit(conn, user, 'VCH_' + action, 'vch:%s' % tid, receipt.get('title') or biz_type)
    oplog(conn, user, 'VCH_' + action, 'txn', tid)


def _mark(conn, user, code, msg, ok=True):
    try:
        from .engine import mark_step
        mark_step(conn, user, code, msg, ok=ok)
    except Exception:
        pass


def _mark_success_pack(conn, user, group):
    for code in group:
        _mark(conn, user, code, '凭证管理规范操作完成', True)


def _txno_lines(conn, eid):
    if not eid:
        return []
    return [dict(r) for r in conn.execute(
        'SELECT l.subject_code, s.name AS subject_name, l.direction, l.amount_fen '
        'FROM journal_lines l LEFT JOIN accounting_subjects s ON s.code=l.subject_code '
        'WHERE l.entry_id=? ORDER BY l.id', (eid,)).fetchall()]


# ---------------------------------------------------------------- 数据迁移与种子
def _ensure_column(conn, table, col, ddl):
    cols = [r[1] for r in conn.execute('PRAGMA table_info(%s)' % table).fetchall()]
    if col not in cols:
        conn.execute('ALTER TABLE %s ADD COLUMN %s' % (table, ddl))


def _insert_stock_if_missing(conn, vtype, prefix, start, count, b1):
    existing = {r[0] for r in conn.execute('SELECT voucher_no FROM vouchers WHERE type_code=?', (vtype,)).fetchall()}
    ts = db.now()
    rows = []
    for i in range(start, start + count):
        no = prefix + str(i)
        if no not in existing:
            rows.append((vtype, no, b1, 'STOCK', ts, ts))
    if rows:
        conn.executemany('INSERT OR IGNORE INTO vouchers(type_code,voucher_no,branch_id,status,created_at,updated_at) '
                         'VALUES(?,?,?,?,?,?)', rows)


def ensure_account_media(conn, aid):
    a = conn.execute('SELECT * FROM accounts WHERE id=?', (aid,)).fetchone()
    if not a:
        return None
    row = conn.execute("SELECT * FROM account_media WHERE account_id=? AND status!='VOID' ORDER BY id LIMIT 1",
                       (aid,)).fetchone()
    if row:
        return row['id']
    mt = 'DEPOSIT_CERT' if a['type'] in ('TIME', 'FIXED_TIME') else 'PASSBOOK'
    base = ('CD' if mt == 'DEPOSIT_CERT' else 'PB') + str(a['account_no'])[-12:]
    no, i = base, 1
    while conn.execute('SELECT 1 FROM account_media WHERE media_no=?', (no,)).fetchone():
        i += 1
        no = base + str(i)
    ts = db.now()
    cur = conn.execute(
        'INSERT INTO account_media(account_id,media_type,media_no,status,issue_date,value_date,rate,'
        'term_months,due_date,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
        (aid, mt, no, 'NORMAL', a['open_date'] or today(), a['open_date'] or today(), a['interest_rate'],
         a['term_months'], a['due_date'], ts, ts))
    return cur.lastrowid


def migrate_v15(conn):
    """幂等迁移：主库、新教学库和旧 data/tenants/*.db 通用。"""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bank_cards'").fetchone():
        _ensure_column(conn, 'bank_cards', 'pwd_locked', 'pwd_locked INTEGER NOT NULL DEFAULT 0')
    conn.executescript(V15_SCHEMA)
    conn.execute('UPDATE bank_cards SET pwd_locked=1 WHERE COALESCE(fail_count,0)>=3')
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if 'settlements' in tables:
        _ensure_column(conn, 'settlements', 'voucher_no', 'voucher_no TEXT')
    ts = db.now()
    for code, prefix, seq, name in [
        ('PASSBOOK', 'PB', 1, '活期存折/存折介质'), ('DEP_CERT', 'CD', 1, '定期/储蓄存单介质'),
        ('DEBIT_CARD', '62', 1, '借记卡成品卡（表外库存）')]:
        conn.execute('INSERT OR IGNORE INTO voucher_types(code,name,prefix,price_fen) VALUES(?,?,?,?)',
                     (code, name, prefix, 0))
    for k, v, note in DEFAULT_PARAMS:
        conn.execute('INSERT OR IGNORE INTO params(key,value,description,effective_date,updated_at) VALUES(?,?,?,?,?)',
                     (k, v, note, today(), ts))

    b1 = conn.execute('SELECT id FROM institutions ORDER BY id LIMIT 1').fetchone()
    b1 = b1[0] if b1 else 1
    _insert_stock_if_missing(conn, 'CHQ_CASH', '', 10000001, 200, b1)
    _insert_stock_if_missing(conn, 'CHQ_TRANS', '', 30000001, 200, b1)
    _insert_stock_if_missing(conn, 'PASSBOOK', '', 71000001, 120, b1)
    _insert_stock_if_missing(conn, 'DEP_CERT', '', 72000001, 120, b1)
    # 借记卡实物卡号采用 16 位模拟 BIN，和既有卡号段不重叠
    exist_cards = {r[0] for r in conn.execute('SELECT card_no FROM bank_cards').fetchall()}
    for i in range(1, 301):
        cno = '6217%012d' % (900000000000 + i)
        if cno in exist_cards:
            continue
        if not conn.execute('SELECT 1 FROM vouchers WHERE voucher_no=?', (cno,)).fetchone():
            conn.execute('INSERT INTO vouchers(type_code,voucher_no,branch_id,status,created_at,updated_at) '
                         'VALUES(?,?,?,?,?,?)', ('DEBIT_CARD', cno, b1, 'STOCK', ts, ts))

    # 存量账户默认介质（不从柜员尾箱库存扣减：属于上线前已在外介质）
    for a in conn.execute('SELECT * FROM accounts').fetchall():
        ensure_account_media(conn, a['id'])
    # 修正历史迁移把 FIXED_TIME 自动默认介质生成成存折的情况（仅改系统默认编号 PB+账号后12位，不动实体凭证号）
    for a in conn.execute("SELECT id FROM accounts WHERE type IN ('TIME','FIXED_TIME')").fetchall():
        m = conn.execute("SELECT * FROM account_media WHERE account_id=? AND status!='VOID' ORDER BY id LIMIT 1", (a['id'],)).fetchone()
        if m and m['media_type'] != 'DEPOSIT_CERT' and m['media_no'].startswith('PB'):
            tail = m['media_no'][2:]
            cand = 'CD' + tail
            if tail.isdigit() and len(tail) >= 10 and not conn.execute('SELECT 1 FROM account_media WHERE media_no=?', (cand,)).fetchone():
                conn.execute('UPDATE account_media SET media_type=?,media_no=?,updated_at=? WHERE id=?', ('DEPOSIT_CERT', cand, ts, m['id']))

    # 预开户演示客户（专用于 预开户拦截→激活→继续出售 课堂案例）
    cust = conn.execute("SELECT id FROM customers WHERE code='C900001'").fetchone()
    if not cust:
        cur = conn.execute(
            'INSERT INTO customers(code,type,name,cert_type,cert_no,birth_date,phone,address,occupation,level,risk_level,'
            'status,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            ('C900001', 'PERSONAL', '林预开（预开户演示）', '模拟居民身份证', '110101199905069911', '1999-05-06',
             '13800009001', '模拟地址-教学路900号', '高校教师', '普通', '低', 'NORMAL', None, ts))
        cid = cur.lastrowid
    else:
        cid = cust[0]
    pacc = conn.execute("SELECT id FROM accounts WHERE account_no='629000000000000001'").fetchone()
    if not pacc:
        cur = conn.execute(
            'INSERT INTO accounts(account_no,customer_id,branch_id,type,category,balance_fen,status,interest_rate,'
            'open_date,opened_by,created_at,account_class,seal_no) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
            ('629000000000000001', cid, b1, 'DEMAND_TIME', 'PERSONAL', 0, 'PRE_OPEN',
             float(param(conn, 'demand_rate', '0.0035') or 0.0035), today(), None, ts, 'GENERAL', 'SEAL900001'))
        ensure_account_media(conn, cur.lastrowid)

    # 期初表外库存建账（每个库只做一次）
    marker = conn.execute("SELECT value FROM params WHERE key='vch_m15_opening_seeded'").fetchone()
    if not marker:
        u = conn.execute("SELECT * FROM users WHERE username='admin' LIMIT 1").fetchone()
        ou = {'id': u['id'] if u else 1, 'branch_id': b1, 'real_name': '系统初始化', 'username': 'system'}
        for vt in MANAGED_VT:
            q = conn.execute("SELECT COUNT(*) c FROM vouchers WHERE type_code=? AND status IN ('STOCK','ISSUED')",
                             (vt,)).fetchone()['c']
            if q > 0:
                _ob_add(conn, ou, today(), 'IN', vt, q, None, 'OPENING_V15',
                        'v1.5 上线期初柜员重空库存建账（对应实物未领用库存）')
        conn.execute("INSERT OR IGNORE INTO params(key,value,description) VALUES('vch_m15_opening_seeded','1','v1.5期初表外已建账')")

    # 教师只读凭证查询权限
    trole = conn.execute("SELECT permissions FROM roles WHERE code='TEACHER'").fetchone()
    if trole and 'voucher.query' not in trole['permissions'].split(','):
        conn.execute("UPDATE roles SET permissions=permissions||',voucher.query,voucher.view' WHERE code='TEACHER'")

    # E15–E18 任务模板（v1.6 校准：course/role 写入真实变量；步骤闭环与系统行为一致）
    templates = [
        ('E15', '凭证管理实训：支票出售与取消出售闭环', '凭证与银行卡实训', 'TELLER', 30,
         '完成账户核验、支票出售（工本手续费计收与表外付出自动登记），并在会计主管双人授权下取消出售、核对退费回单与库存退回。',
         [('VM_QUERY', '查询委托账户状态与可售凭证信息', 15), ('CHQ_SELL', '合规出售支票并计收费用', 35),
          ('CHQ_SELL_CANCEL', '主管授权取消出售并收回实物支票', 35), ('VM_RECEIPT', '核对取消出售回单与库存退回', 15)]),
        ('E16', '凭证管理实训：存折存单挂失换发全周期', '凭证与银行卡实训', 'TELLER', 35,
         '演示介质挂失与解挂换发，随后重新查询核对补发介质继承账户要素且余额不重复，核对业务回单。',
         [('MEDIA_LOSS', '身份核验后办理介质挂失', 20), ('MEDIA_UNLOSS_REPLACE', '办理解挂换发并占用尾箱新介质', 35),
          ('MEDIA_INHERIT_CHECK', '换发后查询核对介质继承要素与余额', 25), ('VM_RECEIPT', '核对挂失与换发电子回单', 20)]),
        ('E17', '凭证管理实训：支票挂失止付与核销', '凭证与银行卡实训', 'TELLER', 35,
         '练习支票挂失止付登记，在兑付资格试算中验证挂失支票被拒付拦截，再办理支票核销并核对台账回单。',
         [('CHQ_LOSS', '办理支票挂失止付登记', 25), ('CHQ_STOP_PAY', '通过兑付试算验证挂失支票被拒付拦截', 25),
          ('CHQ_VERIFY', '按状态机完成支票核销或缴回作废', 35), ('VM_RECEIPT', '核对挂失/核销电子回单与台账', 15)]),
        ('E18', '凭证管理实训：银行卡挂失换卡与密码安全', '凭证与银行卡实训', 'TELLER', 35,
         '掌握挂失卡不换号解挂与换卡解挂的边界、强密码规则与授权密码重置，核对卡号脱敏回单且无明文密码。',
         [('CARD_LOSS_V2', '办理银行卡挂失并联动状态', 20), ('CARD_UNLOSS_OR_REPLACE', '按原卡状态选择正确解挂方式', 30),
          ('CARD_PWD_SAFE', '正确完成密码修改、锁定或授权重置', 35), ('VM_RECEIPT', '核对卡号脱敏回单且无明文密码', 15)]),
    ]
    for code, name, course, role, dur, obj, steps in templates:
        conn.execute('INSERT OR IGNORE INTO tasks(code,name,course,role,objective,steps,total_points,published,'
                     'allow_retry,created_by,created_at) VALUES(?,?,?,?,?,?,100,1,1,?,?)',
                     (code, name, course, role, obj,
                      json.dumps([{'code': c, 'title': t, 'weight': w} for c, t, w in steps], ensure_ascii=False), 7, ts))


def migrate_all_tenants():
    """启动时升级已有租户数据库；单库失败只记录日志，不阻断主服务。"""
    import os
    paths = set()
    tdir = os.path.join(db.DATA_DIR, 'tenants')
    if os.path.isdir(tdir):
        for fn in os.listdir(tdir):
            if fn.endswith('.db'):
                paths.add(os.path.join(tdir, fn))
    try:
        c = db.connect(db.DB_PATH)
        for r in c.execute('SELECT db_path FROM tenants').fetchall():
            if r[0] and os.path.exists(r[0]):
                paths.add(r[0])
        c.close()
    except Exception:
        pass
    for p in sorted(paths):
        conn = None
        try:
            conn = db.connect(p)
            migrate_v15(conn)
            from .ux_v16 import migrate_v16
            migrate_v16(conn)
            try:
                from .v17 import migrate_v17
                migrate_v17(conn)
                conn.commit()
            except Exception as _e17:
                try:
                    with open(os.path.join(db.DATA_DIR, 'migrate_v17.log'), 'a', encoding='utf-8') as _f:
                        _f.write('%s %s: %s\n' % (db.now(), p, _e17))
                except Exception:
                    pass
            try:
                from .v18 import migrate_v18
                migrate_v18(conn)
                conn.commit()
            except Exception as _e18:
                try:
                    with open(os.path.join(db.DATA_DIR, 'migrate_v18.log'), 'a', encoding='utf-8') as _f:
                        _f.write('%s %s: %s\n' % (db.now(), p, _e18))
                except Exception:
                    pass
            try:
                from .v19 import migrate_v19
                migrate_v19(conn)
                conn.commit()
            except Exception as _e19:
                try:
                    with open(os.path.join(db.DATA_DIR, 'migrate_v19.log'), 'a', encoding='utf-8') as _f:
                        _f.write('%s %s: %s\n' % (db.now(), p, _e19))
                except Exception:
                    pass
            try:
                from .v20 import migrate_v20
                migrate_v20(conn)
                conn.commit()
            except Exception as _e20:
                try:
                    with open(os.path.join(db.DATA_DIR, 'migrate_v20.log'), 'a', encoding='utf-8') as _f:
                        _f.write('%s %s: %s\n' % (db.now(), p, _e20))
                except Exception:
                    pass
            conn.close()
        except Exception as exc:
            if conn:
                conn.close()
            try:
                with open(os.path.join(db.DATA_DIR, 'migrate_v15.log'), 'a', encoding='utf-8') as f:
                    f.write('%s %s: %s\n' % (db.now(), p, exc))
            except Exception:
                pass


# ---------------------------------------------------------------- 号段工具
def _compress_numbers(nums):
    nums = sorted(set(str(x) for x in nums if x is not None))
    if not nums:
        return ''
    if all(x.isdigit() for x in nums):
        parts = []
        start = prev = int(nums[0])
        width = max(len(x) for x in nums)
        for x in nums[1:]:
            n = int(x)
            if n == prev + 1:
                prev = n
                continue
            parts.append('%0*d' % (width, start) if start == prev else '%0*d-%0*d' % (width, start, width, prev))
            start = prev = n
        parts.append('%0*d' % (width, start) if start == prev else '%0*d-%0*d' % (width, start, width, prev))
        return '、'.join(parts)
    return '、'.join(nums[:20]) + (' 等' if len(nums) > 20 else '')


def _range_values(start_no, end_no):
    s, e = str(start_no or '').strip(), str(end_no or '').strip()
    if not s or not e:
        raise BizError('请填写完整起讫号码（start_no / end_no）')
    if s.isdigit() and e.isdigit():
        i1, i2 = int(s), int(e)
        if i2 < i1:
            raise BizError('讫号不能小于起号')
        if i2 - i1 + 1 > 10000:
            raise BizError('单次号段跨度过大（超过 10000 个号码）')
        w = max(len(s), len(e))
        return [str(i).zfill(w) for i in range(i1, i2 + 1)]
    m1, m2 = re.match(r'^(.*?)(\d+)$', s), re.match(r'^(.*?)(\d+)$', e)
    if not m1 or not m2 or m1.group(1) != m2.group(1):
        raise BizError('起讫号码前缀必须一致且末尾为数字')
    i1, i2 = int(m1.group(2)), int(m2.group(2))
    if i2 < i1 or i2 - i1 + 1 > 10000:
        raise BizError('讫号必须大于起号且单次跨度不超过 10000')
    w = max(len(m1.group(2)), len(m2.group(2)))
    return [m1.group(1) + str(i).zfill(w) for i in range(i1, i2 + 1)]


def _stock_rows_for_range(conn, type_code, start_no, end_no, user):
    targets = _range_values(start_no, end_no)
    tset = set(targets)
    rows = [r for r in conn.execute(
        "SELECT * FROM vouchers WHERE type_code=? AND (voucher_no IN (%s) OR "
        "(voucher_no GLOB '[0-9]*' AND CAST(voucher_no AS INTEGER) IN (%s)))" %
        (','.join('?' * len(targets)), ','.join('?' * len(targets))),
        [type_code] + targets + targets).fetchall()] if targets else []
    # 上面的宽松匹配再按数值/字符串精确收敛，避免前导零重复
    uniq = {}
    for r in rows:
        uniq[str(int(r['voucher_no'])) if r['voucher_no'].isdigit() and targets[0].isdigit()
             else r['voucher_no']] = r
    selected = []
    bad = []
    for t in targets:
        key = str(int(t)) if t.isdigit() else t
        v = uniq.get(key)
        if not v:
            bad.append(t + '(未入库)')
        elif v['status'] not in ('STOCK', 'ISSUED'):
            bad.append('%s(%s)' % (v['voucher_no'], v['status']))
        elif v['status'] == 'ISSUED' and v['holder_id'] != user['id'] and _ud(user).get('role') != 'ADMIN':
            bad.append('%s(非本人领用)' % v['voucher_no'])
        else:
            selected.append(v)
    if bad:
        raise BizError('号段中含不可出售号码：%s' % '、'.join(bad[:12]), 'STOCK_NOT_AVAILABLE')
    selected.sort(key=lambda r: int(r['voucher_no']) if r['voucher_no'].isdigit() else r['voucher_no'])
    # 用号码实际数值验证严格连续无跳号
    if len({v['voucher_no'] for v in selected}) != len(targets):
        raise BizError('号段匹配数量与跨度不一致，请核对起讫号码')
    return selected


def _auto_stock_start(conn, vtype):
    r = conn.execute(
        "SELECT voucher_no FROM vouchers WHERE type_code=? AND status='STOCK' ORDER BY "
        "CASE WHEN voucher_no GLOB '[0-9]*' THEN 0 ELSE 1 END, LENGTH(voucher_no), voucher_no LIMIT 1",
        (vtype,)).fetchone()
    if not r:
        # 机构库存补充（演示环境不足时自动入库一批）
        return _auto_replenish(conn, vtype, None)
    return r['voucher_no']


def _auto_replenish(conn, vtype, branch_id):
    mx = conn.execute("SELECT MAX(CAST(voucher_no AS INTEGER)) m FROM vouchers WHERE type_code=? "
                      "AND voucher_no GLOB '[0-9]*'", (vtype,)).fetchone()['m'] or 10000000
    ts = db.now()
    first = None
    for i in range(1, 201):
        no = str(int(mx) + i)
        if not conn.execute('SELECT 1 FROM vouchers WHERE voucher_no=?', (no,)).fetchone():
            conn.execute('INSERT INTO vouchers(type_code,voucher_no,branch_id,status,created_at,updated_at) '
                         'VALUES(?,?,?,?,?,?)', (vtype, no, branch_id or 1, 'STOCK', ts, ts))
            if first is None:
                first = no
    return first


def _auto_stock_range(conn, vtype, qty, user):
    all_rows = [r for r in conn.execute(
        "SELECT * FROM vouchers WHERE type_code=? AND status IN ('STOCK','ISSUED')",
        (vtype,)).fetchall()
        if not (r['status'] == 'ISSUED' and r['holder_id'] != user['id'])]
    nums = sorted({int(r['voucher_no']) for r in all_rows if r['voucher_no'].isdigit()})
    if len(nums) >= qty:
        nset = set(nums)
        for n in nums:
            if all((n + k) in nset for k in range(qty)):
                w = max(len(r['voucher_no']) for r in all_rows if r['voucher_no'] == str(n)) if str(n) in [r['voucher_no'] for r in all_rows] else len(str(n))
                w = max([len(r['voucher_no']) for r in all_rows if r['voucher_no'].isdigit() and int(r['voucher_no']) == n] or [8])
                s = str(n).zfill(max(8, w))
                e = str(n + qty - 1).zfill(max(8, w))
                return s, e
    # 非数字库存或不足时顺序拼接可用库存
    rows = sorted(all_rows, key=lambda r: r['voucher_no'])[:qty]
    if len(rows) < qty:
        _auto_replenish(conn, vtype, _ud(user).get('branch_id'))
        return _auto_stock_range(conn, vtype, qty, user)
    return rows[0]['voucher_no'], rows[-1]['voucher_no']


# ---------------------------------------------------------------- 账户信息聚合
def _resolve_account(conn, q):
    aid = q.get('account_id')
    ano = (q.get('account_no') or q.get('account') or '').strip()
    cno = (q.get('card_no') or '').strip()
    ccode = (q.get('customer_no') or q.get('customer_code') or '').strip()
    a = None
    if aid:
        a = conn.execute('SELECT * FROM accounts WHERE id=?', (aid,)).fetchone()
    if not a and ano:
        a = conn.execute('SELECT * FROM accounts WHERE account_no=?', (ano,)).fetchone()
    if not a and cno:
        card = conn.execute('SELECT account_id FROM bank_cards WHERE card_no=?', (cno,)).fetchone()
        if card:
            a = conn.execute('SELECT * FROM accounts WHERE id=?', (card['account_id'],)).fetchone()
        else:
            raise BizError('卡号 %s 未绑定本行借记账户' % cno, 'NO_CARD_ACCOUNT', 404)
    if not a and ccode:
        a = conn.execute('SELECT a.* FROM accounts a JOIN customers c ON c.id=a.customer_id WHERE c.code=? '
                         "ORDER BY CASE a.status WHEN 'NORMAL' THEN 0 ELSE 1 END, a.id LIMIT 1", (ccode,)).fetchone()
    if not a:
        raise BizError('未找到对应账户（可输入账号、卡号、客户号，或从右侧示例账户载入）', 'NO_ACCOUNT', 404)
    return a


def _customer_cheque_summary(conn, aid):
    rows = [dict(r) for r in conn.execute(
        'SELECT * FROM voucher_customer_holdings WHERE account_id=? ORDER BY voucher_no', (aid,)).fetchall()]
    by_type = {}
    for vt, label in CHQ_TYPES.items():
        sub = [r for r in rows if r['voucher_type'] == vt]
        nums = lambda pred: [r['voucher_no'] for r in sub if pred(r)]
        sold = [r for r in sub if r['sale_txn_id'] is not None]
        cancel_cnt = sum(1 for r in sub if r['cancelled_sale'])
        pay_cnt = sum(1 for r in sub if r['status'] == 'VERIFIED' and r['verify_reason'] == 'PAYMENT')
        void_cnt = sum(1 for r in sub if r['status'] == 'VERIFIED' and r['verify_reason'] != 'PAYMENT')
        out_nums = nums(lambda r: r['status'] in ('SOLD', 'LOST_HOLD'))
        lost_nums = nums(lambda r: r['status'] == 'LOST_HOLD')
        by_type[vt] = {
            'type_name': label, 'cum_sold': len(sold), 'cancel_return': cancel_cnt,
            'verified_payment': pay_cnt, 'voided': void_cnt, 'outstanding': len(out_nums),
            'lost_hold': len(lost_nums), 'outstanding_ranges': _compress_numbers(out_nums),
            'lost_ranges': _compress_numbers(lost_nums),
            'balance_check': len(out_nums) == (len(sold) - cancel_cnt - pay_cnt - void_cnt),
        }
    return by_type


def stock_suggestion(conn, vtype, qty):
    s, e = _auto_stock_range(conn, vtype, qty, {'id': -1, 'branch_id': 1})
    return {'start_no': s, 'end_no': e}


def account_info(conn, user, q, mark=True):
    _require_view(conn, user)
    a = _resolve_account(conn, q)
    d = dict(a)
    cust = conn.execute('SELECT * FROM customers WHERE id=?', (a['customer_id'],)).fetchone()
    d.update({
        'account_id': a['id'], 'customer_name': cust['name'] if cust else '',
        'customer_code': cust['code'] if cust else '', 'customer_type': cust['type'] if cust else '',
        'cert_type': cust['cert_type'] if cust else '', 'cert_no_masked': _mask_cert(cust['cert_no'] if cust else ''),
        'risk_level': cust['risk_level'] if cust else '', 'kyc_level': cust['level'] if (cust and 'level' in cust.keys()) else '',
        'balance': yuan(a['balance_fen']), 'frozen': yuan(a['frozen_fen']),
        'available': yuan(a['balance_fen'] - a['frozen_fen']), 'frozen_fen': a['frozen_fen'],
        'balance_fen': a['balance_fen'],
        'value_date': a['open_date'], 'rate_percent': round((a['interest_rate'] or 0) * 100, 4),
        'status_label': '预开户（未激活）' if a['status'] == 'PRE_OPEN' else {
            'NORMAL': '正常', 'FROZEN': '冻结', 'DORMANT': '久悬未激活', 'CLOSED': '已销户',
        }.get(a['status'], a['status']),
        'type_label': {'DEMAND_TIME': '活期/定活两便', 'CORP_DEMAND': '单位活期存款', 'TIME': '整存整取定期', 'FIXED_TIME': '整存整取定期'}.get(a['type'], a['type']),
        'class_label': {'BASIC': '基本存款账户', 'GENERAL': '一般存款账户', 'SPECIAL': '专用存款账户',
                        'TEMPORARY': '临时存款账户'}.get(a['account_class'] or 'GENERAL', '个人结算账户'),
    })
    d['media'] = [dict(r) | {'media_type_label': MEDIA_TYPES.get(r['media_type'], r['media_type']),
                             'status_label': MEDIA_STATUS.get(r['status'], r['status'])}
                  for r in conn.execute('SELECT * FROM account_media WHERE account_id=? ORDER BY '
                                        "CASE status WHEN 'NORMAL' THEN 0 WHEN 'LOST' THEN 1 ELSE 2 END, id DESC",
                                        (a['id'],)).fetchall()]
    cards = []
    for r in conn.execute('SELECT * FROM bank_cards WHERE account_id=? ORDER BY id DESC', (a['id'],)).fetchall():
        cd = dict(r)
        cd.pop('pwd_hash', None)
        cd['card_masked'] = _mask_no(cd['card_no'])
        cd['pwd_locked'] = bool(cd.get('pwd_locked'))
        cd['status_label'] = {'NORMAL': '正常', 'INACTIVE': '未激活', 'LOST': '已挂失', 'FROZEN': '冻结',
                              'CANCELLED': '已作废/销卡'}.get(cd['status'], cd['status'])
        cards.append(cd)
    d['cards'] = cards
    active_cards = [c for c in cards if c['status'] not in ('CANCELLED',)]
    d['active_card'] = next((c for c in active_cards if c['status'] == 'NORMAL'), active_cards[0] if active_cards else None)
    d['current_media'] = next((m for m in d['media'] if m['status'] != 'VOID'), None)
    d['cheque_summary'] = _customer_cheque_summary(conn, a['id'])
    d['losses'] = [dict(r) for r in conn.execute(
        'SELECT * FROM voucher_loss_records WHERE account_id=? ORDER BY id DESC LIMIT 20', (a['id'],)).fetchall()]
    per_book = _p_int(conn, 'vch_chq_book_qty', 25)
    max_books = _p_int(conn, 'vch_chq_max_books', 20)
    d['cheque_params'] = {
        'per_book': per_book, 'max_books': max_books, 'allow_odd': bool(_p_int(conn, 'vch_chq_allow_odd_qty', 0)),
        'cost_per_book': yuan(_p_fen(conn, 'vch_chq_cost_per_book', '1.00')),
        'fee_per_book': yuan(_p_fen(conn, 'vch_chq_fee_per_book', '1.00')),
        'loss_fee': yuan(_p_fen(conn, 'vch_cheque_loss_fee', '10.00')),
        'media_loss_fee': yuan(_p_fen(conn, 'vch_loss_fee', '10.00')),
        'media_replace_cost': yuan(_p_fen(conn, 'vch_media_replace_cost', '5.00')),
        'cert_change_cost': yuan(_p_fen(conn, 'vch_cert_change_cost', '2.00')),
        'card_change_cost': yuan(_p_fen(conn, 'vch_card_change_cost', '10.00')),
        'card_loss_fee': yuan(_p_fen(conn, 'vch_card_loss_fee', '5.00')),
    }
    d['stock_suggestions'] = {}
    for vt in CHQ_TYPES:
        s, e = _auto_stock_range(conn, vt, per_book, user)
        d['stock_suggestions'][vt] = {'start_no': s, 'end_no': e, 'qty': per_book}
    # 最近可取消/可撤销流水（供下拉选择）
    d['sell_history'] = [dict(r) | {'amount': yuan(r['amount_fen']), 'fee': yuan(r['fee_fen'])} for r in conn.execute(
        "SELECT id,txn_no,type,status,business_date,fee_fen,amount_fen,created_at FROM transactions "
        "WHERE account_id=? AND type IN ('VCH_CHQ_SELL','VCH_CHQ_SELL_CANCEL') ORDER BY id DESC LIMIT 12",
        (a['id'],)).fetchall()]
    d['verify_history'] = [dict(r) | {'fee': yuan(r['fee_fen'])} for r in conn.execute(
        "SELECT id,txn_no,type,status,business_date,fee_fen,created_at FROM transactions "
        "WHERE account_id=? AND type='VCH_CHQ_VERIFY' ORDER BY id DESC LIMIT 12", (a['id'],)).fetchall()]
    # 不暴露内部时间戳字段之外的敏感信息
    if mark:
        _mark(conn, user, 'VM_QUERY', '完成凭证管理账户及客户信息查询', True)
        # v1.6：E16 第 3 步要求换发完成后的“重新查询核对”，防止换发前提前点查询白捡分
        replaced = conn.execute("SELECT 1 FROM task_step_logs WHERE step_code='MEDIA_UNLOSS_REPLACE' AND ok=1 "
                                "AND assignment_id IN (SELECT id FROM task_assignments WHERE student_id=? "
                                "AND status IN ('IN_PROGRESS','SUBMITTED')) LIMIT 1",
                                (user['id'],)).fetchone()
        if replaced:
            _mark(conn, user, 'MEDIA_INHERIT_CHECK', '换发后重新查询核对介质要素继承与余额未翻倍', True)
    return d


def account_list(conn, user, q=None):
    _require_view(conn, user)
    kw = (q or '').strip()
    w, args = '1=1', []
    if kw:
        w = '(a.account_no LIKE ? OR c.name LIKE ? OR c.code LIKE ?)'
        args = ['%%%s%%' % kw] * 3
    # 简单稳定排序：预开户示例置顶，其余按 id
    sql = ('SELECT a.id account_id,a.account_no,a.category,a.type,a.account_class,a.status,a.balance_fen,'
           'c.name customer_name,c.code customer_code FROM accounts a LEFT JOIN customers c ON c.id=a.customer_id '
           'WHERE ' + w + " ORDER BY CASE a.account_no WHEN '629000000000000001' THEN 0 ELSE 1 END, a.id LIMIT 50")
    rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
    for r in rows:
        r['balance'] = yuan(r['balance_fen'])
        r['status_label'] = '预开户（未激活）' if r['status'] == 'PRE_OPEN' else {
            'NORMAL': '正常', 'FROZEN': '冻结', 'DORMANT': '久悬', 'CLOSED': '销户'}.get(r['status'], r['status'])
    # 附上各类型代表账户方便一键演示
    features = []
    for label, cond in [
        ('预开户演示（先激活再出售）', "a.status='PRE_OPEN'"),
        ('个人活期户（余额充足）', "a.category='PERSONAL' AND a.status='NORMAL' AND a.balance_fen>10000000"),
        ('对公基本户（可买现金支票）', "a.category='CORPORATE' AND a.account_class='BASIC' AND a.status='NORMAL'"),
        ('定期存单户（可换存单）', "a.type IN ('TIME','FIXED_TIME') AND a.status='NORMAL'"),
    ]:
        r = conn.execute('SELECT a.account_no FROM accounts a WHERE ' + cond + ' ORDER BY a.id LIMIT 1').fetchone()
        if r:
            features.append({'label': label, 'account_no': r['account_no']})
    return {'items': rows, 'features': features}


# ---------------------------------------------------------------- 账户激活与介质管理
def account_activate(conn, user, data):
    _require_operate(conn, user)
    key, replay = _check_idem(conn, data)
    if replay:
        return replay
    with _tx(conn):
        a = _resolve_account(conn, data)
        bd, _ = _bd(conn, user)
        if a['status'] != 'PRE_OPEN':
            raise BizError('该账户当前状态为 %s，不是预开户（PRE_OPEN），无需激活' % a['status'], 'NOT_PREOPEN')
        conn.execute("UPDATE accounts SET status='NORMAL' WHERE id=?", (a['id'],))
        conn.execute('INSERT INTO account_status_log(account_id,old_status,new_status,reason,operator_id,created_at) '
                     "VALUES(?,?,?,?,?,?)", (a['id'], 'PRE_OPEN', 'NORMAL', data.get('reason') or '预开户审核激活', user['id'], db.now()))
        memo = '预开户账户激活（账号 %s）' % a['account_no']
        tid, tno, _, _ = _new_txn(conn, user, bd, 'ACCOUNT_ACTIVATE', a, 0, 0, memo, key)
        r = {'ok': True, 'receipt_no': 'ACT-%s' % tno[-8:], 'title': '预开户账户激活回单', 'action': 'ACCOUNT_ACTIVATE',
             'action_label': '预开户账户激活', 'txn_id': tid, 'txn_no': tno, 'business_date': bd,
             'account_no': a['account_no'], 'account_status': 'NORMAL', 'status_label': '正常',
             'message': '预开户已正式激活，可继续办理支票出售等柜面业务', 'fee': '0.00', 'fee_total': '0.00',
             'journal_lines': [], 'off_balance': [], 'teller_name': user['real_name'], 'receipt_stamp': '模拟教学专用'}
        _save_log(conn, 'ACCOUNT_ACTIVATE', 'ACCOUNT', tid, a, user, bd, {'idem_key': key}, r)
        _mark(conn, user, 'PREOPEN_ACTIVATE', '预开户账户已激活', True)
        return r


def _get_media(conn, user, data, a):
    mid, mno = data.get('media_id'), (data.get('media_no') or '').strip()
    m = None
    if mid:
        m = conn.execute('SELECT * FROM account_media WHERE id=? AND account_id=?', (mid, a['id'])).fetchone()
    elif mno:
        m = conn.execute('SELECT * FROM account_media WHERE media_no=? AND account_id=?', (mno, a['id'])).fetchone()
    if not m:
        mt = (data.get('media_type') or '').strip()
        m = conn.execute("SELECT * FROM account_media WHERE account_id=? AND status!='VOID' "
                         + ('AND media_type=? ' if mt else '') + 'ORDER BY id LIMIT 1',
                         (a['id'], mt) if mt else (a['id'],)).fetchone()
    if not m:
        raise BizError('未找到该账户对应的存折/存单介质，请核对介质号码', 'NO_MEDIA', 404)
    return m


def _consume_media_stock(conn, user, mtype, preferred_no, txn_teller):
    vtype = MEDIA_VT.get(mtype, 'PASSBOOK')
    if preferred_no:
        v = conn.execute('SELECT * FROM vouchers WHERE voucher_no=?', (preferred_no,)).fetchone()
        if not v or v['type_code'] != vtype:
            raise BizError('新介质号码 %s 不在尾箱%s库存中' % (preferred_no, MEDIA_TYPES.get(mtype, mtype)), 'NO_MEDIA_STOCK')
        rows = [v]
    else:
        rows = conn.execute(
            "SELECT * FROM vouchers WHERE type_code=? AND status IN ('STOCK','ISSUED') ORDER BY "
            "CASE WHEN status='STOCK' THEN 0 ELSE 1 END, LENGTH(voucher_no), voucher_no",
            (vtype,)).fetchall()
        rows = [r for r in rows if r['status'] == 'STOCK' or r['holder_id'] == user['id']]
        if not rows:
            raise BizError('本柜员尾箱暂无可用%s库存，请先领用重空' % MEDIA_TYPES.get(mtype, mtype), 'NO_MEDIA_STOCK')
        rows = rows[:1]
    v = rows[0]
    if v['status'] not in ('STOCK', 'ISSUED') or (v['status'] == 'ISSUED' and v['holder_id'] != user['id']):
        raise BizError('所选新介质号码 %s 当前不可用（状态 %s）' % (v['voucher_no'], v['status']), 'MEDIA_STOCK_BUSY')
    return v


def media_action(conn, user, data):
    _require_operate(conn, user)
    act = (data.get('action') or '').strip().upper()
    if act not in MEDIA_ACTION_LABEL:
        raise BizError('不支持的介质操作类型：%s' % act)
    key, replay = _check_idem(conn, data)
    if replay:
        return replay
    try:
        with _tx(conn):
            a = _resolve_account(conn, data)
            bd, day_status = _bd(conn, user)
            fees_lines, cb_id = [], None
            ob_rows, items, notes = [], [], []
            inherit = {}
            extra_fee = 0
            if act == 'LOSS':
                if a['status'] in ('CLOSED', 'DORMANT'):
                    raise BizError('账户状态为 %s，不允许办理介质挂失' % a['status'], 'ACC_STATUS')
                if not _truth(data.get('id_verified')):
                    raise BizError('介质挂失前必须核验客户本人有效证件（请勾选“已核验客户身份证件”）', 'ID_REQUIRED')
                if _truth(data.get('is_proxy')) and (not data.get('proxy_cert_no') or not _truth(data.get('proxy_letter_confirmed'))):
                    raise BizError('代办挂失须登记代理人证件号并确认已提交授权委托书', 'PROXY_DOC_REQUIRED')
                m = _get_media(conn, user, data, a)
                if m['status'] == 'LOST':
                    raise BizError('该介质（%s）已处于挂失状态，不可重复挂失' % m['media_no'], 'DUP_LOSS')
                if m['status'] != 'NORMAL':
                    raise BizError('当前介质状态（%s）不能办理挂失' % MEDIA_STATUS.get(m['status'], m['status']), 'MEDIA_STATUS')
                default_fee = _p_fen(conn, 'vch_loss_fee', '10.00')
                total_charge, method = _flat_fee(conn, data, default_fee)
                fee_lines, cb_id = _charge_fee(conn, user, a, bd, total_charge, method, 'MEDIA_LOSS', '存折存单挂失手续费')
                fees_lines = fee_lines
                loss_no = next_no(conn, 'voucher_loss_records', 'loss_no', 'GS', 8)
                scope = (data.get('loss_scope') or data.get('scope') or 'MEDIA').upper()
                linked_pwd = False
                if scope == 'MEDIA_AND_PASSWORD':
                    conn.execute('UPDATE bank_cards SET pwd_locked=1 WHERE account_id=? AND status!=? ',
                                 (a['id'], 'CANCELLED'))
                    linked_pwd = True
                    notes.append('已按客户选择同步锁定本账户借记卡交易密码（需另行密码重置解除）')
                cur = conn.execute(
                    'INSERT INTO voucher_loss_records(biz_kind,loss_no,account_id,media_id,voucher_no,media_type,status,'
                    'reason,apply_date,business_date,fee_fen,fee_method,channel,extra_json,operator_id,created_at,updated_at) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    ('MEDIA', loss_no, a['id'], m['id'], m['media_no'], m['media_type'], 'ACTIVE',
                     data.get('reason') or '客户遗失介质', bd, bd, total_charge, method, data.get('channel') or 'COUNTER',
                     json.dumps({'id_verified': True, 'is_proxy': _truth(data.get('is_proxy')),
                                 'loss_scope': scope, 'linked_password_lock': linked_pwd}, ensure_ascii=False),
                     user['id'], db.now(), db.now()))
                lr_id = cur.lastrowid
                conn.execute("UPDATE account_media SET status='LOST',loss_no=?,loss_reason=?,updated_at=? WHERE id=?",
                             (loss_no, data.get('reason') or '客户遗失', db.now(), m['id']))
                tid, tno, eid, eno = _new_txn(conn, user, bd, 'VCH_MEDIA_LOSS', a, 0, total_charge,
                                              '%s挂失（%s）' % (MEDIA_TYPES.get(m['media_type'], m['media_type']), loss_no),
                                              key, fee_lines)
                _apply_cashbox(conn, user, cb_id, tid, 'IN', total_charge, '介质挂失手续费')
                conn.execute('UPDATE voucher_loss_records SET fee_txn_id=? WHERE id=?', (tid, lr_id))
                items = [{'old_media_no': m['media_no'], 'media_type': m['media_type'],
                          'media_type_label': MEDIA_TYPES.get(m['media_type'], m['media_type']), 'status': 'LOST',
                          'loss_no': loss_no}]
                detail = {'loss_no': loss_no, 'media_no': m['media_no'], 'old_media_id': m['id'],
                          'fee_fen': total_charge, 'fee_method': method, 'idem_key': key}
                _mark_success_pack(conn, user, ['MEDIA_LOSS'])
                title = '介质挂失止付回单'

            else:
                # 三类涉及原挂失记录或换发介质的操作
                if act in ('UNLOSS_KEEP', 'UNLOSS_REPLACE'):
                    lno = (data.get('loss_no') or '').strip()
                    m = _get_media(conn, user, data, a)
                    lr = None
                    if lno:
                        lr = conn.execute("SELECT * FROM voucher_loss_records WHERE loss_no=? AND biz_kind='MEDIA' "
                                          'ORDER BY id DESC LIMIT 1', (lno,)).fetchone()
                    if not lr and m:
                        lr = conn.execute("SELECT * FROM voucher_loss_records WHERE media_id=? AND biz_kind='MEDIA' "
                                          "AND status='ACTIVE' ORDER BY id DESC LIMIT 1", (m['id'],)).fetchone()
                    if lno and lr and data.get('media_no') and lr['media_id'] and lr['media_id'] != m['id']:
                        raise BizError('挂失编号与原介质号码不匹配，请核对后重试', 'LOSS_MEDIA_MISMATCH')
                    if not lr or lr['status'] != 'ACTIVE':
                        raise BizError('未找到对应有效（未解除）的介质挂失记录；已解挂或已换发的记录不能重复使用', 'LOSS_NOT_ACTIVE')
                    m = conn.execute('SELECT * FROM account_media WHERE id=?', (lr['media_id'],)).fetchone()
                    if m['status'] != 'LOST':
                        raise BizError('原介质当前状态不是“挂失中”，不能办理解挂', 'MEDIA_NOT_LOST')
                    if act == 'UNLOSS_KEEP':
                        fee_fen_default = _p_fen(conn, 'vch_unloss_fee', '0.00')
                        total_charge, method = _flat_fee(conn, data, fee_fen_default)
                        fee_lines, cb_id = _charge_fee(conn, user, a, bd, total_charge, method, 'MEDIA_UNLOSS_KEEP', '解挂手续费')
                        conn.execute("UPDATE account_media SET status='NORMAL',loss_no=NULL,loss_reason=NULL,updated_at=? WHERE id=?",
                                     (db.now(), m['id']))
                        conn.execute("UPDATE voucher_loss_records SET status='UNLOSS_KEEP',solved_at=?,updated_at=? WHERE id=?",
                                     (db.now(), db.now(), lr['id']))
                        # 密码联动锁不自动解除，须单独验证身份办理密码重置
                        notes.append('仅解除该介质挂失；若账户存在司法冻结，冻结继续有效')
                        if a['status'] == 'FROZEN':
                            notes.append('提示：账户当前仍为冻结状态，本次解挂不影响冻结措施')
                        items = [{'old_media_no': m['media_no'], 'media_no': m['media_no'],
                                  'media_type_label': MEDIA_TYPES.get(m['media_type'], m['media_type']), 'status': 'NORMAL'}]
                        detail = {'loss_no': lr['loss_no'], 'media_no': m['media_no'], 'fee_fen': total_charge,
                                  'fee_method': method, 'idem_key': key}
                        _mark_success_pack(conn, user, ['MEDIA_UNLOSS_KEEP'])
                        title = '解挂保留原介质回单'
                    else:
                        apply_d = datetime.date.fromisoformat(lr['apply_date'] or bd)
                        days_wait = _p_int(conn, 'vch_loss_replace_days', 0)
                        elapsed = (datetime.date.fromisoformat(bd) - apply_d).days
                        if elapsed < days_wait:
                            raise BizError('挂失未满规定等待期（需满 %d 天，已 %d 天，还差 %d 天）；紧急情况请走特殊审批'
                                           % (days_wait, max(0, elapsed), days_wait - elapsed), 'WAIT_DAYS')
                        nv = _consume_media_stock(conn, user, m['media_type'],
                                                  (data.get('new_media_no') or '').strip(), user['id'])
                        total_charge_default = _p_fen(conn, 'vch_media_replace_cost', '5.00')
                        total_charge, method = _flat_fee(conn, data, total_charge_default)
                        fee_lines, cb_id = _charge_fee(conn, user, a, bd, total_charge, method, 'MEDIA_UNLOSS_REPLACE', '介质换发工本费')
                        inherit = {'value_date': m['value_date'] or a['open_date'], 'rate': m['rate'] if m['rate'] is not None else a['interest_rate'],
                                   'due_date': m['due_date'] if m['due_date'] is not None else a['due_date'],
                                   'term_months': m['term_months'] if m['term_months'] is not None else a['term_months'],
                                   'interest_rate': a['interest_rate'], 'open_date': a['open_date'],
                                   'balance_before_fen': a['balance_fen'], 'new_media_type': m['media_type']}
                        conn.execute("UPDATE account_media SET status='VOID',replaced_by_no=?,loss_reason='解挂换发作废',updated_at=? WHERE id=?",
                                     (nv['voucher_no'], db.now(), m['id']))
                        ts = db.now()
                        cur = conn.execute(
                            'INSERT INTO account_media(account_id,media_type,media_no,status,issue_date,value_date,rate,'
                            'term_months,due_date,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                            (a['id'], m['media_type'], nv['voucher_no'], 'NORMAL', bd, inherit['value_date'],
                             inherit['rate'], inherit['term_months'], inherit['due_date'], ts, ts))
                        new_mid = cur.lastrowid
                        conn.execute("UPDATE voucher_loss_records SET status='REPLACED',solved_at=?,updated_at=? WHERE id=?",
                                     (ts, db.now(), lr['id']))
                        # 暂定新介质类型相同；分录后统一补写流水关联
                        items = [{'old_media_no': m['media_no'], 'media_no': nv['voucher_no'],
                                  'media_type_label': MEDIA_TYPES.get(m['media_type'], m['media_type']), 'status': 'NORMAL'}]
                        ob_rows_meta = ('OUT', nv['type_code'], 1, '解挂换发付出新介质')
                        detail = {'loss_no': lr['loss_no'], 'old_media_no': m['media_no'], 'new_media_no': nv['voucher_no'],
                                  'new_media_id': new_mid, 'fee_fen': total_charge, 'fee_method': method, 'inherit': inherit,
                                  'idem_key': key}
                        _mark_success_pack(conn, user, ['MEDIA_UNLOSS_REPLACE'])
                        title = '解挂换发新介质回单'
                        new_stock_no = nv['voucher_no']
                        consume_vtype = nv['type_code']
                else:
                    # CHANGE_CERT
                    m = _get_media(conn, user, data, a)
                    if m['media_type'] not in ('DEPOSIT_CERT', 'SAVING_CERT'):
                        raise BizError('换存单业务仅适用于定期存单/储蓄存单介质；存折请使用解挂换发或对应业务', 'MEDIA_TYPE_MISMATCH')
                    if m['status'] != 'NORMAL':
                        raise BizError('只有状态正常的存单可以换发，当前状态：%s' % MEDIA_STATUS.get(m['status'], m['status']), 'MEDIA_STATUS')
                    if m['pledged']:
                        raise BizError('该存单已办理质押登记，质押期间禁止换发存单（防止质押物脱保）', 'MEDIA_PLEDGED')
                    reason = (data.get('change_reason') or data.get('reason') or '').strip()
                    if not reason:
                        raise BizError('请选择或填写换存单原因（如破损换发、票面信息不清等）', 'REASON_REQUIRED')
                    nv = _consume_media_stock(conn, user, m['media_type'],
                                              (data.get('new_media_no') or '').strip(), user['id'])
                    default_charge = _p_fen(conn, 'vch_cert_change_cost', '2.00')
                    total_charge, method = _flat_fee(conn, data, default_charge)
                    fee_lines, cb_id = _charge_fee(conn, user, a, bd, total_charge, method, 'CHANGE_CERT', '存单换发工本费')
                    inherit = {'value_date': m['value_date'] or a['open_date'], 'rate': m['rate'] if m['rate'] is not None else a['interest_rate'],
                               'due_date': m['due_date'] if m['due_date'] is not None else a['due_date'],
                               'term_months': m['term_months'] if m['term_months'] is not None else a['term_months'],
                               'interest_rate': a['interest_rate'], 'open_date': a['open_date'],
                               'balance_before_fen': a['balance_fen'], 'new_media_type': m['media_type']}
                    ts = db.now()
                    conn.execute("UPDATE account_media SET status='VOID',replaced_by_no=?,loss_reason=?,updated_at=? WHERE id=?",
                                 (nv['voucher_no'], '换存单作废：' + reason, ts, m['id']))
                    cur = conn.execute(
                        'INSERT INTO account_media(account_id,media_type,media_no,status,issue_date,value_date,rate,'
                        'term_months,due_date,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                        (a['id'], m['media_type'], nv['voucher_no'], 'NORMAL', bd, inherit['value_date'],
                         inherit['rate'], inherit['term_months'], inherit['due_date'], ts, ts))
                    new_mid = cur.lastrowid
                    items = [{'old_media_no': m['media_no'], 'media_no': nv['voucher_no'],
                              'media_type_label': MEDIA_TYPES.get(m['media_type'], m['media_type']), 'status': 'NORMAL'}]
                    detail = {'change_reason': reason, 'old_media_no': m['media_no'], 'new_media_no': nv['voucher_no'],
                              'new_media_id': new_mid, 'fee_fen': total_charge, 'fee_method': method, 'inherit': inherit,
                              'idem_key': key}
                    _mark_success_pack(conn, user, ['CERT_CHANGE', 'MEDIA_INHERIT_CHECK'])
                    title = '定期存单换发回单'
                    new_stock_no = nv['voucher_no']
                    consume_vtype = nv['type_code']
                    ob_rows_meta = ('OUT', nv['type_code'], 1, '换存单付出新介质')

            tid, tno, eid, eno = None, None, None, None
            # 除挂失外上面只算好了费用与状态，这里统一落流水和分录（挂失分支已建流水则跳过重复创建）
            if act == 'LOSS':
                pass
            else:
                total_charge = detail['fee_fen']
                tlabel = MEDIA_ACTION_LABEL[act]
                tid, tno, eid, eno = _new_txn(conn, user, bd, 'VCH_' + act, a, 0, total_charge,
                                              '%s（%s）' % (tlabel, a['account_no']), key, fee_lines)
                _apply_cashbox(conn, user, cb_id, tid, 'IN', total_charge, tlabel)
                if act in ('UNLOSS_REPLACE', 'CHANGE_CERT'):
                    conn.execute('UPDATE vouchers SET status="USED",used_by=?,txn_id=?,updated_at=? WHERE voucher_no=?',
                                 (user['id'], tid, db.now(), new_stock_no))
                    ob_rows.append(_ob_add(conn, user, bd, 'OUT', consume_vtype, 1, tid, act,
                                           consume_vtype and detail.get('change_reason') or tlabel))
                if 'lr' in locals() and lr is not None:
                    conn.execute('UPDATE voucher_loss_records SET solved_txn_id=? WHERE id=?',
                                 (tid, lr['id']))
            # 挂失分支流水在分支内已创建，其他分支在此统一补齐回单并写日志
            if act != 'LOSS':
                pass
            lines_out = _txno_lines(conn, eid)
            ob_rows = [x for x in ob_rows if x]
            snap = conn.execute('SELECT balance_fen FROM accounts WHERE id=?', (a['id'],)).fetchone()['balance_fen']
            fee_change = detail['fee_fen'] if detail.get('fee_method') == 'ACCOUNT' and act != 'UNLOSS_KEEP' else (
                -detail['fee_fen'] if detail.get('fee_method') == 'ACCOUNT' else 0)
            r = {
                'ok': True, 'receipt_no': 'MJ-%s' % (tno[-8:] if tno else str(tid)),
                'title': title, 'action': act, 'action_label': MEDIA_ACTION_LABEL[act], 'biz_category': '存折存单管理',
                'txn_id': tid, 'txn_no': tno, 'entry_no': eno, 'business_date': bd, 'day_status': day_status,
                'branch_id': _ud(user).get('branch_id'), 'teller_id': user['id'], 'teller_name': user['real_name'],
                'teller_no': _ud(user).get('teller_no'), 'account_no': a['account_no'], 'account_id': a['id'],
                'customer_name': a and conn.execute('SELECT name FROM customers WHERE id=?', (a['customer_id'],)).fetchone()[0],
                'cost': yuan(0), 'fee': yuan(detail['fee_fen']), 'fee_total': yuan(detail['fee_fen']),
                'fee_method': detail.get('fee_method'), 'fee_method_label': '现金缴费' if detail.get('fee_method') == 'CASH' else '账户扣款',
                'items': items, 'voucher_nos': [x.get('media_no') for x in items], 'qty': 1,
                'journal_lines': lines_out, 'journal_summary': '借方合计=贷方合计=%s 元' % yuan(sum(x['amount_fen'] for x in lines_out if x['direction'] == 'DEBIT')),
                'off_balance': ob_rows, 'inherit': inherit, 'notes': notes + ['介质换发/补发只改变介质载体，账户余额、利率、起息日、到期日保持不变'],
                'balance_after': yuan(snap), 'message': '业务已入账并同步更新介质与挂失台账', 'receipt_stamp': '模拟教学专用',
            }
            _save_log(conn, act, 'MEDIA', tid, a, user, bd, detail, r)
            _mark(conn, user, 'VM_RECEIPT', '已生成介质业务回单', True)
            return r
    except BizError as e:
        if act == 'LOSS':
            _mark(conn, user, 'MEDIA_LOSS', e.message, False)
        return _reraise(e)


def _reraise(e):
    raise e


# ---------------------------------------------------------------- 支票六种状态机
def _latest_holdings(conn, numbers, account_id=None):
    """按 voucher_no 取最新一条客户持有台账（支持退库后再次出售）。"""
    nums = [str(x) for x in numbers if str(x).strip()]
    if not nums:
        return {}
    ph = ','.join('?' * len(nums))
    rows = conn.execute('SELECT * FROM voucher_customer_holdings WHERE voucher_no IN (%s)%s ORDER BY id' %
                        (ph, (' AND account_id=?' if account_id else '')),
                        list(nums) + ([account_id] if account_id else [])).fetchall()
    out = {}
    for r in rows:
        out[r['voucher_no']] = r
    # 兼容前导零差异：若目标纯数字但库存无前导零，再补一层数值键匹配
    for r in rows:
        if r['voucher_no'].isdigit():
            out['N:' + str(int(r['voucher_no']))] = r
    result = {}
    for n in nums:
        h = out.get(n) or (out.get('N:' + str(int(n))) if n.isdigit() else None)
        if h:
            result[n] = h
    return result


def _selected_numbers(data):
    if isinstance(data.get('voucher_nos'), list) and data['voucher_nos']:
        nums = [str(x).strip() for x in data['voucher_nos'] if x is not None and str(x).strip()]
        if nums:
            return nums
    if data.get('voucher_no') and str(data['voucher_no']).strip():
        return [str(data['voucher_no']).strip()]
    if data.get('start_no') and data.get('end_no'):
        return _range_values(data['start_no'], data['end_no'])
    raise BizError('请先输入有效的支票号码（或在列表中勾选至少 1 张支票）', 'VOUCHER_NO_REQUIRED')


def _holdings_for_action(conn, data, a):
    nums = _selected_numbers(data)
    hmap = _latest_holdings(conn, nums, a['id'])
    missing = [n for n in nums if n not in hmap]
    if missing:
        raise BizError('以下支票号码不在本账户领用台账中：%s' % '、'.join(missing[:12]), 'NOT_CUST_VOUCHER')
    ordered = []
    seen = set()
    for n in nums:
        h = hmap[n]
        if h['id'] not in seen:
            ordered.append(h)
            seen.add(h['id'])
    return ordered


def _orig_txn(conn, data, expected_type):
    val = (data.get('original_txn_id') or data.get('orig_txn_id') or data.get('original_txn_no') or
           data.get('orig_txn_no') or data.get('sale_txn_id') or data.get('verify_txn_id') or data.get('txn_no'))
    if not val:
        raise BizError('请选择或填写需要撤销的原业务流水号', 'ORIG_REQUIRED')
    t = None
    sval = str(val).strip()
    if sval.isdigit() and int(sval) > 0:
        t = conn.execute('SELECT * FROM transactions WHERE id=?', (int(sval),)).fetchone()
    if not t:
        t = conn.execute('SELECT * FROM transactions WHERE txn_no=?', (sval,)).fetchone()
    if not t:
        raise BizError('未找到原业务流水：%s' % sval, 'NO_ORIG_TXN', 404)
    if t['type'] != expected_type:
        raise BizError('所选流水类型不是%s（流水号 %s，类型 %s）' % (
            '支票出售' if expected_type == 'VCH_CHQ_SELL' else '支票核销', t['txn_no'], t['type']), 'ORIG_TYPE')
    return t


def _normalize_verify_reason(raw):
    s = (raw or '').strip()
    if s in VERIFY_REASONS:
        return s, VERIFY_REASONS[s]
    for code, label in VERIFY_REASONS.items():
        if s and (s in label or label in s):
            return code, label
    if '缴回' in s or '作废' in s:
        return 'RETURN_VOID', VERIFY_REASONS['RETURN_VOID']
    if '销户' in s:
        return 'ACCOUNT_CLOSE', VERIFY_REASONS['ACCOUNT_CLOSE']
    return 'PAYMENT', VERIFY_REASONS['PAYMENT']


def _sensitive_cancel_allowed(conn, user, data, t, bd, day_status):
    if t['status'] != 'POSTED':
        raise BizError('原交易状态为 %s，只有“已入账”的原始交易可以撤销（不可重复撤销）' % t['status'], 'ORIG_NOT_POSTED')
    if day_status != 'OPEN':
        raise BizError('网点当日未处于正常开门营业状态（已日终轧账或未开门），不能办理取消', 'DAY_NOT_OPEN')
    if t['business_date'] != bd:
        if not (_p_int(conn, 'vch_allow_cross_day_cancel', 0) or _truth(data.get('allow_cross_day'))):
            raise BizError('原交易日期为 %s，与当前营业日 %s 不同：隔日交易不能取消（特殊审批开启参数后方可跨日处理）'
                           % (t['business_date'], bd), 'CROSS_DAY')
    if t['teller_id'] != user['id'] and not can(conn, user, 'auth.approve') and not _truth(data.get('allow_cross_day')):
        raise BizError('非原经办柜员办理取消须具备授权权限或勾选特殊授权说明', 'NOT_ORIG_TELLER')


def chq_action(conn, user, data):
    _require_operate(conn, user)
    act = (data.get('action') or '').strip().upper()
    if act not in CHQ_ACTION_LABEL:
        raise BizError('不支持的支票操作类型：%s（可选 SELL/SELL_CANCEL/LOSS/UNLOSS/VERIFY/VERIFY_CANCEL）' % act)
    key, replay = _check_idem(conn, data, required=True)
    if replay:
        return replay
    score_code = {'SELL': 'CHQ_SELL', 'SELL_CANCEL': 'CHQ_SELL_CANCEL', 'LOSS': 'CHQ_LOSS',
                  'UNLOSS': 'CHQ_UNLOSS', 'VERIFY': 'CHQ_VERIFY', 'VERIFY_CANCEL': 'CHQ_VERIFY_CANCEL'}[act]
    try:
        with _tx(conn):
            a = _resolve_account(conn, data)
            bd, day_status = _bd(conn, user)
            fee_lines, cb_id = [], None
            ob_rows, items, notes = [], [], []
            sup = None
            sup_id = None
            orig = None
            related_tid = None
            amount_fen = 0
            fee_total = 0
            cost_fen = 0
            fee_only_fen = 0
            method = (data.get('fee_method') or 'ACCOUNT').upper()
            extra_meta = {}

            if act == 'SELL':
                if a['status'] == 'PRE_OPEN':
                    # 预开户拦截在入账前完成；标记步骤放到外层错误处理，保证扣分不被回滚
                    if not _p_int(conn, 'vch_allow_special_preopen', 0):
                        raise BizError('预开户账户尚未正式激活，请先办理预开户激活', 'PRE_OPEN_BLOCK')
                    notes.append('特殊审批提示：本笔按参数允许预开户办理，正式制度教学请谨慎使用')
                if a['status'] != 'NORMAL':
                    raise BizError('账户状态为 %s，只有“正常”状态账户可购买支票（冻结/久悬/销户均受限）' % a['status'], 'ACC_STATUS')
                vtype = (data.get('type_code') or data.get('chq_type') or data.get('voucher_type') or 'CHQ_CASH').upper()
                if vtype not in CHQ_TYPES:
                    raise BizError('支票类型须为 CHQ_CASH（现金支票）或 CHQ_TRANS（转账支票）')
                if vtype == 'CHQ_CASH':
                    if a['category'] == 'CORPORATE' and (a['account_class'] or 'GENERAL') != 'BASIC':
                        raise BizError('单位一般/专用/临时存款账户不得购买现金支票，仅限基本存款账户', 'NOT_BASIC')
                    if a['category'] == 'PERSONAL' and not _p_int(conn, 'vch_personal_cash_chq', 1):
                        raise BizError('当前课程参数未开放个人账户购买现金支票', 'PARAM_BLOCK')
                if not _truth(data.get('id_verified')):
                    raise BizError('出售支票前须完成客户身份证件核验（id_verified）', 'ID_REQUIRED')
                if not _truth(data.get('seal_verified')):
                    raise BizError('出售支票前须完成预留印鉴/密码器核验（seal_verified）', 'SEAL_REQUIRED')
                per_book = max(1, _p_int(conn, 'vch_chq_book_qty', 25))
                allow_odd = bool(_p_int(conn, 'vch_chq_allow_odd_qty', 0)) or _truth(data.get('allow_odd_qty'))
                if data.get('start_no') and data.get('end_no'):
                    vrows = _stock_rows_for_range(conn, vtype, data['start_no'], data['end_no'], user)
                    qty = len(vrows)
                    if data.get('qty') not in (None, '') and int(data['qty']) != qty:
                        raise BizError('填写份数（%s）与起讫号段实际跨度（%d 份）不一致' % (data['qty'], qty), 'QTY_RANGE_MISMATCH')
                    s_no, e_no = vrows[0]['voucher_no'], vrows[-1]['voucher_no']
                else:
                    qty = int(data['qty']) if data.get('qty') not in (None, '') else int(data.get('books') or 1) * per_book
                    if qty <= 0:
                        raise BizError('出售份数必须大于 0')
                    s_no, e_no = _auto_stock_range(conn, vtype, qty, user)
                    vrows = _stock_rows_for_range(conn, vtype, s_no, e_no, user)
                    if len(vrows) != qty:
                        raise BizError('自动分配库存号段跨度与份数不一致，请手动指定起讫号')
                if qty > max(1, _p_int(conn, 'vch_chq_max_books', 20)) * per_book:
                    raise BizError('单次出售不能超过参数设定的最大本数限制', 'MAX_BOOKS')
                if qty % per_book != 0 and not allow_odd:
                    raise BizError('出售份数须为每本 %d 份的整数倍；不足一本的零数出售须开启 allow_odd_qty 参数' % per_book,
                                   'NOT_BOOK_MULTIPLE')
                cost_per_book_fen = _p_fen(conn, 'vch_chq_cost_per_book', '1.00')
                fee_per_book_fen = _p_fen(conn, 'vch_chq_fee_per_book', '1.00')
                cost_def = int(round(qty * cost_per_book_fen / float(per_book)))
                fee_def = int(round(qty * fee_per_book_fen / float(per_book)))
                cost_fen = money(data['cost'], '工本费') if data.get('cost') not in (None, '') else cost_def
                fee_only_fen = money(data['fee'], '手续费') if data.get('fee') not in (None, '') else fee_def
                fee_total = cost_fen + fee_only_fen
                if method == 'ACCOUNT' and a['balance_fen'] - a['frozen_fen'] < fee_total:
                    raise BizError('账户可用余额不足以支付支票工本手续费（需 %s 元）；可改选现金收费或先存款'
                                   % yuan(fee_total), 'INSUFFICIENT')
                fee_lines, cb_id = _charge_fee(conn, user, a, bd, fee_total, method, 'CHQ_SELL', '支票工本手续费')
                memo = '出售%s %s（%s，共%d份）' % (CHQ_TYPES[vtype], s_no, e_no, qty)
                tid, tno, eid, eno = _new_txn(conn, user, bd, 'VCH_CHQ_SELL', a, 0, fee_total, memo, key, fee_lines)
                _apply_cashbox(conn, user, cb_id, tid, 'IN', fee_total, '支票工本手续费')
                ts = db.now()
                for v in vrows:
                    conn.execute('UPDATE vouchers SET status="SOLD",holder_id=NULL,used_by=?,txn_id=?,updated_at=? WHERE id=?',
                                 (user['id'], tid, ts, v['id']))
                    conn.execute(
                        'INSERT INTO voucher_customer_holdings(voucher_no,voucher_type,account_id,customer_id,status,'
                        'sale_txn_id,issue_date,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)',
                        (v['voucher_no'], vtype, a['id'], a['customer_id'], 'SOLD', tid, bd, ts, ts))
                ob_rows.append(_ob_add(conn, user, bd, 'OUT', vtype, qty, tid, 'CHQ_SELL', memo))
                items = [{'start_no': s_no, 'end_no': e_no, 'qty': qty, 'voucher_type': vtype, 'type_name': CHQ_TYPES[vtype]}]
                extra_meta = {'voucher_type': vtype, 'type_name': CHQ_TYPES[vtype], 'qty': qty, 'start_no': s_no, 'end_no': e_no,
                              'voucher_nos': [v['voucher_no'] for v in vrows], 'per_book': per_book, 'cost_fen': cost_fen,
                              'fee_only_fen': fee_only_fen, 'fee_total_fen': fee_total, 'fee_method': method,
                              'id_verified': True, 'seal_verified': True, 'idem_key': key}
                _mark_success_pack(conn, user, ['CHQ_SELL', 'CHQ_OFF_BALANCE'])
                title = '支票领用出售回单'

            elif act == 'SELL_CANCEL':
                orig = _orig_txn(conn, data, 'VCH_CHQ_SELL')
                sup = _verify_supervisor(conn, user, data, 'SELL_CANCEL', orig['fee_fen'])
                sup_id = sup['id']
                _sensitive_cancel_allowed(conn, user, data, orig, bd, day_status)
                reason = (data.get('cancel_reason') or data.get('reason') or '').strip()
                if not reason:
                    raise BizError('取消出售必须填写原因（cancel_reason）', 'REASON_REQUIRED')
                if data.get('paper_returned') is not None and not _truth(data.get('paper_returned')):
                    raise BizError('取消出售须确认已收回客户手中全部空白支票实物（paper_returned）', 'PAPER_NOT_RETURNED')
                hrows = conn.execute('SELECT * FROM voucher_customer_holdings WHERE sale_txn_id=? ORDER BY id', (orig['id'],)).fetchall()
                if not hrows:
                    raise BizError('未找到原出售交易对应的客户凭证台账', 'NO_ORIG_HOLDING')
                bad = [h['voucher_no'] for h in hrows if h['status'] not in ('SOLD',)]
                if bad:
                    raise BizError('该批号段中已有支票被挂失、兑付或核销（%s），不能整笔取消出售；请对已使用支票走兑付核销'
                                   % '、'.join(bad[:8]), 'HOLDING_CHANGED')
                orig_log = conn.execute("SELECT detail_json FROM voucher_action_logs WHERE txn_id=? AND action='SELL'", (orig['id'],)).fetchone()
                odetail = json.loads(orig_log['detail_json']) if orig_log and orig_log['detail_json'] else {}
                refund = odetail.get('fee_total_fen', orig['fee_fen']) if odetail else orig['fee_fen']
                omethod = odetail.get('fee_method') or 'ACCOUNT'
                vtype = odetail.get('voucher_type') or hrows[0]['voucher_type']
                disp = (data.get('disposition') or data.get('target_status') or 'STOCK').upper()
                to_stock = disp not in ('VOID', 'CANCEL_VOID')
                ts = db.now()
                for h in hrows:
                    v = conn.execute('SELECT * FROM vouchers WHERE voucher_no=?', (h['voucher_no'],)).fetchone()
                    if v:
                        conn.execute('UPDATE vouchers SET status=?,holder_id=NULL,used_by=NULL,txn_id=NULL,updated_at=? WHERE id=?',
                                     ('STOCK' if to_stock else 'VOID', ts, v['id']))
                    conn.execute('UPDATE voucher_customer_holdings SET status="RETURNED_VOID",prev_status=?,cancelled_sale=1,'
                                 'verify_reason=?,updated_at=? WHERE id=?',
                                 (h['status'], 'SELL_CANCEL_RETURN' if to_stock else 'SELL_CANCEL_VOID', ts, h['id']))
                fee_lines, cb_id = _refund_fee(conn, user, a, bd, refund, omethod, '取消支票出售退费')
                qty = len(hrows)
                s_no = sorted([h['voucher_no'] for h in hrows])[0]
                e_no = sorted([h['voucher_no'] for h in hrows])[-1]
                memo = '取消支票出售：原流水 %s，退回费用 %s 元，原因：%s' % (orig['txn_no'], yuan(refund), reason)
                tid, tno, eid, eno = _new_txn(conn, user, bd, 'VCH_CHQ_SELL_CANCEL', a, 0, refund, memo, key, fee_lines,
                                              related_txn_id=orig['id'], supervisor_id=sup_id)
                _apply_cashbox(conn, user, cb_id, tid, 'OUT', refund, '取消出售退工本手续费')
                conn.execute("UPDATE transactions SET status='REVERSED' WHERE id=?", (orig['id'],))
                conn.execute("UPDATE voucher_action_logs SET status='REVERSED' WHERE txn_id=?", (orig['id'],))
                if to_stock:
                    ob_rows.append(_ob_add(conn, user, bd, 'IN', vtype, qty, tid, 'SELL_CANCEL', '取消出售退回库存：' + s_no + '-' + e_no))
                method = omethod
                fee_total = refund
                items = [{'start_no': s_no, 'end_no': e_no, 'qty': qty, 'voucher_type': vtype, 'type_name': CHQ_TYPES.get(vtype, vtype)}]
                extra_meta = {'original_txn_id': orig['id'], 'original_txn_no': orig['txn_no'], 'reason': reason,
                              'disposition': 'STOCK' if to_stock else 'VOID', 'refunded_fee_fen': refund,
                              'voucher_nos': [h['voucher_no'] for h in hrows], 'qty': qty, 'start_no': s_no, 'end_no': e_no,
                              'voucher_type': vtype, 'type_name': CHQ_TYPES.get(vtype, vtype), 'fee_method': method}
                notes = ['原出售流水已标记为“已撤销（冲正）”，原记录与审计轨迹保留未删除',
                         '退回库存的支票重新计入表外收入与可用库存' if to_stock else '本次选择转作废处理：支票物理作废，不回到可用库存']
                related_tid = orig['id']
                _mark_success_pack(conn, user, ['CHQ_SELL_CANCEL'])
                title = '取消支票出售（冲正）回单'

            elif act == 'LOSS':
                if not _truth(data.get('id_verified')):
                    raise BizError('支票挂失止付必须核验客户本人身份证件（id_verified=true）', 'ID_REQUIRED')
                hrows = _holdings_for_action(conn, data, a)
                bad = [h['voucher_no'] for h in hrows if h['status'] != 'SOLD']
                if bad:
                    why = []
                    for h in hrows:
                        if h['status'] != 'SOLD':
                            why.append('%s(%s)' % (h['voucher_no'], HOLDING_STATUS.get(h['status'], h['status'])))
                    raise BizError('以下支票当前不可办理挂失（仅“在外未销”状态可挂失）：%s' % '、'.join(why[:10]),
                                   'CHQ_LOSS_STATE')
                issue_date = (data.get('issue_date') or '').strip()
                present_days = _p_int(conn, 'vch_cheque_present_days', 10)
                overdue = False
                if issue_date:
                    try:
                        elapsed = (datetime.date.fromisoformat(bd) - datetime.date.fromisoformat(issue_date)).days
                        if elapsed > present_days:
                            overdue = True
                            if not (data.get('overdue_note') or data.get('approval_note')):
                                raise BizError('支票出票日 %s 已超过提示付款期 %d 天，挂失/付款须补充超期说明或审批信息'
                                               % (issue_date, present_days), 'CHEQUE_OVERDUE')
                    except ValueError:
                        raise BizError('出票日期格式不正确，应为 YYYY-MM-DD')
                total_charge, method = _flat_fee(conn, data, _p_fen(conn, 'vch_cheque_loss_fee', '10.00'))
                fee_lines, cb_id = _charge_fee(conn, user, a, bd, total_charge, method, 'CHQ_LOSS', '支票挂失手续费')
                face_fen = money(data['face_amount'], '票面金额') if data.get('face_amount') not in (None, '') else 0
                master_loss = next_no(conn, 'voucher_loss_records', 'loss_no', 'ZP', 8)
                ts = db.now()
                loss_nos = []
                for i, h in enumerate(hrows):
                    lno = master_loss if len(hrows) == 1 else '%s-%02d' % (master_loss, i + 1)
                    loss_nos.append(lno)
                    conn.execute(
                        'INSERT INTO voucher_loss_records(biz_kind,loss_no,account_id,voucher_no,media_type,status,reason,'
                        'apply_date,business_date,fee_fen,fee_method,extra_json,operator_id,created_at,updated_at) '
                        'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                        ('CHEQUE', lno, a['id'], h['voucher_no'], h['voucher_type'], 'ACTIVE',
                         data.get('reason') or '客户遗失支票', bd, bd, int(round(total_charge / float(len(hrows)))),
                         method, json.dumps({'master_loss_no': master_loss, 'payee_name': data.get('payee_name') or '',
                                             'lost_place_time': data.get('lost_place_time') or '',
                                             'overdue_note': data.get('overdue_note') or ''}, ensure_ascii=False),
                         user['id'], ts, ts))
                    conn.execute('UPDATE voucher_customer_holdings SET status="LOST_HOLD",prev_status=?,loss_no=?,loss_date=?,'
                                 'face_amount_fen=?,payee_name=?,issue_date=COALESCE(?,issue_date),updated_at=? WHERE id=?',
                                 (h['status'], master_loss, bd, face_fen, data.get('payee_name'), issue_date or None, ts, h['id']))
                    v = conn.execute('SELECT * FROM vouchers WHERE voucher_no=?', (h['voucher_no'],)).fetchone()
                    if v:
                        conn.execute("UPDATE vouchers SET status='LOST',used_by=?,updated_at=? WHERE id=?",
                                     (user['id'], ts, v['id']))
                nums = [h['voucher_no'] for h in hrows]
                memo = '支票挂失止付 %s（共%d份，止付单号 %s）' % (_compress_numbers(nums), len(hrows), master_loss)
                tid, tno, eid, eno = _new_txn(conn, user, bd, 'VCH_CHQ_LOSS', a, 0, total_charge, memo, key, fee_lines)
                _apply_cashbox(conn, user, cb_id, tid, 'IN', total_charge, '支票挂失手续费')
                fee_total, fee_only_fen = total_charge, total_charge
                items = [{'voucher_no': n, 'loss_no': ln, 'face_amount': yuan(face_fen),
                          'payee_name': data.get('payee_name') or ''} for n, ln in zip(nums, loss_nos)]
                extra_meta = {'loss_no': master_loss, 'loss_nos': loss_nos, 'voucher_nos': nums, 'qty': len(hrows),
                              'start_no': min(nums), 'end_no': max(nums), 'face_amount': yuan(face_fen),
                              'payee_name': data.get('payee_name') or '', 'lost_place_time': data.get('lost_place_time') or '',
                              'overdue': overdue, 'overdue_note': data.get('overdue_note') or '',
                              'fee_method': method, 'fee_total_fen': total_charge}
                notes = ['回执仅为银行受理止付的证明，不等同于票面权利最终消灭；客户仍应依法向法院申请公示催告或提起诉讼',
                         '挂失期间任何提示付款/托收均将被系统拒付拦截（状态 LOST_HOLD）']
                _mark_success_pack(conn, user, ['CHQ_LOSS'])
                title = '支票挂失止付回执（受理证明）'

            elif act == 'UNLOSS':
                lno = (data.get('loss_no') or '').strip()
                if lno:
                    hrows = [r for r in conn.execute('SELECT * FROM voucher_customer_holdings WHERE account_id=? AND loss_no=?',
                                                     (a['id'], lno)).fetchall() if r['status'] == 'LOST_HOLD']
                    if not hrows:
                        raise BizError('未找到挂失止付单号 %s 对应的“挂失中”支票（可能已解挂或核销）' % lno, 'LOSS_NOT_ACTIVE')
                else:
                    hrows = _holdings_for_action(conn, data, a)
                    bad = [h['voucher_no'] for h in hrows if h['status'] != 'LOST_HOLD']
                    if bad:
                        raise BizError('只有“挂失止付中”的支票可以办理解挂，不可解挂号码：%s' % '、'.join(bad[:8]), 'CHQ_NOT_LOST')
                basis = (data.get('basis') or 'RECOVER').upper()
                court_doc = (data.get('court_doc_no') or data.get('court_doc') or '').strip()
                judicial = any(h['judicial_stop'] for h in hrows) or basis == 'COURT' or _truth(data.get('judicial_stop'))
                if judicial:
                    if basis != 'COURT' or not court_doc:
                        raise BizError('司法挂失/法院止付解除必须选择“法院裁定”依据并填写生效法律文书号（court_doc_no）', 'COURT_DOC_REQUIRED')
                disp = (data.get('after_action') or data.get('disposition') or 'RESTORE').upper()
                to_void = disp in ('VOID', 'CANCEL_VOID', 'RETURN_VOID')
                total_charge, method = _flat_fee(conn, data, _p_fen(conn, 'vch_unloss_fee', '0.00'))
                fee_lines, cb_id = _charge_fee(conn, user, a, bd, total_charge, method, 'CHQ_UNLOSS', '支票解挂手续费')
                ts = db.now()
                restored, voided = [], []
                for h in hrows:
                    target = 'VERIFIED' if to_void else (h['prev_status'] if h['prev_status'] in ('SOLD',) else 'SOLD')
                    if to_void:
                        conn.execute('UPDATE voucher_customer_holdings SET status="VERIFIED",verify_reason="UNLOSS_RETURN_VOID",'
                                     'verify_reason_text=?,loss_no=NULL,updated_at=? WHERE id=?',
                                     ('解挂后作废：' + (data.get('reason') or ''), ts, h['id']))
                        voided.append(h['voucher_no'])
                    else:
                        conn.execute('UPDATE voucher_customer_holdings SET status=?,loss_no=NULL,prev_status=NULL,updated_at=? WHERE id=?',
                                     (target, ts, h['id']))
                        restored.append(h['voucher_no'])
                    v = conn.execute('SELECT * FROM vouchers WHERE voucher_no=?', (h['voucher_no'],)).fetchone()
                    if v:
                        conn.execute('UPDATE vouchers SET status=?,updated_at=? WHERE id=?',
                                     ('VOID' if to_void else 'SOLD', ts, v['id']))
                    conn.execute("UPDATE voucher_loss_records SET status=?,solved_at=?,updated_at=? "
                                 'WHERE biz_kind="CHEQUE" AND voucher_no=?',
                                 ('VOIDED' if to_void else 'UNLOSS', ts, ts, h['voucher_no']))
                nums = [h['voucher_no'] for h in hrows]
                memo = '支票解除挂失（%s）%s' % ('作废处理' if to_void else '恢复在外未销', _compress_numbers(nums))
                tid, tno, eid, eno = _new_txn(conn, user, bd, 'VCH_CHQ_UNLOSS', a, 0, total_charge, memo, key, fee_lines)
                for h in hrows:
                    conn.execute("UPDATE voucher_loss_records SET solved_txn_id=? WHERE biz_kind='CHEQUE' AND voucher_no=?",
                                 (tid, h['voucher_no']))
                _apply_cashbox(conn, user, cb_id, tid, 'IN', total_charge, '支票解挂手续费')
                fee_total = total_charge
                items = [{'start_no': nums[0], 'end_no': nums[-1], 'qty': len(nums), 'action': '解挂后作废' if to_void else '恢复在外未销'}]
                extra_meta = {'basis': basis, 'court_doc_no': court_doc, 'disposition': 'VOID' if to_void else 'RESTORE',
                              'voucher_nos': nums, 'qty': len(nums), 'fee_method': method, 'fee_total_fen': total_charge,
                              'restored_count': len(restored), 'voided_count': len(voided)}
                notes = ['解挂后恢复客户“在外未销”台账，绝不直接退回银行可用库存（STOCK）']
                if any(h['issue_date'] for h in hrows):
                    try:
                        d0 = max(h['issue_date'] for h in hrows if h['issue_date'])
                        el = (datetime.date.fromisoformat(bd) - datetime.date.fromisoformat(d0)).days
                        if el > _p_int(conn, 'vch_cheque_present_days', 10):
                            notes.append('时效提示：部分支票出票已超过 %d 天提示付款期限，解挂后仍须依法审查提示付款效力' % _p_int(conn, 'vch_cheque_present_days', 10))
                    except Exception:
                        pass
                _mark(conn, user, 'CHQ_UNLOSS', '支票解挂处理完成', True)
                title = '支票解除挂失回执'

            elif act == 'VERIFY':
                vcode, vlabel = _normalize_verify_reason(data.get('reason') or data.get('verify_reason') or 'PAYMENT')
                hrows = _holdings_for_action(conn, data, a)
                bad = []
                for h in hrows:
                    if h['status'] in ('VERIFIED', 'RETURNED_VOID'):
                        bad.append('%s(已核销/已注销，不能重复核销)' % h['voucher_no'])
                    elif h['status'] == 'LOST_HOLD' and vcode not in ('ACCOUNT_CLOSE', 'COURT_VOID'):
                        bad.append('%s(挂失止付中，仅销户缴回或法院裁定注销等特殊业务可核销)' % h['voucher_no'])
                if bad:
                    raise BizError('以下支票不满足核销条件：' + '；'.join(bad[:8]), 'VERIFY_STATE')
                ref_pay = (data.get('ref_payment_txn_id') or data.get('payment_txn_id') or '').strip()
                if ref_pay:
                    pt = conn.execute('SELECT * FROM transactions WHERE txn_no=? OR CAST(id AS TEXT)=? ORDER BY id DESC LIMIT 1',
                                      (ref_pay, ref_pay)).fetchone()
                    if not pt or pt['status'] != 'POSTED':
                        raise BizError('关联付款交易（%s）不存在或未成功入账，不能按正常兑付销号' % ref_pay, 'NO_PAYMENT_TXN')
                total_charge, method = _flat_fee(conn, data, _p_fen(conn, 'vch_verify_fee', '0.00'))
                fee_lines, cb_id = _charge_fee(conn, user, a, bd, total_charge, method, 'CHQ_VERIFY', '核销手续费')
                ts = db.now()
                for h in hrows:
                    conn.execute('UPDATE voucher_customer_holdings SET prev_status=?,status="VERIFIED",verify_reason=?,'
                                 'verify_reason_text=?,ref_biz_no=?,updated_at=? WHERE id=?',
                                 (h['status'], vcode, data.get('reason_text') or vlabel, ref_pay or None, ts, h['id']))
                    v = conn.execute('SELECT * FROM vouchers WHERE voucher_no=?', (h['voucher_no'],)).fetchone()
                    if v:
                        conn.execute('UPDATE vouchers SET status=?,used_by=?,updated_at=? WHERE id=?',
                                     ('USED' if vcode == 'PAYMENT' else 'VOID', user['id'], ts, v['id']))
                    if h['status'] == 'LOST_HOLD':
                        conn.execute("UPDATE voucher_loss_records SET status='VOIDED',solved_at=?,updated_at=? "
                                     "WHERE biz_kind='CHEQUE' AND voucher_no=?", (ts, ts, h['voucher_no']))
                nums = [h['voucher_no'] for h in hrows]
                memo = '支票核销（%s）：%s（不产生资金收付）' % (vlabel, _compress_numbers(nums))
                tid, tno, eid, eno = _new_txn(conn, user, bd, 'VCH_CHQ_VERIFY', a, 0, total_charge, memo, key, fee_lines)
                for h in hrows:
                    conn.execute('UPDATE voucher_customer_holdings SET verified_txn_id=? WHERE id=?', (tid, h['id']))
                _apply_cashbox(conn, user, cb_id, tid, 'IN', total_charge, '核销手续费')
                fee_total = total_charge
                items = [{'start_no': nums[0], 'end_no': nums[-1], 'qty': len(nums), 'reason': vcode, 'reason_label': vlabel}]
                extra_meta = {'reason': vcode, 'reason_label': vlabel, 'reason_text': data.get('reason_text') or vlabel,
                              'voucher_nos': nums, 'qty': len(nums), 'ref_payment_txn': ref_pay,
                              'holding_ids': [h['id'] for h in hrows], 'fee_method': method, 'fee_total_fen': total_charge}
                notes = ['客户领用未销台账已销记 %d 份；销记≠作废退票：正常兑付对应真实对外付款，缴回未用对应实物作废' % len(hrows),
                         '本次核销仅减少客户未销登记，不增加柜员可用重空库存（9011 库存数量不变），也不产生本金借贷分录']
                related_tid = int(ref_pay) if ref_pay.isdigit() else None
                _mark_success_pack(conn, user, ['CHQ_VERIFY'])
                title = '支票核销登记回执'

            else:  # VERIFY_CANCEL
                orig = _orig_txn(conn, data, 'VCH_CHQ_VERIFY')
                sup = _verify_supervisor(conn, user, data, 'VERIFY_CANCEL', orig['fee_fen'])
                sup_id = sup['id']
                _sensitive_cancel_allowed(conn, user, data, orig, bd, day_status)
                reason = (data.get('cancel_reason') or data.get('reason') or '').strip()
                presets = ('核销录入错误', '重复核销纠错', '授权补录撤销', '系统测试误操作')
                if len(reason) < 5 and reason not in presets:
                    raise BizError('取消核销必须填写不少于 5 个字的具体原因，或从规范原因中选择', 'REASON_TOO_SHORT')
                hrows = [r for r in conn.execute('SELECT * FROM voucher_customer_holdings WHERE verified_txn_id=?', (orig['id'],)).fetchall()
                         if r['status'] == 'VERIFIED']
                if not hrows:
                    raise BizError('未找到该笔核销当前仍有效的台账记录（可能已撤销或后续变更），请核对原流水', 'NO_ACTIVE_VERIFY')
                orig_log = conn.execute("SELECT detail_json FROM voucher_action_logs WHERE txn_id=? AND action='VERIFY'", (orig['id'],)).fetchone()
                odetail = json.loads(orig_log['detail_json']) if orig_log and orig_log['detail_json'] else {}
                ovcode = odetail.get('reason') or (hrows[0]['verify_reason'] if hrows else 'PAYMENT')
                refund = odetail.get('fee_total_fen', 0) or 0
                omethod = odetail.get('fee_method') or 'ACCOUNT'
                ts = db.now()
                for h in hrows:
                    back = h['prev_status'] if h['prev_status'] in ('SOLD', 'LOST_HOLD') else 'SOLD'
                    conn.execute('UPDATE voucher_customer_holdings SET status=?,verify_reason=NULL,verify_reason_text=?,'
                                 'verified_txn_id=NULL,updated_at=? WHERE id=?',
                                 (back, '由取消核销流水恢复', ts, h['id']))
                    v = conn.execute('SELECT * FROM vouchers WHERE voucher_no=?', (h['voucher_no'],)).fetchone()
                    if v:
                        conn.execute('UPDATE vouchers SET status=?,updated_at=? WHERE id=?',
                                     ('LOST' if back == 'LOST_HOLD' else 'SOLD', ts, v['id']))
                fee_lines, cb_id = _refund_fee(conn, user, a, bd, refund, omethod, '取消核销退费') if refund > 0 else ([], None)
                nums = [h['voucher_no'] for h in hrows]
                memo = '取消核销（恢复客户未销台账）：原流水 %s，原因：%s' % (orig['txn_no'], reason)
                tid, tno, eid, eno = _new_txn(conn, user, bd, 'VCH_CHQ_VERIFY_CANCEL', a, 0, refund, memo, key, fee_lines,
                                              related_txn_id=orig['id'], supervisor_id=sup_id)
                if refund > 0:
                    _apply_cashbox(conn, user, cb_id, tid, 'OUT', refund, '取消核销退费')
                conn.execute("UPDATE transactions SET status='REVERSED' WHERE id=?", (orig['id'],))
                conn.execute("UPDATE voucher_action_logs SET status='REVERSED' WHERE txn_id=?", (orig['id'],))
                fee_total = refund
                method = omethod
                items = [{'voucher_no': n, 'restored_status': '已恢复未销'} for n in nums]
                extra_meta = {'original_txn_id': orig['id'], 'original_txn_no': orig['txn_no'], 'reason': reason,
                              'voucher_nos': nums, 'qty': len(nums), 'restored_from_reason': ovcode}
                notes = ['已恢复支票客户未销状态（SOLD），不增加柜员可用库存；原核销流水已标记为“已撤销”并完整保留']
                if ovcode == 'PAYMENT':
                    notes.append('重要提示：撤销核销不会退回已支付的资金！如该笔付款本身错误，须另行由会计主管办理原付款交易冲正')
                related_tid = orig['id']
                _mark(conn, user, 'CHQ_VERIFY_CANCEL', '取消核销完成', True)
                title = '取消核销（核销撤销）回执'

            # 统一组装回单（SELL 已建立 eid/tid/tno；部分非 SELL 分支也已建，均可用局部变量）
            lines_out = _txno_lines(conn, eid)
            ob_rows = [x for x in ob_rows if x]
            acct_now = conn.execute('SELECT balance_fen FROM accounts WHERE id=?', (a['id'],)).fetchone()
            r = {
                'ok': True, 'receipt_no': ('CHQ' if act == 'SELL' else 'RC') + '-' + tno[-8:],
                'title': title, 'action': act, 'action_label': CHQ_ACTION_LABEL[act], 'biz_category': '支票业务',
                'txn_id': tid, 'txn_no': tno, 'entry_no': eno, 'original_txn_id': related_tid,
                'business_date': bd, 'day_status': day_status, 'branch_id': _ud(user).get('branch_id'),
                'teller_id': user['id'], 'teller_name': user['real_name'], 'teller_no': _ud(user).get('teller_no'),
                'supervisor_name': sup['real_name'] if sup else None, 'supervisor_username': sup['username'] if sup else None,
                'account_no': a['account_no'], 'account_id': a['id'],
                'customer_name': conn.execute('SELECT name FROM customers WHERE id=?', (a['customer_id'],)).fetchone()[0],
                'voucher_type': extra_meta.get('voucher_type'), 'type_name': extra_meta.get('type_name'),
                'start_no': extra_meta.get('start_no'), 'end_no': extra_meta.get('end_no'),
                'voucher_nos': extra_meta.get('voucher_nos'), 'qty': extra_meta.get('qty', len(items)),
                'cost': yuan(cost_fen), 'cost_fen': cost_fen,
                'fee': yuan(fee_only_fen if act == 'SELL' else fee_total),
                'fee_total': yuan(fee_total), 'fee_total_fen': fee_total,
                'fee_method': extra_meta.get('fee_method') or method,
                'fee_method_label': '现金缴费' if (extra_meta.get('fee_method') or method) == 'CASH' else '账户扣款',
                'items': items, 'journal_lines': lines_out,
                'journal_note': '本笔为票据状态/表外管理业务，无本金资金分录' if not lines_out else '工本费/手续费计入 6021 手续费及佣金收入',
                'off_balance': ob_rows,
                'off_balance_summary': (['9011 重要空白凭证 表外付出 %d 份（凭证状态 SOLD，客户持有未销）' % extra_meta['qty']]
                                        if act == 'SELL' and ob_rows else
                                        ['9011 重要空白凭证 表外收入 %d 份（退回库存）' % extra_meta['qty']]
                                        if act == 'SELL_CANCEL' and extra_meta.get('disposition') == 'STOCK' and ob_rows else
                                        ['客户领用未销台账已更新，表内记账仅涉及费用（如有）；表外柜员库存数量不因客户核销而增加']),
                'notes': notes, 'balance_after': yuan(acct_now['balance_fen']) if acct_now else '0.00',
                'extra': {k: v for k, v in extra_meta.items() if k not in ('voucher_nos',)},
                'message': '业务处理成功，台账、表外登记与流水已同步更新', 'receipt_stamp': '模拟教学专用',
            }
            _save_log(conn, act, 'CHQ', tid, a, user, bd, extra_meta, r, sup_id=sup_id, orig_id=related_tid)
            _mark(conn, user, 'VM_RECEIPT', '已生成支票业务回单', True)
            return r
    except BizError as e:
        _mark(conn, user, score_code, e.message, False)
        raise


# ---------------------------------------------------------------- 银行卡与密码安全
import hmac


def _pwd_digest(pwd, salt):
    h, _ = db.hash_password(str(pwd), salt)
    return h


def _verify_pwd_value(stored, pwd):
    if not stored or '$' not in stored or pwd in (None, ''):
        return False
    h, salt = stored.split('$', 1)
    return hmac.compare_digest(_pwd_digest(pwd, salt), h)


def _validate_new_password(data, old_pwd=None, allow_empty=False):
    p = data.get('new_password')
    if p in (None, ''):
        p = data.get('new_pwd')
    if p in (None, '') and data.get('legacy_new'):
        p = data.get('password')
    p = '' if p is None else str(p)
    if not p and allow_empty:
        return ''
    if not re.match(r'^\d{6}$', p):
        raise BizError('新交易密码必须为 6 位纯数字（不能包含字母、符号或不足/超过 6 位）', 'PWD_FORMAT')
    confirm = data.get('confirm_password')
    if confirm is None:
        confirm = data.get('new_password_confirm')
    if confirm not in (None, '') and str(confirm) != p:
        raise BizError('两次输入的新密码不一致（confirm_password 与 new_password 不同）', 'PWD_CONFIRM')
    digits = [int(ch) for ch in p]
    if len(set(p)) == 1:
        raise BizError('弱密码拦截：不能使用全同数字密码（如 111111、666666）', 'PWD_WEAK')
    if all(digits[i + 1] - digits[i] == 1 for i in range(5)) or all(digits[i + 1] - digits[i] == -1 for i in range(5)):
        raise BizError('弱密码拦截：不能使用连续升序或降序数字密码（如 123456、654321）', 'PWD_WEAK')
    if p in ('123123', '112233', '121212', '123321', '135246', '112358'):
        raise BizError('弱密码拦截：该组合属于常见易猜密码，请更换', 'PWD_WEAK')
    if old_pwd is not None and str(old_pwd) == p:
        raise BizError('新密码不能与原密码相同', 'PWD_SAME')
    return p


def _get_card(conn, data, a=None):
    cid, cno = data.get('card_id'), (data.get('card_no') or '').strip()
    c = None
    if cid:
        c = conn.execute('SELECT * FROM bank_cards WHERE id=?', (int(cid),)).fetchone()
    elif cno:
        c = conn.execute('SELECT * FROM bank_cards WHERE card_no=?', (cno,)).fetchone()
    if not c:
        raise BizError('未找到该银行卡（请核对卡号或先从账户信息中选择卡片）', 'NO_CARD', 404)
    if a and c['account_id'] != a['id']:
        raise BizError('所选银行卡不属于当前账户，请核对账号与卡号是否匹配', 'CARD_ACCOUNT_MISMATCH')
    return c


def _password_gate(conn, card, data, allow_locked=False):
    if card['status'] == 'LOST' and data.get('allow_when_lost') is None:
        pass
    if _ud(card).get('pwd_locked') and not allow_locked:
        raise BizError('交易密码已锁定（连续错误次数已达上限），请办理密码挂失重置；解挂不能清除密码锁',
                       'PWD_LOCKED')
    old = data.get('old_password') if data.get('old_password') is not None else data.get('old_pwd')
    if old in (None, ''):
        raise BizError('请填写原交易密码（old_password）进行身份与密码核验', 'OLD_PWD_REQUIRED')
    if not _verify_pwd_value(card['pwd_hash'], old):
        max_fail = max(1, _p_int(conn, 'vch_password_max_fail', 3))
        # 在事务外调用：先独立提交失败计数，保证错误次数与锁定真实落库
        row = conn.execute('SELECT fail_count FROM bank_cards WHERE id=?', (card['id'],)).fetchone()
        fc = (row['fail_count'] or 0) + 1
        locked = 1 if fc >= max_fail else 0
        conn.execute('UPDATE bank_cards SET fail_count=?, pwd_locked=? WHERE id=?', (fc, locked, card['id']))
        audit(conn, {'id': card['id'], 'username': 'counter', 'role': 'TELLER', 'branch_id': None},
              'CARD_PWD_FAIL', 'card:%s' % card['card_no'], '密码校验失败第 %d 次%s' % (fc, '，密码已锁定' if locked else ''))
        if locked:
            raise BizError('原交易密码错误，累计连续错误已达 %d 次，交易密码已锁定！请走“密码挂失重置”解锁'
                           % max_fail, 'PWD_LOCKED_NOW')
        raise BizError('原交易密码错误（第 %d 次，再错 %d 次将锁定）' % (fc, max_fail - fc), 'PWD_WRONG')
    conn.execute('UPDATE bank_cards SET fail_count=0 WHERE id=? AND fail_count<>0 AND COALESCE(pwd_locked,0)=0', (card['id'],))
    return str(old)


def _new_card_from_stock(conn, user, preferred_no=None):
    if preferred_no:
        v = conn.execute("SELECT * FROM vouchers WHERE voucher_no=? AND type_code='DEBIT_CARD'", (preferred_no,)).fetchone()
        if not v:
            raise BizError('新卡号 %s 不在表外借记卡库存中，请换用尾箱可用卡或先入库' % preferred_no, 'NO_CARD_STOCK')
    else:
        v = conn.execute("SELECT * FROM vouchers WHERE type_code='DEBIT_CARD' AND status IN ('STOCK','ISSUED') "
                         "ORDER BY CASE WHEN status='STOCK' THEN 0 ELSE 1 END, LENGTH(voucher_no), voucher_no LIMIT 50",
                         ()).fetchall()
        v = next((r for r in v if r['status'] == 'STOCK' or r['holder_id'] == user['id']), None)
        if not v:
            raise BizError('本柜员尾箱暂无可用借记卡成品卡库存', 'NO_CARD_STOCK')
    if v['status'] not in ('STOCK', 'ISSUED') or (v['status'] == 'ISSUED' and v['holder_id'] != user['id']):
        raise BizError('所选新卡号 %s 当前不可用（状态 %s）' % (v['voucher_no'], v['status']), 'CARD_STOCK_BUSY')
    if conn.execute('SELECT 1 FROM bank_cards WHERE card_no=?', (v['voucher_no'],)).fetchone():
        raise BizError('该卡号已存在于银行卡主档中，不能重复使用', 'CARD_DUP')
    return v


def card_action(conn, user, data):
    _require_operate(conn, user)
    act = (data.get('action') or '').strip().upper()
    if act not in CARD_ACTION_LABEL:
        raise BizError('不支持的银行卡操作：%s（支持 CHANGE/LOSS/UNLOSS_KEEP/UNLOSS_REPLACE/PWD_CHANGE/PWD_RESET）' % act)
    key, replay = _check_idem(conn, data)
    if replay:
        return replay

    # 密码修改/不换号解挂先验原密码（错误计数独立落库，不能被后续异常回滚）
    pre_a = None
    pre_c = None
    old_pwd_plain = None
    if data.get('account_no') or data.get('account_id') or data.get('card_no'):
        try:
            pre_a = _resolve_account(conn, data)
            pre_c = _get_card(conn, data, pre_a if data.get('account_id') or data.get('account_no') else None)
        except BizError:
            if data.get('card_id') or data.get('card_no'):
                raise
            pre_c = None
    elif data.get('card_id'):
        pre_c = _get_card(conn, data)
    if pre_c is None and data.get('card_no'):
        pre_c = _get_card(conn, data)
    if act in ('PWD_CHANGE', 'UNLOSS_KEEP'):
        if not pre_c:
            raise BizError('请先选择要办理的银行卡', 'NO_CARD')
        if act == 'PWD_CHANGE' and pre_c['status'] != 'NORMAL':
            raise BizError('只有状态正常的银行卡可以修改密码（当前：%s；挂失卡请先解挂或换卡）' % pre_c['status'], 'CARD_NOT_NORMAL')
        old_pwd_plain = _password_gate(conn, pre_c, data, allow_locked=(act == 'UNLOSS_KEEP'))
    new_pwd = None
    if act in ('PWD_CHANGE', 'PWD_RESET') or (act == 'UNLOSS_REPLACE' and (data.get('new_password') or data.get('new_pwd'))):
        new_pwd = _validate_new_password(data, old_pwd_plain, allow_empty=False)
    elif act == 'CHANGE' and (data.get('new_password') or data.get('new_pwd')):
        new_pwd = _validate_new_password(data, None, allow_empty=False)
    if act == 'CHANGE':
        # 换卡时可选旧密码核验：传了则强制核对；密码锁定不可通过换卡绕过
        if pre_c and _ud(pre_c).get('pwd_locked'):
            raise BizError('该卡交易密码已锁定，请先办理解挂或密码挂失重置后再换卡', 'PWD_LOCKED')
        if pre_c and (data.get('old_password') or data.get('old_pwd')):
            _password_gate(conn, pre_c, data, allow_locked=False)

    try:
        with _tx(conn):
            a = _resolve_account(conn, data) if (data.get('account_id') or data.get('account_no')) else None
            c = pre_c or _get_card(conn, data, a)
            if a is None:
                a = get_account(conn, c['account_id'])
            if a['status'] == 'CLOSED':
                raise BizError('已销户账户不能办理银行卡业务', 'ACC_CLOSED')
            bd, day_status = _bd(conn, user)
            fee_lines, cb_id = [], None
            ob_rows, notes, items = [], [], []
            fee_total, method = 0, (data.get('fee_method') or 'ACCOUNT').upper()
            sup = None
            ts = db.now()
            new_card_no = c['card_no']
            keep_same = True

            if act == 'LOSS':
                if c['status'] == 'LOST':
                    raise BizError('该银行卡已处于挂失状态，请勿重复挂失', 'CARD_ALREADY_LOST')
                if c['status'] in ('CANCELLED',):
                    raise BizError('该银行卡已作废/销卡，不能办理挂失', 'CARD_CANCELLED')
                total_charge, method = _flat_fee(conn, data, _p_fen(conn, 'vch_card_loss_fee', '5.00'))
                fee_lines, cb_id = _charge_fee(conn, user, a, bd, total_charge, method, 'CARD_LOSS', '银行卡挂失手续费')
                lno = next_no(conn, 'voucher_loss_records', 'loss_no', 'KL', 8)
                conn.execute("UPDATE bank_cards SET status='LOST' WHERE id=?", (c['id'],))
                cur = conn.execute(
                    'INSERT INTO voucher_loss_records(biz_kind,loss_no,account_id,card_id,voucher_no,status,reason,'
                    'apply_date,business_date,fee_fen,fee_method,channel,extra_json,operator_id,created_at,updated_at) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    ('CARD', lno, a['id'], c['id'], c['card_no'], 'ACTIVE', data.get('reason') or '卡片遗失',
                     bd, bd, total_charge, method, data.get('channel') or 'COUNTER',
                     json.dumps({'phone_loss': _truth(data.get('phone_loss')), 'old_status': c['status']}, ensure_ascii=False),
                     user['id'], ts, ts))
                items = [{'old_card_no': c['card_no'], 'old_card_masked': _mask_no(c['card_no']), 'loss_no': lno,
                          'status': 'LOST'}]
                tid, tno, eid, eno = _new_txn(conn, user, bd, 'VCH_CARD_LOSS', a, 0, total_charge,
                                              '银行卡挂失（%s）' % _mask_no(c['card_no']), key, fee_lines)
                _apply_cashbox(conn, user, cb_id, tid, 'IN', total_charge, '银行卡挂失手续费')
                conn.execute('UPDATE voucher_loss_records SET fee_txn_id=? WHERE id=?', (tid, cur.lastrowid))
                fee_total = total_charge
                extra_meta = {'loss_no': lno, 'card_id': c['id'], 'old_card_no': c['card_no'], 'fee_fen': total_charge,
                              'fee_method': method}
                notes = ['银行卡已置为 LOST，关联账户资金与主账户状态保持不变；账户级司法冻结独立管理',
                         '挂失后不能凭密码解挂绕过挂失状态，只能根据是否找到原卡选择“不换卡解挂”或“挂失补卡”']
                _mark(conn, user, 'CARD_LOSS_V2', '银行卡挂失办理成功', True)
                title = '银行卡挂失受理回执'
                lr = None

            elif act == 'UNLOSS_KEEP':
                if c['status'] != 'LOST':
                    hint = '原卡已换卡作废，不能再做不换号解挂' if c['status'] == 'CANCELLED' else '该卡未处于挂失状态'
                    raise BizError('%s（当前状态 %s）' % (hint, c['status']), 'CARD_NOT_LOST')
                lr = conn.execute("SELECT * FROM voucher_loss_records WHERE card_id=? AND biz_kind='CARD' AND status='ACTIVE' "
                                  'ORDER BY id DESC LIMIT 1', (c['id'],)).fetchone()
                if not lr:
                    raise BizError('未找到该卡有效的挂失登记记录，不能办理不换号解挂', 'CARD_LOSS_RECORD_MISSING')
                total_charge, method = _flat_fee(conn, data, _p_fen(conn, 'vch_unloss_fee', '0.00'))
                fee_lines, cb_id = _charge_fee(conn, user, a, bd, total_charge, method, 'CARD_UNLOSS_KEEP', '银行卡解挂')
                conn.execute("UPDATE bank_cards SET status='NORMAL' WHERE id=?", (c['id'],))
                conn.execute("UPDATE voucher_loss_records SET status='UNLOSS_KEEP',solved_at=?,updated_at=? WHERE id=?",
                             (ts, ts, lr['id']))
                fee_total = total_charge
                items = [{'card_no': c['card_no'], 'card_masked': _mask_no(c['card_no']), 'status': 'NORMAL',
                          'loss_no': lr['loss_no']}]
                extra_meta = {'card_id': c['card_no'] and c['id'], 'card_no': c['card_no'], 'loss_no': lr['loss_no'],
                              'fee_fen': total_charge, 'fee_method': method}
                notes = ['已核验原交易密码，卡状态恢复 NORMAL；密码锁（pwd_locked）如先前独立触发仍须密码重置处理']
                if a['status'] == 'FROZEN':
                    notes.append('账户司法/风控冻结继续有效，本次解挂不解除账户冻结')
                tid, tno, eid, eno = _new_txn(conn, user, bd, 'VCH_CARD_UNLOSS_KEEP', a, 0, total_charge,
                                              '银行卡不换号解挂（%s）' % _mask_no(c['card_no']), key, fee_lines)
                _apply_cashbox(conn, user, cb_id, tid, 'IN', total_charge, '银行卡解挂')
                conn.execute('UPDATE voucher_loss_records SET solved_txn_id=? WHERE id=?', (tid, lr['id']))
                _mark(conn, user, 'CARD_UNLOSS_OR_REPLACE', '不换号解挂成功', True)
                title = '银行卡不换号解挂回单'
                new_card_no = c['card_no']
                keep_same = True

            elif act in ('UNLOSS_REPLACE', 'CHANGE'):
                if act == 'UNLOSS_REPLACE':
                    if c['status'] != 'LOST':
                        raise BizError('挂失补卡仅适用于状态为“已挂失（LOST）”的卡；当前状态 %s' % c['status'], 'CARD_NOT_LOST')
                    lr = conn.execute("SELECT * FROM voucher_loss_records WHERE card_id=? AND biz_kind='CARD' AND status='ACTIVE' "
                                      'ORDER BY id DESC LIMIT 1', (c['id'],)).fetchone()
                    if not lr:
                        raise BizError('未找到该卡有效挂失记录，不能办理挂失补卡', 'CARD_LOSS_RECORD_MISSING')
                    days_wait = _p_int(conn, 'vch_card_replace_days', 0)
                    elapsed = (datetime.date.fromisoformat(bd) - datetime.date.fromisoformat(lr['apply_date'] or bd)).days
                    if elapsed < days_wait:
                        raise BizError('银行卡挂失未满补卡等待期（需 %d 天，已 %d 天）' % (days_wait, max(0, elapsed)), 'WAIT_DAYS')
                    keep_no = _truth(data.get('keep_number')) and bool(_p_int(conn, 'vch_card_keep_no', 0))
                    default_cost = _p_fen(conn, 'vch_card_change_cost', '10.00')
                    mode_label = '挂失补卡（解挂并换卡）'
                    ttype = 'VCH_CARD_REPLACE'
                else:
                    if c['status'] != 'NORMAL':
                        hint = '原卡已因换卡/解挂作废，不能重复换卡' if c['status'] == 'CANCELLED' else '挂失中的卡请使用“挂失补卡（UNLOSS_REPLACE）”，不能走普通换卡'
                        raise BizError('%s（当前状态 %s）' % (hint, c['status']), 'CARD_CHANGE_STATE')
                    keep_no = _truth(data.get('keep_number'))
                    if keep_no and not _p_int(conn, 'vch_card_keep_no', 0):
                        raise BizError('参数未开放保号换卡（默认换卡号）；如需同号补换请由教师开启 vch_card_keep_no', 'KEEP_NO_DISABLED')
                    lr = None
                    default_cost = _p_fen(conn, 'vch_card_change_cost', '10.00')
                    mode_label = '换借记卡'
                    ttype = 'VCH_CARD_CHANGE'

                total_charge, method = _flat_fee(conn, data, default_cost)
                fee_lines, cb_id = _charge_fee(conn, user, a, bd, total_charge, method, 'CARD_REPLACE', mode_label + '工本费')
                pwd_to_store = c['pwd_hash'] if not new_pwd else None
                if new_pwd:
                    h, salt = db.hash_password(new_pwd)
                    pwd_to_store = '%s$%s' % (h, salt)
                if keep_no:
                    # 保号换芯：卡号主档不变，更新物理凭证标识与可选密码
                    nv_no = c['card_no']
                    conn.execute("UPDATE bank_cards SET pwd_hash=?,fail_count=0,pwd_locked=0,status='NORMAL' WHERE id=?",
                                 (pwd_to_store, c['id']))
                    new_card_id = c['id']
                else:
                    nv = _new_card_from_stock(conn, user, (data.get('new_card_no') or '').strip() or None)
                    nv_no = nv['voucher_no']
                    new_status = 'NORMAL' if (data.get('activation_mode') or 'IMMEDIATE').upper() != 'SELF' else 'INACTIVE'
                    cur = conn.execute(
                        'INSERT INTO bank_cards(card_no,account_id,status,pwd_hash,fail_count,daily_limit_fen,pwd_locked,created_at) '
                        'VALUES(?,?,?,?,?,?,0,?)',
                        (nv_no, a['id'], new_status, pwd_to_store, 0, 2000000, ts))
                    new_card_id = cur.lastrowid
                    conn.execute("UPDATE bank_cards SET status='CANCELLED' WHERE id=?", (c['id'],))
                    if lr:
                        conn.execute("UPDATE voucher_loss_records SET status='REPLACED',solved_at=?,updated_at=? WHERE id=?",
                                     (ts, ts, lr['id']))
                fee_total = total_charge
                items = [{'old_card_no': c['card_no'], 'old_card_masked': _mask_no(c['card_no']),
                          'new_card_no': nv_no, 'new_card_masked': _mask_no(nv_no),
                          'mode': mode_label + ('（保号换芯）' if keep_no else '（换卡号）')}]
                extra_meta = {'card_id': c['id'], 'old_card_no': c['card_no'], 'new_card_id': new_card_id,
                              'new_card_no': nv_no, 'keep_number': bool(keep_no), 'loss_no': lr['loss_no'] if lr else None,
                              'fee_fen': total_charge, 'fee_method': method, 'password_updated': bool(new_pwd)}
                notes = ['新卡继承账户 %s 关联关系，不另立账户、不复制本金；原卡状态保留为已作废，历史轨迹可追溯' % a['account_no'],
                         '密码仅保存加盐哈希，任何回单、日志与接口均不返回明文密码']
                # 创建流水以关联尾箱成品卡领用
                tid, tno, eid, eno = _new_txn(conn, user, bd, ttype, a, 0, total_charge,
                                              '%s：%s → %s' % (mode_label, _mask_no(c['card_no']), _mask_no(nv_no)),
                                              key, fee_lines)
                if not keep_no:
                    conn.execute('UPDATE vouchers SET status="USED",used_by=?,txn_id=?,updated_at=? WHERE id=?',
                                 (user['id'], tid, ts, nv['id']))
                    ob_rows.append(_ob_add(conn, user, bd, 'OUT', 'DEBIT_CARD', 1, tid, act, mode_label + '付出成品卡'))
                    notes.append('表外登记：9011 借记卡成品卡表外付出 1 张，尾箱库存同步减少 1 张')
                _apply_cashbox(conn, user, cb_id, tid, 'IN', total_charge, mode_label + '工本费')
                new_card_no = nv_no
                keep_same = keep_no
                _mark_success_pack(conn, user, ['CARD_UNLOSS_OR_REPLACE'])
                title = '银行卡换卡回单' if act == 'CHANGE' else '银行卡挂失补卡回单'

            elif act == 'PWD_CHANGE':
                if not new_pwd:
                    raise BizError('请填写新交易密码 new_password', 'PWD_FORMAT')
                h, salt = db.hash_password(new_pwd)
                conn.execute('UPDATE bank_cards SET pwd_hash=?,fail_count=0,pwd_locked=0 WHERE id=?',
                             ('%s$%s' % (h, salt), c['id']))
                fee_total, method = _flat_fee(conn, data, 0)
                fee_lines, cb_id = _charge_fee(conn, user, a, bd, fee_total, method, 'PWD_CHANGE', '密码修改手续费') if fee_total else ([], None)
                items = [{'card_masked': _mask_no(c['card_no']), 'pwd_locked': False, 'fail_count': 0}]
                extra_meta = {'card_id': c['id'], 'card_no': c['card_no'], 'fee_fen': fee_total, 'fee_method': method}
                tid, tno, eid, eno = _new_txn(conn, user, bd, 'VCH_CARD_PWD_CHANGE', a, 0, fee_total,
                                              '交易密码修改（卡号脱敏 %s）' % _mask_no(c['card_no']), key, fee_lines)
                _apply_cashbox(conn, user, cb_id, tid, 'IN', fee_total, '密码修改手续费')
                notes = ['密码修改成功：错误计数已清零，新密码加盐哈希入库；旧密码哈希立即失效']
                _mark(conn, user, 'CARD_PWD_SAFE', '交易密码安全修改成功', True)
                title = '银行卡密码修改回单'
                new_card_no = c['card_no']
                keep_same = True
                lr = None

            elif act == 'PWD_RESET':
                sup = _verify_supervisor(conn, user, data, 'PWD_RESET', 0)
                if not _truth(data.get('id_verified')):
                    raise BizError('密码挂失重置须先完成本人有效身份证件核验（id_verified=true）', 'ID_REQUIRED')
                if not new_pwd:
                    raise BizError('请设置新的 6 位交易密码（new_password + confirm_password）', 'PWD_FORMAT')
                h, salt = db.hash_password(new_pwd)
                old_locked = c['pwd_locked']
                conn.execute('UPDATE bank_cards SET pwd_hash=?,fail_count=0,pwd_locked=0 WHERE id=?',
                             ('%s$%s' % (h, salt), c['id']))
                items = [{'card_masked': _mask_no(c['card_no']), 'pwd_locked_before': bool(old_locked), 'pwd_locked': False}]
                extra_meta = {'card_id': c['id'], 'card_no': c['card_no'], 'supervisor_id': sup['id'], 'id_verified': True,
                              'phone_verified': _truth(data.get('phone_verified'))}
                tid, tno, eid, eno = _new_txn(conn, user, bd, 'VCH_CARD_PWD_RESET', a, 0, 0,
                                              '密码挂失重置（卡号 %s，主管授权）' % _mask_no(c['card_no']), key, None,
                                              supervisor_id=sup['id'])
                notes = ['本操作仅重置交易密码并解除密码锁，属于授权内安全重置，不冲减账户余额、不产生会计记账分录',
                         '主管 %s 已现场授权（授权人≠经办人，授权记录已入库）' % sup['real_name']]
                if c['status'] == 'LOST':
                    notes.append('注意：本卡卡片状态仍为“已挂失”，密码重置不代替卡片解挂，请另行办理解挂或挂失补卡')
                _mark(conn, user, 'CARD_PWD_RESET', '密码挂失重置成功', True)
                _mark(conn, user, 'CARD_PWD_SAFE', '密码挂失重置解锁完成', True)
                title = '密码挂失重置授权回单'
                new_card_no = c['card_no']
                keep_same = True
                lr = None
                fee_total, method = 0, 'ACCOUNT'
            else:
                # ACTIVATE / CLOSE 附加标准卡操作
                if act == 'ACTIVATE':
                    if c['status'] != 'INACTIVE':
                        raise BizError('只有未激活（INACTIVE）状态的银行卡需要激活，当前状态 %s' % c['status'])
                    conn.execute("UPDATE bank_cards SET status='NORMAL' WHERE id=?", (c['id'],))
                    msg = '银行卡已激活为 NORMAL'
                else:
                    if c['status'] == 'CANCELLED':
                        raise BizError('银行卡已经是已销卡/作废状态')
                    conn.execute("UPDATE bank_cards SET status='CANCELLED' WHERE id=?", (c['id'],))
                    msg = '银行卡已销卡（CANCELLED）'
                items = [{'card_masked': _mask_no(c['card_no']), 'message': msg}]
                extra_meta = {'card_id': c['id'], 'card_no': c['card_no']}
                tid, tno, eid, eno = _new_txn(conn, user, bd, 'VCH_CARD_' + act, a, 0, 0, msg, key)
                new_card_no = c['card_no']
                keep_same = act == 'ACTIVATE'
                title = '银行卡状态变更回单'
                lr = None

            # 更新挂失记录关联流水（换卡场景）
            if 'lr' in locals() and lr is not None and act in ('UNLOSS_REPLACE', 'CHANGE'):
                pass
            new_row = conn.execute('SELECT id,card_no,account_id,status,fail_count,daily_limit_fen,pwd_locked,created_at '
                                   'FROM bank_cards WHERE id=?', (new_card_id if 'new_card_id' in locals() else c['id'],)).fetchone()
            card_out = dict(new_row)
            card_out['card_masked'] = _mask_no(card_out['card_no'])
            card_out['pwd_locked'] = bool(card_out.get('pwd_locked'))
            acct_now = conn.execute('SELECT balance_fen FROM accounts WHERE id=?', (a['id'],)).fetchone()['balance_fen']
            lines_out = _txno_lines(conn, eid)
            r = {
                'ok': True, 'receipt_no': 'CD-' + tno[-8:], 'title': title, 'action': act, 'action_label': CARD_ACTION_LABEL[act],
                'biz_category': '银行卡管理', 'txn_id': tid, 'txn_no': tno, 'business_date': bd,
                'teller_id': user['id'], 'teller_name': user['real_name'], 'teller_no': _ud(user).get('teller_no'),
                'supervisor_name': sup['real_name'] if sup else None, 'account_no': a['account_no'], 'account_id': a['id'],
                'customer_name': conn.execute('SELECT name FROM customers WHERE id=?', (a['customer_id'],)).fetchone()[0],
                'card_no_masked': _mask_no(c['card_no']), 'new_card_no_masked': _mask_no(new_card_no),
                'card_no': new_card_no if keep_same else None, 'items': items, 'card': card_out,
                'cost': yuan(0), 'fee': yuan(fee_total), 'fee_total': yuan(fee_total), 'fee_total_fen': fee_total,
                'fee_method': method, 'fee_method_label': '现金缴费' if method == 'CASH' else '账户扣款',
                'journal_lines': lines_out, 'off_balance': [x for x in ob_rows if x], 'notes': notes,
                'balance_after': yuan(acct_now), 'message': '银行卡业务办理成功，密码与敏感信息已按安全规范处理',
                'receipt_stamp': '模拟教学专用',
            }
            _save_log(conn, act, 'CARD', tid, a, user, bd, extra_meta, r, card_id=c['id'], sup_id=(sup['id'] if sup else None))
            _mark(conn, user, 'VM_RECEIPT', '已生成银行卡业务回单', True)
            return r
    except BizError as e:
        code = {'PWD_CHANGE': 'CARD_PWD_SAFE', 'PWD_RESET': 'CARD_PWD_RESET', 'LOSS': 'CARD_LOSS_V2'}.get(act, 'CARD_UNLOSS_OR_REPLACE')
        _mark(conn, user, code, e.message, False)
        raise


def pwd_change_legacy(conn, user, card_id, data):
    """供原 /api/cards/<id>/pwd 路由复用：强制旧密码、强密码规则、错误计数与锁定。"""
    _require_operate(conn, user)
    key, replay = _check_idem(conn, data)
    if replay:
        return replay
    c = conn.execute('SELECT * FROM bank_cards WHERE id=?', (card_id,)).fetchone()
    if not c:
        raise BizError('银行卡不存在', 'NO_CARD', 404)
    if c['status'] != 'NORMAL':
        raise BizError('当前卡片状态（%s）不允许修改密码' % c['status'], 'CARD_NOT_NORMAL')
    old_p = _password_gate(conn, c, data, allow_locked=False)
    new_p = _validate_new_password(dict(data, legacy_new=True), old_p, allow_empty=False)
    with _tx(conn):
        h, salt = db.hash_password(new_p)
        conn.execute('UPDATE bank_cards SET pwd_hash=?,fail_count=0,pwd_locked=0 WHERE id=?', ('%s$%s' % (h, salt), c['id']))
        audit(conn, user, 'CARD_PWD', 'card:%s' % c['card_no'], '密码修改（已校验原密码、强密码规则）')
        oplog(conn, user, 'CARD_PWD', 'card', c['id'])
    return {'ok': True, 'card_id': c['id'], 'card_masked': _mask_no(c['card_no']), 'pwd_locked': False,
            'message': '交易密码修改成功'}


# ---------------------------------------------------------------- 表外台账、勾稽、入库与盘点
def off_balance_ledger(conn, user, q=None):
    _require_view(conn, user)
    q = q or {}
    w, args = ['1=1'], []
    if q.get('voucher_type'):
        w.append('voucher_type=?')
        args.append(q['voucher_type'])
    if q.get('direction'):
        w.append('direction=?')
        args.append(q['direction'])
    if q.get('date_from'):
        w.append('business_date>=?')
        args.append(q['date_from'])
    if q.get('date_to'):
        w.append('business_date<=?')
        args.append(q['date_to'])
    where = ' AND '.join(w)
    total = conn.execute('SELECT COUNT(*) FROM off_balance_entries WHERE ' + where, args).fetchone()[0]
    page, size = max(1, int(q.get('page') or 1)), min(500, max(1, int(q.get('size') or 50)))
    rows = [dict(r) for r in conn.execute('SELECT * FROM off_balance_entries WHERE ' + where +
                                        ' ORDER BY id DESC LIMIT ? OFFSET ?', args + [size, (page - 1) * size]).fetchall()]
    for r in rows:
        r['direction_label'] = '收入（入库/退回）' if r['direction'] == 'IN' else '付出（出售/领出）'
        r['amount'] = yuan(r['amount_fen'])
    summary = [dict(r) for r in conn.execute(
        "SELECT voucher_type, COALESCE(MAX(voucher_name),voucher_type) name, "
        "SUM(CASE WHEN direction='IN' THEN qty ELSE 0 END) in_qty, "
        "SUM(CASE WHEN direction='OUT' THEN qty ELSE 0 END) out_qty, "
        "SUM(CASE WHEN direction='IN' THEN amount_fen ELSE -amount_fen END) net_amount_fen, "
        "SUM(CASE WHEN direction='IN' THEN qty ELSE -qty END) balance_qty "
        "FROM off_balance_entries WHERE book='TELLER' GROUP BY voucher_type ORDER BY voucher_type").fetchall()]
    for s in summary:
        s['balance_amount'] = yuan(s['net_amount_fen'])
    return {'total': total, 'page': page, 'size': size, 'items': rows, 'summary': summary}


def reconcile(conn, user):
    _require_view(conn, user)
    # 1) 表内试算平衡与表外剔除检查
    tb = conn.execute(
        "SELECT COALESCE(SUM(CASE WHEN l.direction='DEBIT' THEN l.amount_fen ELSE 0 END),0) dr, "
        "COALESCE(SUM(CASE WHEN l.direction='CREDIT' THEN l.amount_fen ELSE 0 END),0) cr "
        "FROM journal_lines l JOIN journal_entries e ON e.id=l.entry_id "
        "LEFT JOIN accounting_subjects s ON s.code=l.subject_code "
        "WHERE e.status='POSTED' AND (s.category IS NULL OR s.category<>'OFF_BALANCE')").fetchone()
    ob_posted = conn.execute(
        "SELECT COUNT(*) c FROM journal_lines l JOIN journal_entries e ON e.id=l.entry_id "
        "JOIN accounting_subjects s ON s.code=l.subject_code "
        "WHERE s.category='OFF_BALANCE' AND e.status='POSTED'").fetchone()['c']
    ob_phys = []
    for vt in MANAGED_VT:
        vname_row = conn.execute('SELECT name FROM voucher_types WHERE code=?', (vt,)).fetchone()
        vname = vname_row['name'] if vname_row else vt
        stock_q = conn.execute("SELECT COUNT(*) FROM vouchers WHERE type_code=? AND status='STOCK'", (vt,)).fetchone()[0]
        issued_q = conn.execute("SELECT COUNT(*) FROM vouchers WHERE type_code=? AND status='ISSUED'", (vt,)).fetchone()[0]
        sold_q = conn.execute("SELECT COUNT(*) FROM vouchers WHERE type_code=? AND status='SOLD'", (vt,)).fetchone()[0]
        lost_q = conn.execute("SELECT COUNT(*) FROM vouchers WHERE type_code=? AND status='LOST'", (vt,)).fetchone()[0]
        ob_row = conn.execute("SELECT COALESCE(SUM(CASE WHEN direction='IN' THEN qty ELSE -qty END),0) q "
                              "FROM off_balance_entries WHERE voucher_type=? AND book='TELLER'", (vt,)).fetchone()
        ob_q = ob_row['q'] or 0
        phys_q = stock_q + issued_q
        ob_phys.append({
            'voucher_type': vt, 'name': vname, 'stock_qty': stock_q, 'issued_qty': issued_q,
            'physical_teller_qty': phys_q, 'off_balance_qty': ob_q, 'qty_diff': phys_q - ob_q,
            'in_sync': phys_q == ob_q, 'sold_outside_qty': sold_q, 'lost_outside_qty': lost_q,
            'formula': '实存（库存 STOCK + 柜员已领用 ISSUED）= 表外 9011 净收入数量',
        })
    # 客户台账公式汇总
    ch = []
    for vt in CHQ_TYPES:
        s = conn.execute("SELECT COUNT(*) c FROM voucher_customer_holdings WHERE voucher_type=? AND sale_txn_id IS NOT NULL", (vt,)).fetchone()['c']
        canc = conn.execute('SELECT COUNT(*) FROM voucher_customer_holdings WHERE voucher_type=? AND cancelled_sale=1', (vt,)).fetchone()[0]
        vp = conn.execute("SELECT COUNT(*) FROM voucher_customer_holdings WHERE voucher_type=? AND status='VERIFIED' AND verify_reason='PAYMENT'", (vt,)).fetchone()[0]
        vv = conn.execute("SELECT COUNT(*) FROM voucher_customer_holdings WHERE voucher_type=? AND status='VERIFIED' AND verify_reason<>'PAYMENT'", (vt,)).fetchone()[0]
        cur_out = conn.execute("SELECT COUNT(*) FROM voucher_customer_holdings WHERE voucher_type=? AND status IN ('SOLD','LOST_HOLD') AND id IN (SELECT MAX(id) FROM voucher_customer_holdings GROUP BY voucher_no)", (vt,)).fetchone()[0]
        # 累计公式按发生笔数汇总，当前在外按每号码最新台账计
        cur_latest_sold = conn.execute("SELECT COUNT(*) FROM voucher_customer_holdings WHERE voucher_type=? AND id IN (SELECT MAX(id) FROM voucher_customer_holdings GROUP BY voucher_no)", (vt,)).fetchone()[0]
        ch.append({'voucher_type': vt, 'name': CHQ_TYPES[vt], 'cum_sold_events': s, 'cancel_return_events': canc,
                   'verified_payment_rows': vp, 'voided_rows': vv, 'current_outstanding': cur_out,
                   'formula_ok': (s - canc - vp - vv) == cur_out})
    return {
        'balanced': tb['dr'] == tb['cr'] and ob_posted == 0, 'trial_balance': {'debit': yuan(tb['dr']), 'credit': yuan(tb['cr'])},
        'off_balance_posted_in_gl_count': ob_posted, 'physical_vs_off_balance': ob_phys,
        'physical_all_synced': all(x['in_sync'] for x in ob_phys),
        'customer_formula': ch, 'customer_all_ok': all(x['formula_ok'] for x in ch),
        'unit_price_note': '表外单价采用教学假定值 %s 分/份（参数 vch_off_balance_unit_fen 可调）；表外数量与实物勾稽，金额不进总账资产负债表' %
                           _p_int(conn, 'vch_off_balance_unit_fen', 100),
    }


def holdings_list(conn, user, q=None):
    _require_view(conn, user)
    q = q or {}
    w, args = ['1=1'], []
    if q.get('account_id'):
        w.append('h.account_id=?')
        args.append(q['account_id'])
    if q.get('account_no'):
        w.append('a.account_no=?')
        args.append(q['account_no'])
    if q.get('voucher_type'):
        w.append('h.voucher_type=?')
        args.append(q['voucher_type'])
    if q.get('status'):
        w.append('h.status=?')
        args.append(q['status'])
    if q.get('only_latest') != '0':
        w.append('h.id IN (SELECT MAX(id) FROM voucher_customer_holdings GROUP BY voucher_no)')
    where = ' AND '.join(w)
    total = conn.execute('SELECT COUNT(*) FROM voucher_customer_holdings h JOIN accounts a ON a.id=h.account_id WHERE ' + where,
                         args).fetchone()[0]
    page, size = max(1, int(q.get('page') or 1)), min(500, max(1, int(q.get('size') or 50)))
    rows = [dict(r) for r in conn.execute(
        'SELECT h.*,a.account_no,c.name customer_name FROM voucher_customer_holdings h '
        'JOIN accounts a ON a.id=h.account_id LEFT JOIN customers c ON c.id=h.customer_id WHERE ' + where +
        ' ORDER BY h.id DESC LIMIT ? OFFSET ?', args + [size, (page - 1) * size]).fetchall()]
    for r in rows:
        r['status_label'] = HOLDING_STATUS.get(r['status'], r['status'])
        r['type_name'] = CHQ_TYPES.get(r['voucher_type'], r['voucher_type'])
        r['face_amount'] = yuan(r['face_amount_fen'])
    return {'total': total, 'page': page, 'size': size, 'items': rows}


def media_list(conn, user, q=None):
    _require_view(conn, user)
    q = q or {}
    w, args = ['1=1'], []
    if q.get('account_id'):
        w.append('m.account_id=?')
        args.append(q['account_id'])
    if q.get('media_type'):
        w.append('m.media_type=?')
        args.append(q['media_type'])
    if q.get('status'):
        w.append('m.status=?')
        args.append(q['status'])
    if q.get('q'):
        w.append('(m.media_no LIKE ? OR a.account_no LIKE ? OR c.name LIKE ?)')
        args += ['%%%s%%' % q['q']] * 3
    where = ' AND '.join(w)
    rows = [dict(r) for r in conn.execute(
        'SELECT m.*,a.account_no,c.name customer_name FROM account_media m JOIN accounts a ON a.id=m.account_id '
        'LEFT JOIN customers c ON c.id=a.customer_id WHERE ' + where + ' ORDER BY m.id DESC LIMIT 200', args).fetchall()]
    for r in rows:
        r['status_label'] = MEDIA_STATUS.get(r['status'], r['status'])
        r['media_type_label'] = MEDIA_TYPES.get(r['media_type'], r['media_type'])
    return {'total': len(rows), 'items': rows}


def loss_list(conn, user, q=None):
    _require_view(conn, user)
    q = q or {}
    w, args = ['1=1'], []
    if q.get('biz_kind'):
        w.append('l.biz_kind=?')
        args.append(q['biz_kind'])
    if q.get('status'):
        w.append('l.status=?')
        args.append(q['status'])
    if q.get('account_id'):
        w.append('l.account_id=?')
        args.append(q['account_id'])
    rows = [dict(r) for r in conn.execute(
        'SELECT l.*,a.account_no FROM voucher_loss_records l LEFT JOIN accounts a ON a.id=l.account_id WHERE ' + ' AND '.join(w) +
        ' ORDER BY l.id DESC LIMIT 200', args).fetchall()]
    for r in rows:
        r['fee'] = yuan(r['fee_fen'])
        r['biz_kind_label'] = {'MEDIA': '存折/存单', 'CHEQUE': '支票', 'CARD': '银行卡'}.get(r['biz_kind'], r['biz_kind'])
        if r['voucher_no'] and r['biz_kind'] == 'CARD':
            r['voucher_no_masked'] = _mask_no(r['voucher_no'])
    return {'total': len(rows), 'items': rows}


def action_list(conn, user, q=None):
    _require_view(conn, user)
    q = q or {}
    w, args = ['1=1'], []
    if q.get('biz_type'):
        w.append('l.biz_type=?')
        args.append(q['biz_type'])
    if q.get('action'):
        w.append('l.action=?')
        args.append(q['action'])
    if q.get('status'):
        w.append('l.status=?')
        args.append(q['status'])
    rows = [dict(r) for r in conn.execute(
        'SELECT l.id,l.action,l.biz_type,l.txn_id,l.original_txn_id,l.account_id,l.operator_id,l.supervisor_id,l.business_date,'
        'l.status,l.created_at,l.receipt_json,a.account_no FROM voucher_action_logs l LEFT JOIN accounts a ON a.id=l.account_id WHERE ' +
        ' AND '.join(w) + ' ORDER BY l.id DESC LIMIT 100', args).fetchall()]
    for r in rows:
        r['receipt'] = json.loads(r.pop('receipt_json')) if r.get('receipt_json') else None
    return {'total': len(rows), 'items': rows}


def stock_in(conn, user, data):
    _require_operate(conn, user)
    vtype = (data.get('voucher_type') or data.get('type_code') or '').upper()
    if vtype not in MANAGED_VT:
        raise BizError('请选择有效的重空凭证种类（%s）' % '/'.join(MANAGED_VT))
    key, replay = _check_idem(conn, data)
    if replay:
        return replay
    with _tx(conn):
        bd, _ = _bd(conn, user)
        if data.get('start_no') and data.get('end_no'):
            numbers = _range_values(data['start_no'], data['end_no'])
        else:
            qty = int(data.get('qty') or 25)
            if qty <= 0 or qty > 1000:
                raise BizError('单次入库数量须在 1~1000 之间')
            mx = conn.execute("SELECT MAX(CAST(voucher_no AS INTEGER)) m FROM vouchers WHERE type_code=? AND voucher_no GLOB '[0-9]*'",
                              (vtype,)).fetchone()['m'] or 10000000
            start = int(mx) + 1
            numbers = [str(start + i).zfill(8) for i in range(qty)]
        dup = []
        ts = db.now()
        b_id = _ud(user).get('branch_id') or 1
        for n in numbers:
            if conn.execute('SELECT 1 FROM vouchers WHERE voucher_no=?', (n,)).fetchone():
                dup.append(n)
            else:
                conn.execute('INSERT INTO vouchers(type_code,voucher_no,branch_id,status,created_at,updated_at) '
                             'VALUES(?,?,?,?,?,?)', (vtype, n, b_id, 'STOCK', ts, ts))
        if dup:
            raise BizError('以下号码已在库存台账中存在，不能重复入库：%s' % '、'.join(dup[:10]), 'STOCK_DUP')
        qty = len(numbers)
        # 机构重空领入：借记表外 9011（表外收入，不进会计分录）
        pseudo_a = None
        memo = '机构重空领入入库 %s 共%d份（%s~%s）' % (vtype, qty, numbers[0], numbers[-1])
        # 直接复用 _ob_add；内部只需要 user 信息，单独创建无分录流水关联审计
        cur = conn.execute(
            'INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,amount_fen,fee_fen,business_date,memo,idem_key,'
            'created_at,posted_at) VALUES(?,?,?,?,?,?,0,?,?,?,?,?)',
            (txn_no(conn), 'VCH_STOCK_IN', 'POSTED', b_id, user['id'], 0, bd, memo, key, ts, ts))
        tid = cur.lastrowid
        tno = conn.execute('SELECT txn_no FROM transactions WHERE id=?', (tid,)).fetchone()[0]
        ob = _ob_add(conn, user, bd, 'IN', vtype, qty, tid, 'STOCK_IN', memo)
        r = {'ok': True, 'receipt_no': 'IN-' + tno[-8:], 'title': '机构重空领用入库回单', 'action': 'STOCK_IN',
             'action_label': '机构重空领入', 'biz_category': '凭证库存', 'txn_id': tid, 'txn_no': tno, 'business_date': bd,
             'start_no': numbers[0], 'end_no': numbers[-1], 'qty': qty, 'fee_total': '0.00', 'fee_method': 'ACCOUNT',
             'fee_method_label': '不涉及现金', 'journal_lines': [], 'off_balance': [ob] if ob else [],
             'notes': ['本次入库增加实物 STOCK 库存与表外 9011 表外收入，不产生借贷记账分录（借记表外科目 9011）'],
             'receipt_stamp': '模拟教学专用'}
        audit(conn, user, 'VCH_STOCK_IN', 'vch:%s' % tid, memo)
        return r


def stock_teller(conn, user, data):
    """柜员领用/缴回复用原凭证模块规则；STOCK↔ISSUED 均属柜员持有，表外数量不变。"""
    _require_operate(conn, user)
    from . import engine
    act = (data.get('action') or 'TAKE').upper()
    vtype = (data.get('voucher_type') or data.get('type_code') or 'CHQ_CASH').upper()
    if act == 'TAKE':
        res = engine.take_vouchers(conn, user, vtype, int(data.get('qty') or 25))
        return {'ok': True, 'message': '柜员领用成功 %d 份（机构库存→本人领用，表外数量不变）' % res['taken'],
                'result': res, 'off_balance_change': 0}
    # 缴回：将本人未使用 ISSUED 凭证退回 STOCK
    vtype_rows = conn.execute("SELECT voucher_no FROM vouchers WHERE holder_id=? AND type_code=? AND status='ISSUED' "
                              'ORDER BY id LIMIT ?', (user['id'], vtype, min(100, int(data.get('qty') or 25)))).fetchall()
    for r in vtype_rows:
        _ops.return_voucher(conn, user, r['voucher_no'])
    return {'ok': True, 'message': '已缴回未用凭证 %d 份至机构库存' % len(vtype_rows), 'returned': len(vtype_rows),
            'off_balance_change': 0}


def off_balance_adjust_legacy(conn, vtype, qty, ref_type, memo):
    """供存量凭证使用/作废钩子同步 9011 柜员库存（仅针对已纳入 v1.5 期初建账的重空种类）。"""
    if vtype not in MANAGED_VT:
        return None
    marker = conn.execute("SELECT value FROM params WHERE key='vch_m15_opening_seeded'").fetchone()
    if not marker:
        return None
    return _ob_add(conn, {'id': 0, 'branch_id': None, 'real_name': '柜面联动'}, today(), 'OUT',
                   vtype, qty, None, ref_type, memo)


def check_cheque_payable(conn, voucher_no, drawer_account_id=None):
    vno = str(voucher_no or '').strip()
    h = _latest_holdings(conn, [vno]).get(vno)
    v = conn.execute('SELECT * FROM vouchers WHERE voucher_no=?', (vno,)).fetchone()
    reasons = []
    if not v and not h:
        return {'voucher_no': vno, 'payable': False, 'code': 'CHEQUE_UNKNOWN', 'status': 'UNKNOWN',
                'reasons': ['该支票号码不存在于本行凭证或客户领用台账']}
    if v and v['type_code'] not in CHQ_TYPES:
        reasons.append('该号码不是支票凭证种类')
    if v and v['type_code'] in CHQ_TYPES:
        pass
    status = h['status'] if h else (v['status'] if v else 'UNKNOWN')
    if h and drawer_account_id and h['account_id'] != int(drawer_account_id):
        reasons.append('支票领用账户与出票人付款账户不一致')
    if h:
        if h['status'] == 'LOST_HOLD':
            reasons.append('该支票已挂失止付（LOST_HOLD），拒绝付款/兑付；若属司法止付同样严禁兑付')
        elif h['status'] == 'VERIFIED':
            reasons.append('该支票已经核销（%s），不得重复提示付款' % VERIFY_REASONS.get(h['verify_reason'], h['verify_reason']))
        elif h['status'] == 'RETURNED_VOID':
            reasons.append('该支票已退回作废或注销，不得付款')
        elif h['status'] != 'SOLD':
            reasons.append('支票客户台账状态异常：%s' % h['status'])
    elif v:
        if v['status'] == 'LOST':
            reasons.append('该支票已挂失，拒绝付款')
        elif v['status'] in ('VOID', 'USED'):
            reasons.append('该支票已作废或已使用（状态 %s）' % v['status'])
        elif v['status'] in ('STOCK', 'ISSUED'):
            reasons.append('该支票尚未出售给客户，不能作为已领用支票兑付')
    return {'voucher_no': vno, 'payable': not reasons,
            'code': 'OK' if not reasons else ('CHEQUE_LOST' if '挂失' in ''.join(reasons) else 'CHEQUE_NOT_PAYABLE'),
            'status': status, 'status_label': HOLDING_STATUS.get(status, status),
            'account_id': h['account_id'] if h else None, 'reasons': reasons}


def check_cheque(conn, user, data):
    _require_view(conn, user)
    res = check_cheque_payable(conn, data.get('voucher_no') or data.get('check_no'),
                               data.get('drawer_account_id'))
    if not res['payable'] and res['code'] == 'CHEQUE_LOST':
        _mark(conn, user, 'CHQ_STOP_PAY', '成功拦截挂失止付支票兑付：' + data.get('voucher_no', ''), True)
    return res


