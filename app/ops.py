# -*- coding: utf-8 -*-
"""v1.2 运营与内控：大额业务授权、现金尾箱交接、凭证作废/缴回、客户 KYC 复核、渠道限额。"""
import datetime

from . import db
from .core import (BizError, money, yuan, audit, oplog, require, branch_day, get_account,
                   require_cashbox, cashbox_move, txn_no, param, today)

CHANNELS = {'COUNTER': '柜面', 'ONLINE': '网上银行', 'MOBILE': '手机银行'}


# ---------------------------------------------------------------- 大额业务授权（主管授权）
def need_auth(conn, amount_fen):
    threshold = int(float(param(conn, 'large_cash_auth_threshold', '50000')) * 100)
    return amount_fen >= threshold, threshold


def require_supervisor(conn, user, data, biz_type, amount_fen):
    """大额业务需另一名有权人（主管）现场授权；返回授权记录或 None。"""
    need, threshold = need_auth(conn, amount_fen)
    if not need:
        return None
    uname = (data.get('supervisor_username') or '').strip()
    pwd = data.get('supervisor_password') or ''
    if not uname or not pwd:
        raise BizError('单笔金额达到 %s 元，需主管授权：请填写主管账号与密码' % yuan(threshold), 'AUTH_REQUIRED')
    sup = conn.execute('SELECT * FROM users WHERE username=?', (uname,)).fetchone()
    if not sup or sup['status'] != 'ENABLED':
        raise BizError('授权人不存在或已停用', 'AUTH_INVALID')
    h, _ = db.hash_password(pwd, sup['salt'])
    if h != sup['password_hash']:
        raise BizError('授权人密码不正确', 'AUTH_INVALID')
    if sup['id'] == user['id']:
        raise BizError('授权人不能是经办柜员本人（双人复核原则）', 'AUTH_SELF')
    perms = conn.execute('SELECT permissions FROM roles WHERE code=?', (sup['role'],)).fetchone()
    p = perms['permissions'] if perms else ''
    if not (p == '*' or 'auth.approve' in p.split(',') or 'head.*' in p.split(',')):
        raise BizError('该用户无大额业务授权权限（需会计主管及以上）', 'AUTH_DENIED')
    cur = conn.execute('INSERT INTO authorizations(biz_type,ref_no,amount_fen,teller_id,supervisor_id,'
                       'supervisor_name,created_at) VALUES(?,?,?,?,?,?,?)',
                       (biz_type, data.get('idem_key') or '', amount_fen, user['id'], sup['id'],
                        sup['real_name'], db.now()))
    audit(conn, user, 'AUTH_GRANT', '%s:%s' % (biz_type, cur.lastrowid),
          '主管 %s 授权 %s 元' % (sup['real_name'], yuan(amount_fen)))
    return {'id': cur.lastrowid, 'supervisor': sup['real_name']}


def authorization_list(conn, page=1, size=20):
    total = conn.execute('SELECT COUNT(*) FROM authorizations').fetchone()[0]
    rows = conn.execute('SELECT * FROM authorizations ORDER BY id DESC LIMIT ? OFFSET ?',
                        (size, (page - 1) * size)).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['amount'] = yuan(r['amount_fen'])
        d['biz_label'] = {'DEPOSIT': '现金存款', 'WITHDRAW': '现金取款', 'TRANSFER': '转账',
                          'BILL': '票据'}.get(r['biz_type'], r['biz_type'])
        items.append(d)
    return {'total': total, 'page': page, 'size': size, 'items': items}


# ---------------------------------------------------------------- 渠道与限额
def check_channel(conn, user, channel, amount_fen):
    """网银/手机银行渠道单日累计限额校验。柜面不受限。"""
    ch = (channel or 'COUNTER').upper()
    if ch not in CHANNELS:
        raise BizError('不支持的交易渠道：%s' % channel)
    if ch == 'COUNTER':
        return {'channel': ch, 'used': '0.00', 'limit': None}
    key = 'channel_online_limit' if ch == 'ONLINE' else 'channel_mobile_limit'
    limit = int(float(param(conn, key, '50000')) * 100)
    bd = today()
    used = conn.execute('SELECT COALESCE(SUM(amount_fen),0) s FROM transactions WHERE teller_id=? '
                        'AND channel=? AND business_date=? AND status="POSTED"',
                        (user['id'], ch, bd)).fetchone()['s']
    if used + amount_fen > limit:
        raise BizError('%s单日累计限额 %s 元，今日已用 %s 元，本笔 %s 元将超限'
                       % (CHANNELS[ch], yuan(limit), yuan(used), yuan(amount_fen)), 'CHANNEL_LIMIT')
    return {'channel': ch, 'used': yuan(used), 'limit': yuan(limit)}


# ---------------------------------------------------------------- 现金尾箱交接
def create_handover(conn, user, data):
    require(conn, user, 'cash.handover')
    bd, status = branch_day(conn, user['branch_id'])
    if status != 'OPEN':
        raise BizError('网点未开门，不能办理尾箱交接', 'DAY_CLOSED')
    cb = require_cashbox(conn, user, bd)
    amt = money(data.get('amount'), '交接金额')
    if amt <= 0:
        raise BizError('交接金额必须大于 0')
    if cb['balance_fen'] < amt:
        raise BizError('本柜员现金箱余额不足（当前 %s 元）' % yuan(cb['balance_fen']), 'INSUFFICIENT')
    uname = (data.get('to_teller') or '').strip()
    to = conn.execute('SELECT * FROM users WHERE username=?', (uname,)).fetchone()
    if not to:
        raise BizError('接收柜员不存在')
    if to['id'] == user['id']:
        raise BizError('不能交接给自己')
    if to['branch_id'] != user['branch_id']:
        raise BizError('只能在同一网点内交接')
    cur = conn.execute('INSERT INTO cash_handovers(business_date,branch_id,from_teller_id,to_teller_id,'
                       'amount_fen,status,reason,created_at) VALUES(?,?,?,?,?,?,?,?)',
                       (bd, user['branch_id'], user['id'], to['id'], amt, 'PENDING',
                        data.get('reason') or '尾箱现金交接', db.now()))
    hid = cur.lastrowid
    cashbox_move(conn, user, cb, None, 'OUT', amt, '尾箱交接转出（待接收）')
    audit(conn, user, 'CASH_HANDOVER_OUT', 'handover:%d' % hid, '%s 元 → %s' % (yuan(amt), to['real_name']))
    oplog(conn, user, 'CASH_HANDOVER', 'handover', hid)
    return handover_detail(conn, hid)


def confirm_handover(conn, user, handover_id, accept=True):
    row = conn.execute('SELECT * FROM cash_handovers WHERE id=?', (handover_id,)).fetchone()
    if not row:
        raise BizError('交接单不存在', 'NO_HANDOVER', 404)
    if row['status'] != 'PENDING':
        raise BizError('该交接单已处理（%s）' % row['status'])
    if row['to_teller_id'] != user['id'] and user['role'] not in ('TEACHER', 'ADMIN'):
        raise BizError('只有接收柜员本人可以确认交接', 'NOT_RECEIVER')
    if not accept:
        conn.execute('UPDATE cash_handovers SET status="REJECTED", confirmed_at=? WHERE id=?',
                     (db.now(), handover_id))
        audit(conn, user, 'CASH_HANDOVER_REJECT', 'handover:%d' % handover_id, '拒绝接收')
        oplog(conn, user, 'CASH_HANDOVER_REJECT', 'handover', handover_id)
        return handover_detail(conn, handover_id)
    bd, status = branch_day(conn, user['branch_id'])
    cb = require_cashbox(conn, user, bd)
    cashbox_move(conn, user, cb, None, 'IN', row['amount_fen'], '尾箱交接转入')
    conn.execute('UPDATE cash_handovers SET status="CONFIRMED", confirmed_at=? WHERE id=?',
                 (db.now(), handover_id))
    audit(conn, user, 'CASH_HANDOVER_IN', 'handover:%d' % handover_id, '%s 元' % yuan(row['amount_fen']))
    oplog(conn, user, 'CASH_HANDOVER_CONFIRM', 'handover', handover_id)
    return handover_detail(conn, handover_id)


def handover_detail(conn, hid):
    r = conn.execute('SELECT h.*, u1.real_name AS from_name, u2.real_name AS to_name '
                     'FROM cash_handovers h LEFT JOIN users u1 ON u1.id=h.from_teller_id '
                     'LEFT JOIN users u2 ON u2.id=h.to_teller_id WHERE h.id=?', (hid,)).fetchone()
    if not r:
        raise BizError('交接单不存在', 'NO_HANDOVER', 404)
    d = dict(r)
    d['amount'] = yuan(r['amount_fen'])
    d['status_label'] = {'PENDING': '待接收', 'CONFIRMED': '已接收', 'REJECTED': '已拒绝'}.get(r['status'], r['status'])
    return d


def handover_list(conn, user, page=1, size=20):
    where, args = '', []
    if user['role'] not in ('TEACHER', 'ADMIN'):
        where = 'WHERE h.branch_id=?'
        args.append(user['branch_id'])
    base = ('FROM cash_handovers h LEFT JOIN users u1 ON u1.id=h.from_teller_id '
            'LEFT JOIN users u2 ON u2.id=h.to_teller_id ' + where)
    total = conn.execute('SELECT COUNT(*) ' + base, args).fetchone()[0]
    rows = conn.execute('SELECT h.*, u1.real_name AS from_name, u2.real_name AS to_name ' + base +
                        ' ORDER BY h.id DESC LIMIT ? OFFSET ?', args + [size, (page - 1) * size]).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['amount'] = yuan(r['amount_fen'])
        d['status_label'] = {'PENDING': '待接收', 'CONFIRMED': '已接收',
                             'REJECTED': '已拒绝'}.get(r['status'], r['status'])
        items.append(d)
    return {'total': total, 'page': page, 'size': size, 'items': items}


# ---------------------------------------------------------------- 重要空白凭证：作废 / 缴回
def void_voucher(conn, user, voucher_no, reason):
    require(conn, user, 'voucher.void')
    v = conn.execute('SELECT * FROM vouchers WHERE voucher_no=?', (voucher_no,)).fetchone()
    if not v:
        raise BizError('凭证不存在：%s' % voucher_no, 'NO_VOUCHER', 404)
    if v['status'] not in ('ISSUED', 'STOCK'):
        raise BizError('当前状态（%s）不能作废' % v['status'])
    if not reason or len(reason.strip()) < 2:
        raise BizError('作废凭证必须填写原因')
    conn.execute('UPDATE vouchers SET status="VOID", used_by=?, updated_at=? WHERE id=?',
                 (user['id'], db.now(), v['id']))
    try:
        from . import voucher_mgmt as _vm
        _vm.off_balance_adjust_legacy(conn, v['type_code'], 1, 'VOUCHER_VOID', '柜面凭证作废减少库存：' + reason)
    except Exception:
        pass
    audit(conn, user, 'VOUCHER_VOID', 'voucher:%s' % voucher_no, reason)
    oplog(conn, user, 'VOUCHER_VOID', 'voucher', v['id'])
    return {'voucher_no': voucher_no, 'status': 'VOID', 'reason': reason}


def return_voucher(conn, user, voucher_no):
    require(conn, user, 'voucher.query')
    v = conn.execute('SELECT * FROM vouchers WHERE voucher_no=?', (voucher_no,)).fetchone()
    if not v:
        raise BizError('凭证不存在：%s' % voucher_no, 'NO_VOUCHER', 404)
    if v['status'] != 'ISSUED':
        raise BizError('只有已领用未使用的凭证可以缴回，当前状态：%s' % v['status'])
    if v['holder_id'] != user['id'] and user['role'] not in ('TEACHER', 'ADMIN'):
        raise BizError('只能缴回本人领用的凭证')
    conn.execute('UPDATE vouchers SET status="STOCK", holder_id=NULL, updated_at=? WHERE id=?',
                 (db.now(), v['id']))
    audit(conn, user, 'VOUCHER_RETURN', 'voucher:%s' % voucher_no, '缴回库存')
    oplog(conn, user, 'VOUCHER_RETURN', 'voucher', v['id'])
    return {'voucher_no': voucher_no, 'status': 'STOCK'}


def voucher_ledger(conn, user, status='', type_code='', page=1, size=30):
    where, args = ['v.holder_id=?'], [user['id']]
    if status:
        where.append('v.status=?')
        args.append(status)
    if type_code:
        where.append('v.type_code=?')
        args.append(type_code)
    w = 'WHERE ' + ' AND '.join(where)
    base = 'FROM vouchers v JOIN voucher_types t ON t.code=v.type_code ' + w
    total = conn.execute('SELECT COUNT(*) ' + base, args).fetchone()[0]
    rows = conn.execute('SELECT v.*, t.name AS type_name ' + base + ' ORDER BY v.id DESC LIMIT ? OFFSET ?',
                        args + [size, (page - 1) * size]).fetchall()
    return {'total': total, 'page': page, 'size': size, 'items': [dict(r) for r in rows]}


# ---------------------------------------------------------------- 客户 KYC 复核
def kyc_review(conn, user, customer_id, data):
    require(conn, user, 'kyc.review')
    c = conn.execute('SELECT * FROM customers WHERE id=?', (customer_id,)).fetchone()
    if not c:
        raise BizError('客户不存在', 'NO_CUSTOMER', 404)
    level = (data.get('risk_level') or '').upper()
    if level not in ('LOW', 'MEDIUM', 'HIGH'):
        raise BizError('风险等级需为 LOW / MEDIUM / HIGH')
    conclusion = (data.get('conclusion') or '').strip()
    if len(conclusion) < 2:
        raise BizError('请填写复核结论')
    nxt = data.get('next_review_date')
    if not nxt:
        months = 6 if level == 'HIGH' else 12
        nxt = (datetime.date.today() + datetime.timedelta(days=30 * months)).isoformat()
    conn.execute('INSERT INTO kyc_reviews(customer_id,old_level,new_level,conclusion,reviewer_id,'
                 'next_review_date,created_at) VALUES(?,?,?,?,?,?,?)',
                 (customer_id, c['risk_level'], level, conclusion, user['id'], nxt, db.now()))
    conn.execute('UPDATE customers SET risk_level=? WHERE id=?', (level, customer_id))
    audit(conn, user, 'KYC_REVIEW', 'customer:%s' % c['code'], '%s → %s' % (c['risk_level'], level))
    oplog(conn, user, 'KYC_REVIEW', 'customer', customer_id)
    return {'customer_id': customer_id, 'risk_level': level, 'next_review_date': nxt,
            'message': '客户风险等级已更新为 %s，下次复核 %s' % (level, nxt)}


def kyc_due_list(conn):
    """到期或高风险客户复核清单。"""
    rows = conn.execute("SELECT c.id, c.code, c.name, c.type, c.risk_level, "
                        "(SELECT MAX(next_review_date) FROM kyc_reviews k WHERE k.customer_id=c.id) AS next_date "
                        "FROM customers c WHERE c.status='NORMAL' ORDER BY c.id").fetchall()
    today_s = today()
    items = []
    for r in rows:
        due = (r['risk_level'] in ('高', 'HIGH')) or (not r['next_date']) or (r['next_date'] <= today_s)
        if due:
            items.append({'id': r['id'], 'code': r['code'], 'name': r['name'], 'type': r['type'],
                          'risk_level': r['risk_level'], 'next_review_date': r['next_date']})
    return {'total': len(items), 'items': items}
