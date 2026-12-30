# -*- coding: utf-8 -*-
"""BPSP v2.4 P0 柜面新业务中心（统一扩展模块，零第三方依赖）。

承载《BPSP迭代全案v2》§3.1/§6.2 的 7 项对私/柜面补缺业务：
  CERT     存款证明 / 资信证明（开立冻结、收费、交回解冻）
  NCD      通知存款 / 协定存款 / 对私大额存单（开户、通知预约、支取、签约解约）
  CREDIT   信用卡账单分期 / 争议申诉 / 额度调整
  BILLER   便民缴费类目中心（类目单位、账单缴费销账）
  COMPLAINT 咨询投诉工单（登记—分派—处理—回访—归档）
  ACCT     账户信息变更审核 / 销户结清
  EWD      个人定期存款提前支取（试算计息 + 办理）

设计：统一 p0_orders 业务单 + p0_events 流转留痕；资金动作复用
accounts / transactions / journal_entries 与 core.post_entry；每个关键动作调用
engine.mark_step 写任务步骤自动评分（教师看板可见、可复核调分）。
教师/管理员只读：写操作仅学生业务岗位；教师 POST 另由 teacher_write_guard 拦截。
"""
import datetime
import json

from . import db, engine
from .core import (BizError, money, yuan, audit, require_open_day, branch_day,
                   get_account, txn_no, post_entry, param, next_no)

ROUTES_P0 = []

# 学生业务岗位（与 engine.STUDENT_BIZ_ROLES 保持一致，模块内再校验一次写权限）
WRITE_ROLES = ('TELLER', 'TELLER_SUPER', 'ACCOUNTANT', 'ACCOUNTANT_CHIEF',
               'LOAN_OFFICER', 'RISK_MANAGER', 'BRANCH_MANAGER')

BIZ = {
    'CERT':     {'name': '存款证明 / 资信证明', 'icon': '📜', 'prefix': 'CERT'},
    'NCD':      {'name': '通知·协定存款 / 对私大额存单', 'icon': '💰', 'prefix': 'NCD'},
    'CREDIT':   {'name': '信用卡分期·争议·调额', 'icon': '💳', 'prefix': 'CC'},
    'BILLER':   {'name': '便民缴费类目中心', 'icon': '🧾', 'prefix': 'BL'},
    'COMPLAINT': {'name': '咨询投诉工单', 'icon': '🎫', 'prefix': 'TS'},
    'ACCT':     {'name': '账户信息变更 / 销户', 'icon': '🪪', 'prefix': 'AC'},
    'EWD':      {'name': '个人定期提前支取', 'icon': '⏪', 'prefix': 'EW'},
}

# 缴费类目种子（code, 大类, 单位, 收费账号, 单笔手续费分）
BILLER_SEED = [
    ('WATER', '水务', '市自来水公司', '110101000001', 0),
    ('ELEC', '电力', '国网西安供电公司', '110101000002', 0),
    ('GAS', '燃气', '秦华燃气集团', '110101000003', 0),
    ('TEL', '通讯', '中国电信西安分公司', '110101000004', 0),
    ('MOBILE', '通讯', '中国移动西安分公司', '110101000005', 0),
    ('PROPERTY', '物业', '和谐物业管理有限公司', '110101000006', 0),
    ('SOCIAL', '社保', '市社会保险经办中心', '110101000007', 0),
    ('TAX', '税费', '市税务局办税服务厅', '110101000008', 0),
    ('FINE', '罚款', '市公安局交通警察支队', '110101000009', 0),
    ('TUITION', '学费', '星河职业技术学院', '110101000010', 0),
]


# ---------------------------------------------------------------- 基础工具
def _now():
    return db.now()


def _bd(conn, user):
    try:
        bd, _st = branch_day(conn, user['branch_id'])
        return bd
    except Exception:
        return datetime.date.today().isoformat()


def _j(v):
    if isinstance(v, str):
        try:
            return json.loads(v) or {}
        except Exception:
            return {}
    return v or {}


def _no(conn, biz):
    return next_no(conn, 'p0_orders', 'order_no', BIZ[biz]['prefix'], 8)


def _mark(conn, user, code, detail='', ok=True, meta=None):
    """业务动作 → 任务步骤自动评分（失败不影响主交易）。"""
    try:
        engine.mark_step(conn, user, code, detail[:280], ok, meta or {})
    except Exception:
        pass


def _require_writer(user):
    role = (user['role'] or '').upper()
    if role in ('TEACHER', 'ADMIN'):
        raise BizError('教师/管理员账号仅可只读查看新业务办理情况，请使用学生岗位账号'
                       '（teller01/teller02/account01/loan01，密码 Bank@123）办理柜面业务',
                       'READ_ONLY_ROLE', 403)
    if role not in WRITE_ROLES:
        raise BizError('当前岗位（%s）不能办理该柜面业务' % role, 'FORBIDDEN', 403)


def _get_order(conn, oid):
    o = conn.execute('SELECT * FROM p0_orders WHERE id=?', (oid,)).fetchone()
    if not o:
        raise BizError('业务单据不存在', 'NO_ORDER', 404)
    return o


def _event(conn, oid, action, frm, to, note, user):
    conn.execute('INSERT INTO p0_events(order_id,action,from_status,to_status,note,operator_id,'
                 'operator_name,created_at) VALUES(?,?,?,?,?,?,?,?)',
                 (oid, action, frm, to, note or '', user['id'] if user else None,
                  user['real_name'] if user else '', _now()))


def _txn(conn, user, bd, typ, amount_fen, account_id, memo, counter_id=None):
    no = txn_no(conn)
    cust = None
    if account_id:
        r = conn.execute('SELECT customer_id FROM accounts WHERE id=?', (account_id,)).fetchone()
        cust = r['customer_id'] if r else None
    cur = conn.execute(
        'INSERT INTO transactions(txn_no,type,status,branch_id,teller_id,customer_id,account_id,'
        'counter_account_id,amount_fen,fee_fen,currency,memo,business_date,channel,created_at,posted_at) '
        'VALUES(?,?,?,?,?,?,?,?,?,0,?,?,?,?,?,?)',
        (no, typ, 'POSTED', user['branch_id'], user['id'], cust, account_id, counter_id,
         amount_fen, 'CNY', memo, bd, 'COUNTER', _now(), _now()))
    return cur.lastrowid


def _ensure_catalog(conn):
    n = conn.execute('SELECT COUNT(*) c FROM biller_catalog').fetchone()['c']
    if n:
        return
    for i, (code, cat, name, acct, fee) in enumerate(BILLER_SEED):
        conn.execute('INSERT INTO biller_catalog(code,category,name,payee_account,fee_fen,enabled,sort,created_at) '
                     'VALUES(?,?,?,?,?,1,?,?)', (code, cat, name, acct, fee, i, _now()))


def _set_customer_field(conn, customer_id, field, value):
    cols = {r[1] for r in conn.execute('PRAGMA table_info(customers)').fetchall()}
    if field in cols and value not in (None, ''):
        conn.execute('UPDATE customers SET %s=? WHERE id=?' % field, (value, customer_id))


# ---------------------------------------------------------------- 序列化
def _order_dict(conn, o, with_events=False):
    d = dict(o)
    d['biz_name'] = BIZ.get(o['biz_type'], {}).get('name', o['biz_type'])
    d['icon'] = BIZ.get(o['biz_type'], {}).get('icon', '📄')
    d['amount'] = yuan(o['amount_fen'] or 0)
    d['fee'] = yuan(o['fee_fen'] or 0)
    d['payload'] = _j(o['payload'])
    d['result'] = _j(o['result'])
    if with_events:
        evs = conn.execute('SELECT * FROM p0_events WHERE order_id=? ORDER BY id', (o['id'],)).fetchall()
        d['events'] = [dict(e) for e in evs]
    d['available_actions'] = _actions_for(o)
    return d


def _actions_for(o):
    """根据业务类型与状态返回前端可渲染的推进动作。"""
    b, st, sub = o['biz_type'], o['status'], o['sub_type']
    A = []
    if b == 'CERT' and st == 'ISSUED':
        A.append({'act': 'RETURN', 'label': '交回证明并解冻', 'kind': 'warn'})
    elif b == 'NCD':
        if st == 'ACTIVE' and sub in ('NOTICE_1D', 'NOTICE_7D'):
            A.append({'act': 'NOTIFY', 'label': '办理支取通知预约', 'kind': 'normal'})
            A.append({'act': 'WD', 'label': '通知到期支取', 'kind': 'primary'})
        elif st == 'ACTIVE' and sub == 'AGREEMENT':
            A.append({'act': 'TERMINATE', 'label': '解除协定存款签约', 'kind': 'warn'})
        elif st == 'ACTIVE':
            A.append({'act': 'WD', 'label': '提前/到期支取', 'kind': 'primary'})
    elif b == 'CREDIT':
        if sub == 'INSTALL' and st == 'ACTIVE':
            A.append({'act': 'PAY_INSTALL', 'label': '偿还一期分期款', 'kind': 'primary'})
        if sub == 'DISPUTE' and st == 'REVIEW':
            A.append({'act': 'RESOLVE', 'label': '争议处理（拒付/退回）', 'kind': 'primary'})
        if sub == 'LIMIT' and st == 'PENDING':
            A.append({'act': 'APPROVE', 'label': '审批通过调额', 'kind': 'primary'})
            A.append({'act': 'REJECT', 'label': '驳回调额申请', 'kind': 'warn'})
    elif b == 'BILLER' and st == 'PENDING':
        A.append({'act': 'PAY', 'label': '确认缴费销账', 'kind': 'primary'})
    elif b == 'COMPLAINT':
        if st == 'REGISTERED':
            A.append({'act': 'ASSIGN', 'label': '分派处理', 'kind': 'primary'})
        elif st == 'PROCESSING':
            A.append({'act': 'HANDLE', 'label': '录入处理结果', 'kind': 'primary'})
        elif st == 'RESOLVED':
            A.append({'act': 'VISIT', 'label': '回访并归档', 'kind': 'primary'})
    elif b == 'ACCT':
        if sub == 'INFO' and st == 'PENDING':
            A.append({'act': 'AUDIT', 'label': '审核通过并变更', 'kind': 'primary'})
            A.append({'act': 'REJECT', 'label': '驳回变更', 'kind': 'warn'})
        if sub == 'CLOSE' and st in ('PENDING', 'SETTLED'):
            A.append({'act': 'SETTLE', 'label': '余额结转', 'kind': 'normal'})
            A.append({'act': 'CLOSE', 'label': '正式销户', 'kind': 'danger'})
    elif b == 'EWD' and st == 'DRAFT':
        A.append({'act': 'WD', 'label': '确认提前支取', 'kind': 'primary'})
    return A


# ================================================================ 创建业务单
def create_order(conn, user, data):
    _require_writer(user)
    b = (data.get('biz_type') or '').upper()
    if b not in BIZ:
        raise BizError('未知业务类型：%s' % b)
    bd = _bd(conn, user)
    sub = (data.get('sub_type') or '').upper()
    oid = None
    if b == 'CERT':
        oid = _create_cert(conn, user, bd, data)
    elif b == 'NCD':
        oid = _create_ncd(conn, user, bd, data, sub)
    elif b == 'CREDIT':
        oid = _create_credit(conn, user, bd, data, sub)
    elif b == 'BILLER':
        oid = _create_biller(conn, user, bd, data)
    elif b == 'COMPLAINT':
        oid = _create_complaint(conn, user, bd, data)
    elif b == 'ACCT':
        oid = _create_acct(conn, user, bd, data, sub)
    elif b == 'EWD':
        oid = _create_ewd(conn, user, bd, data)
    o = _get_order(conn, oid)
    return _order_dict(conn, o, True)


def _insert(conn, user, bd, b, sub, customer_id, account_id, amount_fen, fee_fen,
            status, title, payload, result=None):
    no = _no(conn, b)
    cur = conn.execute(
        'INSERT INTO p0_orders(order_no,biz_type,sub_type,customer_id,account_id,amount_fen,fee_fen,'
        'status,title,payload,result,operator_id,operator_name,branch_id,business_date,created_at,updated_at) '
        'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (no, b, sub, customer_id, account_id, amount_fen or 0, fee_fen or 0, status, title,
         json.dumps(payload or {}, ensure_ascii=False),
         json.dumps(result or {}, ensure_ascii=False),
         user['id'], user['real_name'], user['branch_id'], bd, _now(), _now()))
    oid = cur.lastrowid
    _event(conn, oid, 'CREATE', '', status, '建立业务单 %s' % no, user)
    audit(conn, user, 'P0_CREATE', 'p0_order:%s' % no, '%s %s' % (BIZ[b]['name'], title or ''))
    return oid


# ---- 1 存款证明
def _create_cert(conn, user, bd, d):
    a = get_account(conn, d.get('account_id'))
    if a['status'] != 'NORMAL':
        raise BizError('账户状态异常，不能开立存款证明')
    ctype = (d.get('cert_type') or 'TIME').upper()  # TIME 时点 / PERIOD 时段 / CREDIT 资信
    amount = money(d.get('amount'), '证明金额')
    if amount > a['balance_fen'] - a['frozen_fen']:
        raise BizError('证明金额不能超过账户可用余额（当前可用 %.2f 元）'
                       % yuan(a['balance_fen'] - a['frozen_fen']))
    copies = max(1, min(10, int(d.get('copies') or 1)))
    fee = int(round(float(param(conn, 'cert_fee', '20.00')) * 100)) * copies
    # 冻结证明金额
    conn.execute('UPDATE accounts SET frozen_fen=frozen_fen+? WHERE id=?', (amount, a['id']))
    # 收费（借客户存款 / 贷手续费收入）
    if fee:
        if a['balance_fen'] - a['frozen_fen'] < fee:
            raise BizError('可用余额不足支付证明手续费 %.2f 元' % yuan(fee))
        conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (fee, a['id']))
        tx = _txn(conn, user, bd, 'CERT_FEE', fee, a['id'], '存款证明手续费')
        post_entry(conn, user, tx, bd, '存款证明手续费',
                   [('201101', 'DEBIT', fee), ('6021', 'CREDIT', fee)])
    title = {'TIME': '时点存款证明', 'PERIOD': '时段存款证明', 'CREDIT': '资信证明'}[ctype]
    oid = _insert(conn, user, bd, 'CERT', ctype, a['customer_id'], a['id'], amount, fee, 'ISSUED',
                  '%s %.2f 元 ×%d份' % (title, yuan(amount), copies),
                  {'cert_type': ctype, 'copies': copies, 'freeze_fen': amount,
                   'period_from': d.get('period_from'), 'period_to': d.get('period_to'),
                   'purpose': d.get('purpose'), 'cert_no': 'ZM%s' % _no(conn, 'CERT')[4:]},
                  {'cert_no': 'ZM%s' % _no(conn, 'CERT')[4:]})
    _mark(conn, user, 'P0_CERT_OPEN', '开立%s %.2f 元' % (title, yuan(amount)), True,
          {'amount': yuan(amount), 'biz': 'CERT'})
    return oid


# ---- 2 通知/协定/对私CD
def _create_ncd(conn, user, bd, d, sub):
    a = get_account(conn, d.get('account_id'))
    if a['status'] != 'NORMAL':
        raise BizError('账户状态异常')
    amount = money(d.get('amount'), '存入金额') if d.get('amount') not in (None, '') else 0
    if sub == 'AGREEMENT':
        # 协定存款签约（绑定对公户，约定基本额度）
        if a['category'] != 'CORPORATE':
            raise BizError('协定存款需绑定对公结算账户')
        quota = money(d.get('quota_amount') or d.get('amount'), '协定基本额度')
        rate = float(param(conn, 'agreement_rate', '0.0115'))
        oid = _insert(conn, user, bd, 'NCD', sub, a['customer_id'], a['id'], quota, 0, 'ACTIVE',
                      '协定存款签约（基本额度 %.2f）' % yuan(quota),
                      {'quota_fen': quota, 'rate': rate, 'agreement_no': 'XD%s' % _no(conn, 'NCD')[3:]})
        _mark(conn, user, 'P0_AGREE_SIGN', '签约协定存款 额度%.2f' % yuan(quota), True, {'amount': yuan(quota)})
        return oid
    if sub not in ('NOTICE_1D', 'NOTICE_7D', 'CD_PERSONAL'):
        raise BizError('存款品种只能为 NOTICE_1D/NOTICE_7D/CD_PERSONAL/AGREEMENT')
    if a['category'] != 'PERSONAL':
        raise BizError('通知存款/对私大额存单请使用个人结算账户办理')
    if amount > a['balance_fen'] - a['frozen_fen']:
        raise BizError('活期账户可用余额不足')
    if sub == 'CD_PERSONAL':
        min_amt = int(round(float(param(conn, 'cd_personal_min', '200000.00')) * 100))
        if amount < min_amt:
            raise BizError('个人大额存单起存金额 %.2f 元' % yuan(min_amt))
        rate = float(param(conn, 'cd_personal_rate', '0.0200'))
        term_months = int(d.get('term_months') or 36)
        product = 'CD_PERSONAL'
        prefix = 'CD'
    else:
        min_amt = int(round(float(param(conn, 'notice_min', '50000.00')) * 100))
        if amount < min_amt:
            raise BizError('通知存款起存金额 %.2f 元' % yuan(min_amt))
        rate = float(param(conn, 'notice_1d_rate', '0.0080')) if sub == 'NOTICE_1D' \
            else float(param(conn, 'notice_7d_rate', '0.0135'))
        term_months = 0
        product = sub
        prefix = 'TZ'
    # 活期转定期
    conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (amount, a['id']))
    tx = _txn(conn, user, bd, 'NCD_OPEN', amount, a['id'], '开立%s' % sub)
    post_entry(conn, user, tx, bd, '开立通知/大额存单',
               [('201101', 'DEBIT', amount), ('201104', 'CREDIT', amount)])
    due = None
    if term_months:
        due = (datetime.date.fromisoformat(bd) + datetime.timedelta(days=30 * term_months)).isoformat()
    if due is None:
        # 通知存款不约定固定到期日，而 term_deposits.due_date 为 NOT NULL：给远期占位日，
        # 使其不会被误判为“已到期”，支取按通知/提前支取规则计息。
        due = (datetime.date.fromisoformat(bd) + datetime.timedelta(days=3650)).isoformat()
    cert = next_no(conn, 'term_deposits', 'cert_no', prefix, 8)
    conn.execute('INSERT INTO term_deposits(cert_no,account_id,customer_id,product,principal_fen,rate,'
                 'term_months,start_date,due_date,status,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                 (cert, a['id'], a['customer_id'], product, amount, rate, term_months, bd, due,
                  'ACTIVE', user['id'], _now()))
    oid = _insert(conn, user, bd, 'NCD', sub, a['customer_id'], a['id'], amount, 0, 'ACTIVE',
                  '%s %s 元' % ('个人大额存单' if sub == 'CD_PERSONAL' else '通知存款', yuan(amount)),
                  {'cert_no': cert, 'rate': rate, 'term_months': term_months, 'due_date': due,
                   'notify_date': None})
    _mark(conn, user, 'P0_NCD_OPEN', '开立%s %.2f' % (sub, yuan(amount)), True, {'amount': yuan(amount), 'biz': 'NCD'})
    return oid


# ---- 3 信用卡
def _create_credit(conn, user, bd, d, sub):
    if sub not in ('INSTALL', 'DISPUTE', 'LIMIT'):
        raise BizError('信用卡业务类型只能为 INSTALL/DISPUTE/LIMIT')
    card_id = d.get('card_id')
    card = None
    if card_id:
        card = conn.execute('SELECT * FROM cards WHERE id=?', (card_id,)).fetchone()
    amount = money(d.get('amount'), '账单/交易金额') if sub in ('INSTALL', 'DISPUTE') else 0
    if sub == 'INSTALL':
        periods = int(d.get('periods') or 12)
        if periods not in (3, 6, 12, 24):
            raise BizError('分期期数仅支持 3/6/12/24 期')
        fee_rate = float(param(conn, 'cc_install_fee_rate', '0.0072'))  # 每期费率
        per_principal = amount // periods
        fee_each = int(round(amount * fee_rate))
        schedule = [{'period': i + 1, 'principal': per_principal, 'fee': fee_each,
                     'total': per_principal + fee_each, 'paid': 0} for i in range(periods)]
        oid = _insert(conn, user, bd, 'CREDIT', sub, card['customer_id'] if card else None,
                      card['account_id'] if card and 'account_id' in card.keys() else None,
                      amount, fee_each * periods, 'ACTIVE',
                      '账单分期 %.2f / %d期' % (yuan(amount), periods),
                      {'periods': periods, 'fee_rate': fee_rate, 'schedule': schedule, 'paid_periods': 0})
        _mark(conn, user, 'P0_CC_INSTALL', '账单分期 %.2f %d期' % (yuan(amount), periods), True,
              {'amount': yuan(amount)})
        return oid
    if sub == 'DISPUTE':
        reason = (d.get('reason') or '').strip()
        if len(reason) < 5:
            raise BizError('请填写争议原因（至少 5 个字）与证据说明')
        oid = _insert(conn, user, bd, 'CREDIT', sub, card['customer_id'] if card else None,
                      card['account_id'] if card and 'account_id' in card.keys() else None,
                      amount, 0, 'REVIEW', '交易争议申诉 %.2f' % yuan(amount),
                      {'txn_no': d.get('txn_no'), 'reason': reason, 'evidence': d.get('evidence'),
                       'contact_phone': d.get('phone')})
        _mark(conn, user, 'P0_CC_DISPUTE', '登记争议 %.2f' % yuan(amount), True, {'amount': yuan(amount)})
        return oid
    # LIMIT 调额
    cur_limit = float(d.get('current_limit') or 0)
    new_limit = money(d.get('new_limit'), '申请额度')
    if new_limit <= int(cur_limit * 100):
        raise BizError('申请额度应高于当前额度')
    oid = _insert(conn, user, bd, 'CREDIT', sub, card['customer_id'] if card else None,
                  card['account_id'] if card and 'account_id' in card.keys() else None,
                  new_limit, 0, 'PENDING', '额度调整 %.0f→%.2f' % (cur_limit, yuan(new_limit)),
                  {'current_limit_fen': int(cur_limit * 100), 'new_limit_fen': new_limit,
                   'reason': d.get('reason'), 'income': d.get('income')})
    _mark(conn, user, 'P0_CC_LIMIT', '申请调额至 %.2f' % yuan(new_limit), True, {'amount': yuan(new_limit)})
    return oid


# ---- 4 缴费
def _create_biller(conn, user, bd, d):
    _ensure_catalog(conn)
    code = (d.get('biller_code') or '').upper()
    b = conn.execute('SELECT * FROM biller_catalog WHERE code=? AND enabled=1', (code,)).fetchone()
    if not b:
        raise BizError('请选择有效的缴费类目单位')
    amount = money(d.get('amount'), '应缴金额')
    account_id = d.get('account_id')
    if account_id:
        get_account(conn, account_id)
    oid = _insert(conn, user, bd, 'BILLER', code, d.get('customer_id'), account_id, amount,
                  b['fee_fen'] or 0, 'PENDING', '%s缴费 %.2f' % (b['name'], yuan(amount)),
                  {'biller_code': code, 'biller_name': b['name'], 'sub_account': d.get('sub_account'),
                   'bill_period': d.get('bill_period'), 'payee_account': b['payee_account']})
    _mark(conn, user, 'P0_BILLER_CREATE', '生成%s账单 %.2f' % (b['name'], yuan(amount)), True,
          {'amount': yuan(amount), 'biz': 'BILLER'})
    return oid


# ---- 5 投诉
def _create_complaint(conn, user, bd, d):
    channel = (d.get('channel') or 'COUNTER').upper()
    level = (d.get('level') or 'NORMAL').upper()
    content = (d.get('content') or '').strip()
    if len(content) < 5:
        raise BizError('请填写投诉/咨询内容（至少 5 个字）')
    title = (d.get('title') or content[:24]).strip()
    oid = _insert(conn, user, bd, 'COMPLAINT', channel, d.get('customer_id'), None, 0, 0,
                  'REGISTERED', title,
                  {'channel': channel, 'level': level, 'category': d.get('category'),
                   'content': content, 'customer_name': d.get('customer_name'),
                   'contact_phone': d.get('phone'), 'assignee': None, 'handle_note': None,
                   'satisfaction': None})
    _mark(conn, user, 'P0_CMP_REGISTER', '登记工单：%s' % title, True)
    return oid


# ---- 6 账户变更/销户
def _create_acct(conn, user, bd, d, sub):
    a = get_account(conn, d.get('account_id'))
    if sub == 'INFO':
        before = {k: a[k] for k in ('account_no', 'status') if k in a.keys()}
        cust = conn.execute('SELECT * FROM customers WHERE id=?', (a['customer_id'],)).fetchone()
        if cust:
            for k in ('phone', 'address', 'id_no'):
                if k in cust.keys():
                    before[k] = cust[k]
        after = {'phone': d.get('phone'), 'address': d.get('address'),
                 'id_no': d.get('id_no'), 'email': d.get('email')}
        oid = _insert(conn, user, bd, 'ACCT', sub, a['customer_id'], a['id'], 0, 0, 'PENDING',
                      '账户信息变更申请 %s' % a['account_no'], {'before': before, 'after': after})
        _mark(conn, user, 'P0_ACCT_INFO', '提交信息变更 %s' % a['account_no'], True)
        return oid
    if sub == 'CLOSE':
        # 销户前检查（教学提示，不强制阻断余额，余额走结转）
        cards = 0
        try:
            cards = conn.execute('SELECT COUNT(*) c FROM cards WHERE account_id=? AND status="ACTIVE"',
                                 (a['id'],)).fetchone()['c']
        except Exception:
            cards = 0
        warns = []
        if cards:
            warns.append('名下仍有 %d 张有效银行卡，应先销卡/解绑' % cards)
        if a['frozen_fen']:
            warns.append('账户存在冻结金额 %.2f 元' % yuan(a['frozen_fen']))
        oid = _insert(conn, user, bd, 'ACCT', sub, a['customer_id'], a['id'],
                      a['balance_fen'], 0, 'PENDING', '销户申请 %s' % a['account_no'],
                      {'balance_fen': a['balance_fen'], 'warns': warns,
                       'transfer_account_id': d.get('transfer_account_id'), 'authorized': False})
        _mark(conn, user, 'P0_ACCT_CLOSE_APPLY', '提交销户申请 %s' % a['account_no'], True)
        return oid
    raise BizError('账户业务类型只能为 INFO/CLOSE')


# ---- 7 个人定期提前支取（试算单）
def _create_ewd(conn, user, bd, d):
    tid = d.get('term_id')
    t = conn.execute('SELECT * FROM term_deposits WHERE id=?', (tid,)).fetchone()
    if not t:
        raise BizError('定期存单不存在')
    if t['status'] == 'CLOSED':
        raise BizError('该存单已销户')
    remain = t['principal_fen'] - (t['withdrawn_fen'] or 0)
    amount = money(d.get('amount') or yuan(remain), '支取金额')
    if amount > remain:
        raise BizError('支取金额超过剩余本金 %.2f 元' % yuan(remain))
    days = max(1, (datetime.date.fromisoformat(bd) - datetime.date.fromisoformat(t['start_date'])).days)
    matured = bd >= (t['due_date'] or '9999')
    if matured and amount == remain:
        interest = int(round(amount * (t['rate'] or 0) * (t['term_months'] or 12) / 12.0))
        rate_used = t['rate']
        mode = '到期支取'
    else:
        rate_used = float(param(conn, 'early_withdraw_rate', '0.0035'))
        interest = int(round(amount * rate_used * days / 360.0))
        mode = '提前/部分支取（按活期利率 %.4f）' % rate_used
    oid = _insert(conn, user, bd, 'EWD', 'EARLY', t['customer_id'], t['account_id'], amount, 0,
                  'DRAFT', '定期提前支取试算 %s' % t['cert_no'],
                  {'term_id': t['id'], 'cert_no': t['cert_no'], 'days': days, 'interest_fen': interest,
                   'rate_used': rate_used, 'mode': mode, 'remain_fen': remain})
    return oid


# ================================================================ 推进动作
def act_order(conn, user, oid, data):
    _require_writer(user)
    o = _get_order(conn, oid)
    act = (data.get('act') or '').upper()
    bd = require_open_day(conn, user) if _money_action(o, act) else _bd(conn, user)
    handler = {
        'CERT': _act_cert, 'NCD': _act_ncd, 'CREDIT': _act_credit, 'BILLER': _act_biller,
        'COMPLAINT': _act_complaint, 'ACCT': _act_acct, 'EWD': _act_ewd,
    }[o['biz_type']]
    handler(conn, user, o, act, data, bd)
    o = _get_order(conn, oid)
    return _order_dict(conn, o, True)


def _money_action(o, act):
    if o['biz_type'] in ('CERT', 'BILLER', 'EWD'):
        return act in ('RETURN', 'PAY', 'WD')
    if o['biz_type'] == 'NCD':
        return act in ('WD',)
    if o['biz_type'] == 'CREDIT':
        return act == 'PAY_INSTALL'
    if o['biz_type'] == 'ACCT':
        return act in ('SETTLE', 'CLOSE')
    return False


def _update(conn, oid, status=None, payload=None, result=None, title=None):
    sets, args = [], []
    if status:
        sets.append('status=?'); args.append(status)
    if payload is not None:
        sets.append('payload=?'); args.append(json.dumps(payload, ensure_ascii=False))
    if result is not None:
        sets.append('result=?'); args.append(json.dumps(result, ensure_ascii=False))
    if title:
        sets.append('title=?'); args.append(title)
    sets.append('updated_at=?'); args.append(_now())
    args.append(oid)
    conn.execute('UPDATE p0_orders SET %s WHERE id=?' % ','.join(sets), args)


def _act_cert(conn, user, o, act, d, bd):
    if act != 'RETURN' or o['status'] != 'ISSUED':
        raise BizError('当前状态不允许该操作')
    p = _j(o['payload'])
    conn.execute('UPDATE accounts SET frozen_fen=MAX(0,frozen_fen-?) WHERE id=?',
                 (p.get('freeze_fen') or o['amount_fen'], o['account_id']))
    _update(conn, o['id'], 'CLOSED', result={'returned_at': _now()})
    _event(conn, o['id'], 'RETURN', 'ISSUED', 'CLOSED', '证明交回，冻结解除', user)
    _mark(conn, user, 'P0_CERT_RETURN', '交回存款证明并解冻', True)
    audit(conn, user, 'P0_CERT_RETURN', 'p0_order:%s' % o['order_no'], '')


def _term_withdraw(conn, user, bd, t, amount, notice_rate=None):
    """定期/通知/CD 支取的统一资金与分录处理，返回 (利息, 状态)。

    notice_rate：通知存款已按约通知并到通知日支取时使用的通知利率；其余提前支取按活期。
    """
    remain = t['principal_fen'] - (t['withdrawn_fen'] or 0)
    if amount > remain:
        raise BizError('支取金额超过剩余本金')
    a = get_account(conn, t['account_id'])
    days = max(1, (datetime.date.fromisoformat(bd) - datetime.date.fromisoformat(t['start_date'])).days)
    matured = t['due_date'] and bd >= t['due_date']
    if matured and amount == remain and t['term_months']:
        interest = int(round(amount * (t['rate'] or 0) * t['term_months'] / 12.0))
    else:
        rate = notice_rate if notice_rate is not None else float(param(conn, 'early_withdraw_rate', '0.0035'))
        interest = int(round(amount * rate * days / 360.0))
    conn.execute('UPDATE accounts SET balance_fen=balance_fen+? WHERE id=?', (amount + interest, a['id']))
    tx = _txn(conn, user, bd, 'TERM_WD_V24', amount, a['id'], '支取定期/通知/CD %s' % t['cert_no'])
    lines = [('201104', 'DEBIT', amount), ('201101', 'CREDIT', amount)]
    if interest:
        lines += [('6511', 'DEBIT', interest), ('201101', 'CREDIT', interest)]
    post_entry(conn, user, tx, bd, '支取存款 %s' % t['cert_no'], lines)
    new_wd = (t['withdrawn_fen'] or 0) + amount
    status = 'CLOSED' if new_wd >= t['principal_fen'] else 'PARTIAL'
    conn.execute('UPDATE term_deposits SET withdrawn_fen=?, interest_fen=interest_fen+?, status=?, closed_at=? WHERE id=?',
                 (new_wd, interest, status, _now() if status == 'CLOSED' else None, t['id']))
    return interest, status


def _act_ncd(conn, user, o, act, d, bd):
    p = _j(o['payload'])
    if act == 'NOTIFY':
        if o['status'] != 'ACTIVE' or o['sub_type'] not in ('NOTICE_1D', 'NOTICE_7D'):
            raise BizError('仅通知存款可办理通知预约')
        days = 1 if o['sub_type'] == 'NOTICE_1D' else 7
        nd = (datetime.date.fromisoformat(bd) + datetime.timedelta(days=days)).isoformat()
        p['notify_date'] = nd
        _update(conn, o['id'], payload=p)
        _event(conn, o['id'], 'NOTIFY', 'ACTIVE', 'ACTIVE', '预约 %s 支取' % nd, user)
        _mark(conn, user, 'P0_NCD_NOTIFY', '通知预约 %s' % nd, True)
        return
    if act == 'TERMINATE':
        if o['sub_type'] != 'AGREEMENT' or o['status'] != 'ACTIVE':
            raise BizError('仅生效中的协定存款可解约')
        _update(conn, o['id'], 'CLOSED', result={'terminated_at': _now()})
        _event(conn, o['id'], 'TERMINATE', 'ACTIVE', 'CLOSED', '协定存款解约', user)
        _mark(conn, user, 'P0_AGREE_TERM', '解除协定存款', True)
        return
    if act == 'WD':
        if o['status'] != 'ACTIVE':
            raise BizError('该单据不可支取')
        cert = p.get('cert_no')
        t = conn.execute('SELECT * FROM term_deposits WHERE cert_no=?', (cert,)).fetchone()
        if not t:
            raise BizError('关联存单不存在')
        amount = money(d.get('amount') or yuan(t['principal_fen'] - (t['withdrawn_fen'] or 0)), '支取金额')
        nr = None
        if o['sub_type'] in ('NOTICE_1D', 'NOTICE_7D'):
            cand = float(param(conn, 'notice_1d_rate', '0.0080')) if o['sub_type'] == 'NOTICE_1D' \
                else float(param(conn, 'notice_7d_rate', '0.0135'))
            nd = p.get('notify_date')
            if nd and bd >= nd:
                nr = cand  # 已按规定通知且到达通知日，按通知品种利率计息
        interest, tstatus = _term_withdraw(conn, user, bd, t, amount, nr)
        _update(conn, o['id'], 'CLOSED' if tstatus == 'CLOSED' else 'ACTIVE',
                result={'this_interest_fen': interest, 'term_status': tstatus})
        _event(conn, o['id'], 'WD', 'ACTIVE', o['status'], '支取 %.2f 息 %.2f' % (yuan(amount), yuan(interest)), user)
        _mark(conn, user, 'P0_NCD_WD', '支取 %.2f 息 %.2f' % (yuan(amount), yuan(interest)), True,
              {'amount': yuan(amount)})
        return
    raise BizError('不支持的动作')


def _act_credit(conn, user, o, act, d, bd):
    p = _j(o['payload'])
    if o['sub_type'] == 'INSTALL' and act == 'PAY_INSTALL':
        if o['status'] != 'ACTIVE':
            raise BizError('分期单状态异常')
        idx = p.get('paid_periods', 0)
        sched = p.get('schedule') or []
        if idx >= len(sched):
            raise BizError('分期已全部还清')
        row = sched[idx]
        pay = int(row['total'])
        a = get_account(conn, o['account_id']) if o['account_id'] else None
        if a:
            if a['balance_fen'] - a['frozen_fen'] < pay:
                raise BizError('账户余额不足偿还本期分期 %.2f' % yuan(pay))
            conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (pay, a['id']))
            tx = _txn(conn, user, bd, 'CC_INSTALL_PAY', pay, a['id'], '信用卡分期第%d期' % (idx + 1))
            post_entry(conn, user, tx, bd, '信用卡分期还款',
                       [('201101', 'DEBIT', pay), ('201103', 'CREDIT', int(row['principal'])),
                        ('6021', 'CREDIT', int(row['fee']))])
        row['paid'] = 1
        p['paid_periods'] = idx + 1
        done = p['paid_periods'] >= p['periods']
        _update(conn, o['id'], 'CLOSED' if done else 'ACTIVE', payload=p,
                result={'paid_periods': p['paid_periods'], 'last_pay_fen': pay})
        _event(conn, o['id'], 'PAY_INSTALL', 'ACTIVE', o['status'], '偿还第%d期 %.2f' % (idx + 1, yuan(pay)), user)
        _mark(conn, user, 'P0_CC_PAY', '还分期第%d期' % (idx + 1), True, {'amount': yuan(pay)})
        return
    if o['sub_type'] == 'DISPUTE' and act == 'RESOLVE':
        if o['status'] != 'REVIEW':
            raise BizError('争议单不在处理中')
        result_kind = (d.get('result_kind') or 'CHARGEBACK').upper()  # CHARGEBACK 拒付退回 / REJECT 驳回
        note = (d.get('note') or '').strip()
        _update(conn, o['id'], 'RESOLVED', result={'result_kind': result_kind, 'note': note,
                                                   'resolved_at': _now()})
        _event(conn, o['id'], 'RESOLVE', 'REVIEW', 'RESOLVED', '%s %s' % (result_kind, note), user)
        _mark(conn, user, 'P0_CC_RESOLVE', '争议处理 %s' % result_kind, True)
        return
    if o['sub_type'] == 'LIMIT' and act in ('APPROVE', 'REJECT'):
        if o['status'] != 'PENDING':
            raise BizError('申请已审批')
        if act == 'APPROVE':
            new_limit = p.get('new_limit_fen')
            # 若存在 cards 表且有额度列，尝试同步（列名不确定时静默跳过）
            try:
                cols = {r[1] for r in conn.execute('PRAGMA table_info(cards)').fetchall()}
                if o['account_id'] and 'limit_fen' in cols:
                    conn.execute('UPDATE cards SET limit_fen=? WHERE account_id=?', (new_limit, o['account_id']))
            except Exception:
                pass
            _update(conn, o['id'], 'APPROVED', result={'approved_limit_fen': new_limit})
            _event(conn, o['id'], 'APPROVE', 'PENDING', 'APPROVED', '同意调额', user)
            _mark(conn, user, 'P0_CC_APPROVE', '批准调额 %.2f' % yuan(new_limit), True)
        else:
            _update(conn, o['id'], 'REJECTED', result={'reason': d.get('note')})
            _event(conn, o['id'], 'REJECT', 'PENDING', 'REJECTED', '驳回', user)
        return
    raise BizError('当前状态不允许该操作')


def _act_biller(conn, user, o, act, d, bd):
    if act != 'PAY' or o['status'] != 'PENDING':
        raise BizError('当前账单不可缴费')
    p = _j(o['payload'])
    total = o['amount_fen'] + (o['fee_fen'] or 0)
    a = get_account(conn, o['account_id']) if o['account_id'] else None
    if not a:
        raise BizError('请选择扣款账户')
    if a['balance_fen'] - a['frozen_fen'] < total:
        raise BizError('账户余额不足（应缴 %.2f 元）' % yuan(total))
    conn.execute('UPDATE accounts SET balance_fen=balance_fen-? WHERE id=?', (total, a['id']))
    tx = _txn(conn, user, bd, 'BILLER_PAY', o['amount_fen'], a['id'], '%s缴费 %s' % (p.get('biller_name'), p.get('sub_account')))
    lines = [('201101', 'DEBIT', total), ('2021', 'CREDIT', o['amount_fen'])]
    if o['fee_fen']:
        lines.append(('6021', 'CREDIT', o['fee_fen']))
    post_entry(conn, user, tx, bd, '便民缴费销账', lines)
    voucher = 'JF%s' % _no(conn, 'BILLER')[2:]
    _update(conn, o['id'], 'PAID', result={'voucher_no': voucher, 'paid_at': _now(), 'txn_id': tx})
    _event(conn, o['id'], 'PAY', 'PENDING', 'PAID', '销账凭证 %s' % voucher, user)
    _mark(conn, user, 'P0_BILLER_PAY', '缴费 %.2f 凭证%s' % (yuan(o['amount_fen']), voucher), True,
          {'amount': yuan(o['amount_fen']), 'biz': 'BILLER'})


def _act_complaint(conn, user, o, act, d, bd):
    p = _j(o['payload'])
    if act == 'ASSIGN' and o['status'] == 'REGISTERED':
        p['assignee'] = d.get('assignee') or '大堂经理'
        p['assign_note'] = d.get('note')
        _update(conn, o['id'], 'PROCESSING', payload=p)
        _event(conn, o['id'], 'ASSIGN', 'REGISTERED', 'PROCESSING', '分派给 %s' % p['assignee'], user)
        _mark(conn, user, 'P0_CMP_ASSIGN', '分派工单', True)
    elif act == 'HANDLE' and o['status'] == 'PROCESSING':
        note = (d.get('handle_note') or '').strip()
        if len(note) < 4:
            raise BizError('请填写处理措施与结果')
        p['handle_note'] = note
        _update(conn, o['id'], 'RESOLVED', payload=p)
        _event(conn, o['id'], 'HANDLE', 'PROCESSING', 'RESOLVED', note[:120], user)
        _mark(conn, user, 'P0_CMP_HANDLE', '处理工单并给出方案', True)
    elif act == 'VISIT' and o['status'] == 'RESOLVED':
        sat = int(d.get('satisfaction') or 5)
        sat = max(1, min(5, sat))
        p['satisfaction'] = sat
        _update(conn, o['id'], 'CLOSED', payload=p, result={'closed_at': _now(), 'satisfaction': sat})
        _event(conn, o['id'], 'VISIT', 'RESOLVED', 'CLOSED', '回访满意度 %d/5' % sat, user)
        _mark(conn, user, 'P0_CMP_VISIT', '回访归档 满意度%d' % sat, True)
    else:
        raise BizError('当前状态不允许该操作')


def _act_acct(conn, user, o, act, d, bd):
    p = _j(o['payload'])
    if o['sub_type'] == 'INFO':
        if act == 'AUDIT' and o['status'] == 'PENDING':
            after = p.get('after') or {}
            a = get_account(conn, o['account_id'])
            cust = conn.execute('SELECT * FROM customers WHERE id=?', (a['customer_id'],)).fetchone()
            if cust:
                for f in ('phone', 'address', 'id_no', 'email'):
                    if after.get(f):
                        _set_customer_field(conn, cust['id'], f, after[f])
            _update(conn, o['id'], 'APPROVED', result={'changed': after, 'audited_at': _now()})
            _event(conn, o['id'], 'AUDIT', 'PENDING', 'APPROVED', '变更审核通过', user)
            _mark(conn, user, 'P0_ACCT_AUDIT', '审核通过信息变更', True)
        elif act == 'REJECT':
            _update(conn, o['id'], 'REJECTED', result={'reason': d.get('note')})
            _event(conn, o['id'], 'REJECT', 'PENDING', 'REJECTED', '驳回', user)
        else:
            raise BizError('当前状态不允许该操作')
        return
    # CLOSE 销户
    a = get_account(conn, o['account_id'])
    if act == 'SETTLE':
        if o['status'] not in ('PENDING', 'SETTLED'):
            raise BizError('当前状态不允许结转')
        bal = a['balance_fen']
        target_id = d.get('transfer_account_id') or p.get('transfer_account_id')
        if bal > 0:
            if not target_id:
                raise BizError('账户仍有余额 %.2f 元，请指定余额转入账户' % yuan(bal))
            target = get_account(conn, target_id)
            conn.execute('UPDATE accounts SET balance_fen=0 WHERE id=?', (a['id'],))
            conn.execute('UPDATE accounts SET balance_fen=balance_fen+? WHERE id=?', (bal, target['id']))
            tx = _txn(conn, user, bd, 'ACCT_CLOSE_SETTLE', bal, a['id'], '销户余额结转至 %s' % target['account_no'], target['id'])
            post_entry(conn, user, tx, bd, '销户余额结转',
                       [('201101', 'DEBIT', bal), ('201101', 'CREDIT', bal)])
        p['transfer_account_id'] = target_id
        p['settled_fen'] = bal
        _update(conn, o['id'], 'SETTLED', payload=p)
        _event(conn, o['id'], 'SETTLE', o['status'], 'SETTLED', '余额 %.2f 已结转' % yuan(bal), user)
        _mark(conn, user, 'P0_ACCT_SETTLE', '销户余额结转 %.2f' % yuan(bal), True, {'amount': yuan(bal)})
    elif act == 'CLOSE':
        if o['status'] not in ('SETTLED', 'PENDING'):
            raise BizError('当前状态不允许销户')
        if a['balance_fen'] and a['balance_fen'] > 0:
            raise BizError('账户仍有余额，请先做余额结转')
        if a['frozen_fen']:
            raise BizError('账户存在冻结金额，不能销户')
        conn.execute("UPDATE accounts SET status='CLOSED' WHERE id=?", (a['id'],))
        _update(conn, o['id'], 'CLOSED', result={'closed_at': _now(), 'account_no': a['account_no']})
        _event(conn, o['id'], 'CLOSE', o['status'], 'CLOSED', '账户正式销户', user)
        _mark(conn, user, 'P0_ACCT_CLOSE', '正式销户 %s' % a['account_no'], True)
        audit(conn, user, 'ACCT_CLOSE', 'account:%s' % a['account_no'], '')
    else:
        raise BizError('不支持的动作')


def _act_ewd(conn, user, o, act, d, bd):
    if act != 'WD' or o['status'] != 'DRAFT':
        raise BizError('请在试算单上确认支取')
    p = _j(o['payload'])
    t = conn.execute('SELECT * FROM term_deposits WHERE id=?', (p.get('term_id'),)).fetchone()
    amount = p.get('remain_fen') or o['amount_fen']
    interest, tstatus = _term_withdraw(conn, user, bd, t, amount)
    _update(conn, o['id'], 'CLOSED', result={'interest_fen': interest, 'term_status': tstatus,
                                             'paid_at': _now()})
    _event(conn, o['id'], 'WD', 'DRAFT', 'CLOSED', '提前支取 息 %.2f' % yuan(interest), user)
    _mark(conn, user, 'P0_EWD_WD', '个人定期提前支取 息%.2f' % yuan(interest), True,
          {'amount': yuan(amount), 'biz': 'EWD'})


# ================================================================ 查询
def list_orders(conn, user, q):
    q = q or {}
    biz = (q.get('biz_type') or '').upper()
    status = (q.get('status') or '').upper()
    # 仅教师/管理员可看全部经办单据；学生始终只能看本人，不信任前端传入的 all
    all_view = user['role'] in ('TEACHER', 'ADMIN')
    where, args = [], []
    if biz:
        where.append('biz_type=?'); args.append(biz)
    if status:
        where.append('status=?'); args.append(status)
    if not all_view:
        where.append('operator_id=?'); args.append(user['id'])
    w = ('WHERE ' + ' AND '.join(where)) if where else ''
    try:
        size = min(200, int(q.get('size') or 50))
        page = max(1, int(q.get('page') or 1))
    except Exception:
        size, page = 50, 1
    total = conn.execute('SELECT COUNT(*) c FROM p0_orders ' + w, args).fetchone()['c']
    rows = conn.execute('SELECT * FROM p0_orders ' + w + ' ORDER BY id DESC LIMIT ? OFFSET ?',
                        args + [size, (page - 1) * size]).fetchall()
    return {'total': total, 'page': page, 'size': size,
            'items': [_order_dict(conn, r) for r in rows]}


def catalog(conn):
    _ensure_catalog(conn)
    rows = conn.execute('SELECT * FROM biller_catalog WHERE enabled=1 ORDER BY sort,id').fetchall()
    return {'items': [dict(r) for r in rows]}


def my_terms(conn, user):
    """供提前支取/通知支取选择的个人定期存单。"""
    rows = conn.execute(
        "SELECT t.*, c.name customer_name, a.account_no FROM term_deposits t "
        "LEFT JOIN customers c ON c.id=t.customer_id LEFT JOIN accounts a ON a.id=t.account_id "
        "WHERE t.status!='CLOSED' AND (a.category='PERSONAL' OR t.product IN "
        "('NOTICE_1D','NOTICE_7D','CD_PERSONAL','PERSONAL_TERM')) ORDER BY t.id DESC LIMIT 100").fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['principal'] = yuan(r['principal_fen'])
        d['remain'] = yuan(r['principal_fen'] - (r['withdrawn_fen'] or 0))
        items.append(d)
    return {'items': items}


def meta(conn, user):
    _ensure_catalog(conn)
    return {'biz': [{'key': k, 'name': v['name'], 'icon': v['icon']} for k, v in BIZ.items()],
            'catalog': catalog(conn)['items'],
            'params': {
                'cert_fee': param(conn, 'cert_fee', '20.00'),
                'cd_personal_min': param(conn, 'cd_personal_min', '200000.00'),
                'cd_personal_rate': param(conn, 'cd_personal_rate', '0.0200'),
                'notice_min': param(conn, 'notice_min', '50000.00'),
                'notice_1d_rate': param(conn, 'notice_1d_rate', '0.0080'),
                'notice_7d_rate': param(conn, 'notice_7d_rate', '0.0135'),
                'agreement_rate': param(conn, 'agreement_rate', '0.0115'),
                'early_withdraw_rate': param(conn, 'early_withdraw_rate', '0.0035'),
                'cc_install_fee_rate': param(conn, 'cc_install_fee_rate', '0.0072'),
            }}


# ================================================================ 路由
def route_p0(method, pattern):
    import re
    def deco(fn):
        ROUTES_P0.append((method, re.compile('^' + pattern + '$'), fn))
        return fn
    return deco


class _Q:
    pass


def _q(ctx):
    out = {}
    for k, v in (ctx.query or {}).items():
        out[k] = v[0] if isinstance(v, list) and v else v
    if ctx.body:
        out.update(ctx.body)
    return out


@route_p0('GET', r'/api/v24/p0/meta')
def _r_meta_get(ctx):
    return meta(ctx.conn, ctx.user)


@route_p0('POST', r'/api/v24/p0/meta')
def _r_meta_post(ctx):
    return meta(ctx.conn, ctx.user)


@route_p0('GET', r'/api/v24/p0/catalog')
def _r_cat_get(ctx):
    return catalog(ctx.conn)


@route_p0('GET', r'/api/v24/p0/terms')
def _r_terms_get(ctx):
    return my_terms(ctx.conn, ctx.user)


@route_p0('POST', r'/api/v24/p0/terms')
def _r_terms_post(ctx):
    return my_terms(ctx.conn, ctx.user)


@route_p0('GET', r'/api/v24/p0/list')
def _r_list_get(ctx):
    return list_orders(ctx.conn, ctx.user, _q(ctx))


@route_p0('POST', r'/api/v24/p0/list')
def _r_list_post(ctx):
    return list_orders(ctx.conn, ctx.user, _q(ctx))


@route_p0('GET', r'/api/v24/p0/detail/(\d+)')
def _r_detail_get(ctx, oid):
    return _order_dict(ctx.conn, _get_order(ctx.conn, int(oid)), True)


@route_p0('POST', r'/api/v24/p0/detail')
def _r_detail_post(ctx):
    return _order_dict(ctx.conn, _get_order(ctx.conn, int(ctx.body.get('id'))), True)


@route_p0('POST', r'/api/v24/p0/create')
def _r_create(ctx):
    return create_order(ctx.conn, ctx.user, ctx.body or {})


@route_p0('POST', r'/api/v24/p0/act/(\d+)')
def _r_act_id(ctx, oid):
    return act_order(ctx.conn, ctx.user, int(oid), ctx.body or {})


@route_p0('POST', r'/api/v24/p0/act')
def _r_act_body(ctx):
    return act_order(ctx.conn, ctx.user, int(ctx.body.get('id')), ctx.body or {})


def register(routes):
    for m, rx, fn in ROUTES_P0:
        routes.append((m, rx, fn))
