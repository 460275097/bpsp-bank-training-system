# -*- coding: utf-8 -*-
"""HTTP 路由：统一 JSON、权限、错误码。"""
import json
import os
import re
import urllib.parse

from . import db, engine, market, loan, compliance, trade, ops, teach as teach_mod, settle, retail, classroom, reports, gl, risk, tenant
from . import voucher_mgmt
from . import exam_v24
from . import p0_v24
from . import core as core_mod
from .core import (SESSIONS, BizError, audit, can, get_user, login, logout, money, oplog,
                   param, perms_of, require, today, yuan, branch_day)

ROUTES = []


def route(method, pattern):
    def deco(fn):
        ROUTES.append((method, re.compile('^' + pattern + '$'), fn))
        return fn
    return deco


class Ctx:
    def __init__(self, conn, user, query, body, ip):
        self.conn = conn
        self.user = user
        self.query = query
        self.body = body or {}
        self.ip = ip

    def q(self, key, default=''):
        return self.query.get(key, [default])[0]


# ---------------------------------------------------------------- v2.3 教师写操作硬隔离
# 教师定位 = 教学组织 + 学情评价 + 只读业务监控 + 受控的课堂批量演示；
# 不得办理学生岗位的单笔客户/柜面业务。采用“默认拒绝 + 显式白名单”，仅对 TEACHER 生效；
# 学生(STUDENT)与管理员(ADMIN)不受此守卫影响，仍走各模块原有 require 权限体系。
_TEACHER_WRITE_ALLOW = [
    r'^/api/logout$', r'^/api/change-password$',
    r'^/api/teaching/mode$', r'^/api/day/open$',
    # —— 教学组织与学情评价（教师本职）——
    r'^/api/tasks$', r'^/api/tasks/assign$',
    r'^/api/tasks/\d+/publish$', r'^/api/tasks/\d+/update$',
    r'^/api/score/adjust$', r'^/api/makeup/\d+/allow/\d+$',
    r'^/api/class/create$', r'^/api/class/\d+/import$',
    r'^/api/class/\d+/remove/\d+$', r'^/api/class/\d+/attendance$',
    r'^/api/quiz/questions$', r'^/api/quiz/create$', r'^/api/contest/create$',
    r'^/api/reports/snapshots$', r'^/api/market/import$',
    # —— 课堂演示级批量 / 中后台动作（前端带“教学 · ”标识与二次确认）——
    r'^/api/loans/cob$', r'^/api/loans/provision$',
    r'^/api/interest/demand$', r'^/api/interest/fixed$',
    r'^/api/recon/cash$', r'^/api/recon/deposit$',
    r'^/api/clearing/\d+/clear$', r'^/api/clearing/items/\d+/return$',
    r'^/api/settle/\d+/clear$', r'^/api/settle/\d+/refund$',
    r'^/api/gl/opening$', r'^/api/gl/lock$', r'^/api/dayend/close$',
    # —— v2.3 补充：教学模块写操作（开课包 / 成绩权重 / 学习已读 / 题库导入映射 / 实操评分 / 全景浏览埋点）——
    r'^/api/v19/packs/apply$', r'^/api/v19/gradebook/weights$', r'^/api/v19/learn/read$',
    r'^/api/v17/quiz/questions/import$', r'^/api/v17/quiz/map$', r'^/api/v17/practical/grade$',
    r'^/api/v18/panorama/view$',
    # —— v2.4 题库与考试增强（教师教学写：题库文件解析 / 整卷存档 / 线下录分 / 主观题批阅 / 考试设置）——
    r'^/api/v24/quiz/parse-file$', r'^/api/v24/exam/',
    # —— v2.5 多机同步与教学强管控（教师管控中心 + 学生机本机同步向导/考试）——
    r'^/api/sync/admin/', r'^/api/sync/local/',
]
_TEACHER_WRITE_ALLOW_RX = [re.compile(p) for p in _TEACHER_WRITE_ALLOW]
_TEACHER_BLOCK_MSG = (
    '教师账号用于教学组织、学情评价与业务监控（只读），不能办理学生岗位的柜面/客户业务'
    '（如存取款、贷款申请与还款、票据签发贴现、信用卡消费还款、结算签发、定期、代扣、代发、'
    '现金与凭证交接、KYC/AML 单笔审核，以及学生测验/作业提交等）。请改用对应学生岗位账号体验：'
    'teller01/teller02 柜员、loan01 客户经理、chief01 会计主管、risk01 风险经理、stu2201001 学生，'
    '密码均为 Bank@123；日终关账、COB、计提、对账、清算、总账锁定等课堂批量演示，'
    '仍可使用本页带“教学”标识的按钮。')


def teacher_write_guard(method, path, user):
    if not user or method not in ('POST', 'PUT', 'DELETE', 'PATCH'):
        return
    if str(user['role'] or '').upper() != 'TEACHER':
        return
    if not path.startswith('/api/'):
        return
    for rx in _TEACHER_WRITE_ALLOW_RX:
        if rx.match(path):
            return
    raise BizError(_TEACHER_BLOCK_MSG, 'TEACHER_WRITE_BLOCKED', 403)


def dispatch(conn, method, path, query, body, ip, token):
    # v2.5 学生机设备同步 API：使用 device_token 独立鉴权，不走用户会话
    if path.startswith('/api/sync/dv/'):
        from . import sync_center
        return sync_center.device_dispatch(conn, method, path, query, body, ip, token)
    for m, rx, fn in ROUTES:
        if m != method:
            continue
        mt = rx.match(path)
        if not mt:
            continue
        user = None
        # v2.5 学生机首次激活向导：设备级接口，凭激活码+学生密码鉴权，允许未登录访问
        public_paths = ('/api/login', '/api/tenants/public', '/api/ping',
                        '/api/sync/local/state', '/api/sync/local/activate')
        if path not in public_paths:
            user = get_user(token)
            if not user:
                raise BizError('登录已失效，请重新登录', 'UNAUTHENTICATED', 401)
        else:
            if body.get('must_change_pw'):
                pass
        ctx = Ctx(conn, user, query, body, ip)
        teacher_write_guard(method, path, user)
        return fn(ctx, *mt.groups())
    raise BizError('接口不存在：%s' % path, 'NOT_FOUND', 404)


# ---------------------------------------------------------------- 认证
@route('POST', r'/api/login')
def api_login(ctx):
    username = (ctx.body.get('username') or '').strip()
    password = ctx.body.get('password') or ''
    if not username or not password:
        raise BizError('请输入账号和密码')
    db_path, ten = tenant.resolve(ctx.conn, ctx.body.get('tenant') or '')
    token, u = login(username, password, ctx.ip, db_path=db_path)
    tconn = db.connect(db_path) if db_path else ctx.conn
    try:
        user = public_user(tconn, u)
    finally:
        if db_path:
            tconn.close()
    user['tenant'] = (ten or {}).get('code') or 'PUBLIC'
    user['tenant_name'] = (ten or {}).get('name') or '公共演示环境'
    return {'token': token, 'user': user}


@route('POST', r'/api/logout')
def api_logout(ctx):
    logout(ctx.body.get('token') or '')
    return {'ok': True}


def public_user(conn, u):
    bd, status = branch_day(conn, u['branch_id']) if u['branch_id'] else (today(), 'CLOSED')
    inst = conn.execute('SELECT * FROM institutions WHERE id=?', (u['branch_id'],)).fetchone() if u['branch_id'] else None
    role = conn.execute('SELECT name, scope FROM roles WHERE code=?', (u['role'],)).fetchone()
    return {'id': u['id'], 'username': u['username'], 'real_name': u['real_name'], 'role': u['role'],
            'role_name': role['name'] if role else u['role'],
            'scope': role['scope'] if role else '',
            'teller_no': u['teller_no'], 'branch_id': u['branch_id'],
            'branch_name': inst['name'] if inst else '总行',
            'must_change_pw': bool(u['must_change_pw']),
            'permissions': sorted(perms_of(conn, u['role'])),
            'business_date': bd, 'day_status': status}


@route('GET', r'/api/me')
def api_me(ctx):
    return public_user(ctx.conn, ctx.user)


@route('POST', r'/api/change-password')
def api_change_pw(ctx):
    old = ctx.body.get('old_password') or ''
    new = ctx.body.get('new_password') or ''
    if len(new) < 8:
        raise BizError('新密码至少 8 位', 'WEAK_PASSWORD')
    h, _ = db.hash_password(old, ctx.user['salt'])
    if h != ctx.user['password_hash']:
        raise BizError('原密码不正确', 'WRONG_PASSWORD')
    nh, salt = db.hash_password(new)
    ctx.conn.execute('UPDATE users SET password_hash=?, salt=?, must_change_pw=0 WHERE id=?',
                     (nh, salt, ctx.user['id']))
    audit(ctx.conn, ctx.user, 'PASSWORD_CHANGE', 'user:%s' % ctx.user['username'], '')
    return {'ok': True, 'message': '密码修改成功'}


# ---------------------------------------------------------------- 首页
@route('GET', r'/api/dashboard')
def api_dashboard(ctx):
    conn, u = ctx.conn, ctx.user
    out = {'role': u['role'], 'role_name': None, 'cards': [], 'recent_ops': [], 'tasks': [], 'announcements': [
        '本系统为教学仿真环境，所有客户、账号、卡号均为虚构数据，不接入真实银行系统。']}
    role = conn.execute('SELECT name FROM roles WHERE code=?', (u['role'],)).fetchone()
    out['role_name'] = role['name'] if role else u['role']
    if u['role'] in ('TEACHER', 'ADMIN'):
        students = conn.execute("SELECT COUNT(*) c FROM users WHERE role NOT IN ('TEACHER','ADMIN')").fetchone()['c']
        assign = conn.execute("SELECT COUNT(*) c, SUM(CASE WHEN status='SCORED' THEN 1 ELSE 0 END) s "
                              "FROM task_assignments").fetchone()
        # v2.1 口径修正：均分只统计“已提交/已评分”任务；进行中任务的步骤分单独成卡，
        # 避免学生仅完成 1/3 步骤时的 30 分被并入总均分造成“平均分 65”式误读。
        avg = conn.execute("SELECT AVG(score) a FROM task_assignments "
                           "WHERE score IS NOT NULL AND status IN ('SUBMITTED','SCORED')").fetchone()['a']
        done = conn.execute("SELECT COUNT(*) c FROM task_assignments WHERE status='SCORED'").fetchone()['c']
        submitted = conn.execute("SELECT COUNT(*) c FROM task_assignments WHERE status='SUBMITTED'").fetchone()['c']
        ip = conn.execute("SELECT COUNT(*) c, AVG(score) a FROM task_assignments "
                          "WHERE status='IN_PROGRESS' AND score IS NOT NULL").fetchone()
        errs = conn.execute('SELECT COUNT(*) c FROM task_step_logs WHERE ok=0').fetchone()['c']
        ip_avg = round(ip['a'], 1) if ip['a'] is not None else '—'
        out['cards'] = [
            {'label': '学生账号', 'value': students, 'unit': '人'},
            {'label': '任务分派', 'value': assign['c'] or 0, 'unit': '个'},
            {'label': '已完成任务', 'value': done, 'unit': '个'},
            {'label': '待复核', 'value': submitted, 'unit': '份'},
            {'label': '已交任务均分', 'value': round(avg, 1) if avg is not None else 0, 'unit': '分'},
            {'label': '进行中任务', 'value': ip['c'] or 0, 'unit': '个 · 步骤均分 %s' % ip_avg},
            {'label': '操作差错', 'value': errs, 'unit': '次'},
        ]
        out['tasks'] = engine.task_progress(conn)[:12]
    elif u['role'] == 'ADMIN':
        out['cards'] = [
            {'label': '机构数', 'value': conn.execute('SELECT COUNT(*) c FROM institutions').fetchone()['c'], 'unit': '个'},
            {'label': '用户数', 'value': conn.execute('SELECT COUNT(*) c FROM users').fetchone()['c'], 'unit': '人'},
            {'label': '今日交易', 'value': conn.execute('SELECT COUNT(*) c FROM transactions WHERE business_date=?',
                                                     (today(),)).fetchone()['c'], 'unit': '笔'},
            {'label': '上市银行', 'value': conn.execute('SELECT COUNT(*) c FROM listed_banks').fetchone()['c'], 'unit': '家'},
            {'label': '指标数据', 'value': conn.execute('SELECT COUNT(*) c FROM bank_yearly_metrics').fetchone()['c'],
             'unit': '条'},
        ]
    else:
        bd, status = branch_day(conn, u['branch_id'])
        cb = conn.execute('SELECT * FROM cashboxes WHERE teller_id=? AND business_date=?', (u['id'], bd)).fetchone()
        my = conn.execute("SELECT COUNT(*) c, AVG(score) a FROM task_assignments "
                          "WHERE student_id=? AND status IN ('SUBMITTED','SCORED') AND score IS NOT NULL",
                          (u['id'],)).fetchone()
        errs = conn.execute('SELECT COUNT(DISTINCT l.step_code) c FROM task_step_logs l JOIN task_assignments a ON a.id=l.assignment_id '
                            'WHERE a.student_id=? AND l.ok=0', (u['id'],)).fetchone()['c']
        txc = conn.execute('SELECT COUNT(*) c FROM transactions WHERE teller_id=?', (u['id'],)).fetchone()['c']
        try:
            self_closed = bool(conn.execute('SELECT 1 FROM teller_day_closes WHERE teller_id=? AND business_date=?',
                                            (u['id'], bd)).fetchone())
        except Exception:
            self_closed = False
        out['business_date'] = bd
        out['day_status'] = status
        out['self_closed'] = self_closed
        out['cards'] = [
            {'label': '营业日期', 'value': bd, 'unit': ''},
            {'label': '营业状态', 'value': {'OPEN': '营业中', 'CLOSED': '未开门', 'CLOSED_DAYEND': '已结账'}.get(status, status),
             'unit': ''},
            {'label': '现金箱余额', 'value': yuan(cb['balance_fen']) if cb else 0, 'unit': '元'},
            {'label': '我的交易', 'value': txc, 'unit': '笔'},
            {'label': '已交任务均分', 'value': round(my['a'], 1) if my['a'] is not None else 0, 'unit': '分'},
            {'label': '操作差错', 'value': errs, 'unit': '次'},
        ]
        all_t = engine.list_tasks(conn, u)
        assigned = [t for t in all_t if t.get('assignment_id')]
        prio = {'IN_PROGRESS': 0, 'PENDING': 1, 'SUBMITTED': 2, 'SCORED': 3}
        assigned.sort(key=lambda t: (prio.get(t['my_status'], 4), 0 if t.get('is_focus') else 1, t['code']))
        out['tasks'] = assigned[:12] if assigned else [t for t in all_t if t['role'] in (u['role'], 'ALL', 'TELLER')][:6]
        out['has_assigned_tasks'] = bool(assigned)
    ops = conn.execute('SELECT * FROM operation_logs WHERE user_id=? ORDER BY id DESC LIMIT 10', (u['id'],)).fetchall()
    out['recent_ops'] = [dict(r) for r in ops]
    return out


@route('GET', r'/api/help')
def api_help(ctx):
    if not teach_mod.help_allowed(ctx.conn):
        raise BizError('当前为测评模式，操作提示已关闭，请向教师申请切换为实训模式', 'HELP_DISABLED', 403)
    return {'sections': HELP}


# ---------------------------------------------------------------- 营业 / 柜员
@route('GET', r'/api/day')
def api_day(ctx):
    return engine.day_status(ctx.conn, ctx.user)


@route('POST', r'/api/day/open')
def api_day_open(ctx):
    return engine.open_day(ctx.conn, ctx.user, ctx.body.get('business_date'))


@route('POST', r'/api/teller/checkin')
def api_checkin(ctx):
    res = engine.checkin(ctx.conn, ctx.user)
    engine.mark_step(ctx.conn, ctx.user, 'CHECK_IN', '柜员签到')
    return res


@route('POST', r'/api/teller/cashbox')
def api_cashbox(ctx):
    res = engine.take_cashbox(ctx.conn, ctx.user, ctx.body.get('amount'), ctx.body.get('direction', 'IN'))
    if ctx.body.get('direction', 'IN') == 'IN':
        engine.mark_step(ctx.conn, ctx.user, 'CASHBOX_TAKE', '领用现金箱')
    return res


@route('GET', r'/api/teller/cashbox/movements')
def api_cashbox_moves(ctx):
    bd, _ = branch_day(ctx.conn, ctx.user['branch_id'])
    cb = ctx.conn.execute('SELECT id FROM cashboxes WHERE teller_id=? AND business_date=?',
                          (ctx.user['id'], bd)).fetchone()
    if not cb:
        return {'items': []}
    rows = ctx.conn.execute('SELECT * FROM cashbox_movements WHERE cashbox_id=? ORDER BY id DESC LIMIT 50',
                            (cb['id'],)).fetchall()
    return {'items': [dict(r) | {'amount': yuan(r['amount_fen']), 'balance_after': yuan(r['balance_after_fen'])}
                      for r in rows]}


@route('POST', r'/api/teller/vouchers/take')
def api_take_voucher(ctx):
    res = engine.take_vouchers(ctx.conn, ctx.user, ctx.body.get('type_code'), ctx.body.get('qty'))
    engine.mark_step(ctx.conn, ctx.user, 'VOUCHER_TAKE', '凭证领用')
    return res


@route('GET', r'/api/teller/vouchers')
def api_vouchers(ctx):
    return {'items': engine.vouchers_of(ctx.conn, ctx.user),
            'stock': engine.voucher_stock(ctx.conn, ctx.user['branch_id'])}


@route('GET', r'/api/vouchers/stock')
def api_voucher_stock(ctx):
    return {'items': engine.voucher_stock(ctx.conn)}


# ---------------------------------------------------------------- 客户
@route('GET', r'/api/customers')
def api_customers(ctx):
    require(ctx.conn, ctx.user, 'customer.view')
    res = engine.list_customers(ctx.conn, ctx.q('q'), ctx.q('type'), int(ctx.q('page', '1')), int(ctx.q('size', '20')))
    # v2.1：仅学生主动点“查询”(manual=1) 才标记 CUSTOMER_QUERY；任务引导进入页面时的
    # 自动预填请求（缺省/manual=0）不提前给分；学生点开客户详情 GET /customers/{id} 仍会标记。
    if (ctx.q('q') or '').strip() and ctx.q('manual') == '1':
        engine.mark_step(ctx.conn, ctx.user, 'CUSTOMER_QUERY', ctx.q('q').strip())
    return res


@route('POST', r'/api/customers')
def api_customer_create(ctx):
    res = engine.create_customer(ctx.conn, ctx.user, ctx.body)
    engine.mark_step(ctx.conn, ctx.user, 'CUSTOMER_CREATE', res['name'])
    return res


@route('GET', r'/api/customers/(\d+)')
def api_customer(ctx, cid):
    require(ctx.conn, ctx.user, 'customer.view')
    res = engine.get_customer(ctx.conn, int(cid), ctx.user)
    engine.mark_step(ctx.conn, ctx.user, 'CUSTOMER_QUERY', res['name'])
    return res


@route('POST', r'/api/customers/(\d+)/status')
def api_customer_status(ctx, cid):
    return engine.set_customer_status(ctx.conn, ctx.user, int(cid),
                                      ctx.body.get('status'), ctx.body.get('reason'))


# ---------------------------------------------------------------- 账户
@route('GET', r'/api/accounts')
def api_accounts(ctx):
    require(ctx.conn, ctx.user, 'account.view')
    cid = ctx.q('customer_id')
    return engine.list_accounts(ctx.conn, ctx.q('q'), int(cid) if cid else None,
                                int(ctx.q('page', '1')), int(ctx.q('size', '20')))


@route('POST', r'/api/accounts/open')
def api_account_open(ctx):
    res = engine.open_account(ctx.conn, ctx.user, ctx.body)
    engine.mark_step(ctx.conn, ctx.user, 'ACCOUNT_OPEN', res['account_no'])
    return res


@route('GET', r'/api/accounts/(\d+)')
def api_account(ctx, aid):
    require(ctx.conn, ctx.user, 'account.view')
    return engine.get_account_detail(ctx.conn, int(aid))


@route('POST', r'/api/accounts/(\d+)/status')
def api_account_status(ctx, aid):
    return engine.set_account_status(ctx.conn, ctx.user, int(aid), ctx.body.get('status'), ctx.body.get('reason'))


@route('GET', r'/api/accounts/(\d+)/interest')
def api_interest(ctx, aid):
    return engine.interest_preview(ctx.conn, int(aid), ctx.q('amount'), int(ctx.q('days', '365')))


# ---------------------------------------------------------------- 银行卡
@route('POST', r'/api/cards/apply')
def api_card_apply(ctx):
    res = engine.apply_card(ctx.conn, ctx.user, ctx.body.get('account_id'))
    engine.mark_step(ctx.conn, ctx.user, 'CARD_APPLY', res['card_no'])
    return res


@route('POST', r'/api/cards/(\d+)/(loss|unloss|replace|cancel|pwd)')
def api_card_action(ctx, cid, action):
    res = engine.card_action(ctx.conn, ctx.user, int(cid), action, ctx.body)
    step = {'loss': 'CARD_LOSS', 'unloss': 'CARD_REPLACE', 'replace': 'CARD_REPLACE'}.get(action)
    if step:
        engine.mark_step(ctx.conn, ctx.user, step, action)
    return res


@route('GET', r'/api/cards')
def api_cards(ctx):
    rows = ctx.conn.execute('SELECT c.*, a.account_no, cu.name AS customer_name FROM bank_cards c '
                            'JOIN accounts a ON a.id=c.account_id JOIN customers cu ON cu.id=a.customer_id '
                            'ORDER BY c.id DESC LIMIT 200').fetchall()
    return {'items': [dict(r) for r in rows]}


# ---------------------------------------------------------------- 交易
def _txn_step_meta(res, biz):
    meta = {'biz': biz, 'account_id': res.get('account_id'), 'amount': res.get('amount'),
            'amount_fen': res.get('amount_fen'), 'account_no': res.get('account_no')}
    vs = res.get('vouchers') or []
    if vs:
        meta['voucher_no'] = vs[0].get('voucher_no')
        meta['voucher_type'] = vs[0].get('type_code')
    return meta


@route('POST', r'/api/txn/deposit')
def api_deposit(ctx):
    try:
        res = engine.deposit(ctx.conn, ctx.user, ctx.body)
    except BizError as e:
        engine.mark_step(ctx.conn, ctx.user, 'DEPOSIT', e.message, ok=False)
        raise
    meta = _txn_step_meta(res, 'DEPOSIT')
    engine.mark_step(ctx.conn, ctx.user, 'DEPOSIT', res['txn_no'], meta=meta)
    engine.mark_step(ctx.conn, ctx.user, 'VOUCHER_USE', '存款凭证', meta=meta)
    return res


@route('POST', r'/api/txn/withdraw')
def api_withdraw(ctx):
    try:
        res = engine.withdraw(ctx.conn, ctx.user, ctx.body)
    except BizError as e:
        engine.mark_step(ctx.conn, ctx.user, 'WITHDRAW', e.message, ok=False)
        raise
    meta = _txn_step_meta(res, 'WITHDRAW')
    engine.mark_step(ctx.conn, ctx.user, 'WITHDRAW', res['txn_no'], meta=meta)
    engine.mark_step(ctx.conn, ctx.user, 'VOUCHER_USE', '取款凭证', meta=meta)
    return res


@route('POST', r'/api/txn/transfer')
def api_transfer(ctx):
    try:
        res = engine.transfer(ctx.conn, ctx.user, ctx.body)
    except BizError as e:
        engine.mark_step(ctx.conn, ctx.user, 'TRANSFER', e.message, ok=False)
        raise
    meta = _txn_step_meta(res, 'TRANSFER')
    engine.mark_step(ctx.conn, ctx.user, 'TRANSFER', res['txn_no'], meta=meta)
    engine.mark_step(ctx.conn, ctx.user, 'VOUCHER_USE', '转账凭证', meta=meta)
    return res


@route('GET', r'/api/txn')
def api_txns(ctx):
    return engine.list_txns(ctx.conn, ctx.q('q'), ctx.q('type'), ctx.q('date_from'), ctx.q('date_to'),
                            int(ctx.q('account_id')) if ctx.q('account_id') else None,
                            int(ctx.q('page', '1')), int(ctx.q('size', '20')), ctx.user)


@route('GET', r'/api/txn/(\d+)')
def api_txn(ctx, tid):
    return engine.txn_detail(ctx.conn, int(tid), ctx.user)


@route('POST', r'/api/txn/(\d+)/reverse')
def api_reverse(ctx, tid):
    return engine.reverse(ctx.conn, ctx.user, int(tid), ctx.body.get('reason'))


# ---------------------------------------------------------------- 会计
@route('GET', r'/api/journal')
def api_journal(ctx):
    require(ctx.conn, ctx.user, 'journal.view')
    return engine.journal_list(ctx.conn, ctx.q('date_from'), ctx.q('date_to'), ctx.q('q'),
                               int(ctx.q('page', '1')), int(ctx.q('size', '20')))


@route('GET', r'/api/journal/(\d+)')
def api_journal_one(ctx, eid):
    require(ctx.conn, ctx.user, 'journal.view')
    e = ctx.conn.execute('SELECT * FROM journal_entries WHERE id=?', (int(eid),)).fetchone()
    if not e:
        raise BizError('凭证不存在', 'NO_ENTRY', 404)
    lines = []
    for l in ctx.conn.execute('SELECT l.*, s.name AS subject_name FROM journal_lines l '
                              'LEFT JOIN accounting_subjects s ON s.code=l.subject_code WHERE entry_id=?', (e['id'],)):
        d = dict(l)
        d['amount'] = yuan(l['amount_fen'])
        lines.append(d)
    d = dict(e)
    d['amount'] = yuan(e['amount_fen'])
    d['lines'] = lines
    return d


@route('GET', r'/api/subjects')
def api_subjects(ctx):
    return {'items': [dict(r) for r in ctx.conn.execute(
        'SELECT * FROM accounting_subjects ORDER BY code').fetchall()]}


@route('GET', r'/api/ledger')
def api_ledger(ctx):
    require(ctx.conn, ctx.user, 'journal.view')
    return engine.ledger(ctx.conn, ctx.q('subject'), ctx.q('date_from'), ctx.q('date_to'))


@route('GET', r'/api/trial-balance')
def api_trial(ctx):
    require(ctx.conn, ctx.user, 'journal.view')
    return engine.trial_balance(ctx.conn, ctx.q('date_to'))


@route('GET', r'/api/balance-sheet')
def api_bs(ctx):
    require(ctx.conn, ctx.user, 'report.view')
    return engine.balance_sheet(ctx.conn, ctx.q('date_to'))


@route('GET', r'/api/income-statement')
def api_is(ctx):
    require(ctx.conn, ctx.user, 'report.view')
    return engine.income_statement(ctx.conn, ctx.q('date_from'), ctx.q('date_to'))


# ---------------------------------------------------------------- 日终
@route('GET', r'/api/dayend')
def api_dayend(ctx):
    return engine.dayend_preview(ctx.conn, ctx.user)


@route('POST', r'/api/dayend/count')
def api_count(ctx):
    res = engine.cash_count(ctx.conn, ctx.user, ctx.body.get('counted'))
    engine.mark_step(ctx.conn, ctx.user, 'CASH_COUNT', str(res['diff']))
    return res


@route('POST', r'/api/dayend/close')
def api_close(ctx):
    res = engine.dayend_close(ctx.conn, ctx.user)
    engine.mark_step(ctx.conn, ctx.user, 'DAYEND', '日终结账')
    return res


# ---------------------------------------------------------------- 教学
@route('GET', r'/api/tasks')
def api_tasks(ctx):
    return {'items': engine.list_tasks(ctx.conn, ctx.user)}


@route('POST', r'/api/tasks')
def api_task_create(ctx):
    return engine.create_task(ctx.conn, ctx.user, ctx.body)


@route('POST', r'/api/tasks/(\d+)/start')
def api_task_start(ctx, tid):
    return engine.start_task(ctx.conn, ctx.user, int(tid))


@route('GET', r'/api/progress')
def api_progress(ctx):
    require(ctx.conn, ctx.user, 'score.*')
    return {'items': engine.task_progress(ctx.conn)}


@route('POST', r'/api/score/adjust')
def api_score_adjust(ctx):
    return engine.adjust_score(ctx.conn, ctx.user, ctx.body.get('assignment_id'),
                               ctx.body.get('adjust'), ctx.body.get('comment'))


@route('GET', r'/api/reports/(\d+)')
def api_report(ctx, aid):
    return engine.report(ctx.conn, int(aid))


@route('GET', r'/api/export/scores\.csv')
def api_export_scores(ctx):
    require(ctx.conn, ctx.user, 'score.*')
    rows = engine.task_progress(ctx.conn)
    head = ['学生', '账号', '岗位', '任务编号', '任务名称', '状态', '自动分', '人工调整', '总分', '开始时间', '完成时间', '教师评语']
    lines = [','.join(head)]
    for r in rows:
        lines.append(','.join(str(x if x is not None else '') for x in [
            r['real_name'], r['username'], r['role'], r['code'], r['name'], r['status'],
            r['auto_score'], r['manual_adjust'], r['score'], r['started_at'], r['finished_at'],
            (r['teacher_comment'] or '').replace(',', '；')]))
    return ('\ufeff' + '\n'.join(lines), 'text/csv; charset=utf-8', '班级成绩.csv')


@route('GET', r'/api/audit')
def api_audit(ctx):
    require(ctx.conn, ctx.user, 'audit.view')
    rows = ctx.conn.execute('SELECT * FROM audit_logs ORDER BY id DESC LIMIT 200').fetchall()
    return {'items': [dict(r) for r in rows]}


# ---------------------------------------------------------------- 上市银行数据
@route('GET', r'/api/market/banks')
def api_banks(ctx):
    return {'items': market.banks(ctx.conn)}


@route('GET', r'/api/market/metrics')
def api_metrics(ctx):
    return {'items': market.metric_defs(ctx.conn)}


@route('GET', r'/api/market/years')
def api_years(ctx):
    return {'items': market.years(ctx.conn)}


@route('GET', r'/api/market/rank')
def api_rank(ctx):
    res = market.rank(ctx.conn, ctx.q('metric', 'roa'), int(ctx.q('year', '2025')), ctx.q('category'),
                      ctx.q('order', 'desc'))
    engine.mark_step(ctx.conn, ctx.user, 'MARKET_RANK', ctx.q('metric', 'roa'))
    oplog(ctx.conn, ctx.user, 'MARKET_QUERY', 'rank', None, 'OK', ctx.q('metric', 'roa'))
    return res


@route('GET', r'/api/market/trend')
def api_trend(ctx):
    return market.trend(ctx.conn, ctx.q('bank'), ctx.q('metric', 'roa'))


@route('GET', r'/api/market/compare')
def api_compare(ctx):
    return market.compare(ctx.conn, ctx.q('metric', 'roa'), int(ctx.q('year', '2025')))


@route('GET', r'/api/market/scatter')
def api_scatter(ctx):
    return market.scatter(ctx.conn, int(ctx.q('year', '2025')), ctx.q('x', 'roa'), ctx.q('y', 'npl_ratio'))


@route('GET', r'/api/market/stats')
def api_stats(ctx):
    return market.stats(ctx.conn, ctx.q('metric', 'roa'), int(ctx.q('year', '2025')))


@route('GET', r'/api/market/batches')
def api_batches(ctx):
    return {'items': market.import_batches(ctx.conn)}


@route('GET', r'/api/market/coverage')
def api_coverage(ctx):
    return {'items': market.coverage(ctx.conn)}


@route('GET', r'/api/market/export\.csv')
def api_market_export(ctx):
    csv_text = market.export_csv(ctx.conn, ctx.q('metric', 'roa'), int(ctx.q('year', '2025')))
    engine.mark_step(ctx.conn, ctx.user, 'MARKET_EXPORT', ctx.q('metric', 'roa'))
    return (csv_text, 'text/csv; charset=utf-8', '上市银行排名.csv')


@route('POST', r'/api/market/import')
def api_market_import(ctx):
    require(ctx.conn, ctx.user, 'market.import')
    path = ctx.body.get('path')
    if not path:
        raise BizError('请提供本地 .xlsx 文件路径')
    report = market.import_panel(ctx.conn, path, ctx.user['id'], ctx.body.get('version') or 'v1.0')
    audit(ctx.conn, ctx.user, 'DATA_IMPORT', path, json.dumps(report, ensure_ascii=False)[:3000])
    return report


# ---------------------------------------------------------------- 系统管理
@route('GET', r'/api/org/institutions')
def api_inst(ctx):
    rows = ctx.conn.execute('SELECT * FROM institutions ORDER BY id').fetchall()
    return {'items': [dict(r) for r in rows]}


@route('POST', r'/api/org/institutions')
def api_inst_create(ctx):
    require(ctx.conn, ctx.user, 'org.*')
    b = ctx.body
    cur = ctx.conn.execute('INSERT INTO institutions(code,name,type,parent_id,region,status,manager,created_at) '
                           'VALUES(?,?,?,?,?,?,?,?)',
                           (b.get('code'), b.get('name'), b.get('type') or '支行', b.get('parent_id'),
                            b.get('region'), 'OPEN', b.get('manager'), db.now()))
    return {'id': cur.lastrowid}


@route('GET', r'/api/admin/users')
def api_users(ctx):
    require(ctx.conn, ctx.user, 'user.view')
    rows = ctx.conn.execute('SELECT u.*, i.name AS branch_name FROM users u LEFT JOIN institutions i '
                            'ON i.id=u.branch_id ORDER BY u.id').fetchall()
    return {'items': [{k: v for k, v in dict(r).items() if k not in ('password_hash', 'salt')} for r in rows]}


@route('POST', r'/api/admin/users')
def api_user_create(ctx):
    require(ctx.conn, ctx.user, 'user.create')
    b = ctx.body
    h, salt = db.hash_password(b.get('password') or 'Bank@123')
    cur = ctx.conn.execute('INSERT INTO users(username,password_hash,salt,real_name,role,teller_no,branch_id,status,'
                           'must_change_pw,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                           (b.get('username'), h, salt, b.get('real_name'), b.get('role'), b.get('teller_no'),
                            b.get('branch_id'), 'ENABLED', 1, db.now()))
    audit(ctx.conn, ctx.user, 'USER_CREATE', b.get('username'), b.get('role'))
    return {'id': cur.lastrowid}


@route('POST', r'/api/admin/users/(\d+)/status')
def api_user_status(ctx, uid):
    require(ctx.conn, ctx.user, 'user.edit')
    status = ctx.body.get('status')
    ctx.conn.execute('UPDATE users SET status=? WHERE id=?', (status, int(uid)))
    audit(ctx.conn, ctx.user, 'USER_STATUS', uid, status)
    return {'ok': True}


@route('GET', r'/api/admin/params')
def api_params(ctx):
    require(ctx.conn, ctx.user, 'param.view')
    return {'items': [dict(r) for r in ctx.conn.execute('SELECT * FROM params ORDER BY key').fetchall()]}


@route('POST', r'/api/admin/params')
def api_param_set(ctx):
    require(ctx.conn, ctx.user, 'param.edit')
    key = ctx.body.get('key')
    value = str(ctx.body.get('value'))
    old = ctx.conn.execute('SELECT * FROM params WHERE key=?', (key,)).fetchone()
    if not old:
        raise BizError('参数不存在')
    ctx.conn.execute('UPDATE params SET value=?, version=version+1, updated_by=?, updated_at=? WHERE key=?',
                     (value, ctx.user['id'], db.now(), key))
    audit(ctx.conn, ctx.user, 'PARAM_CHANGE', key, '%s → %s' % (old['value'], value))
    return {'key': key, 'value': value, 'version': (old['version'] or 1) + 1}


# ---------------------------------------------------------------- 贷款 v1.1
@route('GET', r'/api/loans/products')
def api_loan_products(ctx):
    return {'items': loan.products(ctx.conn)}


@route('GET', r'/api/loans')
def api_loans(ctx):
    return loan.list_loans(ctx.conn, ctx.q('q'), ctx.q('status'), int(ctx.q('page', '1')), int(ctx.q('size', '20')))


@route('GET', r'/api/loans/(\d+)')
def api_loan(ctx, lid):
    return loan.loan_detail(ctx.conn, int(lid))


@route('POST', r'/api/loans/apply')
def api_loan_apply(ctx):
    return loan.apply_loan(ctx.conn, ctx.user, ctx.body)


@route('POST', r'/api/loans/(\d+)/(approve|reject)')
def api_loan_approve(ctx, lid, action):
    return loan.approve_loan(ctx.conn, ctx.user, int(lid), action == 'approve', ctx.body.get('note') or '')


@route('POST', r'/api/loans/(\d+)/disburse')
def api_loan_disburse(ctx, lid):
    return loan.disburse_loan(ctx.conn, ctx.user, int(lid))


@route('POST', r'/api/loans/(\d+)/repay')
def api_loan_repay(ctx, lid):
    return loan.repay(ctx.conn, ctx.user, int(lid), ctx.body)


@route('POST', r'/api/loans/cob')
def api_loan_cob(ctx):
    return loan.refresh_overdue(ctx.conn, ctx.user, ctx.body.get('business_date') or None)


@route('POST', r'/api/loans/provision')
def api_loan_provision(ctx):
    return loan.provision(ctx.conn, ctx.user)


@route('GET', r'/api/loans/portfolio')
def api_loan_portfolio(ctx):
    return loan.portfolio(ctx.conn)


@route('GET', r'/api/loans/export\.csv')
def api_loan_export(ctx):
    return (loan.export_csv(ctx.conn, ctx.q('status')), 'text/csv; charset=utf-8', '贷款台账.csv')


# ---------------------------------------------------------------- 结息 / 批处理 v1.1
@route('POST', r'/api/interest/demand')
def api_accrue_demand(ctx):
    return compliance.accrue_demand_interest(ctx.conn, ctx.user)


@route('POST', r'/api/interest/fixed')
def api_settle_fixed(ctx):
    return compliance.settle_fixed_deposits(ctx.conn, ctx.user)


@route('GET', r'/api/interest/accruals')
def api_accruals(ctx):
    return compliance.accrual_list(ctx.conn, ctx.q('date'), int(ctx.q('page', '1')), int(ctx.q('size', '50')))


@route('POST', r'/api/dayend/cob')
def api_cob(ctx):
    return compliance.cob(ctx.conn, ctx.user)


# ---------------------------------------------------------------- 反洗钱 v1.1
@route('GET', r'/api/aml')
def api_aml(ctx):
    return compliance.aml_list(ctx.conn, ctx.q('kind'), ctx.q('status'), int(ctx.q('page', '1')),
                               int(ctx.q('size', '20')))


@route('POST', r'/api/aml/(\d+)/review')
def api_aml_review(ctx, rid):
    res = compliance.aml_review(ctx.conn, ctx.user, int(rid), ctx.body.get('status') or 'REVIEWED',
                                ctx.body.get('reason') or '')
    engine.mark_step(ctx.conn, ctx.user, 'AML_REVIEW', '完成大额/可疑交易核查（报告 #%s）' % rid)
    return res


@route('GET', r'/api/aml/export\.csv')
def api_aml_export(ctx):
    engine.mark_step(ctx.conn, ctx.user, 'AML_EXPORT', '导出反洗钱报告 CSV')
    return (compliance.export_aml_csv(ctx.conn), 'text/csv; charset=utf-8', '反洗钱大额可疑交易报告.csv')


# ---------------------------------------------------------------- 对账 v1.1
@route('GET', r'/api/recon')
def api_recon(ctx):
    return compliance.recon_list(ctx.conn, ctx.q('kind'), int(ctx.q('page', '1')), int(ctx.q('size', '20')))


@route('POST', r'/api/recon/cash')
def api_recon_cash(ctx):
    return compliance.recon_cash(ctx.conn, ctx.user, ctx.body.get('counted', ''))


@route('POST', r'/api/recon/deposit')
def api_recon_deposit(ctx):
    return compliance.recon_deposit(ctx.conn, ctx.user)


# ---------------------------------------------------------------- 票据（银行承兑汇票）v1.2
@route('GET', r'/api/bills')
def api_bills(ctx):
    require(ctx.conn, ctx.user, 'bill.view')
    return trade.list_bills(ctx.conn, ctx.q('q'), ctx.q('status'), int(ctx.q('page', '1')), int(ctx.q('size', '20')))


@route('GET', r'/api/bills/summary')
def api_bill_summary(ctx):
    require(ctx.conn, ctx.user, 'bill.view')
    return trade.bill_summary(ctx.conn)


@route('GET', r'/api/bills/(\d+)')
def api_bill(ctx, bid):
    require(ctx.conn, ctx.user, 'bill.view')
    return trade.bill_detail(ctx.conn, int(bid))


@route('POST', r'/api/bills')
def api_bill_issue(ctx):
    res = trade.issue_bill(ctx.conn, ctx.user, ctx.body)
    engine.mark_step(ctx.conn, ctx.user, 'BILL_ISSUE', res['bill_no'])
    return res


@route('POST', r'/api/bills/(\d+)/(accept|reject|pay)')
def api_bill_action(ctx, bid, action):
    if action == 'accept':
        res = trade.accept_bill(ctx.conn, ctx.user, int(bid))
        engine.mark_step(ctx.conn, ctx.user, 'BILL_ACCEPT', res['bill_no'])
    elif action == 'reject':
        res = trade.reject_bill(ctx.conn, ctx.user, int(bid), ctx.body.get('reason') or '')
    else:
        res = trade.pay_bill(ctx.conn, ctx.user, int(bid))
    return res


@route('POST', r'/api/bills/(\d+)/discount')
def api_bill_discount(ctx, bid):
    res = trade.discount_bill(ctx.conn, ctx.user, int(bid), ctx.body)
    engine.mark_step(ctx.conn, ctx.user, 'BILL_DISCOUNT', res['bill_no'])
    return res


# ---------------------------------------------------------------- 贷记卡 v1.2
@route('GET', r'/api/credit-cards')
def api_credit_cards(ctx):
    require(ctx.conn, ctx.user, 'credit.view')
    cid = ctx.q('customer_id')
    return trade.list_credit_cards(ctx.conn, ctx.q('q'), ctx.q('status'),
                                   int(cid) if cid else None, int(ctx.q('page', '1')), int(ctx.q('size', '20')))


@route('GET', r'/api/credit/summary')
def api_credit_summary(ctx):
    require(ctx.conn, ctx.user, 'credit.view')
    return trade.credit_summary(ctx.conn)


@route('POST', r'/api/credit-cards')
def api_credit_apply(ctx):
    res = trade.apply_credit_card(ctx.conn, ctx.user, ctx.body)
    engine.mark_step(ctx.conn, ctx.user, 'CARD_CREDIT_APPLY', res['card_no'])
    return res


@route('GET', r'/api/credit-cards/(\d+)')
def api_credit_card(ctx, cid):
    require(ctx.conn, ctx.user, 'credit.view')
    return trade.credit_detail(ctx.conn, int(cid))


@route('POST', r'/api/credit-cards/(\d+)/approve')
def api_credit_approve(ctx, cid):
    res = trade.approve_credit_card(ctx.conn, ctx.user, int(cid), True, ctx.body.get('limit'))
    engine.mark_step(ctx.conn, ctx.user, 'CARD_CREDIT_APPROVE', res['card_no'])
    return res


@route('POST', r'/api/credit-cards/(\d+)/reject')
def api_credit_reject(ctx, cid):
    return trade.approve_credit_card(ctx.conn, ctx.user, int(cid), False)


@route('POST', r'/api/credit-cards/(\d+)/consume')
def api_credit_consume(ctx, cid):
    res = trade.credit_consume(ctx.conn, ctx.user, int(cid), ctx.body)
    engine.mark_step(ctx.conn, ctx.user, 'CARD_CREDIT_CONSUME', res['card_no'])
    return res


@route('POST', r'/api/credit-cards/(\d+)/repay')
def api_credit_repay(ctx, cid):
    res = trade.credit_repay(ctx.conn, ctx.user, int(cid), ctx.body)
    engine.mark_step(ctx.conn, ctx.user, 'CARD_CREDIT_REPAY', res['card_no'])
    return res


# ---------------------------------------------------------------- 代理业务 v1.2
@route('POST', r'/api/agent/payroll')
def api_payroll(ctx):
    res = trade.payroll(ctx.conn, ctx.user, ctx.body)
    engine.mark_step(ctx.conn, ctx.user, 'AGENT_PAYROLL', res['batch_no'])
    return res


@route('GET', r'/api/agent/batches')
def api_agent_batches(ctx):
    require(ctx.conn, ctx.user, 'agent.view')
    return trade.list_agents(ctx.conn, int(ctx.q('page', '1')), int(ctx.q('size', '20')))


@route('GET', r'/api/agent/batches/(\d+)')
def api_agent_batch(ctx, bid):
    require(ctx.conn, ctx.user, 'agent.view')
    return trade.agent_detail(ctx.conn, int(bid))


# ---------------------------------------------------------------- 尾箱交接 / 凭证 / 授权 / KYC v1.2
@route('POST', r'/api/cash/handover')
def api_handover_create(ctx):
    return ops.create_handover(ctx.conn, ctx.user, ctx.body)


@route('POST', r'/api/cash/handover/(\d+)/(confirm|reject)')
def api_handover_confirm(ctx, hid, action):
    res = ops.confirm_handover(ctx.conn, ctx.user, int(hid), action == 'confirm')
    engine.mark_step(ctx.conn, ctx.user, 'CASH_HANDOVER_CONFIRM', str(hid))
    return res


@route('GET', r'/api/cash/handover')
def api_handover_list(ctx):
    require(ctx.conn, ctx.user, 'cash.handover')
    return ops.handover_list(ctx.conn, ctx.user, int(ctx.q('page', '1')), int(ctx.q('size', '20')))


@route('POST', r'/api/vouchers/void')
def api_voucher_void(ctx):
    res = ops.void_voucher(ctx.conn, ctx.user, ctx.body.get('voucher_no') or '', ctx.body.get('reason') or '')
    engine.mark_step(ctx.conn, ctx.user, 'VOUCHER_VOID', res['voucher_no'])
    return res


@route('POST', r'/api/vouchers/return')
def api_voucher_return(ctx):
    return ops.return_voucher(ctx.conn, ctx.user, ctx.body.get('voucher_no') or '')


@route('GET', r'/api/vouchers/ledger')
def api_voucher_ledger(ctx):
    return ops.voucher_ledger(ctx.conn, ctx.user, ctx.q('status'), ctx.q('type'), int(ctx.q('page', '1')),
                              int(ctx.q('size', '30')))


@route('GET', r'/api/authorizations')
def api_auth_list(ctx):
    require(ctx.conn, ctx.user, 'auth.approve')
    return ops.authorization_list(ctx.conn, int(ctx.q('page', '1')), int(ctx.q('size', '20')))


@route('POST', r'/api/kyc/(\d+)')
def api_kyc_review(ctx, cid):
    return ops.kyc_review(ctx.conn, ctx.user, int(cid), ctx.body)


@route('GET', r'/api/kyc/due')
def api_kyc_due(ctx):
    require(ctx.conn, ctx.user, 'kyc.review')
    return ops.kyc_due_list(ctx.conn)


# ---------------------------------------------------------------- 教学管理 v1.2
@route('GET', r'/api/teaching/mode')
def api_mode(ctx):
    return teach_mod.get_mode(ctx.conn)


@route('POST', r'/api/teaching/mode')
def api_mode_set(ctx):
    return teach_mod.set_mode(ctx.conn, ctx.user, ctx.body)


@route('GET', r'/api/teaching/analysis')
def api_analysis(ctx):
    tid = ctx.q('task_id')
    return teach_mod.analysis(ctx.conn, ctx.user, int(tid) if tid else None)


@route('GET', r'/api/teaching/report/(\d+)\.md')
def api_student_report(ctx, sid):
    require(ctx.conn, ctx.user, 'score.*')
    res = teach_mod.student_report(ctx.conn, int(sid))
    return (res['content'], 'text/markdown; charset=utf-8', res['filename'])


# ================================================================ v1.3 支付结算
@route('GET', r'/api/settle/summary')
def api_settle_summary(ctx):
    require(ctx.conn, ctx.user, 'settle.view')
    return settle.settle_summary(ctx.conn)


@route('GET', r'/api/settle/list')
def api_settle_list(ctx):
    require(ctx.conn, ctx.user, 'settle.view')
    return settle.list_settlements(ctx.conn, ctx.q('kind'), ctx.q('status'), ctx.q('q'),
                                   int(ctx.q('page') or 1), int(ctx.q('size') or 20))


@route('GET', r'/api/settle/(\d+)')
def api_settle_detail(ctx, sid):
    require(ctx.conn, ctx.user, 'settle.view')
    return settle.detail(ctx.conn, int(sid))


@route('POST', r'/api/settle/issue')
def api_settle_issue(ctx):
    return settle.issue(ctx.conn, ctx.user, ctx.body)


@route('POST', r'/api/settle/(\d+)/clear')
def api_settle_clear(ctx, sid):
    return settle.clear(ctx.conn, ctx.user, int(sid), ctx.body.get('payee_account_id'))


@route('POST', r'/api/settle/(\d+)/refund')
def api_settle_refund(ctx, sid):
    return settle.refund(ctx.conn, ctx.user, int(sid), ctx.body.get('reason') or '未用退回')


@route('GET', r'/api/clearing/list')
def api_clearing_list(ctx):
    require(ctx.conn, ctx.user, 'clearing.view')
    return settle.clearing_list(ctx.conn, int(ctx.q('page') or 1), int(ctx.q('size') or 20))


@route('POST', r'/api/clearing/new')
def api_clearing_new(ctx):
    return settle.clearing_new(ctx.conn, ctx.user)


@route('GET', r'/api/clearing/(\d+)')
def api_clearing_detail(ctx, bid):
    require(ctx.conn, ctx.user, 'clearing.view')
    return settle.batch_detail(ctx.conn, int(bid))


@route('POST', r'/api/clearing/(\d+)/items')
def api_clearing_item(ctx, bid):
    body = dict(ctx.body)
    body['batch_id'] = int(bid)
    return settle.clearing_add(ctx.conn, ctx.user, body)


@route('POST', r'/api/clearing/items/(\d+)/return')
def api_clearing_return(ctx, iid):
    return settle.clearing_return(ctx.conn, ctx.user, int(iid), ctx.body.get('reason'))


@route('POST', r'/api/clearing/(\d+)/clear')
def api_clearing_clear(ctx, bid):
    return settle.clearing_clear(ctx.conn, ctx.user, int(bid))


# ================================================================ v1.3 定期/大额存单/代扣
@route('GET', r'/api/term/list')
def api_term_list(ctx):
    require(ctx.conn, ctx.user, 'term.view')
    return retail.list_terms(ctx.conn, ctx.q('status'), ctx.q('q'),
                             int(ctx.q('page') or 1), int(ctx.q('size') or 20))


@route('GET', r'/api/term/(\d+)')
def api_term_detail(ctx, tid):
    require(ctx.conn, ctx.user, 'term.view')
    return retail.term_detail(ctx.conn, int(tid))


@route('POST', r'/api/term/open')
def api_term_open(ctx):
    return retail.open_term(ctx.conn, ctx.user, ctx.body)


@route('POST', r'/api/term/(\d+)/withdraw')
def api_term_withdraw(ctx, tid):
    return retail.withdraw_term(ctx.conn, ctx.user, int(tid), ctx.body)


@route('GET', r'/api/debit/agreements')
def api_debit_agreements(ctx):
    require(ctx.conn, ctx.user, 'debit.view')
    return retail.list_agreements(ctx.conn, ctx.q('status'), int(ctx.q('page') or 1), int(ctx.q('size') or 20))


@route('POST', r'/api/debit/agreements')
def api_debit_agreement_new(ctx):
    return retail.create_agreement(ctx.conn, ctx.user, ctx.body)


@route('POST', r'/api/debit/agreements/(\d+)/cancel')
def api_debit_agreement_cancel(ctx, aid):
    return retail.cancel_agreement(ctx.conn, ctx.user, int(aid))


@route('GET', r'/api/debit/batches')
def api_debit_batches(ctx):
    require(ctx.conn, ctx.user, 'debit.view')
    return retail.list_batches(ctx.conn, int(ctx.q('page') or 1), int(ctx.q('size') or 20))


@route('GET', r'/api/debit/batches/(\d+)')
def api_debit_batch(ctx, bid):
    require(ctx.conn, ctx.user, 'debit.view')
    return retail.debit_detail(ctx.conn, int(bid))


@route('POST', r'/api/debit/run')
def api_debit_run(ctx):
    return retail.run_debit(ctx.conn, ctx.user, ctx.body)


# ================================================================ v1.3 教学组织
@route('GET', r'/api/class/list')
def api_class_list(ctx):
    if not (can(ctx.conn, ctx.user, 'class.manage') or can(ctx.conn, ctx.user, 'attendance.manage')
            or can(ctx.conn, ctx.user, 'score.view')):
        raise BizError('当前岗位无班级查询权限', 'NO_PERMISSION', 403)
    return classroom.list_classes(ctx.conn, ctx.q('q'))


@route('POST', r'/api/class/create')
def api_class_create(ctx):
    return classroom.create_class(ctx.conn, ctx.user, ctx.body)


@route('GET', r'/api/class/(\d+)')
def api_class_detail(ctx, cid):
    require(ctx.conn, ctx.user, 'score.view')
    return classroom.class_students(ctx.conn, int(cid))


@route('POST', r'/api/class/(\d+)/import')
def api_class_import(ctx, cid):
    rows = ctx.body.get('rows') or []
    if isinstance(rows, str):
        rows = [{'username': x.split(',')[0].strip(), 'real_name': (x.split(',')[1] if ',' in x else '').strip()}
                for x in rows.splitlines() if x.strip()]
    return classroom.import_students(ctx.conn, ctx.user, int(cid), rows)


@route('POST', r'/api/class/(\d+)/remove/(\d+)')
def api_class_remove(ctx, cid, sid):
    return classroom.remove_student(ctx.conn, ctx.user, int(cid), int(sid))


@route('GET', r'/api/class/(\d+)/attendance')
def api_attendance(ctx, cid):
    require(ctx.conn, ctx.user, 'attendance.view')
    return classroom.attendance_of(ctx.conn, int(cid), ctx.q('date') or today())


@route('POST', r'/api/class/(\d+)/attendance')
def api_attendance_save(ctx, cid):
    return classroom.save_attendance(ctx.conn, ctx.user, int(cid), ctx.body.get('date') or today(),
                                     ctx.body.get('entries') or [])


@route('GET', r'/api/class/(\d+)/attendance/summary')
def api_attendance_summary(ctx, cid):
    require(ctx.conn, ctx.user, 'attendance.view')
    return classroom.attendance_summary(ctx.conn, int(cid))


@route('GET', r'/api/quiz/questions')
def api_questions(ctx):
    require(ctx.conn, ctx.user, 'quiz.view')
    return classroom.list_questions(ctx.conn, ctx.q('type'), ctx.q('q'),
                                    int(ctx.q('page') or 1), int(ctx.q('size') or 20))


@route('POST', r'/api/quiz/questions')
def api_question_new(ctx):
    return classroom.create_question(ctx.conn, ctx.user, ctx.body)


@route('GET', r'/api/quiz/list')
def api_quiz_list(ctx):
    require(ctx.conn, ctx.user, 'quiz.view')
    cid = ctx.q('class_id')
    return classroom.list_quizzes(ctx.conn, int(cid) if cid else None)


@route('POST', r'/api/quiz/create')
def api_quiz_new(ctx):
    return classroom.create_quiz(ctx.conn, ctx.user, ctx.body)


@route('GET', r'/api/quiz/mine')
def api_quiz_mine(ctx):
    return classroom.my_quizzes(ctx.conn, ctx.user)


@route('GET', r'/api/quiz/(\d+)/start')
def api_quiz_start(ctx, qid):
    return classroom.start_attempt(ctx.conn, ctx.user, int(qid))


@route('POST', r'/api/quiz/attempt/(\d+)/submit')
def api_quiz_submit(ctx, aid):
    return classroom.submit_attempt(ctx.conn, ctx.user, int(aid), ctx.body.get('answers') or {},
                                    ctx.body.get('assignment_id'))


@route('GET', r'/api/quiz/(\d+)/results')
def api_quiz_results(ctx, qid):
    require(ctx.conn, ctx.user, 'quiz.manage')
    return classroom.quiz_results(ctx.conn, int(qid))


@route('GET', r'/api/quiz/(\d+)/answers')
def api_quiz_answers(ctx, qid):
    require(ctx.conn, ctx.user, 'quiz.manage')
    return classroom.quiz_answers_detail(ctx.conn, int(qid))


@route('GET', r'/api/contest/list')
def api_contest_list(ctx):
    require(ctx.conn, ctx.user, 'contest.view')
    return classroom.list_contests(ctx.conn)


@route('POST', r'/api/contest/create')
def api_contest_new(ctx):
    return classroom.create_contest(ctx.conn, ctx.user, ctx.body)


@route('GET', r'/api/contest/(\d+)')
def api_contest_board(ctx, cid):
    require(ctx.conn, ctx.user, 'contest.view')
    return classroom.contest_board(ctx.conn, int(cid))


@route('POST', r'/api/contest/(\d+)/entry')
def api_contest_entry(ctx, cid):
    return classroom.contest_entry(ctx.conn, ctx.user, int(cid), ctx.body.get('score'))


@route('GET', r'/api/leaderboard')
def api_leaderboard(ctx):
    require(ctx.conn, ctx.user, 'task.view')
    return classroom.leaderboard(ctx.conn, int(ctx.q('limit') or 20))


@route('GET', r'/api/makeup/list')
def api_makeup_list(ctx):
    require(ctx.conn, ctx.user, 'quiz.manage')
    cid = ctx.q('class_id')
    return classroom.makeup_list(ctx.conn, int(cid) if cid else None)


@route('POST', r'/api/makeup/(\d+)/allow/(\d+)')
def api_makeup_allow(ctx, qid, sid):
    return classroom.makeup_allow(ctx.conn, ctx.user, int(qid), int(sid))


# ================================================================ v2.4 题库与考试增强
@route('POST', r'/api/v24/quiz/parse-file')
def api_v24_quiz_parse(ctx):
    return exam_v24.parse_question_file(ctx.conn, ctx.user, ctx.body)


@route('POST', r'/api/v24/exam/paper/upload')
def api_v24_paper_upload(ctx):
    return exam_v24.save_paper(ctx.conn, ctx.user, ctx.body)


@route('GET', r'/api/v24/exam/paper/list')
def api_v24_paper_list(ctx):
    qid = ctx.q('quiz_id')
    return exam_v24.list_papers(ctx.conn, ctx.user, int(qid) if qid else None)


@route('GET', r'/api/v24/exam/paper/(\d+)/download')
def api_v24_paper_download(ctx, fid):
    return exam_v24.get_paper(ctx.conn, ctx.user, int(fid))


@route('POST', r'/api/v24/exam/create')
def api_v24_exam_create(ctx):
    return exam_v24.create_paper_exam(ctx.conn, ctx.user, ctx.body)


@route('POST', r'/api/v24/exam/offline-score')
def api_v24_offline_score(ctx):
    return exam_v24.save_offline_score(ctx.conn, ctx.user, ctx.body)


@route('GET', r'/api/v24/exam/pending')
def api_v24_pending(ctx):
    cid = ctx.q('class_id')
    return exam_v24.pending_list(ctx.conn, ctx.user, int(cid) if cid else None)


@route('GET', r'/api/v24/exam/attempt/(\d+)/grading')
def api_v24_grading(ctx, aid):
    return exam_v24.attempt_grading(ctx.conn, ctx.user, int(aid))


@route('POST', r'/api/v24/exam/answer/(\d+)/grade')
def api_v24_grade(ctx, ans_id):
    return exam_v24.grade_answer(ctx.conn, ctx.user, int(ans_id), ctx.body)


@route('POST', r'/api/v24/exam/quiz/(\d+)/settings')
def api_v24_settings(ctx, qid):
    return exam_v24.update_settings(ctx.conn, ctx.user, int(qid), ctx.body)


# ================================================================ v1.3 报表中心
@route('GET', r'/api/reports/overview')
def api_report_overview(ctx):
    require(ctx.conn, ctx.user, 'report.view')
    return reports.overview(ctx.conn, ctx.q('date_from'), ctx.q('date_to'))


@route('GET', r'/api/reports/turnover')
def api_report_turnover(ctx):
    require(ctx.conn, ctx.user, 'report.view')
    return reports.turnover(ctx.conn, ctx.q('date_from'), ctx.q('date_to'))


@route('GET', r'/api/reports/trial')
def api_report_trial(ctx):
    require(ctx.conn, ctx.user, 'report.view')
    return reports.trial(ctx.conn, ctx.q('date_to'))


@route('GET', r'/api/reports/balance')
def api_report_balance(ctx):
    require(ctx.conn, ctx.user, 'report.view')
    return reports.balance(ctx.conn, ctx.q('date_to'))


@route('GET', r'/api/reports/income')
def api_report_income(ctx):
    require(ctx.conn, ctx.user, 'report.view')
    return reports.income(ctx.conn, ctx.q('date_from'), ctx.q('date_to'))


@route('GET', r'/api/reports/(\w+)\.csv')
def api_report_csv(ctx, kind):
    require(ctx.conn, ctx.user, 'report.view')
    name, text = reports.export_csv(ctx.conn, kind, ctx.q('date_from'), ctx.q('date_to'))
    return (text, 'text/csv; charset=utf-8', name)


# ================================================================ v1.4 总账 / 风险 / 教学环境
# ---------------------------------------------------------------- v1.6 师生流程体验接口
@route('GET', r'/api/tasks/catalog')
def api_tasks_catalog(ctx):
    from .ux_v16 import catalog_payload
    return catalog_payload(ctx.conn, ctx.user)


@route('POST', r'/api/tasks/assign')
def api_tasks_assign(ctx):
    from .ux_v16 import assign_tasks
    return assign_tasks(ctx.conn, ctx.user, ctx.body)


@route('GET', r'/api/tasks/board')
def api_tasks_board(ctx):
    from .ux_v16 import task_board
    q = {k: ctx.q(k) for k in ('status', 'task_id', 'role', 'only_teacher', 'q')}
    return task_board(ctx.conn, ctx.user, q)


@route('POST', r'/api/tasks/(\d+)/publish')
def api_task_publish(ctx, tid):
    from .ux_v16 import publish_task
    return publish_task(ctx.conn, ctx.user, int(tid), bool(ctx.body.get('published', True)))


@route('POST', r'/api/tasks/(\d+)/update')
def api_task_update(ctx, tid):
    from .ux_v16 import update_task
    return update_task(ctx.conn, ctx.user, int(tid), ctx.body)


@route('GET', r'/api/tasks/(\d+)/prepare')
def api_task_prepare(ctx, tid):
    from .ux_v16 import task_detail_extra
    return task_detail_extra(ctx.conn, ctx.user, int(tid))


@route('POST', r'/api/tasks/(\d+)/retry')
def api_task_retry_by_task(ctx, tid):
    from .ux_v16 import retry_assignment
    a = ctx.conn.execute('SELECT id FROM task_assignments WHERE task_id=? AND student_id=?', (int(tid), ctx.user['id'])).fetchone()
    if not a:
        return engine.start_task(ctx.conn, ctx.user, int(tid))
    r = retry_assignment(ctx.conn, ctx.user, a['id'], is_teacher=False)
    return dict(r, assignment_id=a['id'])


@route('POST', r'/api/assignments/(\d+)/submit')
def api_assignment_submit(ctx, aid):
    from .ux_v16 import submit_assignment
    return submit_assignment(ctx.conn, ctx.user, int(aid))


@route('POST', r'/api/assignments/(\d+)/retry')
def api_assignment_retry(ctx, aid):
    from .ux_v16 import retry_assignment
    from .core import can, BizError
    row = ctx.conn.execute('SELECT student_id FROM task_assignments WHERE id=?', (int(aid),)).fetchone()
    if not row:
        raise BizError('任务记录不存在', 'NO_ASSIGNMENT', 404)
    teacher_reset = (row['student_id'] != ctx.user['id']) and (
        can(ctx.conn, ctx.user, 'task.assign') or can(ctx.conn, ctx.user, 'score.*'))
    return retry_assignment(ctx.conn, ctx.user, int(aid), is_teacher=teacher_reset)


@route('GET', r'/api/assignments/(\d+)')
def api_assignment_detail(ctx, aid):
    return engine.assignment_progress(ctx.conn, ctx.user, int(aid))


@route('GET', r'/api/my/active-task')
def api_my_active_task(ctx):
    return {'item': engine.active_task(ctx.conn, ctx.user)}


@route('GET', r'/api/classroom/day-board')
def api_classroom_day_board(ctx):
    from .core import branch_day, can
    branch_id = int(ctx.q('branch_id') or ctx.user['branch_id'] or 1)
    bd, status = branch_day(ctx.conn, branch_id)
    users = ctx.conn.execute(
        "SELECT u.id, u.username, u.real_name, u.role, u.teller_no, cb.status AS cb_status, cb.balance_fen "
        "FROM users u JOIN cashboxes cb ON cb.teller_id=u.id AND cb.business_date=? "
        "WHERE u.branch_id=? ORDER BY u.id", (bd, branch_id)).fetchall()
    try:
        closed_ids = {r['teller_id'] for r in ctx.conn.execute('SELECT teller_id FROM teller_day_closes WHERE business_date=?', (bd,)).fetchall()}
    except Exception:
        closed_ids = set()
    rows = []
    for u in users:
        rows.append({'user_id': u['id'], 'username': u['username'], 'real_name': u['real_name'], 'role': u['role'],
                     'teller_no': u['teller_no'], 'cashbox_status': u['cb_status'],
                     'balance': (u['balance_fen'] or 0) / 100.0, 'shift_closed': u['id'] in closed_ids})
    return {'branch_id': branch_id, 'business_date': bd, 'day_status': status, 'tellers': rows,
            'checked_in_count': sum(1 for r in rows if r['cashbox_status'] == 'OPEN' and not r['shift_closed']),
            'self_closed': ctx.user['id'] in closed_ids, 'can_open_day': bool(can(ctx.conn, ctx.user, 'day.open'))}


@route('GET', r'/api/ping')
def api_ping(ctx):
    """轻量探活：前端在断线时轮询此接口判断服务是否恢复。"""
    return {'ok': True, 'app': 'BPSP', 'version': '2.4.0', 'portable': True,
            'instance': os.environ.get('BPSP_INSTANCE_ID', ''),
            'business_date': core_mod.today()}


@route('GET', r'/api/tenants/public')
def api_tenants_public(ctx):
    rows = ctx.conn.execute('SELECT code,name FROM tenants WHERE status="ENABLED" ORDER BY id').fetchall()
    return {'items': [{'code': 'PUBLIC', 'name': '公共演示环境'}] +
            [{'code': r['code'], 'name': r['name']} for r in rows]}


@route('GET', r'/api/tenants')
def api_tenants(ctx):
    require(ctx.conn, ctx.user, 'tenant.manage')
    return tenant.list_tenants(ctx.conn)


@route('POST', r'/api/tenants')
def api_tenant_new(ctx):
    return tenant.create_tenant(ctx.conn, ctx.user, ctx.body)


@route('POST', r'/api/tenants/(\d+)/toggle')
def api_tenant_toggle(ctx, tid):
    return tenant.toggle(ctx.conn, ctx.user, int(tid))


@route('GET', r'/api/gl/opening')
def api_gl_opening(ctx):
    require(ctx.conn, ctx.user, 'report.view')
    return gl.opening_balances(ctx.conn)


@route('POST', r'/api/gl/opening')
def api_gl_opening_save(ctx):
    return gl.save_opening(ctx.conn, ctx.user, ctx.body)


@route('POST', r'/api/gl/lock')
def api_gl_lock(ctx):
    return gl.lock_opening(ctx.conn, ctx.user, bool(ctx.body.get('locked')))


@route('GET', r'/api/gl/ledger')
def api_gl_ledger(ctx):
    require(ctx.conn, ctx.user, 'report.view')
    return gl.ledger(ctx.conn, ctx.q('subject') or '', ctx.q('date_from') or '', ctx.q('date_to') or '')


@route('GET', r'/api/gl/trial3')
def api_gl_trial3(ctx):
    require(ctx.conn, ctx.user, 'report.view')
    return gl.trial_three(ctx.conn, ctx.q('date_from') or '', ctx.q('date_to') or '')


@route('GET', r'/api/gl/statement')
def api_gl_statement(ctx):
    require(ctx.conn, ctx.user, 'report.view')
    return gl.statement(ctx.conn, ctx.q('date_from') or '', ctx.q('date_to') or '')


@route('GET', r'/api/reports/snapshots')
def api_snapshots(ctx):
    require(ctx.conn, ctx.user, 'report.view')
    return gl.list_snapshots(ctx.conn, ctx.q('kind') or '')


@route('POST', r'/api/reports/snapshots')
def api_snapshot_new(ctx):
    return gl.make_snapshot(ctx.conn, ctx.user, ctx.body)


@route('GET', r'/api/reports/snapshots/(\d+)')
def api_snapshot_detail(ctx, sid):
    require(ctx.conn, ctx.user, 'report.view')
    return gl.snapshot_detail(ctx.conn, int(sid))


@route('GET', r'/api/risk/rules')
def api_risk_rules(ctx):
    require(ctx.conn, ctx.user, 'risk.view')
    return risk.list_rules(ctx.conn)


@route('POST', r'/api/risk/rules')
def api_risk_rule_save(ctx):
    return risk.save_rule(ctx.conn, ctx.user, ctx.body)


@route('POST', r'/api/risk/rules/([A-Za-z0-9_]+)/toggle')
def api_risk_rule_toggle(ctx, code):
    return risk.toggle_rule(ctx.conn, ctx.user, code)


@route('POST', r'/api/risk/scan')
def api_risk_scan(ctx):
    return risk.scan(ctx.conn, ctx.user, ctx.body)


@route('GET', r'/api/risk/alerts')
def api_risk_alerts(ctx):
    require(ctx.conn, ctx.user, 'risk.view')
    return risk.alerts(ctx.conn, ctx.q('status') or '', ctx.q('level') or '',
                       int(ctx.q('page') or 1), int(ctx.q('size') or 50))


@route('POST', r'/api/risk/alerts/(\d+)/handle')
def api_risk_handle(ctx, aid):
    return risk.handle(ctx.conn, ctx.user, int(aid), ctx.body)


@route('GET', r'/api/risk/fees')
def api_risk_fees(ctx):
    require(ctx.conn, ctx.user, 'report.view')
    return risk.fee_ledger(ctx.conn, ctx.q('date_from') or '', ctx.q('date_to') or '')


@route('GET', r'/api/loans/aging')
def api_loans_aging(ctx):
    require(ctx.conn, ctx.user, 'loan.view')
    return risk.loan_aging(ctx.conn, ctx.q('date_to') or '')


# ================================================================ v1.5 凭证管理（独立模块，不动原 15 项菜单名）
def _vm_q(ctx, keys):
    return {k: ctx.q(k) for k in keys if ctx.q(k) != ''}


@route('GET', r'/api/voucher-mgmt/account-info')
def api_vm_account_info(ctx):
    return voucher_mgmt.account_info(ctx.conn, ctx.user, _vm_q(ctx, ('account_no', 'card_no', 'customer_no', 'account_id')))


@route('GET', r'/api/voucher-mgmt/account-list')
def api_vm_account_list(ctx):
    return voucher_mgmt.account_list(ctx.conn, ctx.user, ctx.q('q'))


@route('POST', r'/api/voucher-mgmt/account-activate')
def api_vm_account_activate(ctx):
    return voucher_mgmt.account_activate(ctx.conn, ctx.user, ctx.body)


@route('POST', r'/api/voucher-mgmt/media-action')
def api_vm_media_action(ctx):
    return voucher_mgmt.media_action(ctx.conn, ctx.user, ctx.body)


@route('POST', r'/api/voucher-mgmt/chq-action')
def api_vm_chq_action(ctx):
    return voucher_mgmt.chq_action(ctx.conn, ctx.user, ctx.body)


@route('POST', r'/api/voucher-mgmt/card-action')
def api_vm_card_action(ctx):
    return voucher_mgmt.card_action(ctx.conn, ctx.user, ctx.body)


@route('GET', r'/api/voucher-mgmt/off-balance')
def api_vm_off_balance(ctx):
    return voucher_mgmt.off_balance_ledger(ctx.conn, ctx.user, _vm_q(ctx, ('voucher_type', 'direction', 'date_from', 'date_to', 'page', 'size')))


@route('GET', r'/api/voucher-mgmt/reconcile')
def api_vm_reconcile(ctx):
    return voucher_mgmt.reconcile(ctx.conn, ctx.user)


@route('GET', r'/api/voucher-mgmt/holdings')
def api_vm_holdings(ctx):
    return voucher_mgmt.holdings_list(ctx.conn, ctx.user, _vm_q(ctx, ('account_id', 'account_no', 'voucher_type', 'status', 'only_latest', 'page', 'size')))


@route('GET', r'/api/voucher-mgmt/media-list')
def api_vm_media_list(ctx):
    return voucher_mgmt.media_list(ctx.conn, ctx.user, _vm_q(ctx, ('account_id', 'media_type', 'status', 'q')))


@route('GET', r'/api/voucher-mgmt/loss-list')
def api_vm_loss_list(ctx):
    return voucher_mgmt.loss_list(ctx.conn, ctx.user, _vm_q(ctx, ('biz_kind', 'status', 'account_id')))


@route('GET', r'/api/voucher-mgmt/actions')
def api_vm_actions(ctx):
    return voucher_mgmt.action_list(ctx.conn, ctx.user, _vm_q(ctx, ('biz_type', 'action', 'status')))


@route('POST', r'/api/voucher-mgmt/stock-in')
def api_vm_stock_in(ctx):
    return voucher_mgmt.stock_in(ctx.conn, ctx.user, ctx.body)


@route('POST', r'/api/voucher-mgmt/stock-teller')
def api_vm_stock_teller(ctx):
    return voucher_mgmt.stock_teller(ctx.conn, ctx.user, ctx.body)


@route('POST', r'/api/voucher-mgmt/cheque-check')
def api_vm_cheque_check(ctx):
    return voucher_mgmt.check_cheque(ctx.conn, ctx.user, ctx.body)


HELP = [    {'title': '系统定位', 'body': '商业银行综合业务仿真实训平台用于高校金融专业教学。所有客户、证件号、卡号、金额均为虚构教学数据，'
                             '不接入真实支付清算、征信或监管系统，不能用于真实银行业务。'},
    {'title': '存款业务（E03）', 'body': '① 网点开门 ② 柜员签到 ③ 领用现金箱 ④ 查询客户与账户 ⑤ 输入金额提交 ⑥ 系统生成流水、'
                                  '会计分录与凭证，现金箱同步增加。会计处理：借 库存现金 / 贷 吸收存款-活期。'},
    {'title': '取款业务（E04）', 'body': '核验客户与账户状态 → 检查可用余额与现金箱余额 → 现金付出。会计处理：借 吸收存款 / 贷 库存现金。'
                                  '余额不足或现金箱不足时系统直接拦截，并在教学评分中记为差错。'},
    {'title': '转账业务（E05）', 'body': '转出账户扣减、转入账户增加，跨网点按参数收取手续费。同行转账不会重复增加全行资产负债总额；'
                                  '手续费计入“手续费及佣金收入”。'},
    {'title': '会计闭环', 'body': '每笔成功交易自动生成借贷平衡的记账凭证，可按科目查询明细账、试算平衡表、资产负债表与利润表。'
                             '已入账凭证不可删除，只能由会计主管冲正，冲正生成反向分录并保留双向追溯。'},
    {'title': '日终轧账（E07）', 'body': '现金盘点 → 系统对比实点金额（长短款登记）→ 凭证核对 → 试算平衡校验 → 结账。'
                                  '试算不平衡或未完成盘点时不允许结账。'},
    {'title': '上市银行分析（E16）', 'body': '导入 42 家上市商业银行 2007—2025 年面板数据，可按年份、指标、银行类别排名，查看单行趋势、'
                                   '类别均值、ROA-不良率散点与描述性统计。缺失值保留为 NA，不当作 0。'},
    {'title': '评分规则', 'body': '过程分：按任务步骤完成度加权（默认 100 分制）；每出现一次规则拦截或操作差错扣 5 分，最多扣 20 分。'
                             '教师可人工加减分并填写评语，总分 = 自动分 + 人工调整。'},
]

# v1.7 P0 扩展路由（情景实训 / 尽调审查工作台 / 学习手册 / 题库批量导入）。
# 置于文件末尾：此时主 ROUTES 与全部内置路由已就绪，v17 以自注册方式挂载。
from . import v17 as _v17  # noqa: E402
_v17.register(ROUTES)
# v1.8 P1：行业全景 + 贷后/信用卡/营销情景 + E23-E26
from . import v18 as _v18  # noqa: E402
_v18.register(ROUTES)

# v1.9 P2：学习中心 / 服务账户情景 / 开课包 / 成绩册 / 薄弱点
from . import v19 as _v19  # noqa: E402
_v19.register(ROUTES)

from . import v20 as _v20  # noqa: E402
_v20.register(ROUTES)

# v2.4 P0 柜面新业务中心（存款证明/存款新品种/信用卡/缴费/投诉/账户/提前支取）
p0_v24.register(ROUTES)

# v2.5 多机同步 + 教学强管控
# - /api/sync/admin/* 教师管控中心（登录会话 + 教师白名单）
# - /api/sync/local/* 学生机本机同步向导/布置/考试（登录会话）
# - /api/sync/dv/*    学生代理↔中心设备 API（device_token，在 dispatch 最前面拦截，不在此注册）
from . import sync_center as _sync_center  # noqa: E402
from . import sync_agent as _sync_agent  # noqa: E402
_sync_center.register_admin_routes(route)
_sync_agent.register_local_routes(route)
