# -*- coding: utf-8 -*-
"""v1.3 支付结算：支票、银行本票、银行汇票、汇兑、委托收款、同城票据交换。"""
import datetime

from . import db
from .core import (BizError, money, yuan, audit, oplog, require, require_open_day, get_account,
                   check_account_tradable, txn_no, post_entry, param, next_no)

KINDS = {'CHEQUE_CASH': '现金支票', 'CHEQUE_TRANS': '转账支票', 'PROMISSORY': '银行本票',
         'BANK_DRAFT': '银行汇票', 'REMITTANCE': '汇兑', 'ENTRUST': '委托收款'}
STATUS = {'ISSUED': '已签发', 'PRESENTED': '已提示付款', 'CLEARED': '已解付',
          'RETURNED': '已退票', 'VOID': '已退回'}


def _txn(conn, user, bd, typ, amount_fen, account_id, counter_id=None, memo='', channel='COUNTER'):
    no = txn_no(conn)
    cur = conn.execute('INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,customer_id,account_id,'
                       'counter_account_id,amount_fen,fee_fen,currency,memo,business_date,channel,created_at,posted_at) '
                       'VALUES(?,?,?,?,?,?,?,?,?,0,?,?,?,?,?,?)',
                       (no, typ, 'POSTED', user['branch_id'], user['id'],
                        conn.execute('SELECT customer_id FROM accounts WHERE id=?', (account_id,)).fetchone()[0]
                        if account_id else None,
                        account_id, counter_id, amount_fen, 'CNY', memo, bd, channel, db.now(), db.now()))
    return cur.lastrowid, no


def _cust_name(conn, cid):
    if not cid:
        return ''
    r = conn.execute('SELECT name FROM customers WHERE id=?', (cid,)).fetchone()
    return r[0] if r else ''


def _settle_no(conn, kind):
    prefix = {'CHEQUE_CASH': 'XZ', 'CHEQUE_TRANS': 'ZZ', 'PROMISSORY': 'BP',
              'BANK_DRAFT': 'HP', 'REMITTANCE': 'HT', 'ENTRUST': 'WS'}.get(kind, 'JS')
    return next_no(conn, 'settlements', 'settle_no', prefix, 8)


def list_settlements(conn, kind='', status='', q='', page=1, size=20):
    where, args = [], []
    if kind:
        where.append('kind=?')
        args.append(kind)
    if status:
        where.append('status=?')
        args.append(status)
    if q:
        where.append('(settle_no LIKE ? OR payee_name LIKE ? OR drawer_name LIKE ?)')
        args += ['%%%s%%' % q] * 3
    w = ('WHERE ' + ' AND '.join(where)) if where else ''
    total = conn.execute('SELECT COUNT(*) FROM settlements ' + w, args).fetchone()[0]
    rows = conn.execute('SELECT * FROM settlements ' + w + ' ORDER BY id DESC LIMIT ? OFFSET ?',
                        args + [size, (page - 1) * size]).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['amount'] = yuan(r['amount_fen'])
        d['fee'] = yuan(r['fee_fen'])
        d['kind_label'] = KINDS.get(r['kind'], r['kind'])
        d['status_label'] = STATUS.get(r['status'], r['status'])
        items.append(d)
    return {'total': total, 'page': page, 'size': size, 'items': items}


def settle_summary(conn):
    rows = conn.execute('SELECT kind, status, COUNT(*) c, SUM(amount_fen) s FROM settlements GROUP BY kind, status').fetchall()
    by_kind = {}
    total = 0
    for r in rows:
        k = by_kind.setdefault(r['kind'], {'kind': r['kind'], 'label': KINDS.get(r['kind'], r['kind']),
                                           'count': 0, 'amount': 0.0, 'cleared': 0})
        k['count'] += r['c']
        k['amount'] = round(k['amount'] + yuan(r['s'] or 0), 2)
        if r['status'] == 'CLEARED':
            k['cleared'] += r['c']
        total += r['s'] or 0
    return {'items': sorted(by_kind.values(), key=lambda x: x['kind']), 'total_amount': yuan(total)}


def issue(conn, user, data):
    """签发支票 / 银行本票 / 银行汇票 / 汇兑。"""
    require(conn, user, 'settle.issue')
    bd = require_open_day(conn, user)
    kind = (data.get('kind') or '').upper()
    if kind not in KINDS:
        raise BizError('不支持的结算种类：%s' % kind)
    aid = data.get('account_id')
    a = get_account(conn, aid)
    check_account_tradable(a)
    chq_vno = (data.get('voucher_no') or data.get('check_no') or '').strip()
    if chq_vno and kind in ('CHEQUE_CASH', 'CHEQUE_TRANS'):
        from . import voucher_mgmt as _vm
        chk = _vm.check_cheque_payable(conn, chq_vno, aid)
        if not chk['payable']:
            raise BizError('支票拒付/止付拦截（%s）：%s' % (chq_vno, '；'.join(chk['reasons'])), chk['code'], 400)
    amount = money(data.get('amount'), '结算金额')
    fee_key = {'CHEQUE_CASH': 'cheque_fee', 'CHEQUE_TRANS': 'cheque_fee', 'PROMISSORY': 'draft_fee',
               'BANK_DRAFT': 'draft_fee', 'REMITTANCE': 'remittance_fee', 'ENTRUST': 'entrust_fee'}[kind]
    fee = int(round(float(param(conn, fee_key, '2.00')) * 100))
    if a['category'] == 'CORPORATE' and kind == 'CHEQUE_CASH':
        if (a['account_class'] or 'GENERAL') != 'BASIC':
            raise BizError('现金支票只能由基本存款账户签发，一般户/专户只能签发转账支票', 'NOT_BASIC')
    if a['balance_fen'] - a['frozen_fen'] < amount + fee:
        raise BizError('账户可用余额不足（可用 %.2f 元，需 %.2f 元）'
                       % (yuan(a['balance_fen'] - a['frozen_fen']), yuan(amount + fee)), 'NO_BALANCE')
    payee_name = (data.get('payee_name') or '').strip()
    if not payee_name:
        raise BizError('请填写收款人名称')
    payee_acc = data.get('payee_account_id')
    cross = True
    if payee_acc:
        p = get_account(conn, payee_acc)
        check_account_tradable(p)
        cross = p['branch_id'] != a['branch_id']
    elif kind in ('CHEQUE_TRANS', 'REMITTANCE'):
        think_bank = (data.get('payee_bank') or '').strip()
        if not think_bank:
            raise BizError('跨行结算需填写收款人开户行（或选择本行收款账户）', 'NO_PAYEE_BANK')
        cross = True
    due = data.get('due_date') or (datetime.date.fromisoformat(bd) + datetime.timedelta(days=10)).isoformat()
    no = _settle_no(conn, kind)
    # 资金处理：本行同行即时入账；跨行先挂清算资金往来
    if kind in ('CHEQUE_CASH',):
        lines = [('201103' if a['category'] == 'CORPORATE' else '201101', 'DEBIT', amount + fee),
                 ('1001', 'CREDIT', amount)]
        if fee:
            lines.append(('6021', 'CREDIT', fee))
        conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (amount + fee, aid))
        status = 'CLEARED'
    elif kind in ('CHEQUE_TRANS', 'REMITTANCE') and payee_acc and not cross:
        lines = [('201103' if a['category'] == 'CORPORATE' else '201101', 'DEBIT', amount + fee),
                 ('201103' if p['category'] == 'CORPORATE' else '201101', 'CREDIT', amount)]
        if fee:
            lines.append(('6021', 'CREDIT', fee))
        conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (amount + fee, aid))
        conn.execute('UPDATE accounts SET balance_fen=balance_fen+? WHERE id=?', (amount, payee_acc))
        status = 'CLEARED'
    elif kind == 'ENTRUST':
        lines = [('201103', 'DEBIT', fee)] if fee else []
        lines.append(('201103', 'DEBIT', amount))
        lines.append(('2021', 'CREDIT', amount))
        if fee:
            lines.append(('6021', 'CREDIT', fee))
        conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (amount + fee, aid))
        status = 'ISSUED'
    else:
        # 本票/汇票/跨行支票/汇兑：扣款，挂开出票据或清算往来
        subject = {'PROMISSORY': '2016', 'BANK_DRAFT': '2017'}.get(kind, '2015')
        lines = [('201103' if a['category'] == 'CORPORATE' else '201101', 'DEBIT', amount + fee),
                 (subject, 'CREDIT', amount)]
        if fee:
            lines.append(('6021', 'CREDIT', fee))
        conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (amount + fee, aid))
        status = 'ISSUED'
    tid, tno = _txn(conn, user, bd, 'SETTLE_' + kind, amount, aid, payee_acc,
                    '%s %s' % (KINDS[kind], payee_name))
    post_entry(conn, user, tid, bd, '%s %s' % (KINDS[kind], no), lines)
    conn.execute('INSERT INTO settlements(settle_no,kind,direction,drawer_account_id,drawer_name,payee_name,'
                 'payee_account_id,payee_bank,amount_fen,fee_fen,status,issue_date,due_date,remark,operator_id,'
                 'branch_id,txn_id,created_at,updated_at,voucher_no) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                 (no, kind, 'OUT', aid, _cust_name(conn, a['customer_id']), payee_name, payee_acc,
                  data.get('payee_bank'), amount, fee, status, bd, due, data.get('remark'),
                  user['id'], user['branch_id'], tid, db.now(), db.now(), chq_vno or None))
    sid = conn.execute('SELECT id FROM settlements WHERE settle_no=?', (no,)).fetchone()[0]
    audit(conn, user, 'SETTLE_ISSUE', 'settle:%s' % no, '%s %.2f 元' % (KINDS[kind], yuan(amount)))
    oplog(conn, user, 'SETTLE_ISSUE', 'settlement', sid, 'OK', no)
    return detail(conn, sid)


def detail(conn, sid):
    r = conn.execute('SELECT s.*, a.account_no AS drawer_account_no, c.name AS customer_name '
                     'FROM settlements s LEFT JOIN accounts a ON a.id=s.drawer_account_id '
                     'LEFT JOIN customers c ON c.id=a.customer_id WHERE s.id=?', (sid,)).fetchone()
    if not r:
        raise BizError('结算业务不存在', 'NO_SETTLE', 404)
    d = dict(r)
    d['amount'] = yuan(r['amount_fen'])
    d['fee'] = yuan(r['fee_fen'])
    d['kind_label'] = KINDS.get(r['kind'], r['kind'])
    d['status_label'] = STATUS.get(r['status'], r['status'])
    d['entry'] = _entry(conn, r['settle_no'])
    return d


def _entry(conn, settle_no):
    s = conn.execute('SELECT txn_id FROM settlements WHERE settle_no=?', (settle_no,)).fetchone()
    if not s or not s['txn_id']:
        return None
    e = conn.execute('SELECT * FROM journal_entries WHERE txn_id=? ORDER BY id LIMIT 1', (s['txn_id'],)).fetchone()
    if not e:
        return None
    d = dict(e)
    d['lines'] = [dict(l) | {'amount': yuan(l['amount_fen'])} for l in conn.execute(
        'SELECT l.*, s.name AS subject_name FROM journal_lines l LEFT JOIN accounting_subjects s '
        'ON s.code=l.subject_code WHERE entry_id=?', (e['id'],))]
    return d


def clear(conn, user, sid, payee_account_id=None):
    """解付（本票/汇票/跨行支票到账、委托收款收妥）。"""
    require(conn, user, 'settle.issue')
    bd = require_open_day(conn, user)
    r = conn.execute('SELECT * FROM settlements WHERE id=?', (sid,)).fetchone()
    if not r:
        raise BizError('结算业务不存在', 'NO_SETTLE', 404)
    if r['status'] not in ('ISSUED', 'PRESENTED'):
        raise BizError('当前状态（%s）不能解付' % STATUS.get(r['status'], r['status']), 'BAD_STATUS')
    if r['voucher_no']:
        from . import voucher_mgmt as _vm
        chk = _vm.check_cheque_payable(conn, r['voucher_no'], r['drawer_account_id'])
        if not chk['payable']:
            raise BizError('解付拦截：%s' % '；'.join(chk['reasons']), chk['code'], 400)
    subject = {'PROMISSORY': '2016', 'BANK_DRAFT': '2017'}.get(r['kind'], '2015')
    lines = [(subject, 'DEBIT', r['amount_fen'])]
    if payee_account_id:
        p = get_account(conn, payee_account_id)
        check_account_tradable(p)
        conn.execute('UPDATE accounts SET balance_fen=balance_fen+? WHERE id=?', (r['amount_fen'], payee_account_id))
        lines.append(('201103' if p['category'] == 'CORPORATE' else '201101', 'CREDIT', r['amount_fen']))
    elif r['kind'] == 'CHEQUE_CASH':
        lines.append(('1001', 'CREDIT', r['amount_fen']))
    else:
        lines.append(('2021', 'CREDIT', r['amount_fen']))
    tid, _ = _txn(conn, user, bd, 'SETTLE_CLEAR', r['amount_fen'], r['drawer_account_id'],
                  payee_account_id, '解付 %s' % r['settle_no'])
    post_entry(conn, user, tid, bd, '解付 %s' % r['settle_no'], lines)
    conn.execute('UPDATE settlements SET status="CLEARED", updated_at=? WHERE id=?', (db.now(), sid))
    audit(conn, user, 'SETTLE_CLEAR', 'settle:%s' % r['settle_no'], '')
    return detail(conn, sid)


def refund(conn, user, sid, reason='未用退回'):
    """未用退回 / 退票：资金退回原出票账户。"""
    require(conn, user, 'settle.issue')
    bd = require_open_day(conn, user)
    r = conn.execute('SELECT * FROM settlements WHERE id=?', (sid,)).fetchone()
    if not r:
        raise BizError('结算业务不存在', 'NO_SETTLE', 404)
    if r['status'] not in ('ISSUED', 'PRESENTED'):
        raise BizError('当前状态不能退回', 'BAD_STATUS')
    subject = {'PROMISSORY': '2016', 'BANK_DRAFT': '2017'}.get(r['kind'], '2015')
    a = get_account(conn, r['drawer_account_id'])
    lines = [(subject, 'DEBIT', r['amount_fen']),
             ('201103' if a['category'] == 'CORPORATE' else '201101', 'CREDIT', r['amount_fen'])]
    conn.execute('UPDATE accounts SET balance_fen=balance_fen+? WHERE id=?', (r['amount_fen'], a['id']))
    tid, _ = _txn(conn, user, bd, 'SETTLE_REFUND', r['amount_fen'], a['id'], None,
                  '%s %s' % (reason, r['settle_no']))
    post_entry(conn, user, tid, bd, '%s %s' % (reason, r['settle_no']), lines)
    conn.execute('UPDATE settlements SET status=?, remark=COALESCE(?,remark), updated_at=? WHERE id=?',
                 ('VOID' if '未用' in reason else 'RETURNED', reason, db.now(), sid))
    audit(conn, user, 'SETTLE_REFUND', 'settle:%s' % r['settle_no'], reason)
    return detail(conn, sid)


# ---------------------------------------------------------------- 同城票据交换
def clearing_new(conn, user):
    require(conn, user, 'clearing.view')
    bd = require_open_day(conn, user)
    exist = conn.execute('SELECT * FROM clearing_batches WHERE branch_id=? AND business_date=? AND status="OPEN"',
                         (user['branch_id'], bd)).fetchone()
    if exist:
        return batch_detail(conn, exist['id'])
    no = next_no(conn, 'clearing_batches', 'batch_no', 'QS', 6)
    cur = conn.execute('INSERT INTO clearing_batches(batch_no,business_date,branch_id,status,created_by,created_at) '
                       'VALUES(?,?,?,?,?,?)', (no, bd, user['branch_id'], 'OPEN', user['id'], db.now()))
    return batch_detail(conn, cur.lastrowid)


def batch_detail(conn, bid):
    b = conn.execute('SELECT b.*, i.name AS branch_name FROM clearing_batches b '
                     'LEFT JOIN institutions i ON i.id=b.branch_id WHERE b.id=?', (bid,)).fetchone()
    if not b:
        raise BizError('交换批次不存在', 'NO_BATCH', 404)
    d = dict(b)
    for k in ('present_debit_fen', 'present_credit_fen', 'inward_debit_fen', 'inward_credit_fen', 'net_fen'):
        d[k.replace('_fen', '')] = yuan(b[k])
    d['items'] = []
    for r in conn.execute('SELECT ci.*, s.settle_no, s.kind FROM clearing_items ci '
                          'LEFT JOIN settlements s ON s.id=ci.settle_id WHERE ci.batch_id=? ORDER BY ci.id', (bid,)):
        x = dict(r)
        x['amount'] = yuan(r['amount_fen'])
        x['direction_label'] = {'PRESENT': '提出', 'INWARD': '提入'}.get(r['direction'], r['direction'])
        x['side_label'] = {'DEBIT': '借方', 'CREDIT': '贷方'}.get(r['side'], r['side'])
        d['items'].append(x)
    return d


def clearing_add(conn, user, data):
    require(conn, user, 'clearing.view')
    bid = data.get('batch_id')
    b = conn.execute('SELECT * FROM clearing_batches WHERE id=?', (bid,)).fetchone()
    if not b or b['status'] != 'OPEN':
        raise BizError('交换批次不存在或已清算', 'BAD_BATCH')
    side = (data.get('side') or 'DEBIT').upper()
    direction = (data.get('direction') or 'PRESENT').upper()
    amount = money(data.get('amount'), '交换金额')
    if side not in ('DEBIT', 'CREDIT'):
        raise BizError('借贷方向只能为 DEBIT/CREDIT')
    if direction not in ('PRESENT', 'INWARD'):
        raise BizError('提出/提入方向只能为 PRESENT/INWARD')
    conn.execute('INSERT INTO clearing_items(batch_id,direction,side,settle_id,amount_fen,status,created_at) '
                 'VALUES(?,?,?,?,?,?,?)', (bid, direction, side, data.get('settle_id'), amount, 'PENDING', db.now()))
    col = ('present_' if direction == 'PRESENT' else 'inward_') + ('debit_fen' if side == 'DEBIT' else 'credit_fen')
    conn.execute('UPDATE clearing_batches SET %s=%s+? WHERE id=?' % (col, col), (amount, bid))
    net = 0
    b = conn.execute('SELECT * FROM clearing_batches WHERE id=?', (bid,)).fetchone()
    net = (b['present_debit_fen'] - b['present_credit_fen']) + (b['inward_credit_fen'] - b['inward_debit_fen'])
    conn.execute('UPDATE clearing_batches SET net_fen=? WHERE id=?', (net, bid))
    return batch_detail(conn, bid)


def clearing_return(conn, user, item_id, reason='付款人账户不足'):
    require(conn, user, 'clearing.view')
    it = conn.execute('SELECT * FROM clearing_items WHERE id=?', (item_id,)).fetchone()
    if not it or it['status'] != 'PENDING':
        raise BizError('交换条目不存在或已处理', 'BAD_ITEM')
    conn.execute('UPDATE clearing_items SET status="RETURNED", reason=? WHERE id=?', (reason, item_id))
    return batch_detail(conn, it['batch_id'])


def clearing_clear(conn, user, bid):
    """清算：差额通过清算资金往来科目入账。"""
    require(conn, user, 'clearing.clear')
    bd = require_open_day(conn, user)
    b = conn.execute('SELECT * FROM clearing_batches WHERE id=?', (bid,)).fetchone()
    if not b or b['status'] != 'OPEN':
        raise BizError('交换批次不存在或已清算', 'BAD_BATCH')
    pending = conn.execute('SELECT COUNT(*) FROM clearing_items WHERE batch_id=? AND status="PENDING"',
                           (bid,)).fetchone()[0]
    if not pending:
        raise BizError('请先录入交换条目（提出/提入）')
    net = b['net_fen']
    lines = []
    if net >= 0:
        lines = [('1011', 'DEBIT', net)]
        # 对方行应付 → 本行应收，教学简化用 2021 挂账
        lines.append(('2021', 'CREDIT', net))
    else:
        lines = [('2021', 'DEBIT', -net), ('1011', 'CREDIT', -net)]
    tid, _ = _txn(conn, user, bd, 'CLEARING', abs(net), None, None, '同城交换清算 %s' % b['batch_no'])
    post_entry(conn, user, tid, bd, '同城票据交换清算 %s' % b['batch_no'], lines)
    conn.execute('UPDATE clearing_items SET status="ACCEPTED" WHERE batch_id=? AND status="PENDING"', (bid,))
    conn.execute('UPDATE clearing_batches SET status="CLEARED", cleared_at=? WHERE id=?', (db.now(), bid))
    audit(conn, user, 'CLEARING_CLEAR', 'batch:%s' % b['batch_no'], '差额 %.2f 元' % yuan(net))
    return batch_detail(conn, bid)


def clearing_list(conn, page=1, size=20):
    total = conn.execute('SELECT COUNT(*) FROM clearing_batches').fetchone()[0]
    rows = conn.execute('SELECT b.*, i.name AS branch_name FROM clearing_batches b '
                        'LEFT JOIN institutions i ON i.id=b.branch_id ORDER BY b.id DESC LIMIT ? OFFSET ?',
                        (size, (page - 1) * size)).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['net'] = yuan(r['net_fen'])
        items.append(d)
    return {'total': total, 'page': page, 'size': size, 'items': items}
