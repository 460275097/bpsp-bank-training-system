# -*- coding: utf-8 -*-
"""核心：会话、鉴权、权限、审计、业务日期、金额换算。"""
import datetime
import json
import secrets
import threading
import time
import os
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

from . import db


class BizError(Exception):
    def __init__(self, message, code='BIZ_ERROR', status=400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


SESSIONS = {}
LOCK = threading.RLock()


def login(username, password, ip='', db_path=None):
    conn = db.connect(db_path)
    try:
        u = conn.execute('SELECT * FROM users WHERE username=?', (username,)).fetchone()
        if not u:
            raise BizError('账号或密码错误', 'AUTH_FAILED', 401)
        if u['status'] != 'ENABLED':
            raise BizError('账号已停用，请联系管理员', 'ACCOUNT_DISABLED', 403)
        if u['locked_until'] and u['locked_until'] > db.now():
            raise BizError('连续登录失败次数过多，账号临时锁定，请稍后再试', 'ACCOUNT_LOCKED', 423)
        h, _ = db.hash_password(password, u['salt'])
        if h != u['password_hash']:
            fails = u['failed_count'] + 1
            locked = None
            if fails >= 5:
                locked = (datetime.datetime.now() + datetime.timedelta(minutes=15)).strftime('%Y-%m-%d %H:%M:%S')
                fails = 0
            conn.execute('UPDATE users SET failed_count=?, locked_until=? WHERE id=?', (fails, locked, u['id']))
            conn.execute('INSERT INTO audit_logs(user_id,username,role,action,target,detail,ip,created_at) '
                         'VALUES(?,?,?,?,?,?,?,?)',
                         (u['id'], u['username'], u['role'], 'LOGIN_FAILED', 'auth', '密码错误', ip, db.now()))
            raise BizError('账号或密码错误', 'AUTH_FAILED', 401)
        conn.execute('UPDATE users SET failed_count=0, locked_until=NULL WHERE id=?', (u['id'],))
        conn.execute('INSERT INTO audit_logs(user_id,username,role,branch_id,action,target,detail,ip,created_at) '
                     'VALUES(?,?,?,?,?,?,?,?,?)',
                     (u['id'], u['username'], u['role'], u['branch_id'], 'LOGIN', 'auth', '', ip, db.now()))
        token = secrets.token_urlsafe(24)
        SESSIONS[token] = {'user_id': u['id'], 'created': db.now(), 'ip': ip,
                           'db_path': db_path, 'last': time.time()}
        return token, u
    finally:
        conn.close()


def logout(token):
    SESSIONS.pop(token, None)


def session_of(token):
    """取会话；超过空闲超时则失效作废。"""
    if not token:
        return None
    s = SESSIONS.get(token)
    if not s:
        return None
    limit = int(os.environ.get('BPSP_SESSION_TIMEOUT_MIN') or 0)
    if not limit:
        try:
            conn = db.connect(s.get('db_path'))
            try:
                v = conn.execute("SELECT value FROM params WHERE key='session_timeout_min'").fetchone()
                limit = int(float(v[0])) if v else 120
            finally:
                conn.close()
        except Exception:
            limit = 120
    if limit and time.time() - s.get('last', time.time()) > limit * 60:
        SESSIONS.pop(token, None)
        return None
    s['last'] = time.time()
    return s


def db_path_of(token):
    s = SESSIONS.get(token)
    return s.get('db_path') if s else None


def get_user(token):
    s = session_of(token)
    if not s:
        return None
    conn = db.connect(s.get('db_path'))
    try:
        u = conn.execute('SELECT * FROM users WHERE id=?', (s['user_id'],)).fetchone()
        return u
    finally:
        conn.close()


def perms_of(conn, role):
    r = conn.execute('SELECT permissions FROM roles WHERE code=?', (role,)).fetchone()
    if not r:
        return set()
    return set(p.strip() for p in r['permissions'].split(',') if p.strip())


def can(conn, user, perm):
    perms = perms_of(conn, user['role'])
    if '*' in perms:
        return True
    if perm in perms:
        return True
    head = perm.split('.')[0]
    return head + '.*' in perms


def require(conn, user, perm):
    if not can(conn, user, perm):
        raise BizError('当前岗位（%s）无此操作权限：%s' % (user['role'], perm), 'FORBIDDEN', 403)


def money(value, field='金额'):
    """把“元”输入转成分（整数）。"""
    if value is None or value == '':
        raise BizError('%s不能为空' % field, 'INVALID_AMOUNT')
    try:
        d = Decimal(str(value).replace(',', '').strip())
    except (InvalidOperation, ValueError):
        raise BizError('%s格式不正确' % field, 'INVALID_AMOUNT')
    if d <= 0:
        raise BizError('%s必须大于 0' % field, 'INVALID_AMOUNT')
    return int(d.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) * 100)


def yuan(fen):
    if fen is None:
        return None
    return float(Decimal(fen) / 100)


def audit(conn, user, action, target='', detail='', ip=''):
    conn.execute('INSERT INTO audit_logs(user_id,username,role,branch_id,action,target,detail,ip,created_at) '
                 'VALUES(?,?,?,?,?,?,?,?,?)',
                 (user['id'] if user else None, user['username'] if user else None,
                  user['role'] if user else None, user['branch_id'] if user else None,
                  action, target, detail, ip, db.now()))


def oplog(conn, user, action, target_type='', target_id=None, result='OK', detail=''):
    conn.execute('INSERT INTO operation_logs(user_id,action,target_type,target_id,result,detail,created_at) '
                 'VALUES(?,?,?,?,?,?,?)',
                 (user['id'], action, target_type, target_id, result, detail, db.now()))


def today():
    return datetime.date.today().isoformat()


def branch_day(conn, branch_id):
    """返回 (business_date, status)。教师可开门/关门。"""
    row = conn.execute('SELECT * FROM business_days WHERE branch_id=? ORDER BY business_date DESC LIMIT 1',
                       (branch_id,)).fetchone()
    if not row:
        return today(), 'CLOSED'
    return row['business_date'], row['status']


def next_no(conn, table, field, prefix, width=6):
    n = conn.execute('SELECT COUNT(*) FROM %s' % table).fetchone()[0] + 1
    while True:
        no = '%s%0*d' % (prefix, width, n)
        if not conn.execute('SELECT 1 FROM %s WHERE %s=?' % (table, field), (no,)).fetchone():
            return no
        n += 1


def txn_no(conn):
    today_s = datetime.date.today().strftime('%Y%m%d')
    n = conn.execute("SELECT COUNT(*) FROM transactions WHERE txn_no LIKE ?", ('TX%s%%' % today_s,)).fetchone()[0] + 1
    while True:
        no = 'TX%s%05d' % (today_s, n)
        if not conn.execute('SELECT 1 FROM transactions WHERE txn_no=?', (no,)).fetchone():
            return no
        n += 1


def journal_no(conn, business_date):
    d = business_date.replace('-', '')
    n = conn.execute("SELECT COUNT(*) FROM journal_entries WHERE voucher_no LIKE ?", ('PZ%s%%' % d,)).fetchone()[0] + 1
    while True:
        no = 'PZ%s%04d' % (d, n)
        if not conn.execute('SELECT 1 FROM journal_entries WHERE voucher_no=?', (no,)).fetchone():
            return no
        n += 1


def param(conn, key, default=None):
    r = conn.execute('SELECT value FROM params WHERE key=?', (key,)).fetchone()
    return r['value'] if r else default


def cashbox_of(conn, teller_id, business_date):
    return conn.execute('SELECT * FROM cashboxes WHERE teller_id=? AND business_date=?',
                        (teller_id, business_date)).fetchone()


def require_open_day(conn, user):
    bd, status = branch_day(conn, user['branch_id'])
    if status != 'OPEN':
        raise BizError('本网点当前营业日为“未开门/已结账”，不能办理柜面交易，请先完成网点开门与柜员签到',
                       'DAY_CLOSED')
    # v1.6：柜员个人班后结账只限制本人当日柜面交易，不影响网点其他同事营业
    try:
        closed_self = conn.execute('SELECT 1 FROM teller_day_closes WHERE teller_id=? AND business_date=?',
                                   (user['id'], bd)).fetchone()
    except Exception:
        closed_self = None
    if closed_self:
        raise BizError('本人柜员今日已完成班后结账，不能继续办理柜面业务；如需继续练习请到「营业准备」重新签到开班',
                       'TELLER_SHIFT_CLOSED')
    return bd


def require_cashbox(conn, user, business_date):
    cb = cashbox_of(conn, user['id'], business_date)
    if not cb or cb['status'] != 'OPEN':
        raise BizError('未领用现金箱或现金箱已关闭，不能办理现金类交易', 'NO_CASHBOX')
    return cb


def pick_voucher(conn, user, type_code):
    v = conn.execute('SELECT * FROM vouchers WHERE type_code=? AND status="ISSUED" AND holder_id=? '
                     'ORDER BY id LIMIT 1', (type_code, user['id'])).fetchone()
    return v


def use_voucher(conn, user, type_code, txn_id, business_date):
    v = pick_voucher(conn, user, type_code)
    if not v:
        # 自动从库存领用一张，保证业务不中断（教学提示记入审计）
        stock = conn.execute('SELECT * FROM vouchers WHERE type_code=? AND status="STOCK" AND branch_id=? '
                             'ORDER BY id LIMIT 1', (type_code, user['branch_id'])).fetchone()
        if not stock:
            raise BizError('凭证库存不足：%s，请联系凭证管理员入库' % type_code, 'NO_VOUCHER')
        conn.execute('UPDATE vouchers SET status="ISSUED", holder_id=?, updated_at=? WHERE id=?',
                     (user['id'], db.now(), stock['id']))
        audit(conn, user, 'VOUCHER_AUTO_TAKE', 'vouchers', stock['voucher_no'])
        v = stock
    conn.execute('UPDATE vouchers SET status="USED", used_by=?, txn_id=?, updated_at=? WHERE id=?',
                 (user['id'], txn_id, db.now(), v['id']))
    oplog(conn, user, 'VOUCHER_USE', 'voucher', v['id'], 'OK', v['voucher_no'])
    try:
        from . import voucher_mgmt as _vm
        _vm.off_balance_adjust_legacy(conn, v['type_code'], 1, 'LEGACY_USE', '凭证实物使用减少柜员库存')
    except Exception:
        pass
    return v['voucher_no']


def post_entry(conn, user, txn_id, business_date, summary, lines):
    """lines: [(subject_code, 'DEBIT'/'CREDIT', fen)]；借贷必须平衡。"""
    debit = sum(a for _, d, a in lines if d == 'DEBIT')
    credit = sum(a for _, d, a in lines if d == 'CREDIT')
    if debit != credit:
        raise BizError('借贷不平衡（借 %d / 贷 %d 分），交易已回滚' % (debit, credit), 'UNBALANCED')
    for code, _, _ in lines:
        sc = conn.execute('SELECT category FROM accounting_subjects WHERE code=?', (code,)).fetchone()
        if sc and sc['category'] == 'OFF_BALANCE':
            raise BizError('表外科目（如 9011 重要空白凭证）不能进入借贷记账凭证与总账，请使用表外收付登记', 'OFF_BALANCE_IN_GL')
    no = journal_no(conn, business_date)
    cur = conn.execute('INSERT INTO journal_entries(voucher_no,txn_id,business_date,summary,status,amount_fen,created_by,posted_at) '
                       'VALUES(?,?,?,?,?,?,?,?)',
                       (no, txn_id, business_date, summary, 'POSTED', debit, user['id'], db.now()))
    eid = cur.lastrowid
    for code, direction, amt in lines:
        conn.execute('INSERT INTO journal_lines(entry_id,subject_code,direction,amount_fen,summary) '
                     'VALUES(?,?,?,?,?)', (eid, code, direction, amt, summary))
    return no, eid


def cashbox_move(conn, user, cashbox, txn_id, direction, amount_fen, reason):
    if direction == 'OUT' and cashbox['balance_fen'] < amount_fen:
        raise BizError('柜员现金箱余额不足（当前 %s 元），不能付款' % yuan(cashbox['balance_fen']), 'NO_CASH')
    newbal = cashbox['balance_fen'] + (amount_fen if direction == 'IN' else -amount_fen)
    conn.execute('UPDATE cashboxes SET balance_fen=? WHERE id=?', (newbal, cashbox['id']))
    conn.execute('INSERT INTO cashbox_movements(cashbox_id,txn_id,direction,amount_fen,balance_after_fen,reason,'
                 'operator_id,created_at) VALUES(?,?,?,?,?,?,?,?)',
                 (cashbox['id'], txn_id, direction, amount_fen, newbal, reason, user['id'], db.now()))


def get_account(conn, account_id):
    a = conn.execute('SELECT * FROM accounts WHERE id=?', (account_id,)).fetchone()
    if not a:
        raise BizError('账户不存在', 'NO_ACCOUNT', 404)
    return a


def check_account_tradable(account, allow_status=('NORMAL',)):
    if account['status'] not in allow_status:
        raise BizError('账户状态为 %s，不允许办理该交易' % account['status'], 'ACCOUNT_STATUS')
