# -*- coding: utf-8 -*-
"""贷款业务闭环（参考 Apache Fineract 贷款模块的教学简化实现）。

覆盖：贷款产品 → 申请 → 审批（四眼原则）→ 放款 → 还款计划（等额本息/等额本金/按月付息到期还本）
→ 还款（本金+利息+罚息）→ 逾期识别 → 五级分类 → 拨备计提（COB 批处理）。
金额一律以“分”为整数，利息计算用 Decimal 四舍五入到分，所有分录借贷平衡。
"""
import datetime
from decimal import Decimal, ROUND_HALF_UP

from . import db
from .core import (BizError, audit, branch_day, money, oplog, param, post_entry, require,
                   require_open_day, txn_no)

CLASS_LABEL = {'NORMAL': '正常', 'SPECIAL': '关注', 'SUBSTANDARD': '次级', 'DOUBTFUL': '可疑', 'LOSS': '损失'}
CLASS_PROVISION = {'NORMAL': 'provision_normal', 'SPECIAL': 'provision_special',
                   'SUBSTANDARD': 'provision_substandard', 'DOUBTFUL': 'provision_doubtful',
                   'LOSS': 'provision_loss'}
STATUS_LABEL = {'APPLIED': '待审批', 'APPROVED': '已审批待放款', 'ACTIVE': '正常', 'OVERDUE': '逾期',
                'SETTLED': '已结清', 'REJECTED': '已拒绝'}


def _d(fen):
    return Decimal(fen) / Decimal(100)


def _fen(dec):
    return int(dec.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) * 100)


def add_months(date_str, n):
    d = datetime.date.fromisoformat(date_str)
    m = d.month - 1 + n
    y = d.year + m // 12
    m = m % 12 + 1
    leap = (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0))
    days = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    return datetime.date(y, m, min(d.day, days[m - 1])).isoformat()


def loan_no(conn):
    n = conn.execute('SELECT COUNT(*) FROM loans').fetchone()[0] + 1
    prefix = 'DK' + datetime.date.today().strftime('%Y%m%d')
    while True:
        no = '%s%04d' % (prefix, n)
        if not conn.execute('SELECT 1 FROM loans WHERE loan_no=?', (no,)).fetchone():
            return no
        n += 1


def products(conn):
    return [dict(r) for r in conn.execute('SELECT * FROM loan_products WHERE enabled=1 ORDER BY category, code')]


def build_schedule(principal_fen, rate, months, method, start_date):
    """生成还款计划，本金合计严格等于放款额。"""
    p = _d(principal_fen)
    r = Decimal(str(rate)) / Decimal(12)
    n = int(months)
    rows, bal = [], p
    if method == 'EQUAL_PAYMENT' and r > 0:
        factor = (1 + r) ** n
        pay_fen = _fen(p * r * factor / (factor - 1))
        remaining = principal_fen
        for i in range(1, n + 1):
            interest = _fen(bal * r)
            principal = pay_fen - interest if i < n else remaining
            principal = max(1, min(principal, remaining))
            rows.append({'period': i, 'due_date': add_months(start_date, i),
                         'principal_fen': principal, 'interest_fen': interest})
            remaining -= principal
            bal = bal - _d(principal)
    elif method == 'EQUAL_PRINCIPAL':
        base = principal_fen // n
        for i in range(1, n + 1):
            principal = base if i < n else principal_fen - base * (n - 1)
            rows.append({'period': i, 'due_date': add_months(start_date, i),
                         'principal_fen': principal, 'interest_fen': _fen(bal * r)})
            bal = bal - _d(principal)
    else:  # INTEREST_ONLY：按月付息，到期还本
        for i in range(1, n + 1):
            principal = principal_fen if i == n else 0
            rows.append({'period': i, 'due_date': add_months(start_date, i),
                         'principal_fen': principal, 'interest_fen': _fen(bal * r)})
            if i == n:
                bal = Decimal(0)
    return rows


def apply_loan(conn, user, data):
    require(conn, user, 'loan.apply')
    cid = data.get('customer_id')
    c = conn.execute('SELECT * FROM customers WHERE id=?', (cid,)).fetchone()
    if not c:
        raise BizError('客户不存在', 'NO_CUSTOMER', 404)
    if c['status'] != 'NORMAL':
        raise BizError('客户状态为 %s，不能申请贷款' % c['status'])
    aid = data.get('account_id')
    a = conn.execute('SELECT * FROM accounts WHERE id=?', (aid,)).fetchone()
    if not a:
        raise BizError('请选择放款/还款账户')
    if a['customer_id'] != cid:
        raise BizError('放款账户必须属于该客户')
    if a['status'] != 'NORMAL':
        raise BizError('账户状态为 %s，不能作为放款账户' % a['status'])
    code = data.get('product_code')
    prod = conn.execute('SELECT * FROM loan_products WHERE code=? AND enabled=1', (code,)).fetchone()
    if not prod:
        raise BizError('贷款产品不存在或已停用', 'NO_PRODUCT')
    if prod['category'] == 'PERSONAL' and c['type'] != 'PERSONAL':
        raise BizError('该产品仅面向个人客户')
    if prod['category'] == 'CORPORATE' and c['type'] != 'CORPORATE':
        raise BizError('该产品仅面向对公客户')
    amt = money(data.get('amount'), '申请金额')
    if amt < prod['min_amount_fen'] or amt > prod['max_amount_fen']:
        raise BizError('申请金额需在 %s ~ %s 元之间' % (round(prod['min_amount_fen'] / 100, 2),
                                                    round(prod['max_amount_fen'] / 100, 2)))
    no = loan_no(conn)
    cur = conn.execute('INSERT INTO loans(loan_no,customer_id,account_id,product_code,principal_fen,balance_fen,rate,'
                       'term_months,method,status,branch_id,officer_id,purpose,created_at,updated_at) '
                       'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (no, cid, aid, code, amt, amt, prod['rate'], prod['term_months'], prod['method'], 'APPLIED',
                        user['branch_id'], user['id'], data.get('purpose'), db.now(), db.now()))
    lid = cur.lastrowid
    audit(conn, user, 'LOAN_APPLY', 'loan:%s' % no, '%s 申请 %s 元' % (c['name'], round(amt / 100, 2)))
    oplog(conn, user, 'LOAN_APPLY', 'loan', lid)
    try:
        from . import engine
        engine.mark_step(conn, user, 'LOAN_APPLY', no)
    except Exception:
        pass
    return loan_detail(conn, lid)


def approve_loan(conn, user, lid, approve=True, note=''):
    require(conn, user, 'loan.approve')
    l = conn.execute('SELECT * FROM loans WHERE id=?', (lid,)).fetchone()
    if not l:
        raise BizError('贷款不存在', 'NO_LOAN', 404)
    if l['status'] != 'APPLIED':
        raise BizError('只有待审批贷款可以审批，当前状态 %s' % STATUS_LABEL.get(l['status'], l['status']))
    if l['officer_id'] == user['id']:
        raise BizError('四眼原则：审批人不能是经办人本人', 'FOUR_EYES')
    status = 'APPROVED' if approve else 'REJECTED'
    conn.execute('UPDATE loans SET status=?, approver_id=?, updated_at=? WHERE id=?', (status, user['id'], db.now(), lid))
    audit(conn, user, 'LOAN_APPROVE', 'loan:%s' % l['loan_no'], '%s %s' % (status, note))
    oplog(conn, user, 'LOAN_APPROVE', 'loan', lid, 'OK', status)
    try:
        from . import engine
        engine.mark_step(conn, user, 'LOAN_APPROVE', l['loan_no'])
    except Exception:
        pass
    return loan_detail(conn, lid)


def disburse_loan(conn, user, lid):
    require(conn, user, 'loan.issue')
    bd = require_open_day(conn, user)
    l = conn.execute('SELECT * FROM loans WHERE id=?', (lid,)).fetchone()
    if not l:
        raise BizError('贷款不存在', 'NO_LOAN', 404)
    if l['status'] != 'APPROVED':
        raise BizError('只有已审批贷款可以放款，当前状态 %s' % STATUS_LABEL.get(l['status'], l['status']))
    a = conn.execute('SELECT * FROM accounts WHERE id=?', (l['account_id'],)).fetchone()
    if not a or a['status'] != 'NORMAL':
        raise BizError('放款账户状态异常，不能放款')
    no = txn_no(conn)
    cur = conn.execute('INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,customer_id,account_id,'
                       'amount_fen,fee_fen,business_date,created_at,posted_at,memo) '
                       'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (no, 'LOAN_DISBURSE', 'POSTED', user['branch_id'], user['id'], l['customer_id'], l['account_id'],
                        l['principal_fen'], 0, bd, db.now(), db.now(), '贷款放款 %s' % l['loan_no']))
    tid = cur.lastrowid
    conn.execute('UPDATE accounts SET balance_fen=balance_fen+? WHERE id=?', (l['principal_fen'], l['account_id']))
    subject = '110101' if a['category'] == 'PERSONAL' else '110102'
    dsub = '201101' if a['category'] == 'PERSONAL' else '201103'
    post_entry(conn, user, tid, bd, '贷款放款 %s' % l['loan_no'],
               [(subject, 'DEBIT', l['principal_fen']), (dsub, 'CREDIT', l['principal_fen'])])
    sched = build_schedule(l['principal_fen'], l['rate'], l['term_months'], l['method'], bd)
    for s in sched:
        conn.execute('INSERT INTO loan_schedules(loan_id,period,due_date,principal_fen,interest_fen) VALUES(?,?,?,?,?)',
                     (lid, s['period'], s['due_date'], s['principal_fen'], s['interest_fen']))
    conn.execute('UPDATE loans SET status="ACTIVE", start_date=?, maturity_date=?, next_due_date=?, updated_at=? '
                 'WHERE id=?', (bd, sched[-1]['due_date'], sched[0]['due_date'], db.now(), lid))
    audit(conn, user, 'LOAN_ISSUE', 'loan:%s' % l['loan_no'], '放款 %s 元' % round(l['principal_fen'] / 100, 2))
    oplog(conn, user, 'LOAN_ISSUE', 'loan', lid)
    try:
        from . import engine
        engine.mark_step(conn, user, 'LOAN_ISSUE', l['loan_no'])
    except Exception:
        pass
    return loan_detail(conn, lid)


def loan_detail(conn, lid):
    l = conn.execute('SELECT l.*, c.name AS customer_name, c.code AS customer_code, a.account_no, '
                     'p.name AS product_name, u.real_name AS officer_name, u2.real_name AS approver_name '
                     'FROM loans l LEFT JOIN customers c ON c.id=l.customer_id '
                     'LEFT JOIN accounts a ON a.id=l.account_id LEFT JOIN loan_products p ON p.code=l.product_code '
                     'LEFT JOIN users u ON u.id=l.officer_id LEFT JOIN users u2 ON u2.id=l.approver_id '
                     'WHERE l.id=?', (lid,)).fetchone()
    if not l:
        raise BizError('贷款不存在', 'NO_LOAN', 404)
    d = dict(l)
    for k, f in (('principal', 'principal_fen'), ('balance', 'balance_fen'),
                 ('paid_principal', 'paid_principal_fen'), ('paid_interest', 'paid_interest_fen'),
                 ('penalty', 'penalty_fen'), ('provision', 'provision_fen')):
        d[k] = round(l[f] / 100, 2)
    d['status_label'] = STATUS_LABEL.get(l['status'], l['status'])
    d['classification_label'] = CLASS_LABEL.get(l['classification'], l['classification'])
    d['schedules'] = []
    for s in conn.execute('SELECT * FROM loan_schedules WHERE loan_id=? ORDER BY period', (lid,)):
        x = dict(s)
        x['principal'] = round(s['principal_fen'] / 100, 2)
        x['interest'] = round(s['interest_fen'] / 100, 2)
        x['paid'] = round(s['paid_fen'] / 100, 2)
        d['schedules'].append(x)
    d['repayments'] = []
    for r in conn.execute('SELECT * FROM loan_repayments WHERE loan_id=? ORDER BY id', (lid,)):
        x = dict(r)
        x['principal'] = round(r['principal_fen'] / 100, 2)
        x['interest'] = round(r['interest_fen'] / 100, 2)
        x['penalty'] = round(r['penalty_fen'] / 100, 2)
        x['total'] = round(r['total_fen'] / 100, 2)
        d['repayments'].append(x)
    return d


def list_loans(conn, q='', status='', page=1, size=20):
    where, args = [], []
    if q:
        where.append('(l.loan_no LIKE ? OR c.name LIKE ? OR l.purpose LIKE ?)')
        args += ['%%%s%%' % q] * 3
    if status:
        where.append('l.status=?')
        args.append(status)
    w = ('WHERE ' + ' AND '.join(where)) if where else ''
    base = ('FROM loans l LEFT JOIN customers c ON c.id=l.customer_id LEFT JOIN accounts a ON a.id=l.account_id '
            'LEFT JOIN loan_products p ON p.code=l.product_code ' + w)
    total = conn.execute('SELECT COUNT(*) ' + base, args).fetchone()[0]
    rows = conn.execute('SELECT l.*, c.name AS customer_name, a.account_no, p.name AS product_name ' + base +
                        ' ORDER BY l.id DESC LIMIT ? OFFSET ?', args + [size, (page - 1) * size]).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['principal'] = round(r['principal_fen'] / 100, 2)
        d['balance'] = round(r['balance_fen'] / 100, 2)
        d['status_label'] = STATUS_LABEL.get(r['status'], r['status'])
        d['classification_label'] = CLASS_LABEL.get(r['classification'], r['classification'])
        items.append(d)
    return {'total': total, 'page': page, 'size': size, 'items': items}


def due_info(conn, loan, bd=None):
    """最早未结清的一期 + 逾期天数 + 罚息（按剩余本金 × 日罚息率 × 逾期天数）。"""
    bd = bd or datetime.date.today().isoformat()
    s = conn.execute('SELECT * FROM loan_schedules WHERE loan_id=? AND status!="PAID" ORDER BY period LIMIT 1',
                     (loan['id'],)).fetchone()
    if not s:
        return None
    od = 0
    if bd > s['due_date']:
        od = (datetime.date.fromisoformat(bd) - datetime.date.fromisoformat(s['due_date'])).days
    penalty = 0
    if od > 0:
        daily = float(param(conn, 'loan_penalty_daily', '0.0005'))
        penalty = _fen(_d(loan['balance_fen']) * Decimal(str(daily)) * od)
    return {'schedule': dict(s), 'overdue_days': od, 'penalty_fen': penalty,
            'total_fen': s['principal_fen'] + s['interest_fen'] + penalty}


def repay(conn, user, lid, data=None):
    from .engine import txn_detail
    require(conn, user, 'loan.repay')
    data = data or {}
    bd = require_open_day(conn, user)
    l = conn.execute('SELECT * FROM loans WHERE id=?', (lid,)).fetchone()
    if not l:
        raise BizError('贷款不存在', 'NO_LOAN', 404)
    if l['status'] not in ('ACTIVE', 'OVERDUE'):
        raise BizError('当前贷款状态为 %s，不能还款' % STATUS_LABEL.get(l['status'], l['status']))
    idem = data.get('idem_key')
    if idem:
        old = conn.execute('SELECT * FROM transactions WHERE idem_key=?', (idem,)).fetchone()
        if old:
            return txn_detail(conn, old['id'], user)
    info = due_info(conn, l, bd)
    if not info:
        raise BizError('该笔贷款已无未结清期次')
    s = info['schedule']
    principal, interest, penalty = s['principal_fen'], s['interest_fen'], info['penalty_fen']
    total = principal + interest + penalty
    a = conn.execute('SELECT * FROM accounts WHERE id=?', (l['account_id'],)).fetchone()
    if a['status'] != 'NORMAL':
        raise BizError('还款账户状态异常，不能扣款')
    if a['balance_fen'] - a['frozen_fen'] < total:
        raise BizError('还款账户余额不足，本期应还 %s 元（本息 %s + 罚息 %s）'
                       % (round(total / 100, 2), round((principal + interest) / 100, 2), round(penalty / 100, 2)),
                       'INSUFFICIENT')
    no = txn_no(conn)
    cur = conn.execute('INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,customer_id,account_id,'
                       'amount_fen,fee_fen,business_date,idem_key,created_at,posted_at,memo) '
                       'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (no, 'LOAN_REPAY', 'POSTED', user['branch_id'], user['id'], l['customer_id'], l['account_id'],
                        total, 0, bd, idem, db.now(), db.now(), '贷款还款 %s 第%d期' % (l['loan_no'], s['period'])))
    tid = cur.lastrowid
    conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (total, l['account_id']))
    subject = '110101' if a['category'] == 'PERSONAL' else '110102'
    dsub = '201101' if a['category'] == 'PERSONAL' else '201103'
    lines = [(dsub, 'DEBIT', total), (subject, 'CREDIT', principal), ('6011', 'CREDIT', interest)]
    if penalty:
        lines.append(('6011', 'CREDIT', penalty))
    post_entry(conn, user, tid, bd, '贷款还款 %s 第%d期' % (l['loan_no'], s['period']), lines)
    conn.execute('UPDATE loan_schedules SET status="PAID", paid_fen=? WHERE id=?',
                 (principal + interest + penalty, s['id']))
    conn.execute('INSERT INTO loan_repayments(loan_id,txn_id,period,principal_fen,interest_fen,penalty_fen,total_fen,'
                 'paid_at,operator_id) VALUES(?,?,?,?,?,?,?,?,?)',
                 (lid, tid, s['period'], principal, interest, penalty, total, db.now(), user['id']))
    newbal = max(0, l['balance_fen'] - principal)
    nxt = conn.execute('SELECT * FROM loan_schedules WHERE loan_id=? AND status!="PAID" ORDER BY period LIMIT 1',
                       (lid,)).fetchone()
    closed = newbal <= 0 or not nxt
    status = 'SETTLED' if closed else ('OVERDUE' if info['overdue_days'] > 0 else 'ACTIVE')
    conn.execute('UPDATE loans SET balance_fen=?, paid_principal_fen=paid_principal_fen+?, '
                 'paid_interest_fen=paid_interest_fen+?, penalty_fen=penalty_fen+?, status=?, next_due_date=?, '
                 'overdue_days=?, updated_at=? WHERE id=?',
                 (newbal, principal, interest, penalty, status, nxt['due_date'] if nxt else None,
                  0 if closed else info['overdue_days'], db.now(), lid))
    audit(conn, user, 'LOAN_REPAY', 'loan:%s' % l['loan_no'],
          '第%d期 本息 %s 元，罚息 %s 元' % (s['period'], round((principal + interest) / 100, 2),
                                          round(penalty / 100, 2)))
    oplog(conn, user, 'LOAN_REPAY', 'loan', lid)
    try:
        from . import compliance
        t = conn.execute('SELECT * FROM transactions WHERE id=?', (tid,)).fetchone()
        if t:
            compliance.record_txn(conn, user, dict(t))
    except Exception:
        pass
    try:
        from . import engine
        engine.mark_step(conn, user, 'LOAN_REPAY', l['loan_no'])
    except Exception:
        pass
    return txn_detail(conn, tid, user)


def refresh_overdue(conn, user=None, bd=None):
    """COB：逾期识别 + 五级分类（不改账，只更新状态）。"""
    bd = bd or datetime.date.today().isoformat()
    changed = []
    for l in conn.execute('SELECT * FROM loans WHERE status IN ("ACTIVE","OVERDUE")').fetchall():
        info = due_info(conn, l, bd)
        if not info:
            continue
        od = info['overdue_days']
        if od > 360:
            cls = 'LOSS'
        elif od > 180:
            cls = 'DOUBTFUL'
        elif od > 90:
            cls = 'SUBSTANDARD'
        elif od > 0:
            cls = 'SPECIAL'
        else:
            cls = 'NORMAL'
        status = 'OVERDUE' if od > 0 else 'ACTIVE'
        if (status, cls, od) != (l['status'], l['classification'], l['overdue_days']):
            conn.execute('UPDATE loans SET status=?, classification=?, overdue_days=?, next_due_date=?, updated_at=? '
                         'WHERE id=?', (status, cls, od, info['schedule']['due_date'], db.now(), l['id']))
            changed.append({'loan_no': l['loan_no'], 'status': status, 'classification': cls, 'overdue_days': od})
    if changed:
        audit(conn, user, 'LOAN_COB', 'loans', '更新 %d 笔贷款逾期/分类' % len(changed))
    return {'business_date': bd, 'changed': changed}


def provision(conn, user):
    """按五级分类计提贷款损失准备，差额入账（借 6531 / 贷 1102）。"""
    require(conn, user, 'loan.provision')
    bd, _ = branch_day(conn, user['branch_id'])
    total_delta, items = 0, []
    for l in conn.execute('SELECT * FROM loans WHERE status IN ("ACTIVE","OVERDUE")').fetchall():
        rate = float(param(conn, CLASS_PROVISION.get(l['classification'], 'provision_normal'), '0.01'))
        target = _fen(_d(l['balance_fen']) * Decimal(str(rate)))
        delta = target - l['provision_fen']
        if delta > 0:
            post_entry(conn, user, None, bd, '计提贷款损失准备 %s' % l['loan_no'],
                       [('6531', 'DEBIT', delta), ('1102', 'CREDIT', delta)])
        elif delta < 0:
            post_entry(conn, user, None, bd, '转回贷款损失准备 %s' % l['loan_no'],
                       [('1102', 'DEBIT', -delta), ('6531', 'CREDIT', -delta)])
        conn.execute('UPDATE loans SET provision_fen=?, updated_at=? WHERE id=?', (target, db.now(), l['id']))
        total_delta += delta
        items.append({'loan_no': l['loan_no'], 'classification': l['classification'],
                      'classification_label': CLASS_LABEL.get(l['classification']), 'rate': rate,
                      'balance': round(l['balance_fen'] / 100, 2), 'provision': round(target / 100, 2),
                      'delta': round(delta / 100, 2)})
    audit(conn, user, 'LOAN_PROVISION', 'loans', '计提差额 %s 元' % round(total_delta / 100, 2))
    return {'business_date': bd, 'items': items, 'total_delta': round(total_delta / 100, 2)}


def portfolio(conn):
    rows = conn.execute('SELECT classification, COUNT(*) c, COALESCE(SUM(balance_fen),0) bal, '
                        'COALESCE(SUM(provision_fen),0) prov FROM loans WHERE status IN ("ACTIVE","OVERDUE") '
                        'GROUP BY classification').fetchall()
    items = [{'classification': r['classification'],
              'label': CLASS_LABEL.get(r['classification'], r['classification']),
              'count': r['c'], 'balance': round(r['bal'] / 100, 2), 'provision': round(r['prov'] / 100, 2)}
             for r in rows]
    tot = conn.execute('SELECT COUNT(*) c, COALESCE(SUM(principal_fen),0) p, COALESCE(SUM(balance_fen),0) b, '
                       'COALESCE(SUM(CASE WHEN overdue_days>0 THEN 1 ELSE 0 END),0) od FROM loans '
                       'WHERE status IN ("ACTIVE","OVERDUE")').fetchone()
    return {'items': items, 'active_count': tot['c'], 'total_principal': round(tot['p'] / 100, 2),
            'outstanding': round(tot['b'] / 100, 2), 'overdue_count': tot['od']}


def export_csv(conn, status=''):
    where = 'WHERE l.status=?' if status else ''
    args = [status] if status else []
    rows = conn.execute('SELECT l.*, c.name AS customer_name, p.name AS product_name FROM loans l '
                        'LEFT JOIN customers c ON c.id=l.customer_id LEFT JOIN loan_products p ON p.code=l.product_code '
                        '%s ORDER BY l.id' % where, args).fetchall()
    out = ['贷款编号,客户,产品,金额(元),剩余本金(元),年利率,期限(月),状态,五级分类,逾期天数,已还利息(元),拨备(元)\n']
    for r in rows:
        out.append(','.join(str(x) for x in [
            r['loan_no'], r['customer_name'], r['product_name'], round(r['principal_fen'] / 100, 2),
            round(r['balance_fen'] / 100, 2), r['rate'], r['term_months'],
            STATUS_LABEL.get(r['status'], r['status']), CLASS_LABEL.get(r['classification'], r['classification']),
            r['overdue_days'], round(r['paid_interest_fen'] / 100, 2), round(r['provision_fen'] / 100, 2)]) + '\n')
    return '\ufeff' + ''.join(out)
