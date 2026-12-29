# -*- coding: utf-8 -*-
"""业务引擎：所有业务都有真实的数据状态变化、事务与会计分录。"""
import json
from . import db
from . import ops as _ops
from .core import (BizError, money, yuan, audit, oplog, require, require_open_day, branch_day,
                   require_cashbox, txn_no, post_entry, cashbox_move, get_account,
                   check_account_tradable, param, today)


def rowdict(row):
    return dict(row) if row else None


# ---------------------------------------------------------------- 营业准备
def day_status(conn, user):
    bd, status = branch_day(conn, user['branch_id'])
    cb = conn.execute('SELECT * FROM cashboxes WHERE teller_id=? AND business_date=?', (user['id'], bd)).fetchone()
    inst = conn.execute('SELECT * FROM institutions WHERE id=?', (user['branch_id'],)).fetchone()
    # v2.1：区分“签到开箱（零余额）”与“领用现金（发生网点调拨入箱流水）”。
    # 领用调拨流水特征：direction=IN 且 txn_id 为空；存款等交易入金会带 txn_id。
    cash_taken = False
    if cb:
        cash_taken = bool(conn.execute(
            "SELECT 1 FROM cashbox_movements WHERE cashbox_id=? AND direction='IN' AND txn_id IS NULL LIMIT 1",
            (cb['id'],)).fetchone())
    return {'business_date': bd, 'day_status': status,
            'institution': rowdict(inst),
            'cashbox': rowdict(cb) and {**rowdict(cb), 'balance': yuan(cb['balance_fen'])},
            'checked_in': bool(cb and cb['status'] == 'OPEN'),
            'cash_taken': cash_taken}


def open_day(conn, user, date=None):
    require(conn, user, 'day.open')
    import datetime as _dt
    cur_bd, cur_status = branch_day(conn, user['branch_id'])
    advanced_from = None
    if date:
        bd = date
    elif cur_status == 'CLOSED_DAYEND':
        # 日终关账后老师未指定日期点击开门：自动推进到下一营业日
        try:
            bd = (_dt.date.fromisoformat(cur_bd) + _dt.timedelta(days=1)).isoformat()
            advanced_from = cur_bd
        except Exception:
            bd = today()
    else:
        bd = cur_bd or today()
    row = conn.execute('SELECT * FROM business_days WHERE branch_id=? AND business_date=?',
                       (user['branch_id'], bd)).fetchone()
    if row and row['status'] == 'OPEN':
        raise BizError('该营业日已开门', 'ALREADY_OPEN')
    conn.execute('INSERT INTO business_days(branch_id,business_date,status,opened_by,opened_at) VALUES(?,?,?,?,?) '
                 'ON CONFLICT(branch_id,business_date) DO UPDATE SET status="OPEN", opened_by=?, opened_at=?',
                 (user['branch_id'], bd, 'OPEN', user['id'], db.now(), user['id'], db.now()))
    audit(conn, user, 'DAY_OPEN', 'branch:%s' % user['branch_id'], '营业日 %s 开门' % bd)
    oplog(conn, user, 'DAY_OPEN', 'branch', user['branch_id'])
    return {'business_date': bd, 'day_status': 'OPEN', 'advanced_from': advanced_from}


def checkin(conn, user):
    require(conn, user, 'teller.cashbox')
    bd, status = branch_day(conn, user['branch_id'])
    if status != 'OPEN':
        raise BizError('网点未开门，不能签到。请先由网点负责人/教师执行“网点开门”', 'DAY_CLOSED')
    cb = conn.execute('SELECT * FROM cashboxes WHERE teller_id=? AND business_date=?', (user['id'], bd)).fetchone()
    if cb:
        conn.execute('UPDATE cashboxes SET status="OPEN" WHERE id=?', (cb['id'],))
    else:
        conn.execute('INSERT INTO cashboxes(teller_id,branch_id,business_date,balance_fen,limit_fen,status,created_at) '
                     'VALUES(?,?,?,?,?,?,?)',
                     (user['id'], user['branch_id'], bd, 0, int(float(param(conn, 'cashbox_limit', '500000')) * 100),
                      'OPEN', db.now()))
    try:
        conn.execute('DELETE FROM teller_day_closes WHERE teller_id=? AND business_date=?', (user['id'], bd))
    except Exception:
        pass
    audit(conn, user, 'TELLER_CHECKIN', 'teller:%s' % user['teller_no'], '柜员签到 %s' % bd)
    oplog(conn, user, 'TELLER_CHECKIN', 'teller', user['id'])
    return day_status(conn, user)


def take_cashbox(conn, user, amount, direction='IN'):
    require(conn, user, 'teller.cashbox')
    bd, status = branch_day(conn, user['branch_id'])
    if status != 'OPEN':
        raise BizError('网点未开门，不能领用现金箱', 'DAY_CLOSED')
    cb = conn.execute('SELECT * FROM cashboxes WHERE teller_id=? AND business_date=?', (user['id'], bd)).fetchone()
    if not cb:
        raise BizError('请先完成柜员签到', 'NOT_CHECKED_IN')
    amt = money(amount, '金额')
    if direction == 'IN':
        cashbox_move(conn, user, cb, None, 'IN', amt, '领用现金（模拟调拨）')
        oplog(conn, user, 'CASHBOX_TAKE', 'cashbox', cb['id'])
        audit(conn, user, 'CASHBOX_TAKE', 'cashbox', '%s 元' % yuan(amt))
    else:
        cashbox_move(conn, user, cb, None, 'OUT', amt, '现金上缴（模拟调拨）')
        oplog(conn, user, 'CASHBOX_UPLOAD', 'cashbox', cb['id'])
    return day_status(conn, user)


def take_vouchers(conn, user, type_code, qty, to='ISSUED'):
    require(conn, user, 'voucher.query')
    bd, status = branch_day(conn, user['branch_id'])
    if status != 'OPEN':
        raise BizError('网点未开门，不能领用凭证', 'DAY_CLOSED')
    try:
        q = int(qty)
    except (TypeError, ValueError):
        raise BizError('数量必须是整数')
    if q <= 0 or q > 100:
        raise BizError('单次领用数量需在 1~100 之间')
    stock = conn.execute('SELECT * FROM vouchers WHERE type_code=? AND status="STOCK" AND branch_id=? '
                         'ORDER BY id LIMIT ?', (type_code, user['branch_id'], q)).fetchall()
    if len(stock) < q:
        raise BizError('凭证库存不足，当前可领用 %d 张' % len(stock), 'NO_STOCK')
    for v in stock:
        conn.execute('UPDATE vouchers SET status="ISSUED", holder_id=?, updated_at=? WHERE id=?',
                     (user['id'], db.now(), v['id']))
    audit(conn, user, 'VOUCHER_TAKE', type_code, '领用 %d 张' % q)
    oplog(conn, user, 'VOUCHER_TAKE', 'voucher_type', type_code, 'OK', str(q))
    return {'taken': q, 'type': type_code}


def vouchers_of(conn, user):
    rows = conn.execute('SELECT v.*, t.name AS type_name FROM vouchers v JOIN voucher_types t ON t.code=v.type_code '
                        'WHERE v.holder_id=? AND v.status="ISSUED" ORDER BY v.type_code, v.voucher_no',
                        (user['id'],)).fetchall()
    return [dict(r) for r in rows]


def voucher_stock(conn, branch_id=None):
    # v2.1：可按网点过滤；营业准备页传当前柜员网点，避免“全局有货、本网点可领 0”的口径错位。
    sql = ('SELECT t.code, t.name, t.prefix, '
           'SUM(CASE WHEN v.status="STOCK" THEN 1 ELSE 0 END) AS stock_cnt, '
           'SUM(CASE WHEN v.status="ISSUED" THEN 1 ELSE 0 END) AS issued_cnt, '
           'SUM(CASE WHEN v.status="USED" THEN 1 ELSE 0 END) AS used_cnt '
           'FROM voucher_types t LEFT JOIN vouchers v ON v.type_code=t.code ')
    args = ()
    if branch_id is not None:
        sql += 'AND v.branch_id=? '
        args = (branch_id,)
    sql += 'GROUP BY t.code'
    rows = conn.execute(sql, args).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- 客户
def list_customers(conn, q='', ctype='', page=1, size=20):
    where, args = [], []
    if q:
        where.append('(name LIKE ? OR code LIKE ? OR cert_no LIKE ? OR phone LIKE ?)')
        args += ['%%%s%%' % q] * 4
    if ctype:
        where.append('type=?')
        args.append(ctype)
    w = ('WHERE ' + ' AND '.join(where)) if where else ''
    total = conn.execute('SELECT COUNT(*) FROM customers %s' % w, args).fetchone()[0]
    rows = conn.execute('SELECT * FROM customers %s ORDER BY id LIMIT ? OFFSET ?' % w,
                        args + [size, (page - 1) * size]).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d['acc_count'] = conn.execute('SELECT COUNT(*) FROM accounts WHERE customer_id=?', (r['id'],)).fetchone()[0]
        out.append(d)
    return {'total': total, 'page': page, 'size': size, 'items': out}


def create_customer(conn, user, data):
    require(conn, user, 'customer.create')
    ctype = data.get('type') or 'PERSONAL'
    name = (data.get('name') or '').strip()
    if not name:
        raise BizError('客户名称必填')
    # v1.2 KYC 要素校验：证件号、联系方式必填，企业还需法人、行业、注册资本
    if not (data.get('cert_no') or '').strip():
        raise BizError('KYC 要素不全：证件号码必填', 'KYC_INCOMPLETE')
    if not (data.get('phone') or data.get('contact') or '').strip():
        raise BizError('KYC 要素不全：联系电话必填', 'KYC_INCOMPLETE')
    if ctype == 'ENTERPRISE':
        if not (data.get('legal_person') or '').strip() or not (data.get('industry') or '').strip():
            raise BizError('KYC 要素不全：企业客户须填写法人代表与所属行业', 'KYC_INCOMPLETE')
    code = db.connect().execute('SELECT COUNT(*) FROM customers').fetchone()[0] + 1
    prefix = 'C' if ctype == 'PERSONAL' else 'E'
    cid = None
    n = code
    while True:
        c = '%s%06d' % (prefix, n)
        if not conn.execute('SELECT 1 FROM customers WHERE code=?', (c,)).fetchone():
            break
        n += 1
    cur = conn.execute(
        'INSERT INTO customers(code,type,name,cert_type,cert_no,birth_date,phone,address,occupation,level,risk_level,'
        'status,legal_person,reg_capital_fen,industry,reg_address,contact,created_by,created_at) '
        'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (c, ctype, name, data.get('cert_type') or '模拟居民身份证', data.get('cert_no') or '',
         data.get('birth_date'), data.get('phone'), data.get('address'), data.get('occupation'),
         data.get('level') or '普通', data.get('risk_level') or '低', 'NORMAL',
         data.get('legal_person'), int(float(data.get('reg_capital') or 0) * 10000 * 100)
         if data.get('reg_capital') else None,
         data.get('industry'), data.get('reg_address'), data.get('contact'), user['id'], db.now()))
    cid = cur.lastrowid
    audit(conn, user, 'CUSTOMER_CREATE', 'customer:%s' % c, name)
    oplog(conn, user, 'CUSTOMER_CREATE', 'customer', cid)
    return get_customer(conn, cid)


def get_customer(conn, cid, user=None):
    c = conn.execute('SELECT * FROM customers WHERE id=?', (cid,)).fetchone()
    if not c:
        raise BizError('客户不存在', 'NO_CUSTOMER', 404)
    d = dict(c)
    if user:
        oplog(conn, user, 'CUSTOMER_QUERY', 'customer', cid)
    d['accounts'] = [dict(r) for r in conn.execute(
        'SELECT a.*, i.name AS branch_name FROM accounts a LEFT JOIN institutions i ON i.id=a.branch_id '
        'WHERE customer_id=? ORDER BY a.id', (cid,)).fetchall()]
    d['cards'] = [dict(r) for r in conn.execute(
        'SELECT c.*, a.account_no FROM bank_cards c JOIN accounts a ON a.id=c.account_id '
        'JOIN accounts a2 ON a2.id=c.account_id WHERE a2.customer_id=?', (cid,)).fetchall()]
    d['logs'] = [dict(r) for r in conn.execute(
        'SELECT * FROM customer_status_log WHERE customer_id=? ORDER BY id DESC LIMIT 20', (cid,)).fetchall()]
    return d


def set_customer_status(conn, user, cid, status, reason):
    require(conn, user, 'customer.edit')
    if not reason or len(reason.strip()) < 2:
        raise BizError('必须填写变更原因')
    old = conn.execute('SELECT status FROM customers WHERE id=?', (cid,)).fetchone()
    if not old:
        raise BizError('客户不存在', 'NO_CUSTOMER', 404)
    conn.execute('UPDATE customers SET status=? WHERE id=?', (status, cid))
    conn.execute('INSERT INTO customer_status_log(customer_id,old_status,new_status,reason,operator_id,created_at) '
                 'VALUES(?,?,?,?,?,?)', (cid, old['status'], status, reason, user['id'], db.now()))
    audit(conn, user, 'CUSTOMER_STATUS', 'customer:%s' % cid, '%s→%s %s' % (old['status'], status, reason))
    return get_customer(conn, cid)


# ---------------------------------------------------------------- 账户
def list_accounts(conn, q='', customer_id=None, page=1, size=20):
    where, args = [], []
    if q:
        where.append('(a.account_no LIKE ? OR c.name LIKE ? OR c.code LIKE ?)')
        args += ['%%%s%%' % q] * 3
    if customer_id:
        where.append('a.customer_id=?')
        args.append(customer_id)
    w = ('WHERE ' + ' AND '.join(where)) if where else ''
    total = conn.execute('SELECT COUNT(*) FROM accounts a LEFT JOIN customers c ON c.id=a.customer_id %s'
                         % w, args).fetchone()[0]
    rows = conn.execute('SELECT a.*, c.name AS customer_name, c.code AS customer_code, c.type AS customer_type, '
                        'i.name AS branch_name FROM accounts a LEFT JOIN customers c ON c.id=a.customer_id '
                        'LEFT JOIN institutions i ON i.id=a.branch_id %s ORDER BY a.id LIMIT ? OFFSET ?' % w,
                        args + [size, (page - 1) * size]).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['balance'] = yuan(r['balance_fen'])
        d['frozen'] = yuan(r['frozen_fen'])
        d['available'] = yuan(r['balance_fen'] - r['frozen_fen'])
        items.append(d)
    return {'total': total, 'page': page, 'size': size, 'items': items}


def open_account(conn, user, data):
    require(conn, user, 'account.open')
    bd, status = branch_day(conn, user['branch_id'])
    if status != 'OPEN':
        raise BizError('网点未开门，不能开户', 'DAY_CLOSED')
    cid = data.get('customer_id')
    c = conn.execute('SELECT * FROM customers WHERE id=?', (cid,)).fetchone()
    if not c:
        raise BizError('客户不存在')
    if c['status'] != 'NORMAL':
        raise BizError('客户状态异常（%s），不能开户' % c['status'], 'CUSTOMER_STATUS')
    atype = data.get('type') or ('CORP_DEMAND' if c['type'] == 'ENTERPRISE' else 'DEMAND_TIME')
    category = 'CORPORATE' if atype.startswith('CORP') else 'PERSONAL'
    if c['type'] == 'ENTERPRISE' and category != 'CORPORATE':
        raise BizError('企业客户只能开立对公账户')
    if c['type'] == 'PERSONAL' and category != 'PERSONAL':
        raise BizError('个人客户只能开立个人账户')
    term = None
    rate_key = 'demand_rate'
    if atype in ('FIXED_TIME', 'CORP_FIXED'):
        term = int(data.get('term_months') or 12)
        if term not in (3, 6, 12, 24, 36):
            raise BizError('定期期限只支持 3/6/12/24/36 个月')
        rate_key = 'fixed_1y_rate' if term <= 12 else 'fixed_3y_rate'
    elif atype in ('CORP_DEMAND',):
        rate_key = 'corp_demand_rate'
    # v1.3 对公账户属性：基本户 / 一般户 / 专用户 / 临时户 + 印鉴号
    account_class = (data.get('account_class') or '').upper()
    seal_no = (data.get('seal_no') or '').strip()
    if category == 'CORPORATE':
        if account_class not in ('BASIC', 'GENERAL', 'SPECIAL', 'TEMPORARY'):
            account_class = 'GENERAL'
        if account_class == 'BASIC':
            dup = conn.execute('SELECT account_no FROM accounts WHERE customer_id=? AND category="CORPORATE" '
                               'AND account_class="BASIC" AND status<>"CLOSED"', (cid,)).fetchone()
            if dup:
                raise BizError('该客户已有基本存款账户 %s，基本户只能开立一个' % dup['account_no'], 'BASIC_EXISTS')
            if not seal_no:
                raise BizError('开立基本存款账户须登记印鉴号（预留印鉴）', 'NO_SEAL')
    else:
        account_class = 'PERSONAL'
    amount_fen = money(data.get('amount'), '开户存入金额') if data.get('amount') else 0
    rate = float(param(conn, rate_key, '0.0035'))
    n = conn.execute('SELECT COUNT(*) FROM accounts').fetchone()[0] + 1
    while True:
        no = '62%016d' % (1000000000 + n)
        if not conn.execute('SELECT 1 FROM accounts WHERE account_no=?', (no,)).fetchone():
            break
        n += 1
    import datetime as _dt
    open_date = bd
    due = (_dt.date.fromisoformat(bd) + _dt.timedelta(days=30 * term)).isoformat() if term else None
    cur = conn.execute('INSERT INTO accounts(account_no,customer_id,branch_id,type,category,balance_fen,status,'
                       'interest_rate,term_months,open_date,due_date,opened_by,created_at,account_class,seal_no) '
                       'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (no, cid, user['branch_id'], atype, category, amount_fen, 'NORMAL', rate, term,
                        open_date, due, user['id'], db.now(), account_class, seal_no or None))
    aid = cur.lastrowid
    try:
        from . import voucher_mgmt as _vm
        _vm.ensure_account_media(conn, aid)
    except Exception:
        pass
    if amount_fen > 0:
        cb = require_cashbox(conn, user, bd)
        ensure_txn_permission(conn, user, 'teller.deposit')
        tn = txn_no(conn)
        c2 = conn.execute('INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,customer_id,account_id,'
                          'amount_fen,business_date,created_at,posted_at,memo) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                          (tn, 'DEPOSIT', 'POSTED', user['branch_id'], user['id'], cid, aid, amount_fen, bd,
                           db.now(), db.now(), '开户存入'))
        tid = c2.lastrowid
        subject = '201102' if term else ('201103' if category == 'CORPORATE' else '201101')
        post_entry(conn, user, tid, bd, '开户存入现金', [('1001', 'DEBIT', amount_fen), (subject, 'CREDIT', amount_fen)])
        cashbox_move(conn, user, cb, tid, 'IN', amount_fen, '开户存入')
        use_voucher_safe(conn, user, 'OPEN_APP', tid, bd)
        oplog(conn, user, 'DEPOSIT', 'txn', tid)
    audit(conn, user, 'ACCOUNT_OPEN', 'account:%s' % no,
          '客户 %s 开户 %s（%s）' % (c['name'], atype, account_class))
    oplog(conn, user, 'ACCOUNT_OPEN', 'account', aid)
    a = get_account_detail(conn, aid)
    a['opened_notice'] = '开户成功，账号 %s' % no
    return a


def ensure_txn_permission(conn, user, perm):
    require(conn, user, perm)


def use_voucher_safe(conn, user, type_code, txn_id, bd):
    from .core import use_voucher
    try:
        return use_voucher(conn, user, type_code, txn_id, bd)
    except BizError:
        return None


def get_account_detail(conn, aid):
    a = conn.execute('SELECT a.*, c.name AS customer_name, c.code AS customer_code, c.type AS customer_type, '
                     'c.risk_level, i.name AS branch_name FROM accounts a LEFT JOIN customers c ON c.id=a.customer_id '
                     'LEFT JOIN institutions i ON i.id=a.branch_id WHERE a.id=?', (aid,)).fetchone()
    if not a:
        raise BizError('账户不存在', 'NO_ACCOUNT', 404)
    d = dict(a)
    d['balance'] = yuan(a['balance_fen'])
    d['frozen'] = yuan(a['frozen_fen'])
    d['available'] = yuan(a['balance_fen'] - a['frozen_fen'])
    d['cards'] = [dict(r) for r in conn.execute('SELECT * FROM bank_cards WHERE account_id=?', (aid,)).fetchall()]
    d['txns'] = [txn_brief(r) for r in conn.execute(
        'SELECT * FROM transactions WHERE account_id=? OR counter_account_id=? ORDER BY id DESC LIMIT 30',
        (aid, aid)).fetchall()]
    d['status_logs'] = [dict(r) for r in conn.execute(
        'SELECT * FROM account_status_log WHERE account_id=? ORDER BY id DESC LIMIT 20', (aid,)).fetchall()]
    return d


def set_account_status(conn, user, aid, status, reason):
    require(conn, user, 'account.edit')
    if not reason or len(reason.strip()) < 2:
        raise BizError('账户状态变更必须填写原因')
    a = get_account(conn, aid)
    if a['status'] == 'CLOSED':
        raise BizError('已销户账户不能再变更状态')
    conn.execute('UPDATE accounts SET status=? WHERE id=?', (status, aid))
    conn.execute('INSERT INTO account_status_log(account_id,old_status,new_status,reason,operator_id,created_at) '
                 'VALUES(?,?,?,?,?,?)', (aid, a['status'], status, reason, user['id'], db.now()))
    audit(conn, user, 'ACCOUNT_STATUS', 'account:%s' % a['account_no'], '%s→%s %s' % (a['status'], status, reason))
    return get_account_detail(conn, aid)


def interest_preview(conn, aid, amount=None, days=365):
    a = get_account(conn, aid)
    rate = a['interest_rate'] or float(param(conn, 'demand_rate', '0.0035'))
    base = a['balance_fen'] if amount in (None, '') else money(amount)
    interest = int(round(base * rate * days / 365.0))
    return {'rate': rate, 'base': yuan(base), 'days': days, 'interest': yuan(interest)}


# ---------------------------------------------------------------- 银行卡
def apply_card(conn, user, account_id):
    require(conn, user, 'card.manage')
    a = get_account(conn, account_id)
    if a['category'] != 'PERSONAL':
        raise BizError('对公账户不办理个人借记卡')
    n = conn.execute('SELECT COUNT(*) FROM bank_cards').fetchone()[0] + 1
    while True:
        no = '6217%012d' % (900000000 + n)
        if not conn.execute('SELECT 1 FROM bank_cards WHERE card_no=?', (no,)).fetchone():
            break
        n += 1
    h, salt = db.hash_password('111111')
    cur = conn.execute('INSERT INTO bank_cards(card_no,account_id,status,pwd_hash,fail_count,daily_limit_fen,created_at) '
                       'VALUES(?,?,?,?,?,?,?)', (no, account_id, 'NORMAL', '%s$%s' % (h, salt), 0, 2000000, db.now()))
    cid = cur.lastrowid
    audit(conn, user, 'CARD_APPLY', 'card:%s' % no, '教学模拟卡号')
    oplog(conn, user, 'CARD_APPLY', 'card', cid)
    return {'id': cid, 'card_no': no, 'tip': '教学模拟卡号，不具备真实支付功能，初始密码 111111'}


def card_action(conn, user, card_id, action, data=None):
    require(conn, user, 'card.manage')
    data = data or {}
    c = conn.execute('SELECT * FROM bank_cards WHERE id=?', (card_id,)).fetchone()
    if not c:
        raise BizError('卡片不存在', 'NO_CARD', 404)
    if action == 'loss':
        if c['status'] != 'NORMAL':
            raise BizError('当前卡片状态为 %s，不能挂失' % c['status'])
        conn.execute('UPDATE bank_cards SET status="LOST" WHERE id=?', (card_id,))
        audit(conn, user, 'CARD_LOSS', 'card:%s' % c['card_no'], data.get('reason', '卡片挂失'))
        oplog(conn, user, 'CARD_LOSS', 'card', card_id)
    elif action == 'unloss':
        if c['status'] != 'LOST':
            raise BizError('只有挂失状态的卡片可以解挂')
        conn.execute('UPDATE bank_cards SET status="NORMAL" WHERE id=?', (card_id,))
        audit(conn, user, 'CARD_UNLOSS', 'card:%s' % c['card_no'], '解挂')
        oplog(conn, user, 'CARD_REPLACE', 'card', card_id)
    elif action == 'replace':
        if c['status'] != 'LOST':
            raise BizError('换卡需先办理挂失')
        res = apply_card(conn, user, c['account_id'])
        conn.execute('UPDATE bank_cards SET status="CANCELLED" WHERE id=?', (card_id,))
        oplog(conn, user, 'CARD_REPLACE', 'card', card_id)
        return res
    elif action == 'cancel':
        if c['status'] == 'CANCELLED':
            raise BizError('卡片已销卡')
        conn.execute('UPDATE bank_cards SET status="CANCELLED" WHERE id=?', (card_id,))
        audit(conn, user, 'CARD_CANCEL', 'card:%s' % c['card_no'], '销卡')
        oplog(conn, user, 'CARD_CANCEL', 'card', card_id)
    elif action == 'pwd':
        from . import voucher_mgmt as _vm
        return _vm.pwd_change_legacy(conn, user, card_id, data)
    else:
        raise BizError('不支持的卡片操作')
    out = dict(conn.execute('SELECT * FROM bank_cards WHERE id=?', (card_id,)).fetchone())
    out.pop('pwd_hash', None)
    return out


# ---------------------------------------------------------------- 交易
def aml_hook(conn, user, tid):
    """交易成功后自动做反洗钱大额/可疑登记（失败不影响主交易）。"""
    try:
        from . import compliance
        t = conn.execute('SELECT * FROM transactions WHERE id=?', (tid,)).fetchone()
        if t:
            compliance.record_txn(conn, user, dict(t))
    except Exception:
        pass


def txn_brief(r):
    d = dict(r)
    d['amount'] = yuan(r['amount_fen'])
    d['fee'] = yuan(r['fee_fen'])
    return d


def deposit(conn, user, data):
    require(conn, user, 'teller.deposit')
    bd = require_open_day(conn, user)
    cb = require_cashbox(conn, user, bd)
    aid = data.get('account_id')
    amt = money(data.get('amount'), '存款金额')
    if amt > 500000000:
        raise BizError('单笔存款金额超过 500 万元教学限额')
    a = get_account(conn, aid)
    check_account_tradable(a)
    if a['category'] == 'CORPORATE' and (a['account_class'] or 'GENERAL') != 'BASIC':
        raise BizError('对公%s不得办理现金存取，现金收付仅限基本存款账户' %
                       {'GENERAL': '一般户', 'SPECIAL': '专用户', 'TEMPORARY': '临时户'}.get(
                           a['account_class'] or 'GENERAL', '账户'), 'NOT_BASIC')
    if a['type'] not in ('DEMAND_TIME', 'CORP_DEMAND'):
        raise BizError('该账户类型不办理活期存款，请使用定期业务')
    ch = _ops.check_channel(conn, user, data.get('channel') or 'COUNTER', amt)
    auth = _ops.require_supervisor(conn, user, data, 'DEPOSIT', amt)
    idem = data.get('idem_key')
    if idem:
        old = conn.execute('SELECT * FROM transactions WHERE idem_key=?', (idem,)).fetchone()
        if old:
            return txn_detail(conn, old['id'], user)
    no = txn_no(conn)
    cur = conn.execute('INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,customer_id,account_id,'
                       'amount_fen,fee_fen,business_date,idem_key,created_at,posted_at,memo) '
                       'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (no, 'DEPOSIT', 'POSTED', user['branch_id'], user['id'], a['customer_id'], aid, amt, 0,
                        bd, idem, db.now(), db.now(), data.get('memo')))
    tid = cur.lastrowid
    conn.execute('UPDATE transactions SET channel=?, supervisor_id=? WHERE id=?',
                 (ch['channel'], auth['id'] if auth else None, tid))
    conn.execute('UPDATE accounts SET balance_fen=balance_fen+? WHERE id=?', (amt, aid))
    subject = '201103' if a['category'] == 'CORPORATE' else '201101'
    post_entry(conn, user, tid, bd, '个人客户现金存款' if a['category'] == 'PERSONAL' else '单位现金存款',
               [('1001', 'DEBIT', amt), (subject, 'CREDIT', amt)])
    cashbox_move(conn, user, cb, tid, 'IN', amt, '现金存款')
    use_voucher_safe(conn, user, 'DEP_SLIP' if a['category'] == 'PERSONAL' else 'CASH_PAY_IN', tid, bd)
    audit(conn, user, 'TXN_DEPOSIT', 'txn:%s' % no, '账户 %s 存入 %s 元' % (a['account_no'], yuan(amt)))
    oplog(conn, user, 'TXN_DEPOSIT', 'txn', tid)
    aml_hook(conn, user, tid)
    return txn_detail(conn, tid, user)


def withdraw(conn, user, data):
    require(conn, user, 'teller.withdraw')
    bd = require_open_day(conn, user)
    cb = require_cashbox(conn, user, bd)
    aid = data.get('account_id')
    amt = money(data.get('amount'), '取款金额')
    a = get_account(conn, aid)
    check_account_tradable(a)
    if data.get('media_no'):
        m = conn.execute('SELECT status FROM account_media WHERE media_no=?', (data.get('media_no'),)).fetchone()
        if m and m['status'] != 'NORMAL':
            raise BizError('该存折/存单介质当前不可支取（状态 %s）：已挂失介质须先解挂或换发' % m['status'], 'MEDIA_LOST')
    if data.get('card_no'):
        c = conn.execute('SELECT status,pwd_locked FROM bank_cards WHERE card_no=?', (data.get('card_no'),)).fetchone()
        if c and (c['status'] != 'NORMAL' or c['pwd_locked']):
            raise BizError('该银行卡已挂失/作废或密码已锁定，不能刷卡支取', 'CARD_NOT_USABLE')
    if a['category'] == 'CORPORATE' and (a['account_class'] or 'GENERAL') != 'BASIC':
        raise BizError('对公%s不得办理现金存取，现金收付仅限基本存款账户' %
                       {'GENERAL': '一般户', 'SPECIAL': '专用户', 'TEMPORARY': '临时户'}.get(
                           a['account_class'] or 'GENERAL', '账户'), 'NOT_BASIC')
    if a['type'] not in ('DEMAND_TIME', 'CORP_DEMAND'):
        raise BizError('定期账户请使用“定期支取”业务')
    if a['balance_fen'] - a['frozen_fen'] < amt:
        raise BizError('账户余额不足，可用余额 %s 元' % yuan(a['balance_fen'] - a['frozen_fen']), 'INSUFFICIENT')
    ch = _ops.check_channel(conn, user, data.get('channel') or 'COUNTER', amt)
    auth = _ops.require_supervisor(conn, user, data, 'WITHDRAW', amt)
    idem = data.get('idem_key')
    if idem:
        old = conn.execute('SELECT * FROM transactions WHERE idem_key=?', (idem,)).fetchone()
        if old:
            return txn_detail(conn, old['id'], user)
    no = txn_no(conn)
    cur = conn.execute('INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,customer_id,account_id,'
                       'amount_fen,fee_fen,business_date,idem_key,created_at,posted_at,memo) '
                       'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (no, 'WITHDRAW', 'POSTED', user['branch_id'], user['id'], a['customer_id'], aid, amt, 0,
                        bd, idem, db.now(), db.now(), data.get('memo')))
    tid = cur.lastrowid
    conn.execute('UPDATE transactions SET channel=?, supervisor_id=? WHERE id=?',
                 (ch['channel'], auth['id'] if auth else None, tid))
    conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (amt, aid))
    subject = '201103' if a['category'] == 'CORPORATE' else '201101'
    post_entry(conn, user, tid, bd, '现金取款', [ (subject, 'DEBIT', amt), ('1001', 'CREDIT', amt)])
    cashbox_move(conn, user, cb, tid, 'OUT', amt, '现金取款')
    use_voucher_safe(conn, user, 'WD_SLIP' if a['category'] == 'PERSONAL' else 'CASH_PAY_IN', tid, bd)
    audit(conn, user, 'TXN_WITHDRAW', 'txn:%s' % no, '账户 %s 支取 %s 元' % (a['account_no'], yuan(amt)))
    oplog(conn, user, 'TXN_WITHDRAW', 'txn', tid)
    aml_hook(conn, user, tid)
    return txn_detail(conn, tid, user)


def transfer(conn, user, data):
    require(conn, user, 'teller.transfer')
    bd = require_open_day(conn, user)
    frm = get_account(conn, data.get('from_account_id'))
    to_no = (data.get('to_account_no') or '').strip()
    if not to_no:
        raise BizError('请输入转入账号')
    to = conn.execute('SELECT * FROM accounts WHERE account_no=?', (to_no,)).fetchone()
    if not to:
        raise BizError('转入账号不存在（本系统仅支持模拟银行内部账户）', 'NO_ACCOUNT', 404)
    if to['id'] == frm['id']:
        raise BizError('转出与转入账户相同，无需转账')
    check_account_tradable(frm)
    check_account_tradable(to)
    if frm['type'] not in ('DEMAND_TIME', 'CORP_DEMAND'):
        raise BizError('定期账户不办理转账，请先支取')
    amt = money(data.get('amount'), '转账金额')
    cross = frm['branch_id'] != to['branch_id']
    fee = int(float(param(conn, 'fee_transfer_cross', '2')) * 100) if cross else int(float(param(conn, 'fee_transfer_same', '0')) * 100)
    if frm['balance_fen'] - frm['frozen_fen'] < amt + fee:
        raise BizError('转出账户可用余额不足（需 %s 元，含手续费 %s 元）'
                       % (yuan(amt + fee), yuan(fee)), 'INSUFFICIENT')
    ch = _ops.check_channel(conn, user, data.get('channel') or 'COUNTER', amt)
    auth = _ops.require_supervisor(conn, user, data, 'TRANSFER', amt)
    idem = data.get('idem_key')
    if idem:
        old = conn.execute('SELECT * FROM transactions WHERE idem_key=?', (idem,)).fetchone()
        if old:
            return txn_detail(conn, old['id'], user)
    no = txn_no(conn)
    cur = conn.execute('INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,customer_id,counter_account_id,'
                       'account_id,amount_fen,fee_fen,business_date,idem_key,created_at,posted_at,memo) '
                       'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (no, 'TRANSFER', 'POSTED', user['branch_id'], user['id'], frm['customer_id'], to['id'],
                        frm['id'], amt, fee, bd, idem, db.now(), db.now(), data.get('memo')))
    tid = cur.lastrowid
    conn.execute('UPDATE transactions SET channel=?, supervisor_id=? WHERE id=?',
                 (ch['channel'], auth['id'] if auth else None, tid))
    conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (amt + fee, frm['id']))
    conn.execute('UPDATE accounts SET balance_fen=balance_fen+? WHERE id=?', (amt, to['id']))
    fsub = '201103' if frm['category'] == 'CORPORATE' else '201101'
    tsub = '201103' if to['category'] == 'CORPORATE' else '201101'
    lines = [(fsub, 'DEBIT', amt), (tsub, 'CREDIT', amt)]
    if fee:
        lines = [(fsub, 'DEBIT', amt + fee), (tsub, 'CREDIT', amt), ('6021', 'CREDIT', fee)]
    post_entry(conn, user, tid, bd, '账户转账（%s）' % ('跨网点' if cross else '同行'), lines)
    use_voucher_safe(conn, user, 'TRF_VOUCHER', tid, bd)
    audit(conn, user, 'TXN_TRANSFER', 'txn:%s' % no,
          '%s → %s，金额 %s 元，手续费 %s 元' % (frm['account_no'], to['account_no'], yuan(amt), yuan(fee)))
    oplog(conn, user, 'TXN_TRANSFER', 'txn', tid)
    aml_hook(conn, user, tid)
    return txn_detail(conn, tid, user)


def txn_detail(conn, tid, user=None):
    t = conn.execute('SELECT t.*, c.name AS customer_name, a.account_no, a2.account_no AS counter_account_no, '
                     'u.real_name AS teller_name, b.name AS branch_name FROM transactions t '
                     'LEFT JOIN customers c ON c.id=t.customer_id LEFT JOIN accounts a ON a.id=t.account_id '
                     'LEFT JOIN accounts a2 ON a2.id=t.counter_account_id LEFT JOIN users u ON u.id=t.teller_id '
                     'LEFT JOIN institutions b ON b.id=t.branch_id WHERE t.id=?', (tid,)).fetchone()
    if not t:
        raise BizError('交易不存在', 'NO_TXN', 404)
    d = txn_brief(t)
    e = conn.execute('SELECT * FROM journal_entries WHERE txn_id=?', (tid,)).fetchone()
    if e:
        d['entry'] = dict(e)
        d['entry']['lines'] = []
        for l in conn.execute('SELECT l.*, s.name AS subject_name FROM journal_lines l '
                              'LEFT JOIN accounting_subjects s ON s.code=l.subject_code WHERE entry_id=?', (e['id'],)):
            line = dict(l)
            line['amount'] = yuan(l['amount_fen'])
            d['entry']['lines'].append(line)
    v = conn.execute('SELECT * FROM vouchers WHERE txn_id=?', (tid,)).fetchall()
    d['vouchers'] = [dict(x) for x in v]
    if user:
        oplog(conn, user, 'TXN_QUERY', 'txn', tid)
    return d


def list_txns(conn, q='', ttype='', date_from='', date_to='', account_id=None, page=1, size=20, user=None):
    where, args = [], []
    if q:
        where.append('(t.txn_no LIKE ? OR a.account_no LIKE ? OR c.name LIKE ?)')
        args += ['%%%s%%' % q] * 3
    if ttype:
        where.append('t.type=?')
        args.append(ttype)
    if date_from:
        where.append('t.business_date>=?')
        args.append(date_from)
    if date_to:
        where.append('t.business_date<=?')
        args.append(date_to)
    if account_id:
        where.append('t.account_id=?')
        args.append(account_id)
    w = ('WHERE ' + ' AND '.join(where)) if where else ''
    base = ('FROM transactions t LEFT JOIN accounts a ON a.id=t.account_id '
            'LEFT JOIN accounts a2 ON a2.id=t.counter_account_id '
            'LEFT JOIN customers c ON c.id=t.customer_id '
            'LEFT JOIN users u ON u.id=t.teller_id ' + w)
    total = conn.execute('SELECT COUNT(*) ' + base, args).fetchone()[0]
    rows = conn.execute('SELECT t.*, a.account_no, a2.account_no AS counter_account_no, c.name AS customer_name, '
                        'u.real_name AS teller_name ' + base + ' ORDER BY t.id DESC LIMIT ? OFFSET ?',
                        args + [size, (page - 1) * size]).fetchall()
    return {'total': total, 'page': page, 'size': size, 'items': [txn_brief(r) for r in rows]}


def reverse(conn, user, tid, reason):
    require(conn, user, 'journal.reverse')
    if not reason or len(reason.strip()) < 3:
        raise BizError('冲正必须填写原因（不少于 3 个字）')
    t = conn.execute('SELECT * FROM transactions WHERE id=?', (tid,)).fetchone()
    if not t:
        raise BizError('交易不存在', 'NO_TXN', 404)
    if str(t['type']).startswith('VCH_') or t['type'] == 'ACCOUNT_ACTIVATE':
        raise BizError('凭证管理类业务请使用“凭证管理”内对应的取消出售/取消核销/解挂功能处理，'
                       '不能仅冲正费用分录而不恢复凭证台账', 'VCH_USE_DOMAIN_CANCEL')
    if t['status'] != 'POSTED':
        raise BizError('只有已入账交易可以冲正，当前状态 %s' % t['status'])
    e = conn.execute('SELECT * FROM journal_entries WHERE txn_id=? AND status="POSTED"', (tid,)).fetchone()
    if not e:
        raise BizError('未找到该交易的有效会计分录，不能冲正')
    if t['type'] == 'DEPOSIT':
        acc = conn.execute('SELECT balance_fen FROM accounts WHERE id=?', (t['account_id'],)).fetchone()
        if not acc or acc['balance_fen'] < t['amount_fen']:
            raise BizError('账户当前余额不足以冲正该笔存款（冲正后将出现负余额），请先补足资金或按错账调整流程处理',
                           'REVERSE_INSUFFICIENT')
    # 冲正分录：借贷方向互换
    lines = []
    for l in conn.execute('SELECT * FROM journal_lines WHERE entry_id=?', (e['id'],)):
        lines.append((l['subject_code'], 'CREDIT' if l['direction'] == 'DEBIT' else 'DEBIT', l['amount_fen']))
    bd = t['business_date']
    no, eid = post_entry(conn, user, None, bd, '冲正：%s（%s）' % (e['summary'], reason), lines)
    # 恢复账户余额；现金调整落到“原交易柜员”的现金箱，会计主管无需自己领用现金箱
    cb = conn.execute('SELECT * FROM cashboxes WHERE teller_id=? AND business_date=?',
                      (t['teller_id'], bd)).fetchone()
    if t['type'] == 'DEPOSIT':
        conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (t['amount_fen'], t['account_id']))
        if cb and cb['balance_fen'] >= t['amount_fen']:
            cashbox_move(conn, user, cb, tid, 'OUT', t['amount_fen'], '存款冲正')
    elif t['type'] == 'WITHDRAW':
        conn.execute('UPDATE accounts SET balance_fen=balance_fen+? WHERE id=?', (t['amount_fen'], t['account_id']))
        if cb:
            cashbox_move(conn, user, cb, tid, 'IN', t['amount_fen'], '取款冲正')
    elif t['type'] == 'TRANSFER':
        conn.execute('UPDATE accounts SET balance_fen=balance_fen+? WHERE id=?',
                     (t['amount_fen'] + t['fee_fen'], t['account_id']))
        conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (t['amount_fen'], t['counter_account_id']))
    conn.execute('UPDATE transactions SET status="REVERSED" WHERE id=?', (tid,))
    conn.execute('INSERT INTO audit_logs(user_id,username,role,branch_id,action,target,detail,created_at) '
                 'VALUES(?,?,?,?,?,?,?,?)',
                 (user['id'], user['username'], user['role'], user['branch_id'], 'TXN_REVERSE',
                  'txn:%s' % t['txn_no'], reason, db.now()))
    oplog(conn, user, 'TXN_REVERSE', 'txn', tid)
    return {'reversed': t['txn_no'], 'reverse_entry': no, 'reason': reason}


# ---------------------------------------------------------------- 会计
def journal_list(conn, date_from='', date_to='', q='', page=1, size=20):
    where, args = ["e.status!='DRAFT'"], []
    if date_from:
        where.append('e.business_date>=?')
        args.append(date_from)
    if date_to:
        where.append('e.business_date<=?')
        args.append(date_to)
    if q:
        where.append('(e.voucher_no LIKE ? OR e.summary LIKE ?)')
        args += ['%%%s%%' % q] * 2
    w = 'WHERE ' + ' AND '.join(where)
    total = conn.execute('SELECT COUNT(*) FROM journal_entries e %s' % w, args).fetchone()[0]
    rows = conn.execute('SELECT e.* FROM journal_entries e %s ORDER BY e.id DESC LIMIT ? OFFSET ?' % w,
                        args + [size, (page - 1) * size]).fetchall()
    items = []
    for r in rows:
        d = rowdict(r)
        d['amount'] = yuan(r['amount_fen'])
        d['lines'] = [dict(l) | {'amount': yuan(l['amount_fen'])} for l in conn.execute(
            'SELECT l.*, s.name AS subject_name FROM journal_lines l LEFT JOIN accounting_subjects s '
            'ON s.code=l.subject_code WHERE entry_id=?', (r['id'],))]
        items.append(d)
    return {'total': total, 'page': page, 'size': size, 'items': items}


def trial_balance(conn, date_to=''):
    args = []
    w = "WHERE e.status='POSTED' AND (s.category IS NULL OR s.category <> 'OFF_BALANCE')"
    if date_to:
        w += ' AND e.business_date<=?'
        args.append(date_to)
    rows = conn.execute("SELECT l.subject_code, s.name, s.category, s.direction, "
                       "SUM(CASE WHEN l.direction='DEBIT' THEN l.amount_fen ELSE 0 END) AS debit_fen, "
                       "SUM(CASE WHEN l.direction='CREDIT' THEN l.amount_fen ELSE 0 END) AS credit_fen "
                       "FROM journal_lines l JOIN journal_entries e ON e.id=l.entry_id "
                       "LEFT JOIN accounting_subjects s ON s.code=l.subject_code %s "
                       "GROUP BY l.subject_code ORDER BY l.subject_code" % w, args).fetchall()
    items, td, tc = [], 0, 0
    for r in rows:
        net = r['debit_fen'] - r['credit_fen']
        if r['direction'] == 'DEBIT':
            bal, side = net, ('借' if net >= 0 else '贷')
        else:
            bal, side = -net, ('贷' if -net >= 0 else '借')
        d = {'subject_code': r['subject_code'], 'subject_name': r['name'], 'category': r['category'],
             'direction': r['direction'], 'debit': yuan(r['debit_fen']), 'credit': yuan(r['credit_fen']),
             'balance': yuan(abs(bal)), 'side': side}
        items.append(d)
        td += r['debit_fen']
        tc += r['credit_fen']
    return {'items': items, 'total_debit': yuan(td), 'total_credit': yuan(tc),
            'balanced': td == tc, 'diff': yuan(td - tc)}


def ledger(conn, subject_code, date_from='', date_to=''):
    args = [subject_code]
    w = 'WHERE l.subject_code=?'
    if date_from:
        w += ' AND e.business_date>=?'
        args.append(date_from)
    if date_to:
        w += ' AND e.business_date<=?'
        args.append(date_to)
    rows = conn.execute('SELECT e.business_date, e.voucher_no, e.summary, l.direction, l.amount_fen, e.txn_id '
                        'FROM journal_lines l JOIN journal_entries e ON e.id=l.entry_id %s ORDER BY e.id' % w,
                        args).fetchall()
    items, run = [], 0
    for r in rows:
        amt = r['amount_fen'] if r['direction'] == 'DEBIT' else -r['amount_fen']
        run += amt
        items.append({'date': r['business_date'], 'voucher_no': r['voucher_no'], 'summary': r['summary'],
                      'direction': r['direction'], 'amount': yuan(r['amount_fen']), 'balance': yuan(run),
                      'txn_id': r['txn_id']})
    return {'subject_code': subject_code, 'items': items, 'ending': yuan(run)}


def balance_sheet(conn, date_to=''):
    tb = trial_balance(conn, date_to)
    agg = {}
    for i in tb['items']:
        signed = i['balance'] if i['side'] == '借' else -i['balance']
        agg.setdefault(i['category'], 0.0)
        agg[i['category']] += signed
    asset = round(agg.get('ASSET', 0), 2)
    liability = round(-agg.get('LIABILITY', 0), 2)
    equity = round(-agg.get('EQUITY', 0), 2)
    # 损益类科目在结账前未结转：净利润 = 收入 - 支出；权益需包含当期损益
    profit = round(-agg.get('INCOME', 0) - agg.get('EXPENSE', 0), 2)
    equity_total = round(equity + profit, 2)
    return {'assets': asset, 'liabilities': liability, 'equity': equity_total,
            'equity_detail': equity, 'retained_profit': profit,
            'liab_equity': round(liability + equity_total, 2),
            'balanced': abs(asset - (liability + equity_total)) < 0.01,
            'note': '教学简化报表：按科目余额归集，仅用于实训演示，不是监管口径报表'}


def income_statement(conn, date_from='', date_to=''):
    args, w = [], "WHERE e.status='POSTED'"
    if date_from:
        w += ' AND e.business_date>=?'
        args.append(date_from)
    if date_to:
        w += ' AND e.business_date<=?'
        args.append(date_to)
    rows = conn.execute('SELECT s.category, l.direction, SUM(l.amount_fen) amt FROM journal_lines l '
                        'JOIN journal_entries e ON e.id=l.entry_id LEFT JOIN accounting_subjects s '
                        'ON s.code=l.subject_code %s GROUP BY s.category, l.direction' % w, args).fetchall()
    inc = exp = 0
    detail = []
    for r in rows:
        if r['category'] == 'INCOME':
            v = r['amt'] if r['direction'] == 'CREDIT' else -r['amt']
            inc += v
            detail.append({'item': '收入类科目合计', 'amount': yuan(v)})
        elif r['category'] == 'EXPENSE':
            v = r['amt'] if r['direction'] == 'DEBIT' else -r['amt']
            exp += v
            detail.append({'item': '支出类科目合计', 'amount': yuan(v)})
    return {'income': yuan(inc), 'expense': yuan(exp), 'profit': yuan(inc - exp), 'detail': detail,
            'note': '教学简化利润表'}


# ---------------------------------------------------------------- 日终
def dayend_preview(conn, user):
    bd, status = branch_day(conn, user['branch_id'])
    cb = conn.execute('SELECT * FROM cashboxes WHERE teller_id=? AND business_date=?', (user['id'], bd)).fetchone()
    txn_stats = conn.execute('SELECT COUNT(*) c, COALESCE(SUM(amount_fen),0) amt FROM transactions '
                             'WHERE business_date=? AND teller_id=? AND status="POSTED"', (bd, user['id'])).fetchone()
    issued = conn.execute('SELECT COUNT(*) c FROM vouchers WHERE holder_id=? AND status="ISSUED"',
                          (user['id'],)).fetchone()['c']
    used = conn.execute('SELECT COUNT(*) c FROM vouchers WHERE used_by=? AND status="USED"',
                        (user['id'],)).fetchone()['c']
    tb = trial_balance(conn, bd)
    from .core import can
    try:
        self_closed = bool(conn.execute('SELECT 1 FROM teller_day_closes WHERE teller_id=? AND business_date=?',
                                        (user['id'], bd)).fetchone())
    except Exception:
        self_closed = False
    return {'business_date': bd, 'day_status': status,
            'cashbox_balance': yuan(cb['balance_fen']) if cb else 0,
            'cashbox_status': cb['status'] if cb else None,
            'self_closed': self_closed, 'can_branch_close': bool(can(conn, user, 'day.open')),
            'txn_count': txn_stats['c'], 'txn_amount': yuan(txn_stats['amt']),
            'vouchers_issued_unused': issued, 'vouchers_used': used,
            'journal_balanced': tb['balanced'], 'journal_diff': tb['diff'], 'total_debit': tb['total_debit']}


def cash_count(conn, user, counted):
    require(conn, user, 'dayend.close')
    bd, status = branch_day(conn, user['branch_id'])
    cb = require_cashbox(conn, user, bd)
    counted_fen = money(counted, '盘点金额')
    diff = counted_fen - cb['balance_fen']
    conn.execute('INSERT INTO audit_logs(user_id,username,role,branch_id,action,target,detail,created_at) '
                 'VALUES(?,?,?,?,?,?,?,?)',
                 (user['id'], user['username'], user['role'], user['branch_id'], 'CASH_COUNT',
                  'cashbox:%s' % cb['id'],
                  '系统 %s 元 / 实点 %s 元 / 差额 %s 元' % (yuan(cb['balance_fen']), yuan(counted_fen), yuan(diff)),
                  db.now()))
    oplog(conn, user, 'CASH_COUNT', 'cashbox', cb['id'], 'OK', 'diff=%s' % yuan(diff))
    if diff != 0:
        conn.execute("INSERT INTO cashbox_movements(cashbox_id,txn_id,direction,amount_fen,balance_after_fen,reason,"
                     "operator_id,created_at) VALUES(?,NULL,?,?,?,?,?,?)",
                     (cb['id'], 'IN' if diff > 0 else 'OUT', abs(diff), cb['balance_fen'], '长短款登记（模拟）',
                      user['id'], db.now()))
    return {'system': yuan(cb['balance_fen']), 'counted': yuan(counted_fen), 'diff': yuan(diff),
            'matched': diff == 0}


def dayend_close(conn, user):
    from .core import can
    is_branch_op = can(conn, user, 'day.open')
    if not is_branch_op:
        require(conn, user, 'dayend.close')
    bd, status = branch_day(conn, user['branch_id'])
    if status != 'OPEN':
        raise BizError('本营业日未开门或已结账（未开门）')
    cb = conn.execute('SELECT * FROM cashboxes WHERE teller_id=? AND business_date=?', (user['id'], bd)).fetchone()
    if not is_branch_op and not cb:
        raise BizError('未签到，无需日终')
    issued = conn.execute('SELECT COUNT(*) c FROM vouchers WHERE holder_id=? AND status="ISSUED"',
                          (user['id'],)).fetchone()['c']
    tb = trial_balance(conn, bd)
    if not tb['balanced']:
        raise BizError('试算不平衡（差额 %s 元），不能日终结账' % tb['diff'])

    if not can(conn, user, 'day.open'):
        # v1.6：普通/综合柜员执行“本人班后结账”，只关闭本人现金箱并登记本人班后结账，不关闭网点营业日
        already = conn.execute('SELECT 1 FROM teller_day_closes WHERE teller_id=? AND business_date=?',
                               (user['id'], bd)).fetchone()
        if already and cb['status'] != 'OPEN':
            raise BizError('本人今日已完成班后结账，请勿重复结账；如需继续练习请先重新签到开班')
        conn.execute('UPDATE cashboxes SET status="CLOSED" WHERE id=?', (cb['id'],))
        conn.execute('INSERT OR REPLACE INTO teller_day_closes(teller_id,branch_id,business_date,closed_at) VALUES(?,?,?,?)',
                     (user['id'], user['branch_id'], bd, db.now()))
        summary = dayend_preview(conn, user)
        summary['vouchers_returned'] = issued
        summary['close_scope'] = 'TELLER_SELF'
        summary['message'] = '本人班后结账已完成，不影响本网点其他同学继续营业；如需继续练习可重新柜员签到。'
        audit(conn, user, 'TELLER_SHIFT_CLOSE', 'cashbox:%s' % cb['id'], '柜员本人班后结账 %s' % bd)
        oplog(conn, user, 'TELLER_SHIFT_CLOSE', 'cashbox', cb['id'], 'OK', json.dumps(summary, ensure_ascii=False))
        return summary

    # 教师/有网点开门权限的管理岗位：执行全网点日终结账
    conn.execute('UPDATE cashboxes SET status="CLOSED" WHERE teller_id IN (SELECT id FROM users WHERE branch_id=?) AND business_date=?',
                 (user['branch_id'], bd))
    conn.execute('UPDATE business_days SET status="CLOSED_DAYEND", closed_at=? WHERE branch_id=? AND business_date=?',
                 (db.now(), user['branch_id'], bd))
    summary = dayend_preview(conn, user)
    summary['vouchers_returned'] = issued
    summary['close_scope'] = 'BRANCH'
    summary['message'] = '全网点日终结账完成，营业日已关账；开启下一营业日可自动顺延到次日。'
    audit(conn, user, 'DAYEND_CLOSE', 'branch:%s' % user['branch_id'], '全网点日终结账 %s' % bd)
    oplog(conn, user, 'DAYEND_CLOSE', 'branch', user['branch_id'], 'OK', json.dumps(summary, ensure_ascii=False))
    return summary


# ---------------------------------------------------------------- 教学
STUDENT_BIZ_ROLES = ('TELLER', 'TELLER_SUPER', 'ACCOUNTANT', 'ACCOUNTANT_CHIEF',
                     'LOAN_OFFICER', 'RISK_MANAGER', 'BRANCH_MANAGER')


def _variants(code):
    from .ux_v16 import code_variants
    return code_variants(code)


def _step_log_rows(conn, assignment_id):
    try:
        return conn.execute('SELECT * FROM task_step_logs WHERE assignment_id=? ORDER BY id DESC', (assignment_id,)).fetchall()
    except Exception:
        return []


def _eval_steps(conn, assignment_id, steps):
    """按等价动作码与 meta 业务参数匹配每个步骤，返回 (done_codes, step_notes, warn_map, err_codes)。"""
    rows = _step_log_rows(conn, assignment_id)
    ok_rows = [r for r in rows if r['ok'] == 1]
    warn_map, err_codes = {}, {}
    for r in rows:
        if r['ok'] == 2 and r['step_code'] not in warn_map:
            warn_map[r['step_code']] = r['detail']
        if r['ok'] == 0 and r['step_code'] not in err_codes:
            err_codes[r['step_code']] = r['detail']
    done, notes = [], {}
    for s in steps:
        variants = set(_variants(s['code']))
        matched_row = None
        for r in ok_rows:
            if r['step_code'] not in variants:
                continue
            if s.get('min_amount') or s.get('biz'):
                try:
                    m = json.loads(r['meta']) if r['meta'] else {}
                except Exception:
                    m = {}
                if m:  # 有 meta 信息时严格校验业务参数；无 meta 兼容历史日志
                    if s.get('min_amount') and m.get('amount') is not None and float(m['amount']) < float(s['min_amount']):
                        continue
                    if s.get('biz') and m.get('biz') and m['biz'] != s['biz']:
                        continue
            matched_row = r
            break
        if matched_row:
            done.append(s['code'])
            notes[s['code']] = '已完成' + ('（%s）' % matched_row['detail'] if matched_row['detail'] else '')
    return done, notes, warn_map, err_codes


def _param_mismatch(step, meta):
    meta = meta or {}
    if step.get('min_amount') and meta.get('amount') is not None:
        if float(meta['amount']) < float(step['min_amount']):
            return '本笔金额 %s 元未达到委托书要求（不少于 %s 元），已记录一次尝试但不计分，请补足金额重新办理' % (
                meta['amount'], step['min_amount'])
    biz = step.get('biz')
    if biz and meta.get('biz') and meta['biz'] != biz:
        cn = {'DEPOSIT': '现金存款', 'WITHDRAW': '现金取款', 'TRANSFER': '账户转账'}
        return '本步要求使用「%s」业务的凭证，您刚才办理的是「%s」，请前往正确业务页操作' % (
            cn.get(biz, biz), cn.get(meta['biz'], meta['biz']))
    return None


def recompute_score(conn, assignment_id):
    a = conn.execute('SELECT a.*, t.steps, t.total_points FROM task_assignments a JOIN tasks t ON t.id=a.task_id '
                     'WHERE a.id=?', (assignment_id,)).fetchone()
    if not a:
        return None
    steps = json.loads(a['steps'])
    done, notes, warn_map, err_codes = _eval_steps(conn, assignment_id, steps)
    total_w = sum(s['weight'] for s in steps) or 1
    details = []
    for s in steps:
        is_done = s['code'] in done
        note = notes.get(s['code']) or warn_map.get(s['code']) or err_codes.get(s['code']) or '未完成'
        details.append({'dimension': '流程步骤：' + s['title'], 'weight': s['weight'],
                        'points': s['weight'] if is_done else 0, 'note': note})
    errs = len(err_codes)
    auto = round(sum(d['points'] for d in details) / total_w * 100, 1)
    auto = max(0.0, round(auto - min(20, errs * 5), 1))
    conn.execute('DELETE FROM score_details WHERE assignment_id=?', (assignment_id,))
    for d in details:
        conn.execute('INSERT INTO score_details(assignment_id,dimension,weight,points,note) VALUES(?,?,?,?,?)',
                     (assignment_id, d['dimension'], d['weight'], d['points'], d['note']))

    st = a['status']
    new_score = round(auto + (a['manual_adjust'] or 0), 1)
    now = db.now()
    if st == 'SCORED':
        # 老师已复核评分的成绩不被无关业务覆盖
        return {'auto_score': auto, 'completed': done, 'total_steps': len(steps), 'errors': errs,
                'all_done': len(done) == len(steps), 'status': st, 'score': a['score']}
    if len(done) == len(steps):
        st = 'SUBMITTED'  # 步骤全部完成后进入“待老师复核”，而非直接变成已评分
        conn.execute('UPDATE task_assignments SET auto_score=?, score=?, status=?, '
                     'submitted_at=COALESCE(submitted_at,?), finished_at=COALESCE(finished_at,?) WHERE id=?',
                     (auto, new_score, st, now, now, assignment_id))
    else:
        # 部分完成的主动提交保持 SUBMITTED；普通练习中保持 IN_PROGRESS
        if st not in ('SUBMITTED', 'PENDING'):
            st = 'IN_PROGRESS'
        conn.execute('UPDATE task_assignments SET auto_score=?, score=?, status=?, finished_at=? WHERE id=?',
                     (auto, new_score, st, a['finished_at'], assignment_id))
    return {'auto_score': auto, 'completed': done, 'total_steps': len(steps), 'errors': errs,
            'all_done': len(done) == len(steps), 'status': st, 'score': new_score}


def mark_step(conn, user, action, detail='', ok=True, meta=None):
    """业务动作 → 教学步骤。只记当前聚焦且进行中的任务；兼容等价码并校验金额/业务类型参数。"""
    if user['role'] not in STUDENT_BIZ_ROLES:
        return
    rows = conn.execute("SELECT a.*, t.steps FROM task_assignments a JOIN tasks t ON t.id=a.task_id "
                        "WHERE a.student_id=? AND a.status='IN_PROGRESS' AND a.is_focus=1",
                        (user['id'],)).fetchall()
    # 严格互斥：无聚焦进行中任务时绝不回退记到其它未聚焦任务上
    meta_json = json.dumps(meta, ensure_ascii=False) if meta else None
    for a in rows:
        steps = json.loads(a['steps'])
        for s in steps:
            if action not in _variants(s['code']):
                continue
            sc = s['code']
            if not ok:
                conn.execute('DELETE FROM task_step_logs WHERE assignment_id=? AND step_code=? AND ok=0', (a['id'], sc))
                conn.execute('INSERT INTO task_step_logs(assignment_id,step_code,ok,detail,created_at,meta) VALUES(?,?,0,?,?,?)',
                             (a['id'], sc, str(detail or '')[:300], db.now(), meta_json))
                continue
            mismatch = _param_mismatch(s, meta)
            if mismatch:
                conn.execute('DELETE FROM task_step_logs WHERE assignment_id=? AND step_code=? AND ok=2', (a['id'], sc))
                conn.execute('INSERT INTO task_step_logs(assignment_id,step_code,ok,detail,created_at,meta) VALUES(?,?,2,?,?,?)',
                             (a['id'], sc, mismatch, db.now(), meta_json))
                continue
            variants = _variants(sc)
            ph = ','.join('?' * len(variants))
            ex = conn.execute('SELECT 1 FROM task_step_logs WHERE assignment_id=? AND ok=1 AND step_code IN (%s) LIMIT 1' % ph,
                              [a['id']] + variants).fetchone()
            if ex:
                continue
            conn.execute('DELETE FROM task_step_logs WHERE assignment_id=? AND step_code=? AND ok IN (0,2)', (a['id'], sc))
            conn.execute('INSERT INTO task_step_logs(assignment_id,step_code,ok,detail,created_at,meta) VALUES(?,?,1,?,?,?)',
                         (a['id'], sc, detail, db.now(), meta_json))
    # 对当前聚焦的进行中任务复算（最多 1 个），保证撤回重进或步骤全勾后能立即回到 SUBMITTED
    for a in rows:
        recompute_score(conn, a['id'])


def mark_quiz_step(conn, user, task_code, step_code, attempt_id, percent, assignment_id=None):
    """测验及格后把关联任务步骤标记完成（v1.7 成绩回写）。

    assignment_id 优先（前端从任务详情进入测验时带入）；否则自动找该学生该任务下
    IN_PROGRESS 的 assignment，优先 is_focus=1。幂等：同 assignment+step 已有 ok=1 日志则跳过。
    返回 {'assignment_id':..., 'logged': bool} 或 None（未找到可回写任务）。
    """
    if user['role'] not in STUDENT_BIZ_ROLES:
        return None
    row = conn.execute('SELECT id FROM tasks WHERE code=?', (task_code,)).fetchone()
    if not row:
        return None
    task_id = row['id']
    aid = None
    if assignment_id:
        a = conn.execute('SELECT id FROM task_assignments WHERE id=? AND task_id=? AND student_id=?',
                         (assignment_id, task_id, user['id'])).fetchone()
        if a:
            aid = a['id']
    if not aid:
        a = conn.execute("SELECT id FROM task_assignments WHERE task_id=? AND student_id=? AND status='IN_PROGRESS' "
                         'ORDER BY is_focus DESC, id DESC LIMIT 1', (task_id, user['id'])).fetchone()
        if a:
            aid = a['id']
    if not aid:
        return None
    existed = conn.execute('SELECT 1 FROM task_step_logs WHERE assignment_id=? AND step_code=? AND ok=1 LIMIT 1',
                           (aid, step_code)).fetchone()
    if existed:
        return {'assignment_id': aid, 'logged': False}
    conn.execute('INSERT INTO task_step_logs(assignment_id,step_code,ok,detail,created_at,meta) VALUES(?,?,1,?,?,?)',
                 (aid, step_code, '关联测验及格：%.1f 分（答卷#%s）' % (float(percent or 0), attempt_id),
                  db.now(), json.dumps({'quiz_attempt': attempt_id, 'percent': percent}, ensure_ascii=False)))
    recompute_score(conn, aid)
    return {'assignment_id': aid, 'logged': True}


def list_tasks(conn, user):
    from .ux_v16 import role_cn
    if user['role'] in ('TEACHER', 'ADMIN'):
        rows = conn.execute('SELECT t.*, (SELECT COUNT(*) FROM task_assignments a WHERE a.task_id=t.id) AS assigned '
                            'FROM tasks t ORDER BY t.code').fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d['role_name'] = role_cn(d.get('role'))
            d['step_count'] = len(json.loads(d.get('steps') or '[]'))
            out.append(d)
        return out
    rows = conn.execute('SELECT t.*, a.id AS assignment_id, a.status AS my_status, a.score AS my_score, '
                        'a.auto_score, a.manual_adjust, a.is_focus, a.teacher_comment, a.source AS assign_source '
                        'FROM tasks t LEFT JOIN task_assignments a ON a.task_id=t.id AND a.student_id=? '
                        'WHERE t.published=1 ORDER BY t.code', (user['id'],)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        steps = json.loads(d.get('steps') or '[]')
        d['role_name'] = role_cn(d.get('role'))
        d['step_count'] = len(steps)
        d['chapter'] = d.get('chapter') or ''
        if d['assignment_id']:
            done, _, _, _ = _eval_steps(conn, d['assignment_id'], steps)
            d['done_codes'] = done
            d['done_steps'] = len(done)
            d['auto_score'] = d.get('auto_score') or 0
        else:
            d['done_codes'] = []
            d['done_steps'] = 0
        out.append(d)
    return out


def start_task(conn, user, task_id):
    t = conn.execute('SELECT * FROM tasks WHERE id=?', (task_id,)).fetchone()
    if not t:
        raise BizError('任务不存在', 'NO_TASK', 404)
    if not t['published'] and user['role'] not in ('TEACHER', 'ADMIN'):
        raise BizError('该任务暂未向学生发布')
    now = db.now()
    a = conn.execute('SELECT * FROM task_assignments WHERE task_id=? AND student_id=?', (task_id, user['id'])).fetchone()
    if a and a['status'] == 'SCORED':
        # 已评分任务不静默清分，交给前端引导点击“重新挑战”
        need_retry = True
    else:
        need_retry = False
    if not a:
        cid_row = conn.execute('SELECT class_id FROM enrollments WHERE student_id=? ORDER BY id LIMIT 1',
                               (user['id'],)).fetchone()
        cid = cid_row['class_id'] if cid_row else None
        conn.execute("INSERT INTO task_assignments(task_id,student_id,class_id,status,auto_score,score,manual_adjust,started_at,is_focus,source) "
                     "VALUES(?,?,?,'IN_PROGRESS',0,0,0,?,1,'SELF')", (task_id, user['id'], cid, now))
        a = conn.execute('SELECT * FROM task_assignments WHERE task_id=? AND student_id=?', (task_id, user['id'])).fetchone()
    elif not need_retry and a['status'] in ('PENDING', 'SUBMITTED'):
        conn.execute("UPDATE task_assignments SET status='IN_PROGRESS', started_at=COALESCE(started_at,?) WHERE id=?",
                     (now, a['id']))
    if not need_retry:
        conn.execute('UPDATE task_assignments SET is_focus=0 WHERE student_id=? AND id<>?', (user['id'], a['id']))
        conn.execute('UPDATE task_assignments SET is_focus=1 WHERE id=?', (a['id'],))
        a = conn.execute('SELECT * FROM task_assignments WHERE id=?', (a['id'],)).fetchone()
        recompute_score(conn, a['id'])
        a = conn.execute('SELECT * FROM task_assignments WHERE id=?', (a['id'],)).fetchone()
    steps = assignment_steps_view(conn, a['id'], json.loads(t['steps']))
    return {'assignment_id': a['id'], 'task': dict(t), 'steps': steps, 'status': a['status'],
            'score': a['score'], 'auto_score': a['auto_score'], 'is_focus': a['is_focus'], 'need_retry': need_retry}


def assignment_steps_view(conn, assignment_id, raw_steps):
    from .ux_v16 import step_meta_for
    done, notes, warn_map, err_codes = _eval_steps(conn, assignment_id, raw_steps)
    logs = _step_log_rows(conn, assignment_id)
    last_detail = {}
    for l in logs:
        if l['step_code'] not in last_detail:
            last_detail[l['step_code']] = l['detail']
    out = []
    for s in raw_steps:
        meta = step_meta_for(s['code'], biz=s.get('biz'))
        route = s.get('route') or meta['route']
        hint = s.get('hint') or meta['hint']
        vm = s.get('vm') or meta.get('vm')
        item = {'code': s['code'], 'title': s['title'], 'weight': s['weight'], 'done': s['code'] in done,
                'route': route, 'hint': hint, 'note': warn_map.get(s['code']) or notes.get(s['code']) or '',
                'warn': (s['code'] not in done and s['code'] in warn_map),
                'last_detail': last_detail.get(s['code']) or ''}
        if s.get('biz'):
            item['biz'] = s['biz']
        if vm:
            item['vm'] = vm
        out.append(item)
    return out


def assignment_progress(conn, user, assignment_id):
    a = conn.execute('SELECT a.*, t.code, t.name, t.course, t.chapter, t.role AS task_role, t.objective, t.steps, '
                     'u.real_name AS student_name FROM task_assignments a JOIN tasks t ON t.id=a.task_id '
                     'JOIN users u ON u.id=a.student_id WHERE a.id=?', (assignment_id,)).fetchone()
    if not a:
        raise BizError('实训记录不存在', 'NO_ASSIGNMENT', 404)
    if a['student_id'] != user['id'] and user['role'] not in ('TEACHER', 'ADMIN'):
        from .core import can
        if not can(conn, user, 'task.assign'):
            raise BizError('无权查看他人任务进度', 'FORBIDDEN', 403)
    steps = assignment_steps_view(conn, assignment_id, json.loads(a['steps']))
    next_step = next((s for s in steps if not s['done']), None)
    from .ux_v16 import role_cn, STATUS_CN
    return {
        'assignment_id': a['id'], 'task_id': a['task_id'], 'task_code': a['code'], 'task_name': a['name'], 'course': a['course'],
        'chapter': a['chapter'], 'objective': a['objective'], 'role_name': role_cn(a['task_role']),
        'task_role': a['task_role'], 'student_name': a['student_name'], 'student_id': a['student_id'],
        'status': a['status'], 'status_name': STATUS_CN.get(a['status'], a['status']),
        'score': a['score'], 'auto_score': a['auto_score'], 'manual_adjust': a['manual_adjust'] or 0,
        'teacher_comment': a['teacher_comment'], 'is_focus': a['is_focus'], 'assign_note': a['assign_note'],
        'source': a['source'], 'started_at': a['started_at'], 'submitted_at': a['submitted_at'],
        'finished_at': a['finished_at'], 'reviewed_at': a['reviewed_at'],
        'done_count': sum(1 for s in steps if s['done']), 'step_count': len(steps),
        'steps': steps, 'next_step': next_step,
    }


def active_task(conn, user):
    a = conn.execute("SELECT id FROM task_assignments WHERE student_id=? AND is_focus=1 "
                     "AND status IN ('IN_PROGRESS','SUBMITTED') ORDER BY id DESC LIMIT 1", (user['id'],)).fetchone()
    if not a:
        a = conn.execute("SELECT id FROM task_assignments WHERE student_id=? AND status='IN_PROGRESS' "
                         "ORDER BY id DESC LIMIT 1", (user['id'],)).fetchone()
    if not a:
        return None
    return assignment_progress(conn, user, a['id'])


def task_progress(conn, user=None):
    rows = conn.execute('SELECT u.id, u.real_name, u.username, u.role, t.code, t.name, t.course, a.status, '
                        'COALESCE(a.auto_score,0) AS auto_score, a.score, a.manual_adjust, a.started_at, '
                        'a.submitted_at, a.reviewed_at, a.finished_at, a.id AS assignment_id, a.teacher_comment, a.source '
                        'FROM task_assignments a JOIN users u ON u.id=a.student_id JOIN tasks t ON t.id=a.task_id '
                        'ORDER BY u.id, t.code').fetchall()
    return [dict(r) for r in rows]


def adjust_score(conn, user, assignment_id, adjust, comment):
    require(conn, user, 'score.*')
    try:
        adj = float(adjust or 0)
    except (TypeError, ValueError):
        raise BizError('调整分值必须是数字')
    if abs(adj) > 100:
        raise BizError('单次调整幅度不能超过 100 分')
    a = conn.execute('SELECT * FROM task_assignments WHERE id=?', (assignment_id,)).fetchone()
    if not a:
        raise BizError('任务记录不存在')
    # 复核前先刷新一次自动分（兼容尚未触发 recompute 的旧分配记录），再锁定 SCORED
    prev_row = conn.execute('SELECT auto_score, score FROM task_assignments WHERE id=?', (assignment_id,)).fetchone()
    r = recompute_score(conn, assignment_id) or {}
    auto = r.get('auto_score', prev_row['auto_score'] or 0) or 0
    new_score = max(0.0, min(100.0, round(auto + adj, 1)))
    now = db.now()
    conn.execute('UPDATE task_assignments SET auto_score=?, manual_adjust=?, teacher_comment=?, score=?, status="SCORED", '
                 'reviewed_at=?, finished_at=COALESCE(finished_at,?) WHERE id=?',
                 (auto, adj, comment, new_score, now, now, assignment_id))
    conn.execute('INSERT INTO task_score_reviews(assignment_id,reviewer_id,reviewer_name,prev_score,new_score,adjust,comment,created_at) '
                 'VALUES(?,?,?,?,?,?,?,?)',
                 (assignment_id, user['id'], (user['real_name'] if 'real_name' in user.keys() else None) or user['username'],
                  prev_row['score'], new_score, adj, comment or '', now))
    audit(conn, user, 'SCORE_ADJUST', 'assignment:%s' % assignment_id,
          '复核评分：调整 %s 分，总分 %s，评语：%s' % (adj, new_score, comment or ''))
    return {'score': new_score, 'auto_score': auto, 'adjust': adj, 'status': 'SCORED'}


# 任务步骤 → 可能产生的交易类型集合（用于报告只列本任务相关业务流水）
_STEP_TXN_TYPES = {
    'DEPOSIT': ('DEPOSIT',), 'WITHDRAW': ('WITHDRAW',), 'TRANSFER': ('TRANSFER',),
    'LOAN_APPLY': ('LOAN_ISSUE',), 'LOAN_ISSUE': ('LOAN_ISSUE',), 'LOAN_DISBURSE': ('LOAN_ISSUE',), 'LOAN_REPAY': ('LOAN_REPAY',),
    'CHQ_SELL': ('VCH_CHQ_SELL',), 'CHQ_SELL_CANCEL': ('VCH_CHQ_SELL_CANCEL',),
    'CHQ_LOSS': ('VCH_CHQ_LOSS',), 'CHQ_VERIFY': ('VCH_CHQ_VERIFY',),
}


def report(conn, assignment_id):
    a = conn.execute('SELECT a.*, u.real_name, u.username, t.code AS task_code, t.name AS task_name, '
                     't.objective, t.steps, t.course, t.chapter, u.role FROM task_assignments a JOIN users u ON u.id=a.student_id '
                     'JOIN tasks t ON t.id=a.task_id WHERE a.id=?', (assignment_id,)).fetchone()
    if not a:
        raise BizError('实训记录不存在', 'NO_ASSIGNMENT', 404)
    raw_steps = json.loads(a['steps'])
    steps = assignment_steps_view(conn, assignment_id, raw_steps)
    done = {s['code'] for s in steps if s['done']}
    logs = conn.execute('SELECT * FROM task_step_logs WHERE assignment_id=? ORDER BY id', (assignment_id,)).fetchall()

    # 只保留本任务时间窗与相关交易类型，避免混入学生其他练习流水
    types = set()
    for s in raw_steps:
        for t in _STEP_TXN_TYPES.get(s['code'], ()):
            types.add(t)
        if s['code'].startswith('VM_') or s['code'].startswith('MEDIA_') or s['code'].startswith('CARD_') or s['code'].startswith('CHQ_'):
            types.update({'VCH_CHQ_SELL', 'VCH_CHQ_SELL_CANCEL', 'VCH_CHQ_LOSS', 'VCH_CHQ_UNLOSS', 'VCH_CHQ_VERIFY',
                          'VCH_MEDIA_LOSS', 'VCH_MEDIA_UNLOSS', 'VCH_MEDIA_REPLACE', 'VCH_CARD_LOSS', 'VCH_CARD_REPLACE'})
    sql = 'SELECT * FROM transactions WHERE teller_id=? AND created_at>=?'
    args = [a['student_id'], a['started_at'] or '1970-01-01']
    if a['status'] in ('SUBMITTED', 'SCORED'):
        end_t = a['submitted_at'] or a['reviewed_at'] or a['finished_at']
        if end_t:
            sql += ' AND created_at<=?'
            args.append(end_t)
    if types:
        ph = ','.join('?' * len(types))
        sql += ' AND type IN (%s)' % ph
        args.extend(sorted(types))
    sql += ' ORDER BY id'
    txns = conn.execute(sql, args).fetchall()
    details = conn.execute('SELECT * FROM score_details WHERE assignment_id=?', (assignment_id,)).fetchall()
    try:
        reviews = [dict(r) for r in conn.execute(
            'SELECT * FROM task_score_reviews WHERE assignment_id=? ORDER BY id', (assignment_id,)).fetchall()]
    except Exception:
        reviews = []
    from .ux_v16 import role_cn, STATUS_CN
    return {
        'student': a['real_name'], 'username': a['username'], 'role': role_cn(a['role']),
        'task_code': a['task_code'], 'task_name': a['task_name'], 'objective': a['objective'],
        'course': a['course'], 'chapter': a['chapter'],
        'status': a['status'], 'status_name': STATUS_CN.get(a['status'], a['status']),
        'started_at': a['started_at'], 'submitted_at': a['submitted_at'],
        'finished_at': a['finished_at'], 'reviewed_at': a['reviewed_at'],
        'auto_score': a['auto_score'], 'manual_adjust': a['manual_adjust'], 'score': a['score'],
        'teacher_comment': a['teacher_comment'],
        'steps': [{'code': s['code'], 'title': s['title'], 'weight': s['weight'], 'done': s['done'],
                   'note': s['note'], 'detail': s['last_detail']} for s in steps],
        'transactions': [txn_brief(t) for t in txns],
        'score_details': [dict(d) for d in details],
        'errors': [{'step_code': l['step_code'], 'detail': l['detail'], 'created_at': l['created_at']}
                   for l in logs if l['ok'] == 0],
        'warnings': [{'step_code': l['step_code'], 'detail': l['detail'], 'created_at': l['created_at']}
                     for l in logs if l['ok'] == 2],
        'score_reviews': reviews,
        'generated_at': db.now(),
    }


def create_task(conn, user, data):
    require(conn, user, 'task.*')
    from .ux_v16 import validate_steps
    steps = data.get('steps')
    if isinstance(steps, str):
        try:
            steps = json.loads(steps)
        except json.JSONDecodeError:
            raise BizError('步骤定义必须是合法 JSON 数组，或直接使用页面“添加业务动作”下拉框')
    clean_steps = validate_steps(steps)
    wsum = sum(float(s['weight']) for s in clean_steps) or 100.0
    clean_steps = [dict(s, weight=round(float(s['weight']) * 100.0 / wsum, 2)) for s in clean_steps]
    code = (data.get('code') or '').strip().upper()
    if not code:
        raise BizError('任务编号必填')
    if not code.isalnum() and '_' not in code:
        raise BizError('任务编号只能包含字母、数字或下划线')
    try:
        cur = conn.execute('INSERT INTO tasks(code,name,course,chapter,role,objective,steps,total_points,published,'
                           'builtin,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,0,?,?)',
                           (code, data.get('name') or code, data.get('course') or '教师自建任务',
                            data.get('chapter') or '', data.get('role') or 'TELLER',
                            data.get('objective') or '', json.dumps(clean_steps, ensure_ascii=False),
                            float(data.get('total_points') or 100), 1 if data.get('published', True) else 0,
                            user['id'], db.now()))
    except Exception as e:
        if 'UNIQUE' in str(e):
            raise BizError('任务编号 %s 已存在，请换一个编号（或在下方编辑已有任务）' % code, 'DUPLICATE_CODE')
        raise
    return {'id': cur.lastrowid, 'code': code, 'steps': clean_steps}

