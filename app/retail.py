# -*- coding: utf-8 -*-
"""v1.3 单位定期存款 / 大额存单 / 代理收付（代扣代缴）。"""
import datetime

from . import db
from .core import (BizError, money, yuan, audit, oplog, require, require_open_day, get_account,
                   check_account_tradable, txn_no, post_entry, param, next_no)

TERM_STATUS = {'ACTIVE': '正常', 'PARTIAL': '部分支取', 'CLOSED': '已销户'}
BIZ = {'WATER': '水费', 'ELEC': '电费', 'TEL': '话费', 'TUITION': '学费', 'OTHER': '其他'}


def _d(s):
    return datetime.date.fromisoformat(s)


def _fx(v):
    return int(round(v))


def list_terms(conn, status='', q='', page=1, size=20):
    where, args = [], []
    if status:
        where.append('t.status=?')
        args.append(status)
    if q:
        where.append('(t.cert_no LIKE ? OR c.name LIKE ?)')
        args += ['%%%s%%' % q] * 2
    w = ('WHERE ' + ' AND '.join(where)) if where else ''
    base = 'FROM term_deposits t LEFT JOIN customers c ON c.id=t.customer_id ' + w
    total = conn.execute('SELECT COUNT(*) ' + base, args).fetchone()[0]
    rows = conn.execute('SELECT t.*, c.name AS customer_name ' + base + ' ORDER BY t.id DESC LIMIT ? OFFSET ?',
                        args + [size, (page - 1) * size]).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['principal'] = yuan(r['principal_fen'])
        d['withdrawn'] = yuan(r['withdrawn_fen'])
        d['interest'] = yuan(r['interest_fen'])
        d['status_label'] = TERM_STATUS.get(r['status'], r['status'])
        d['product_label'] = '大额存单' if r['product'] == 'CD' else '单位定期存款'
        items.append(d)
    return {'total': total, 'page': page, 'size': size, 'items': items}


def term_detail(conn, tid):
    r = conn.execute('SELECT t.*, c.name AS customer_name, a.account_no FROM term_deposits t '
                     'LEFT JOIN customers c ON c.id=t.customer_id LEFT JOIN accounts a ON a.id=t.account_id '
                     'WHERE t.id=?', (tid,)).fetchone()
    if not r:
        raise BizError('定期存单不存在', 'NO_TERM', 404)
    d = dict(r)
    for k in ('principal_fen', 'withdrawn_fen', 'interest_fen'):
        d[k.replace('_fen', '')] = yuan(r[k])
    d['status_label'] = TERM_STATUS.get(r['status'], r['status'])
    d['product_label'] = '大额存单' if r['product'] == 'CD' else '单位定期存款'
    return d


def open_term(conn, user, data):
    require(conn, user, 'term.open')
    bd = require_open_day(conn, user)
    a = get_account(conn, data.get('account_id'))
    check_account_tradable(a)
    if a['category'] != 'CORPORATE':
        raise BizError('单位定期存款 / 大额存单只能由对公结算账户转存')
    product = (data.get('product') or 'CORP_TERM').upper()
    if product not in ('CORP_TERM', 'CD'):
        raise BizError('产品只能为 CORP_TERM（单位定期）或 CD（大额存单）')
    amount = money(data.get('amount'), '存入金额')
    term = int(data.get('term_months') or 12)
    if term not in (3, 6, 12, 24, 36):
        raise BizError('期限只支持 3/6/12/24/36 个月')
    if product == 'CD':
        cd_min = int(round(float(param(conn, 'cd_min_amount', '200000.00')) * 100))
        if amount < cd_min:
            raise BizError('大额存单起存金额 %.2f 元' % yuan(cd_min))
        rate = float(param(conn, 'cd_rate', '0.0225'))
    else:
        rate = float(param(conn, 'corp_term_1y_rate', '0.0150') if term <= 12
                     else param(conn, 'corp_term_3y_rate', '0.0215'))
    if a['balance_fen'] - a['frozen_fen'] < amount:
        raise BizError('账户可用余额不足', 'NO_BALANCE')
    due = (_d(bd) + datetime.timedelta(days=30 * term)).isoformat()
    cert = next_no(conn, 'term_deposits', 'cert_no', 'CD' if product == 'CD' else 'DW', 8)
    conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (amount, a['id']))
    tid = _txn(conn, user, bd, 'TERM_OPEN', amount, a['id'], '转存%s %s' % ('大额存单' if product == 'CD' else '单位定期', cert))
    post_entry(conn, user, tid, bd, '转存%s %s' % ('大额存单' if product == 'CD' else '单位定期', cert),
               [('201103', 'DEBIT', amount), ('201104', 'CREDIT', amount)])
    cur = conn.execute('INSERT INTO term_deposits(cert_no,account_id,customer_id,product,principal_fen,rate,'
                       'term_months,start_date,due_date,status,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                       (cert, a['id'], a['customer_id'], product, amount, rate, term, bd, due, 'ACTIVE',
                        user['id'], db.now()))
    audit(conn, user, 'TERM_OPEN', 'term:%s' % cert, '%.2f 元 %d 个月' % (yuan(amount), term))
    return term_detail(conn, cur.lastrowid)


def withdraw_term(conn, user, tid, data):
    require(conn, user, 'term.close')
    bd = require_open_day(conn, user)
    t = conn.execute('SELECT * FROM term_deposits WHERE id=?', (tid,)).fetchone()
    if not t:
        raise BizError('定期存单不存在', 'NO_TERM', 404)
    if t['status'] == 'CLOSED':
        raise BizError('该存单已销户')
    remain = t['principal_fen'] - t['withdrawn_fen']
    amount = money(data.get('amount') or yuan(remain), '支取金额')
    if amount > remain:
        raise BizError('支取金额不能超过未支取本金 %.2f 元' % yuan(remain))
    a = get_account(conn, t['account_id'])
    start = _d(t['start_date'])
    today = _d(bd)
    days = max(1, (today - start).days)
    matured = bd >= t['due_date']
    full = amount == remain
    # 计息：全额到期按票面利率；提前或部提按活期
    if matured and full:
        interest = _fx(amount * t['rate'] * t['term_months'] / 12.0)
    else:
        rate = float(param(conn, 'early_withdraw_rate', '0.0035'))
        interest = _fx(amount * rate * days / 360.0)
    conn.execute('UPDATE accounts SET balance_fen=balance_fen+? WHERE id=?', (amount + interest, a['id']))
    tid_txn = _txn(conn, user, bd, 'TERM_WITHDRAW', amount, a['id'], '支取定期 %s%s' % (t['cert_no'], '（到期）' if matured and full else '（提前/部提）'))
    lines = [('201104', 'DEBIT', amount), ('201101', 'CREDIT', amount)]
    if interest:
        lines.append(('6511', 'DEBIT', interest))
        lines.append(('201101', 'CREDIT', interest))
    post_entry(conn, user, tid_txn, bd, '支取定期存款 %s' % t['cert_no'], lines)
    new_withdrawn = t['withdrawn_fen'] + amount
    status = 'CLOSED' if new_withdrawn >= t['principal_fen'] else 'PARTIAL'
    conn.execute('UPDATE term_deposits SET withdrawn_fen=?, interest_fen=interest_fen+?, status=?, closed_at=? '
                 'WHERE id=?', (new_withdrawn, interest, status, db.now() if status == 'CLOSED' else None, tid))
    audit(conn, user, 'TERM_WITHDRAW', 'term:%s' % t['cert_no'], '支取 %.2f 息 %.2f' % (yuan(amount), yuan(interest)))
    d = term_detail(conn, tid)
    d['this_interest'] = yuan(interest)
    d['matured'] = matured
    return d


# ---------------------------------------------------------------- 代理收付（代扣）
def list_agreements(conn, status='', page=1, size=20):
    where, args = [], []
    if status:
        where.append('g.status=?')
        args.append(status)
    w = ('WHERE ' + ' AND '.join(where)) if where else ''
    base = ('FROM debit_agreements g LEFT JOIN customers c ON c.id=g.customer_id '
            'LEFT JOIN accounts a ON a.id=g.account_id ' + w)
    total = conn.execute('SELECT COUNT(*) ' + base, args).fetchone()[0]
    rows = conn.execute('SELECT g.*, c.name AS customer_name, a.account_no ' + base +
                        ' ORDER BY g.id DESC LIMIT ? OFFSET ?', args + [size, (page - 1) * size]).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['amount'] = yuan(r['amount_fen'])
        d['biz_label'] = BIZ.get(r['biz_type'], r['biz_type'])
        items.append(d)
    return {'total': total, 'page': page, 'size': size, 'items': items}


def create_agreement(conn, user, data):
    require(conn, user, 'debit.manage')
    bd = require_open_day(conn, user)
    a = get_account(conn, data.get('account_id'))
    check_account_tradable(a)
    amount = money(data.get('amount'), '代扣金额')
    biz = (data.get('biz_type') or '').upper()
    if biz not in BIZ:
        raise BizError('代扣业务类型只能为 WATER/ELEC/TEL/TUITION/OTHER')
    payee = (data.get('payee_name') or '').strip()
    if not payee:
        raise BizError('请填写收费单位名称')
    no = next_no(conn, 'debit_agreements', 'agreement_no', 'DK', 8)
    cur = conn.execute('INSERT INTO debit_agreements(agreement_no,customer_id,account_id,payee_name,biz_type,'
                       'amount_fen,cycle,status,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                       (no, a['customer_id'], a['id'], payee, biz, amount, 'MONTHLY', 'ACTIVE',
                        user['id'], db.now()))
    audit(conn, user, 'DEBIT_AGREEMENT', 'agreement:%s' % no, '%s %.2f 元' % (BIZ[biz], yuan(amount)))
    return dict(conn.execute('SELECT * FROM debit_agreements WHERE id=?', (cur.lastrowid,)).fetchone())


def cancel_agreement(conn, user, aid):
    require(conn, user, 'debit.manage')
    g = conn.execute('SELECT * FROM debit_agreements WHERE id=?', (aid,)).fetchone()
    if not g:
        raise BizError('代扣协议不存在', 'NO_AGREEMENT', 404)
    if g['status'] == 'CANCELLED':
        raise BizError('该协议已撤销')
    conn.execute('UPDATE debit_agreements SET status="CANCELLED" WHERE id=?', (aid,))
    audit(conn, user, 'DEBIT_CANCEL', 'agreement:%s' % g['agreement_no'], '')
    return {'ok': True, 'message': '代扣协议已撤销'}


def run_debit(conn, user, data):
    """按业务类型跑一批代扣：逐户扣款，失败记原因。"""
    require(conn, user, 'debit.run')
    bd = require_open_day(conn, user)
    biz = (data.get('biz_type') or 'WATER').upper()
    if biz not in BIZ:
        raise BizError('业务类型不合法')
    fee = int(round(float(param(conn, 'debit_fee', '0.50')) * 100))
    rows = conn.execute('SELECT * FROM debit_agreements WHERE biz_type=? AND status="ACTIVE" ORDER BY id',
                        (biz,)).fetchall()
    if not rows:
        raise BizError('该业务类型下没有生效的代扣协议')
    no = next_no(conn, 'debit_batches', 'batch_no', 'DB', 6)
    cur = conn.execute('INSERT INTO debit_batches(batch_no,business_date,biz_type,count,status,created_by,created_at) '
                       'VALUES(?,?,?,?,?,?,?)', (no, bd, biz, len(rows), 'DONE', user['id'], db.now()))
    bid = cur.lastrowid
    ok_count = 0
    total = 0
    items = []
    for g in rows:
        a = conn.execute('SELECT * FROM accounts WHERE id=?', (g['account_id'],)).fetchone()
        reason = None
        if not a:
            reason = '账户不存在'
        elif a['status'] != 'NORMAL':
            reason = '账户状态 %s' % a['status']
        elif a['balance_fen'] - a['frozen_fen'] < g['amount_fen'] + fee:
            reason = '余额不足'
        if reason:
            conn.execute('INSERT INTO debit_items(batch_id,agreement_id,account_id,amount_fen,status,reason,created_at) '
                         'VALUES(?,?,?,?,?,?,?)', (bid, g['id'], g['account_id'], g['amount_fen'], 'FAIL', reason, db.now()))
            items.append({'agreement_no': g['agreement_no'], 'status': 'FAIL', 'reason': reason})
            continue
        conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (g['amount_fen'] + fee, a['id']))
        # 收款单位若在本行有对公账户则直接入账，否则挂代理业务负债
        payee = conn.execute('SELECT * FROM accounts WHERE customer_id IN '
                             '(SELECT id FROM customers WHERE name=?) AND category="CORPORATE" '
                             'ORDER BY id LIMIT 1', (g['payee_name'],)).fetchone()
        lines = [('201103', 'DEBIT', g['amount_fen'] + fee)]
        if payee:
            conn.execute('UPDATE accounts SET balance_fen=balance_fen+? WHERE id=?', (g['amount_fen'], payee['id']))
            lines.append(('201103', 'CREDIT', g['amount_fen']))
        else:
            lines.append(('2021', 'CREDIT', g['amount_fen']))
        if fee:
            lines.append(('6021', 'CREDIT', fee))
        txn = _txn(conn, user, bd, 'DEBIT_' + biz, g['amount_fen'], a['id'], payee['id'] if payee else None,
                   '%s代扣 %s' % (BIZ[biz], g['payee_name']))
        post_entry(conn, user, txn, bd, '%s代扣 %s' % (BIZ[biz], g['payee_name']), lines)
        conn.execute('INSERT INTO debit_items(batch_id,agreement_id,account_id,amount_fen,status,created_at) '
                     'VALUES(?,?,?,?,?,?)', (bid, g['id'], g['account_id'], g['amount_fen'], 'OK', db.now()))
        ok_count += 1
        total += g['amount_fen']
        items.append({'agreement_no': g['agreement_no'], 'status': 'OK', 'reason': ''})
    conn.execute('UPDATE debit_batches SET ok_count=?, total_fen=?, fee_fen=? WHERE id=?',
                 (ok_count, total, fee * ok_count, bid))
    audit(conn, user, 'DEBIT_RUN', 'batch:%s' % no, '成功 %d / 共 %d' % (ok_count, len(rows)))
    d = debit_detail(conn, bid)
    d['items_result'] = items
    return d


def debit_detail(conn, bid):
    b = conn.execute('SELECT * FROM debit_batches WHERE id=?', (bid,)).fetchone()
    if not b:
        raise BizError('代扣批次不存在', 'NO_BATCH', 404)
    d = dict(b)
    d['total'] = yuan(b['total_fen'])
    d['fee'] = yuan(b['fee_fen'])
    d['biz_label'] = BIZ.get(b['biz_type'], b['biz_type'])
    d['items'] = []
    for r in conn.execute('SELECT i.*, a.account_no, g.agreement_no, g.payee_name FROM debit_items i '
                          'LEFT JOIN accounts a ON a.id=i.account_id LEFT JOIN debit_agreements g ON g.id=i.agreement_id '
                          'WHERE i.batch_id=? ORDER BY i.id', (bid,)):
        x = dict(r)
        x['amount'] = yuan(r['amount_fen'])
        d['items'].append(x)
    return d


def list_batches(conn, page=1, size=20):
    total = conn.execute('SELECT COUNT(*) FROM debit_batches').fetchone()[0]
    rows = conn.execute('SELECT * FROM debit_batches ORDER BY id DESC LIMIT ? OFFSET ?',
                        (size, (page - 1) * size)).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['total'] = yuan(r['total_fen'])
        d['fee'] = yuan(r['fee_fen'])
        d['biz_label'] = BIZ.get(r['biz_type'], r['biz_type'])
        items.append(d)
    return {'total': total, 'items': items}


def _txn(conn, user, bd, typ, amount_fen, account_id, memo, counter_id=None):
    no = txn_no(conn)
    cust = conn.execute('SELECT customer_id FROM accounts WHERE id=?', (account_id,)).fetchone()[0] if account_id else None
    cur = conn.execute('INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,customer_id,account_id,'
                       'counter_account_id,amount_fen,fee_fen,currency,memo,business_date,channel,created_at,posted_at) '
                       'VALUES(?,?,?,?,?,?,?,?,?,0,?,?,?,?,?,?)',
                       (no, typ, 'POSTED', user['branch_id'], user['id'], cust, account_id, counter_id,
                        amount_fen, 'CNY', memo, bd, 'COUNTER', db.now(), db.now()))
    return cur.lastrowid
