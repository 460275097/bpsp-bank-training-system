# -*- coding: utf-8 -*-
"""存款结息、反洗钱与对账（参考 Apache Fineract Savings/COB 与合规报表的教学实现）。"""
import datetime
from decimal import Decimal, ROUND_HALF_UP

from . import db, loan
from .core import (BizError, audit, branch_day, oplog, param, post_entry, require, txn_no, yuan)


def _fen(dec):
    return int(dec.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) * 100)


def _days(a, b):
    return (datetime.date.fromisoformat(b) - datetime.date.fromisoformat(a)).days


# ---------------------------------------------------------------- 存款结息
def accrue_demand_interest(conn, user):
    """活期结息：按上次结息日（或开户日）到营业日的天数计息，借 6511 / 贷 201101（或 201103）。"""
    require(conn, user, 'interest.accrue')
    bd, status = branch_day(conn, user['branch_id'])
    if status != 'OPEN':
        raise BizError('当前营业日未开门或已结账，不能结息', 'DAY_CLOSED')
    min_fen = int(float(param(conn, 'interest_round_min_fen', '1')))
    posted, total = [], 0
    rows = conn.execute('SELECT * FROM accounts WHERE type="DEMAND_TIME" AND status="NORMAL" AND balance_fen>0 '
                        'AND branch_id=?', (user['branch_id'],)).fetchall()
    for a in rows:
        last = conn.execute('SELECT MAX(business_date) d FROM interest_accruals WHERE account_id=? AND kind="DEMAND"',
                            (a['id'],)).fetchone()['d']
        start = last or a['open_date'] or bd
        days = _days(start, bd)
        if days <= 0:
            continue
        days = min(days, 365)
        rate = a['interest_rate'] or float(param(conn, 'demand_rate', '0.0035'))
        interest = _fen(Decimal(a['balance_fen']) / 100 * Decimal(str(rate)) * days / 365)
        if interest < max(1, min_fen):
            # 不足起息点也要记录计提基数，避免天数无限累积
            conn.execute('INSERT INTO interest_accruals(business_date,account_id,amount_fen,rate,days,kind,'
                         'txn_id,created_at) VALUES(?,?,?,?,?,?,NULL,?)',
                         (bd, a['id'], 0, rate, days, 'DEMAND', db.now()))
            continue
        no = txn_no(conn)
        cur = conn.execute('INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,customer_id,account_id,'
                           'amount_fen,fee_fen,business_date,created_at,posted_at,memo) '
                           'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           (no, 'INTEREST', 'POSTED', user['branch_id'], user['id'], a['customer_id'], a['id'],
                            interest, 0, bd, db.now(), db.now(), '活期存款结息 %d 天' % days))
        tid = cur.lastrowid
        conn.execute('UPDATE accounts SET balance_fen=balance_fen+? WHERE id=?', (interest, a['id']))
        subject = '201103' if a['category'] == 'CORPORATE' else '201101'
        post_entry(conn, user, tid, bd, '活期存款结息', [('6511', 'DEBIT', interest), (subject, 'CREDIT', interest)])
        conn.execute('INSERT INTO interest_accruals(business_date,account_id,amount_fen,rate,days,kind,txn_id,'
                     'created_at) VALUES(?,?,?,?,?,?,?,?)',
                     (bd, a['id'], interest, rate, days, 'DEMAND', tid, db.now()))
        posted.append({'account_no': a['account_no'], 'days': days, 'rate': rate,
                       'interest': round(interest / 100, 2), 'txn_no': no})
        total += interest
    audit(conn, user, 'INTEREST_ACCRUE', 'branch:%s' % user['branch_id'],
          '活期结息 %d 户，合计 %s 元' % (len(posted), round(total / 100, 2)))
    oplog(conn, user, 'INTEREST_ACCRUE', 'branch', user['branch_id'], 'OK', str(len(posted)))
    return {'business_date': bd, 'posted': len(posted), 'total': round(total / 100, 2), 'items': posted}


def settle_fixed_deposits(conn, user):
    """定期到期结息：到期日 <= 营业日的定期账户，按约定利率计息入账并标记 MATURED。"""
    require(conn, user, 'interest.accrue')
    bd, status = branch_day(conn, user['branch_id'])
    if status != 'OPEN':
        raise BizError('当前营业日未开门或已结账，不能办理定期结息', 'DAY_CLOSED')
    items = []
    rows = conn.execute('SELECT * FROM accounts WHERE type="FIXED_TIME" AND status="NORMAL" AND due_date<=? '
                        'AND branch_id=?', (bd, user['branch_id'])).fetchall()
    for a in rows:
        term = a['term_months'] or 12
        rate = a['interest_rate'] or float(param(conn, 'fixed_1y_rate', '0.0165'))
        interest = _fen(Decimal(a['balance_fen']) / 100 * Decimal(str(rate)) * term / 12)
        subject = '201104' if a['category'] == 'CORPORATE' else '201102'
        no = txn_no(conn)
        cur = conn.execute('INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,customer_id,account_id,'
                           'amount_fen,fee_fen,business_date,created_at,posted_at,memo) '
                           'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           (no, 'INTEREST', 'POSTED', user['branch_id'], user['id'], a['customer_id'], a['id'],
                            interest, 0, bd, db.now(), db.now(), '定期存款到期结息'))
        tid = cur.lastrowid
        conn.execute('UPDATE accounts SET balance_fen=balance_fen+?, status="MATURED" WHERE id=?',
                     (interest, a['id']))
        if interest > 0:
            post_entry(conn, user, tid, bd, '定期存款到期结息', [('6511', 'DEBIT', interest), (subject, 'CREDIT', interest)])
        conn.execute('INSERT INTO interest_accruals(business_date,account_id,amount_fen,rate,days,kind,txn_id,'
                     'created_at) VALUES(?,?,?,?,?,?,?,?)',
                     (bd, a['id'], interest, rate, term * 30, 'FIXED', tid, db.now()))
        items.append({'account_no': a['account_no'], 'due_date': a['due_date'], 'rate': rate,
                      'interest': round(interest / 100, 2), 'txn_no': no})
    if items:
        audit(conn, user, 'FIXED_SETTLE', 'branch:%s' % user['branch_id'], '定期到期 %d 户' % len(items))
    return {'business_date': bd, 'settled': len(items), 'items': items}


def accrual_list(conn, bd='', page=1, size=50):
    where, args = [], []
    if bd:
        where.append('a.business_date=?')
        args.append(bd)
    w = ('WHERE ' + ' AND '.join(where)) if where else ''
    total = conn.execute('SELECT COUNT(*) FROM interest_accruals a ' + w, args).fetchone()[0]
    rows = conn.execute('SELECT a.*, acc.account_no, c.name AS customer_name FROM interest_accruals a '
                        'LEFT JOIN accounts acc ON acc.id=a.account_id LEFT JOIN customers c ON c.id=acc.customer_id '
                        + w + ' ORDER BY a.id DESC LIMIT ? OFFSET ?', args + [size, (page - 1) * size]).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['amount'] = round(r['amount_fen'] / 100, 4)
        items.append(d)
    return {'total': total, 'items': items}


# ---------------------------------------------------------------- 反洗钱
def aml_no(conn):
    n = conn.execute('SELECT COUNT(*) FROM aml_reports').fetchone().__getitem__(0) + 1
    while True:
        no = 'AML' + datetime.date.today().strftime('%Y%m%d') + '%04d' % n
        if not conn.execute('SELECT 1 FROM aml_reports WHERE report_no=?', (no,)).fetchone():
            return no
        n += 1


def record_txn(conn, user, txn):
    """每笔交易成功后调用：达到阈值自动登记大额/可疑报告（教学版规则）。"""
    amt = txn['amount_fen'] + (txn['fee_fen'] or 0)
    large = int(float(param(conn, 'aml_large_threshold', '50000')) * 100)
    susp = int(float(param(conn, 'aml_suspicious_threshold', '200000')) * 100)
    kind, reason = None, ''
    if amt >= susp:
        kind, reason = 'SUSPICIOUS', '单笔金额 %s 元达到可疑交易阈值' % round(amt / 100, 2)
    elif amt >= large:
        kind, reason = 'LARGE', '单笔金额 %s 元达到大额交易阈值' % round(amt / 100, 2)
    if txn['type'] in ('DEPOSIT', 'WITHDRAW', 'TRANSFER') and amt >= large:
        kind = kind or 'LARGE'
    if not kind:
        return None
    no = aml_no(conn)
    cur = conn.execute('INSERT INTO aml_reports(report_no,txn_id,kind,customer_id,account_id,amount_fen,reason,'
                       'status,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                       (no, txn['id'], kind, txn['customer_id'], txn['account_id'], amt, reason, 'REPORTED',
                        user['id'] if user else None, db.now()))
    audit(conn, user, 'AML_REPORT', 'txn:%s' % txn['txn_no'], '%s %s' % (kind, reason))
    return {'id': cur.lastrowid, 'report_no': no, 'kind': kind}


def aml_list(conn, kind='', status='', page=1, size=20):
    where, args = [], []
    if kind:
        where.append('r.kind=?')
        args.append(kind)
    if status:
        where.append('r.status=?')
        args.append(status)
    w = ('WHERE ' + ' AND '.join(where)) if where else ''
    base = ('FROM aml_reports r LEFT JOIN customers c ON c.id=r.customer_id '
            'LEFT JOIN accounts a ON a.id=r.account_id LEFT JOIN transactions t ON t.id=r.txn_id ' + w)
    total = conn.execute('SELECT COUNT(*) ' + base, args).fetchone()[0]
    rows = conn.execute('SELECT r.*, c.name AS customer_name, a.account_no, t.txn_no ' + base +
                        ' ORDER BY r.id DESC LIMIT ? OFFSET ?', args + [size, (page - 1) * size]).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['amount'] = round(r['amount_fen'] / 100, 2)
        d['kind_label'] = '大额交易' if r['kind'] == 'LARGE' else '可疑交易'
        items.append(d)
    return {'total': total, 'items': items}


def aml_review(conn, user, rid, status, reason=''):
    require(conn, user, 'aml.review')
    if status not in ('REVIEWED', 'ESCALATED'):
        raise BizError('状态只能是 REVIEWED（已核查）或 ESCALATED（上报）')
    r = conn.execute('SELECT * FROM aml_reports WHERE id=?', (rid,)).fetchone()
    if not r:
        raise BizError('报告不存在', 'NO_REPORT', 404)
    conn.execute('UPDATE aml_reports SET status=?, reason=? WHERE id=?',
                 (status, (r['reason'] or '') + ('；核查意见：' + reason if reason else ''), rid))
    audit(conn, user, 'AML_REVIEW', 'report:%s' % r['report_no'], '%s %s' % (status, reason))
    oplog(conn, user, 'AML_REVIEW', 'aml', rid, 'OK', status)
    return {'id': rid, 'status': status}


def export_aml_csv(conn):
    rows = conn.execute('SELECT r.*, c.name AS customer_name, a.account_no FROM aml_reports r '
                        'LEFT JOIN customers c ON c.id=r.customer_id LEFT JOIN accounts a ON a.id=r.account_id '
                        'ORDER BY r.id').fetchall()
    out = ['报告编号,类型,客户,账号,金额(元),原因,状态,时间\n']
    for r in rows:
        out.append(','.join(str(x).replace(',', '，') for x in [
            r['report_no'], '大额交易' if r['kind'] == 'LARGE' else '可疑交易', r['customer_name'] or '',
            r['account_no'] or '', round(r['amount_fen'] / 100, 2), r['reason'] or '', r['status'], r['created_at']]) + '\n')
    return '\ufeff' + ''.join(out)


# ---------------------------------------------------------------- 对账
def recon_cash(conn, user, counted=''):
    """现金对账：本级机构柜员现金箱账面合计 vs 主管实点金额（不传则取账面）。"""
    require(conn, user, 'recon.view')
    bd, _ = branch_day(conn, user['branch_id'])
    book = conn.execute('SELECT COALESCE(SUM(balance_fen),0) s FROM cashboxes WHERE branch_id=? AND business_date=?',
                        (user['branch_id'], bd)).fetchone()['s']
    if counted in ('', None):
        actual = book
    else:
        from .core import money
        actual = money(counted, '实点金额')
    diff = actual - book
    status = 'MATCHED' if diff == 0 else 'DIFF'
    cur = conn.execute('INSERT INTO recon_results(business_date,branch_id,kind,book_fen,actual_fen,diff_fen,status,'
                       'detail,created_at) VALUES(?,?,?,?,?,?,?,?,?)',
                       (bd, user['branch_id'], 'CASH', book, actual, diff, status,
                        '现金箱合计与实点核对', db.now()))
    audit(conn, user, 'RECON_CASH', 'branch:%s' % user['branch_id'],
          '账面 %s / 实点 %s / 差额 %s' % (yuan(book), yuan(actual), yuan(diff)))
    return {'id': cur.lastrowid, 'business_date': bd, 'book': yuan(book), 'actual': yuan(actual),
            'diff': yuan(diff), 'status': status}


def recon_deposit(conn, user):
    """存款总分核对：账户余额合计 vs 吸收存款科目（2011/201101/201102/201103/201104）余额合计。"""
    require(conn, user, 'recon.view')
    bd, _ = branch_day(conn, user['branch_id'])
    book = conn.execute('SELECT COALESCE(SUM(balance_fen),0) s FROM accounts '
                        'WHERE status IN ("NORMAL","FROZEN","MATURED")').fetchone()['s']
    gl = 0
    for code in ('201101', '201102', '201103', '201104'):
        r = conn.execute('SELECT COALESCE(SUM(CASE WHEN direction="DEBIT" THEN amount_fen ELSE -amount_fen END),0) s '
                         'FROM journal_lines WHERE subject_code=?', (code,)).fetchone()
        gl -= r['s']
    diff = book - gl
    status = 'MATCHED' if diff == 0 else 'DIFF'
    cur = conn.execute('INSERT INTO recon_results(business_date,branch_id,kind,book_fen,actual_fen,diff_fen,status,'
                       'detail,created_at) VALUES(?,?,?,?,?,?,?,?,?)',
                       (bd, user['branch_id'], 'DEPOSIT', book, gl, diff, status,
                        '账户余额合计 vs 吸收存款科目余额', db.now()))
    audit(conn, user, 'RECON_DEPOSIT', 'branch:%s' % user['branch_id'],
          '账户 %s / 科目 %s / 差额 %s' % (yuan(book), yuan(gl), yuan(diff)))
    return {'id': cur.lastrowid, 'business_date': bd, 'accounts_total': yuan(book), 'gl_total': yuan(gl),
            'diff': yuan(diff), 'status': status}


def recon_list(conn, kind='', page=1, size=20):
    where, args = [], []
    if kind:
        where.append('kind=?')
        args.append(kind)
    w = ('WHERE ' + ' AND '.join(where)) if where else ''
    total = conn.execute('SELECT COUNT(*) FROM recon_results ' + w, args).fetchone()[0]
    rows = conn.execute('SELECT * FROM recon_results ' + w + ' ORDER BY id DESC LIMIT ? OFFSET ?',
                        args + [size, (page - 1) * size]).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['book'] = yuan(r['book_fen'])
        d['actual'] = yuan(r['actual_fen'])
        d['diff'] = yuan(r['diff_fen'])
        d['kind_label'] = '现金对账' if r['kind'] == 'CASH' else '存款总分核对'
        items.append(d)
    return {'total': total, 'items': items}


def cob(conn, user):
    """日终批处理：贷款逾期刷新 → 活期结息 → 定期到期 → 拨备计提。"""
    require(conn, user, 'dayend.close')
    bd, status = branch_day(conn, user['branch_id'])
    if status != 'OPEN':
        raise BizError('当前营业日未开门或已结账，不能执行日终批处理', 'DAY_CLOSED')
    od = loan.refresh_overdue(conn, user, bd)
    it = accrue_demand_interest(conn, user)
    fx = settle_fixed_deposits(conn, user)
    pv = {'items': [], 'total_delta': 0}
    try:
        pv = loan.provision(conn, user)
    except BizError:
        pass
    audit(conn, user, 'COB', 'branch:%s' % user['branch_id'], '日终批处理完成')
    return {'business_date': bd, 'overdue_changed': od['changed'], 'interest_posted': it['posted'],
            'interest_total': it['total'], 'fixed_settled': fx['settled'],
            'provision_delta': pv['total_delta']}
