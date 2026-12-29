# -*- coding: utf-8 -*-
"""v1.2 新增业务：银行承兑汇票、贷记卡、代理业务（代发工资）。

设计原则与 v1.0/v1.1 一致：每一步都有真实数据变化 + 借贷平衡的会计分录 + 审计与操作留痕。
"""
import datetime

from . import db
from .core import (BizError, money, yuan, audit, oplog, require, require_open_day, get_account,
                   check_account_tradable, txn_no, post_entry, param, today)

BILL_STATUS = {'ISSUED': '已申请', 'ACCEPTED': '已承兑', 'DISCOUNTED': '已贴现',
               'PAID': '已付款', 'REJECTED': '已拒付'}
CARD_STATUS = {'APPLIED': '待审批', 'ACTIVE': '正常', 'FROZEN': '已冻结',
               'CANCELLED': '已销卡', 'REJECTED': '已拒绝'}


def _d(s):
    return datetime.date.fromisoformat(s)


def _fen(v):
    return int(round(v))


def entry_of(conn, tid):
    """返回一笔交易的会计分录，便于返回给前端/自测校验借贷平衡。"""
    e = conn.execute('SELECT * FROM journal_entries WHERE txn_id=?', (tid,)).fetchone()
    if not e:
        return None
    d = dict(e)
    d['lines'] = []
    for l in conn.execute('SELECT l.*, s.name AS subject_name FROM journal_lines l '
                          'LEFT JOIN accounting_subjects s ON s.code=l.subject_code WHERE entry_id=?', (e['id'],)):
        line = dict(l)
        line['amount'] = yuan(l['amount_fen'])
        d['lines'].append(line)
    return d


# ---------------------------------------------------------------- 银行承兑汇票
def bill_no(conn):
    n = conn.execute('SELECT COUNT(*) FROM bills').fetchone()[0] + 1
    while True:
        no = 'BA%08d' % n
        if not conn.execute('SELECT 1 FROM bills WHERE bill_no=?', (no,)).fetchone():
            return no
        n += 1


def issue_bill(conn, user, data):
    """出票申请：登记票面信息，等待有权人承兑。"""
    require(conn, user, 'bill.issue')
    bd = require_open_day(conn, user)
    a = get_account(conn, data.get('account_id'))
    check_account_tradable(a)
    if a['category'] != 'CORPORATE':
        raise BizError('银行承兑汇票由企业客户申请，个人账户不办理')
    amt = money(data.get('amount'), '票面金额')
    if amt < 100000:
        raise BizError('票面金额不得低于 1,000 元')
    payee = (data.get('payee_name') or '').strip()
    if not payee:
        raise BizError('收款人名称必填')
    months = int(data.get('months') or 6)
    if months not in (1, 3, 6, 12):
        raise BizError('汇票期限只支持 1/3/6/12 个月')
    rate = float(param(conn, 'bill_margin_rate', '0.30'))
    fee_rate = float(param(conn, 'bill_accept_fee_rate', '0.0005'))
    margin = _fen(amt * rate)
    fee = max(1, _fen(amt * fee_rate))
    due = (_d(bd) + datetime.timedelta(days=30 * months)).isoformat()
    no = bill_no(conn)
    cur = conn.execute(
        'INSERT INTO bills(bill_no,kind,drawer_customer_id,drawer_account_id,payee_name,payee_account_no,'
        'amount_fen,margin_fen,fee_fen,issue_date,due_date,status,branch_id,operator_id,created_at,updated_at) '
        'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (no, 'ACCEPTANCE', a['customer_id'], a['id'], payee, (data.get('payee_account_no') or '').strip(),
         amt, margin, fee, bd, due, 'ISSUED', user['branch_id'], user['id'], db.now(), db.now()))
    bid = cur.lastrowid
    conn.execute('INSERT INTO bill_events(bill_id,action,amount_fen,detail,operator_id,created_at) '
                 'VALUES(?,?,?,?,?,?)', (bid, 'ISSUE', amt, '出票申请，收款人 %s' % payee, user['id'], db.now()))
    audit(conn, user, 'BILL_ISSUE', 'bill:%s' % no, '%s 元，收款人 %s' % (yuan(amt), payee))
    oplog(conn, user, 'BILL_ISSUE', 'bill', bid)
    return bill_detail(conn, bid)


def accept_bill(conn, user, bill_id):
    """承兑：有权人复核，收保证金与承兑手续费，表外登记。"""
    require(conn, user, 'bill.approve')
    bd = require_open_day(conn, user)
    b = _bill(conn, bill_id)
    if b['status'] != 'ISSUED':
        raise BizError('只有“已申请”的汇票可以承兑，当前状态：%s' % BILL_STATUS.get(b['status'], b['status']))
    if b['operator_id'] == user['id']:
        raise BizError('四眼原则：承兑人不能是出票经办人本人', 'FOUR_EYES')
    a = get_account(conn, b['drawer_account_id'])
    need = b['margin_fen'] + b['fee_fen']
    if a['balance_fen'] - a['frozen_fen'] < need:
        raise BizError('出票人账户可用余额不足，需保证金 %s 元 + 手续费 %s 元'
                       % (yuan(b['margin_fen']), yuan(b['fee_fen'])), 'INSUFFICIENT')
    conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (need, a['id']))
    no = txn_no(conn)
    cur = conn.execute(
        'INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,customer_id,account_id,amount_fen,fee_fen,'
        'business_date,created_at,posted_at,memo) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (no, 'BILL_ACCEPT', 'POSTED', user['branch_id'], user['id'], a['customer_id'], a['id'], need, 0, bd,
         db.now(), db.now(), '银行承兑汇票承兑（保证金+手续费）'))
    tid = cur.lastrowid
    sub = '201103' if a['category'] == 'CORPORATE' else '201101'
    lines = [(sub, 'DEBIT', b['margin_fen']), ('201105', 'CREDIT', b['margin_fen'])]
    if b['fee_fen']:
        lines += [(sub, 'DEBIT', b['fee_fen']), ('6021', 'CREDIT', b['fee_fen'])]
    post_entry(conn, user, tid, bd, '银行承兑汇票承兑', lines)
    conn.execute('UPDATE bills SET status="ACCEPTED", approver_id=?, updated_at=? WHERE id=?',
                 (user['id'], db.now(), bill_id))
    conn.execute('INSERT INTO bill_events(bill_id,action,amount_fen,detail,operator_id,created_at) '
                 'VALUES(?,?,?,?,?,?)',
                 (bill_id, 'ACCEPT', b['amount_fen'],
                  '承兑人 %s，收保证金 %s 元，手续费 %s 元，表外登记 9013' % (user['real_name'],
                                                                    yuan(b['margin_fen']), yuan(b['fee_fen'])),
                  user['id'], db.now()))
    audit(conn, user, 'BILL_ACCEPT', 'bill:%s' % b['bill_no'], '保证金 %s 元' % yuan(b['margin_fen']))
    oplog(conn, user, 'BILL_ACCEPT', 'bill', bill_id)
    d = bill_detail(conn, bill_id)
    d['txn_no'] = no
    d['entry'] = entry_of(conn, tid)
    return d


def discount_bill(conn, user, bill_id, data):
    """贴现：持票人把未到期票据转让给银行，银行预扣贴现息。"""
    require(conn, user, 'bill.issue')
    bd = require_open_day(conn, user)
    b = _bill(conn, bill_id)
    if b['status'] != 'ACCEPTED':
        raise BizError('只有“已承兑”的汇票可以贴现，当前状态：%s' % BILL_STATUS.get(b['status'], b['status']))
    a = get_account(conn, data.get('account_id') or b['drawer_account_id'])
    check_account_tradable(a)
    days = (_d(b['due_date']) - _d(bd)).days
    if days <= 0:
        raise BizError('票据已到期，请办理到期付款')
    rate = float(param(conn, 'bill_discount_rate', '0.03'))
    interest = _fen(b['amount_fen'] * rate * days / 360.0)
    net = b['amount_fen'] - interest
    if net <= 0:
        raise BizError('贴现息超过票面金额，票据期限或利率参数异常')
    conn.execute('UPDATE accounts SET balance_fen=balance_fen+? WHERE id=?', (net, a['id']))
    no = txn_no(conn)
    cur = conn.execute(
        'INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,customer_id,account_id,amount_fen,fee_fen,'
        'business_date,created_at,posted_at,memo) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (no, 'BILL_DISCOUNT', 'POSTED', user['branch_id'], user['id'], a['customer_id'], a['id'],
         b['amount_fen'], interest, bd, db.now(), db.now(), '票据贴现，贴现息 %s 元' % yuan(interest)))
    tid = cur.lastrowid
    sub = '201103' if a['category'] == 'CORPORATE' else '201101'
    post_entry(conn, user, tid, bd, '银行承兑汇票贴现',
               [('110104', 'DEBIT', b['amount_fen']), (sub, 'CREDIT', net), ('6011', 'CREDIT', interest)])
    conn.execute('UPDATE bills SET status="DISCOUNTED", discount_customer_id=?, discount_interest_fen=?, '
                 'discounted_at=?, updated_at=? WHERE id=?',
                 (a['customer_id'], interest, db.now(), db.now(), bill_id))
    conn.execute('INSERT INTO bill_events(bill_id,action,amount_fen,detail,operator_id,created_at) '
                 'VALUES(?,?,?,?,?,?)',
                 (bill_id, 'DISCOUNT', net, '贴现 %d 天，贴现息 %s 元，实付 %s 元' % (days, yuan(interest), yuan(net)),
                  user['id'], db.now()))
    audit(conn, user, 'BILL_DISCOUNT', 'bill:%s' % b['bill_no'], '贴现息 %s 元' % yuan(interest))
    oplog(conn, user, 'BILL_DISCOUNT', 'bill', bill_id)
    d = bill_detail(conn, bill_id)
    d.update({'days': days, 'interest_fen': interest, 'net_fen': net,
              'interest': yuan(interest), 'net': yuan(net), 'txn_no': no,
              'entry': entry_of(conn, tid)})
    return d


def pay_bill(conn, user, bill_id):
    """到期付款：保证金 + 出票人账户资金对外支付。"""
    require(conn, user, 'bill.issue')
    bd = require_open_day(conn, user)
    b = _bill(conn, bill_id)
    if b['status'] not in ('ACCEPTED', 'DISCOUNTED'):
        raise BizError('当前状态不能付款：%s' % BILL_STATUS.get(b['status'], b['status']))
    if b['due_date'] > bd:
        raise BizError('票据尚未到期（到期日 %s），不能提前付款' % b['due_date'])
    a = get_account(conn, b['drawer_account_id'])
    rest = b['amount_fen'] - b['margin_fen']
    if a['balance_fen'] - a['frozen_fen'] < rest:
        raise BizError('出票人账户余额不足，除保证金外还需 %s 元' % yuan(rest), 'INSUFFICIENT')
    conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (rest, a['id']))
    no = txn_no(conn)
    cur = conn.execute(
        'INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,customer_id,account_id,amount_fen,fee_fen,'
        'business_date,created_at,posted_at,memo) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (no, 'BILL_PAY', 'POSTED', user['branch_id'], user['id'], a['customer_id'], a['id'], b['amount_fen'], 0,
         bd, db.now(), db.now(), '银行承兑汇票到期付款'))
    tid = cur.lastrowid
    sub = '201103' if a['category'] == 'CORPORATE' else '201101'
    post_entry(conn, user, tid, bd, '银行承兑汇票到期付款',
               [('201105', 'DEBIT', b['margin_fen']), (sub, 'DEBIT', rest), ('1001', 'CREDIT', b['amount_fen'])])
    conn.execute('UPDATE bills SET status="PAID", paid_at=?, updated_at=? WHERE id=?', (db.now(), db.now(), bill_id))
    conn.execute('INSERT INTO bill_events(bill_id,action,amount_fen,detail,operator_id,created_at) '
                 'VALUES(?,?,?,?,?,?)',
                 (bill_id, 'PAY', b['amount_fen'], '到期付款，保证金 %s 元冲抵' % yuan(b['margin_fen']),
                  user['id'], db.now()))
    audit(conn, user, 'BILL_PAY', 'bill:%s' % b['bill_no'], '到期付款 %s 元' % yuan(b['amount_fen']))
    oplog(conn, user, 'BILL_PAY', 'bill', bill_id)
    d = bill_detail(conn, bill_id)
    d['txn_no'] = no
    d['entry'] = entry_of(conn, tid)
    return d


def reject_bill(conn, user, bill_id, reason):
    require(conn, user, 'bill.approve')
    b = _bill(conn, bill_id)
    if b['status'] != 'ISSUED':
        raise BizError('只有“已申请”的汇票可以拒付')
    if not reason or len(reason.strip()) < 2:
        raise BizError('拒付必须填写原因')
    conn.execute('UPDATE bills SET status="REJECTED", approver_id=?, updated_at=? WHERE id=?',
                 (user['id'], db.now(), bill_id))
    conn.execute('INSERT INTO bill_events(bill_id,action,detail,operator_id,created_at) VALUES(?,?,?,?,?)',
                 (bill_id, 'REJECT', reason, user['id'], db.now()))
    audit(conn, user, 'BILL_REJECT', 'bill:%s' % b['bill_no'], reason)
    oplog(conn, user, 'BILL_REJECT', 'bill', bill_id)
    return bill_detail(conn, bill_id)


def _bill(conn, bill_id):
    b = conn.execute('SELECT * FROM bills WHERE id=?', (bill_id,)).fetchone()
    if not b:
        raise BizError('票据不存在', 'NO_BILL', 404)
    return b


def bill_detail(conn, bill_id):
    b = _bill(conn, bill_id)
    d = dict(b)
    for k in ('amount_fen', 'margin_fen', 'fee_fen', 'discount_interest_fen'):
        d[k.replace('_fen', '')] = yuan(b[k])
    d['status_label'] = BILL_STATUS.get(b['status'], b['status'])
    c = conn.execute('SELECT name, code FROM customers WHERE id=?', (b['drawer_customer_id'],)).fetchone()
    d['drawer_name'] = c['name'] if c else ''
    a = conn.execute('SELECT account_no FROM accounts WHERE id=?', (b['drawer_account_id'],)).fetchone()
    d['drawer_account_no'] = a['account_no'] if a else ''
    d['events'] = [dict(r) for r in conn.execute(
        'SELECT * FROM bill_events WHERE bill_id=? ORDER BY id', (bill_id,)).fetchall()]
    return d


def list_bills(conn, q='', status='', page=1, size=20):
    where, args = [], []
    if q:
        where.append('(b.bill_no LIKE ? OR b.payee_name LIKE ? OR c.name LIKE ?)')
        args += ['%%%s%%' % q] * 3
    if status:
        where.append('b.status=?')
        args.append(status)
    w = ('WHERE ' + ' AND '.join(where)) if where else ''
    base = ('FROM bills b LEFT JOIN customers c ON c.id=b.drawer_customer_id ' + w)
    total = conn.execute('SELECT COUNT(*) ' + base, args).fetchone()[0]
    rows = conn.execute('SELECT b.*, c.name AS drawer_name ' + base + ' ORDER BY b.id DESC LIMIT ? OFFSET ?',
                        args + [size, (page - 1) * size]).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['amount'] = yuan(r['amount_fen'])
        d['margin'] = yuan(r['margin_fen'])
        d['status_label'] = BILL_STATUS.get(r['status'], r['status'])
        items.append(d)
    return {'total': total, 'page': page, 'size': size, 'items': items}


def bill_summary(conn):
    rows = conn.execute('SELECT status, COUNT(*) c, SUM(amount_fen) s FROM bills GROUP BY status').fetchall()
    by = {r['status']: {'count': r['c'], 'amount': yuan(r['s'] or 0)} for r in rows}
    total = sum((r['s'] or 0) for r in rows)
    return {'by_status': by, 'total_amount': yuan(total),
            'outstanding': yuan(sum((r['s'] or 0) for r in rows if r['status'] in ('ACCEPTED', 'DISCOUNTED'))),
            'count': sum(r['c'] for r in rows)}


# ---------------------------------------------------------------- 贷记卡
def credit_no(conn):
    n = conn.execute('SELECT COUNT(*) FROM credit_cards').fetchone()[0] + 1
    while True:
        no = '6259%012d' % (800000000 + n)
        if not conn.execute('SELECT 1 FROM credit_cards WHERE card_no=?', (no,)).fetchone():
            return no
        n += 1


def apply_credit_card(conn, user, data):
    require(conn, user, 'credit.view')
    bd = require_open_day(conn, user)
    cid = data.get('customer_id')
    c = conn.execute('SELECT * FROM customers WHERE id=?', (cid,)).fetchone()
    if not c:
        raise BizError('客户不存在')
    if c['type'] != 'PERSONAL':
        raise BizError('贷记卡仅面向个人客户')
    if c['status'] != 'NORMAL':
        raise BizError('客户状态异常，不能申请贷记卡')
    limit = money(data.get('limit'), '申请额度')
    cap = int(float(param(conn, 'credit_limit_max', '50000')) * 100)
    if limit <= 0 or limit > cap:
        raise BizError('申请额度需在 1 元 ~ %s 元之间' % yuan(cap))
    no = credit_no(conn)
    cur = conn.execute('INSERT INTO credit_cards(card_no,customer_id,linked_account_id,limit_fen,used_fen,status,'
                       'bill_day,due_day,created_at) VALUES(?,?,?,?,?,?,?,?,?)',
                       (no, cid, data.get('account_id'), limit, 0, 'APPLIED', 5, 25, db.now()))
    card_id = cur.lastrowid
    audit(conn, user, 'CREDIT_APPLY', 'credit:%s' % no, '申请额度 %s 元' % yuan(limit))
    oplog(conn, user, 'CARD_CREDIT_APPLY', 'credit_card', card_id)
    return credit_detail(conn, card_id)


def approve_credit_card(conn, user, card_id, approve=True, limit=None):
    require(conn, user, 'credit.approve')
    c = _credit(conn, card_id)
    if c['status'] != 'APPLIED':
        raise BizError('只有“待审批”的申请可以审批')
    cap = int(float(param(conn, 'credit_limit_max', '50000')) * 100)
    new_limit = money(limit) if limit not in (None, '') else c['limit_fen']
    if new_limit <= 0 or new_limit > cap:
        raise BizError('核定额度需在 1 元 ~ %s 元之间' % yuan(cap))
    status = 'ACTIVE' if approve else 'REJECTED'
    conn.execute('UPDATE credit_cards SET status=?, limit_fen=?, approver_id=?, activated_at=? WHERE id=?',
                 (status, new_limit, user['id'], db.now() if approve else None, card_id))
    audit(conn, user, 'CREDIT_APPROVE', 'credit:%s' % c['card_no'],
          '通过' if approve else '拒绝')
    oplog(conn, user, 'CARD_CREDIT_APPROVE', 'credit_card', card_id)
    return credit_detail(conn, card_id)


def credit_consume(conn, user, card_id, data):
    require(conn, user, 'credit.consume')
    bd = require_open_day(conn, user)
    c = _credit(conn, card_id)
    if c['status'] != 'ACTIVE':
        raise BizError('贷记卡状态为“%s”，不能消费' % CARD_STATUS.get(c['status'], c['status']))
    amt = money(data.get('amount'), '消费金额')
    if c['used_fen'] + amt > c['limit_fen']:
        raise BizError('超过可用额度，当前可用 %s 元' % yuan(c['limit_fen'] - c['used_fen']), 'OVER_LIMIT')
    mid = data.get('merchant_account_id')
    m = get_account(conn, mid)
    check_account_tradable(m)
    if m['category'] != 'CORPORATE':
        raise BizError('消费入账账户应为商户对公账户')
    conn.execute('UPDATE credit_cards SET used_fen=used_fen+? WHERE id=?', (amt, card_id))
    conn.execute('UPDATE accounts SET balance_fen=balance_fen+? WHERE id=?', (amt, m['id']))
    no = txn_no(conn)
    cur = conn.execute(
        'INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,customer_id,counter_account_id,amount_fen,'
        'fee_fen,business_date,created_at,posted_at,memo) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (no, 'CARD_CONSUME', 'POSTED', user['branch_id'], user['id'], c['customer_id'], m['id'], amt, 0, bd,
         db.now(), db.now(), '贷记卡消费（商户 %s）' % m['account_no']))
    tid = cur.lastrowid
    msub = '201103' if m['category'] == 'CORPORATE' else '201101'
    post_entry(conn, user, tid, bd, '贷记卡消费', [('110201', 'DEBIT', amt), (msub, 'CREDIT', amt)])
    conn.execute('INSERT INTO credit_card_txns(card_id,type,amount_fen,merchant_account_id,txn_id,operator_id,'
                 'created_at) VALUES(?,?,?,?,?,?,?)', (card_id, 'CONSUME', amt, m['id'], tid, user['id'], db.now()))
    audit(conn, user, 'CREDIT_CONSUME', 'credit:%s' % c['card_no'], '%s 元 商户 %s' % (yuan(amt), m['account_no']))
    oplog(conn, user, 'CARD_CREDIT_CONSUME', 'credit_card', card_id)
    d = credit_detail(conn, card_id)
    d['txn_no'] = no
    d['entry'] = entry_of(conn, tid)
    return d


def credit_repay(conn, user, card_id, data):
    require(conn, user, 'credit.repay')
    bd = require_open_day(conn, user)
    c = _credit(conn, card_id)
    if c['status'] not in ('ACTIVE', 'FROZEN'):
        raise BizError('贷记卡状态为“%s”，不能还款' % CARD_STATUS.get(c['status'], c['status']))
    if c['used_fen'] <= 0:
        raise BizError('当前无欠款，无需还款')
    amt = money(data.get('amount'), '还款金额')
    if amt > c['used_fen']:
        raise BizError('还款金额超过欠款 %s 元，请按实际欠款还款' % yuan(c['used_fen']), 'OVER_PAY')
    a = get_account(conn, data.get('account_id') or c['linked_account_id'])
    check_account_tradable(a)
    if a['balance_fen'] - a['frozen_fen'] < amt:
        raise BizError('还款账户余额不足，可用 %s 元' % yuan(a['balance_fen'] - a['frozen_fen']), 'INSUFFICIENT')
    conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (amt, a['id']))
    conn.execute('UPDATE credit_cards SET used_fen=used_fen-? WHERE id=?', (amt, card_id))
    no = txn_no(conn)
    cur = conn.execute(
        'INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,customer_id,account_id,amount_fen,fee_fen,'
        'business_date,created_at,posted_at,memo) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (no, 'CARD_REPAY', 'POSTED', user['branch_id'], user['id'], c['customer_id'], a['id'], amt, 0, bd,
         db.now(), db.now(), '贷记卡还款 %s' % c['card_no']))
    tid = cur.lastrowid
    sub = '201103' if a['category'] == 'CORPORATE' else '201101'
    post_entry(conn, user, tid, bd, '贷记卡还款', [(sub, 'DEBIT', amt), ('110201', 'CREDIT', amt)])
    conn.execute('INSERT INTO credit_card_txns(card_id,type,amount_fen,txn_id,operator_id,created_at) '
                 'VALUES(?,?,?,?,?,?)', (card_id, 'REPAY', amt, tid, user['id'], db.now()))
    audit(conn, user, 'CREDIT_REPAY', 'credit:%s' % c['card_no'], '还款 %s 元' % yuan(amt))
    oplog(conn, user, 'CARD_CREDIT_REPAY', 'credit_card', card_id)
    d = credit_detail(conn, card_id)
    d['txn_no'] = no
    d['entry'] = entry_of(conn, tid)
    return d


def _credit(conn, card_id):
    c = conn.execute('SELECT * FROM credit_cards WHERE id=?', (card_id,)).fetchone()
    if not c:
        raise BizError('贷记卡不存在', 'NO_CARD', 404)
    return c


def credit_detail(conn, card_id):
    c = _credit(conn, card_id)
    d = dict(c)
    min_rate = float(param(conn, 'credit_min_pay_rate', '0.10'))
    d.update({'limit': yuan(c['limit_fen']), 'used': yuan(c['used_fen']),
              'available': yuan(c['limit_fen'] - c['used_fen']),
              'min_payment': yuan(_fen(c['used_fen'] * min_rate)) if c['used_fen'] else '0.00',
              'status_label': CARD_STATUS.get(c['status'], c['status'])})
    cu = conn.execute('SELECT name, code FROM customers WHERE id=?', (c['customer_id'],)).fetchone()
    d['customer_name'] = cu['name'] if cu else ''
    d['txns'] = []
    for r in conn.execute('SELECT * FROM credit_card_txns WHERE card_id=? ORDER BY id DESC LIMIT 50', (card_id,)):
        x = dict(r)
        x['amount'] = yuan(r['amount_fen'])
        d['txns'].append(x)
    return d


def list_credit_cards(conn, q='', status='', customer_id=None, page=1, size=20):
    where, args = [], []
    if q:
        where.append('(cc.card_no LIKE ? OR cu.name LIKE ?)')
        args += ['%%%s%%' % q] * 2
    if status:
        where.append('cc.status=?')
        args.append(status)
    if customer_id:
        where.append('cc.customer_id=?')
        args.append(customer_id)
    w = ('WHERE ' + ' AND '.join(where)) if where else ''
    base = 'FROM credit_cards cc LEFT JOIN customers cu ON cu.id=cc.customer_id ' + w
    total = conn.execute('SELECT COUNT(*) ' + base, args).fetchone()[0]
    rows = conn.execute('SELECT cc.*, cu.name AS customer_name ' + base + ' ORDER BY cc.id DESC LIMIT ? OFFSET ?',
                        args + [size, (page - 1) * size]).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d.update({'limit': yuan(r['limit_fen']), 'used': yuan(r['used_fen']),
                  'available': yuan(r['limit_fen'] - r['used_fen']),
                  'status_label': CARD_STATUS.get(r['status'], r['status'])})
        items.append(d)
    return {'total': total, 'page': page, 'size': size, 'items': items}


def credit_summary(conn):
    row = conn.execute('SELECT COUNT(*) c, SUM(limit_fen) l, SUM(used_fen) u FROM credit_cards').fetchone()
    return {'count': row['c'], 'limit_total': yuan(row['l'] or 0), 'used_total': yuan(row['u'] or 0),
            'active': conn.execute('SELECT COUNT(*) c FROM credit_cards WHERE status="ACTIVE"').fetchone()['c']}


# ---------------------------------------------------------------- 代理业务：代发工资
def payroll(conn, user, data):
    """企业代发工资：一次扣款，批量入个人账户。"""
    require(conn, user, 'agent.payroll')
    bd = require_open_day(conn, user)
    corp = get_account(conn, data.get('corp_account_id'))
    check_account_tradable(corp)
    if corp['category'] != 'CORPORATE' or corp['type'] != 'CORP_DEMAND':
        raise BizError('代发工资须使用企业活期结算账户')
    items = data.get('items') or []
    if not isinstance(items, list) or not items:
        raise BizError('请提供代发明细（账号 + 金额）')
    max_n = int(param(conn, 'agent_batch_max', '200'))
    if len(items) > max_n:
        raise BizError('单批最多 %d 笔' % max_n)
    total = 0
    parsed = []
    for it in items:
        no = (it.get('account_no') or '').strip()
        acc = conn.execute('SELECT * FROM accounts WHERE account_no=?', (no,)).fetchone()
        if not acc:
            raise BizError('代发账号 %s 不存在，整批退回' % no)
        if acc['status'] != 'NORMAL':
            raise BizError('代发账号 %s 状态异常（%s），整批退回' % (no, acc['status']))
        amt = money(it.get('amount'), '代发金额')
        if amt <= 0:
            raise BizError('代发金额必须大于 0')
        total += amt
        parsed.append((acc, no, amt))
    fee = int(float(param(conn, 'fee_transfer_same', '0')) * 100)
    if corp['balance_fen'] - corp['frozen_fen'] < total + fee:
        raise BizError('企业账户余额不足，需 %s 元' % yuan(total + fee), 'INSUFFICIENT')
    n = conn.execute('SELECT COUNT(*) FROM agent_batches').fetchone()[0] + 1
    batch_no = 'AG%08d' % n
    cur = conn.execute('INSERT INTO agent_batches(batch_no,kind,corp_account_id,total_fen,count,fee_fen,status,'
                       'operator_id,created_at) VALUES(?,?,?,?,?,?,?,?,?)',
                       (batch_no, 'PAYROLL', corp['id'], total, len(parsed), fee, 'POSTED', user['id'], db.now()))
    batch_id = cur.lastrowid
    conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (total + fee, corp['id']))
    no = txn_no(conn)
    tx = conn.execute(
        'INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,customer_id,account_id,amount_fen,fee_fen,'
        'business_date,created_at,posted_at,memo) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (no, 'AGENT_PAYROLL', 'POSTED', user['branch_id'], user['id'], corp['customer_id'], corp['id'],
         total, fee, bd, db.now(), db.now(), '代发工资 %s（%d 笔）' % (batch_no, len(parsed))))
    tid = tx.lastrowid
    for acc, acc_no, amt in parsed:
        conn.execute('UPDATE accounts SET balance_fen=balance_fen+? WHERE id=?', (amt, acc['id']))
        conn.execute('INSERT INTO agent_items(batch_id,account_id,account_no,amount_fen,status,note) '
                     'VALUES(?,?,?,?,?,?)', (batch_id, acc['id'], acc_no, amt, 'OK', ''))
    lines = [('201103', 'DEBIT', total + fee), ('201101', 'CREDIT', total)]
    if fee:
        lines.append(('6021', 'CREDIT', fee))
    post_entry(conn, user, tid, bd, '代发工资', lines)
    audit(conn, user, 'AGENT_PAYROLL', 'batch:%s' % batch_no, '%d 笔，合计 %s 元' % (len(parsed), yuan(total)))
    oplog(conn, user, 'AGENT_PAYROLL', 'agent_batch', batch_id)
    d = agent_detail(conn, batch_id)
    d['entry'] = entry_of(conn, tid)
    d['txn_no'] = no
    return d


def agent_detail(conn, batch_id):
    b = conn.execute('SELECT * FROM agent_batches WHERE id=?', (batch_id,)).fetchone()
    if not b:
        raise BizError('代发批次不存在', 'NO_BATCH', 404)
    d = dict(b)
    d['total'] = yuan(b['total_fen'])
    d['fee'] = yuan(b['fee_fen'])
    a = conn.execute('SELECT account_no, customer_id FROM accounts WHERE id=?', (b['corp_account_id'],)).fetchone()
    d['corp_account_no'] = a['account_no'] if a else ''
    d['items'] = []
    for r in conn.execute('SELECT * FROM agent_items WHERE batch_id=? ORDER BY id', (batch_id,)):
        x = dict(r)
        x['amount'] = yuan(r['amount_fen'])
        d['items'].append(x)
    return d


def list_agents(conn, page=1, size=20):
    total = conn.execute('SELECT COUNT(*) FROM agent_batches').fetchone()[0]
    rows = conn.execute('SELECT b.*, a.account_no AS corp_account_no FROM agent_batches b '
                        'LEFT JOIN accounts a ON a.id=b.corp_account_id ORDER BY b.id DESC LIMIT ? OFFSET ?',
                        (size, (page - 1) * size)).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['total'] = yuan(r['total_fen'])
        d['fee'] = yuan(r['fee_fen'])
        items.append(d)
    return {'total': total, 'page': page, 'size': size, 'items': items}
