# -*- coding: utf-8 -*-
"""v1.6 师生操作流程迭代（J01–J08）真实 HTTP 端到端专项自测。

运行方式：
1. 本地隔离自测（默认，自动新建临时 BPSP_DATA_DIR，不触碰任何现有数据库）：
   python tools/smoke_test_v16_ux.py
2. 对运行中的便携 EXE / 外部服务做黑盒测试：
   set BPSP_TEST_BASE=http://127.0.0.1:端口 后运行本脚本（只通过 HTTP 调用，不导入本地 db）。
"""
import http.cookiejar
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

EXTERNAL_BASE = os.environ.get('BPSP_TEST_BASE', '').rstrip('/')
IS_LOCAL = not bool(EXTERNAL_BASE)
PORT = 8919
BASE = EXTERNAL_BASE if EXTERNAL_BASE else 'http://127.0.0.1:%d' % PORT

if IS_LOCAL:
    TMP_DATA = tempfile.mkdtemp(prefix='bpsp_v16_ux_')
    os.environ['BPSP_DATA_DIR'] = TMP_DATA
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PASS, FAIL = [], []


def check(name, cond, detail=''):
    (PASS if cond else FAIL).append(name)
    print(('  [OK] ' if cond else '  [!!] ') + name + (('  -> ' + str(detail)[:240]) if detail and not cond else ''), flush=True)


class Client:
    def __init__(self):
        self.cj = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.cj))

    def call(self, path, body=None, method=None):
        url = (BASE + path) if path.startswith('/api') else (BASE + '/api' + path)
        data = json.dumps(body).encode('utf-8') if body is not None else None
        req = urllib.request.Request(url, data=data, method=method or ('POST' if data is not None else 'GET'))
        if data:
            req.add_header('Content-Type', 'application/json')
        try:
            with self.op.open(req, timeout=40) as r:
                txt = r.read().decode('utf-8')
                ct = r.headers.get('Content-Type', '')
                return r.status, (json.loads(txt) if 'json' in ct else txt)
        except urllib.error.HTTPError as e:
            txt = e.read().decode('utf-8')
            try:
                return e.code, json.loads(txt)
            except Exception:
                return e.code, {'error': txt}

    def raw(self, path):
        req = urllib.request.Request(BASE + path, method='GET')
        with self.op.open(req, timeout=40) as r:
            return r.status, r.read().decode('utf-8', errors='ignore')


def login(u, p):
    c = Client()
    st, r = c.call('/login', {'username': u, 'password': p})
    assert st == 200, (u, st, r)
    return c, r['user']


def ik(prefix):
    return 'UX16-%s-%d-%d' % (prefix, int(time.time() * 1000), ik.counter)
ik.counter = 0


def next_ik(prefix):
    ik.counter += 1
    return ik(prefix)


def done_codes_of(c, aid):
    st, r = c.call('/assignments/%d' % aid)
    assert st == 200, (st, r)
    return [s['code'] for s in r['steps'] if s.get('done')], r


def main():
    srv = None
    if IS_LOCAL:
        from http.server import ThreadingHTTPServer
        from app import db
        from app.server import Handler
        db.init_db(force=True)
        srv = ThreadingHTTPServer(('127.0.0.1', PORT), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        time.sleep(0.3)

    teacher, _ = login('teacher', 'Teach@123')
    t1, u1 = login('teller01', 'Bank@123')
    t2, u2 = login('teller02', 'Bank@123')

    print('=== A. 版本、目录中文岗位、内置任务修订 ===')
    st, r = t1.call('/api/ping')
    check('A1 /api/ping 返回 1.6.0 便携实例', st == 200 and r.get('version') == '1.6.0' and r.get('portable') is True, r)
    st, cat = teacher.call('/tasks/catalog')
    check('A2 /tasks/catalog 返回中文角色、动作目录与班级学生', st == 200 and len(cat.get('steps', [])) >= 50
          and all('name' in x for x in cat.get('roles', [])) and len(cat.get('students', [])) > 0, (st, list(cat.keys()) if st == 200 else cat))
    st, tl = t1.call('/tasks')
    tmap = {x['code']: x for x in tl.get('items', [])}
    check('A3 /tasks 返回中文岗位 role_name 与章节 chapter', st == 200 and all(x.get('role_name') for x in tl['items'][:10])
          and tmap.get('E03', {}).get('chapter'), tmap.get('E03'))
    st, s_e10 = t1.call('/tasks/%d' % tmap['E10']['id']) if False else (200, tmap['E10'])
    s_codes = lambda code: [s['code'] for s in json.loads(tmap[code]['steps'])]
    check('A4 E10 已修订为 LOAN_ISSUE+LOAN_REPAY 且岗位为综合柜员', s_codes('E10') == ['LOAN_ISSUE', 'LOAN_REPAY'] and tmap['E10']['role'] == 'TELLER_SUPER', tmap['E10'])
    check('A5 E15–E18 步骤代码均为真实存在动作', all(not x.startswith('LOAN_DISBURSE') for x in s_codes('E15') + s_codes('E16') + s_codes('E17') + s_codes('E18')), [s_codes(c) for c in ('E15', 'E16', 'E17', 'E18')])

    print('=== B. 营业准备与 J02 班后结账分离 / J04 重复开门拦截 ===')
    st, d0 = teacher.call('/day')
    if d0.get('day_status') != 'OPEN':
        teacher.call('/day/open', {})
    st, dcur = teacher.call('/day')
    bd0 = dcur['business_date']
    st, r = teacher.call('/day/open', {})
    check('B1 营业中教师重复开门返回 400 ALREADY_OPEN', st == 400 and r.get('code') == 'ALREADY_OPEN', (st, r))
    st, r = teacher.call('/day/open', {'business_date': bd0})
    check('B2 营业中显式指定同日开门也返回 ALREADY_OPEN', st == 400 and r.get('code') == 'ALREADY_OPEN', (st, r))

    for c in (t1, t2):
        c.call('/teller/checkin', {})
        c.call('/teller/cashbox', {'amount': 100000, 'direction': 'IN'})
        st, vs = c.call('/teller/vouchers')
        for vt in ('DEP_SLIP', 'WD_SLIP', 'TRF_VOUCHER'):
            c.call('/teller/vouchers/take', {'type_code': vt, 'qty': 30})
        c.call('/voucher-mgmt/stock-teller', {'action': 'TAKE', 'voucher_type': 'CHQ_CASH', 'qty': 50, 'idem_key': next_ik('stc')})
        c.call('/voucher-mgmt/stock-teller', {'action': 'TAKE', 'voucher_type': 'CHQ_TRANS', 'qty': 50, 'idem_key': next_ik('stt')})

    # 建立独立练习客户与账户
    st, cp = t1.call('/customers', {'type': 'PERSONAL', 'name': 'UX测试客户' + str(int(time.time()))[-6:], 'cert_no': '610100199501012299', 'phone': '13800002299', 'risk_level': '低'})
    assert st == 200, (st, cp)
    cust_id = cp['id']
    st, pacc = t1.call('/accounts/open', {'customer_id': cust_id, 'type': 'DEMAND_TIME', 'amount': '200000'})
    aid_p, acno_p = pacc['id'], pacc['account_no']
    st, tfix = t1.call('/accounts/open', {'customer_id': cust_id, 'type': 'FIXED_TIME', 'amount': '50000', 'term_months': 12})
    aid_fix = tfix['id']
    st, cc = t1.call('/cards/apply', {'account_id': aid_p})
    card_id = cc['id']
    st, co = t1.call('/customers', {'type': 'ENTERPRISE', 'name': 'UX票据测试企业' + str(int(time.time()))[-5:], 'cert_no': '91610100MA6' + str(int(time.time()))[-5:] + 'X',
                                    'phone': '02988882222', 'risk_level': '低', 'legal_person': '张法人', 'legal_person_id': '610101198001011234',
                                    'industry': '制造业', 'reg_capital': '500', 'contact': '张经理'})
    st, corpacc = t1.call('/accounts/open', {'customer_id': co['id'], 'type': 'CORP_DEMAND', 'amount': '300000', 'account_class': 'BASIC', 'seal_no': 'SEAL-UX16'})
    aid_cb = corpacc['id']
    st, oacc = t2.call('/customers', {'type': 'PERSONAL', 'name': 'UX收款乙' + str(int(time.time()))[-5:], 'cert_no': '610100199203032288', 'phone': '13700002288', 'risk_level': '低'})
    st, oacc2 = t2.call('/accounts/open', {'customer_id': oacc['id'], 'type': 'DEMAND_TIME', 'amount': '50000'})
    aid_other, acno_other = oacc2['id'], oacc2['account_no']
    check('B3 测试专用个人/定期/银行卡/对公基本户准备就绪', bool(aid_p and aid_fix and card_id and aid_cb and aid_other))

    st, r = t1.call('/dayend/close', {})
    check('B4 柜员本人班后结账返回 TELLER_SELF 范围', st == 200 and r.get('close_scope') == 'TELLER_SELF', (st, r))
    st, d_after_self = teacher.call('/day')
    check('B5 柜员自结后网点仍 OPEN 且营业日不变', d_after_self.get('day_status') == 'OPEN' and d_after_self.get('business_date') == bd0, d_after_self)
    st, r = t1.call('/txn/deposit', {'account_id': aid_p, 'amount': '100'})
    check('B6 本人自结后未重签再存款被拦截（提示含结账）', st == 400 and '结账' in r.get('error', ''), (st, r))
    st, r = t2.call('/txn/deposit', {'account_id': aid_other, 'amount': '100'})
    check('B7 同事 teller02 仍可正常存款（不受 teller01 结账影响）', st == 200 and r.get('txn_no'), (st, r))
    st, r = t1.call('/teller/checkin', {})
    check('B8 teller01 重新签到开班成功', st == 200 and r.get('checked_in') is True, (st, r))

    print('=== C. J01 聚焦互斥 + 100 元门槛 + 委托书 prepare ===')
    e3_id, e5_id = tmap['E03']['id'], tmap['E05']['id']
    st, r = t1.call('/tasks/%d/start' % e3_id, {})
    aid_e3 = r['assignment_id']
    st, at = t1.call('/my/active-task')
    check('C1 开始 E03 后当前聚焦任务为 E03', st == 200 and at.get('item') and at['item']['task_code'] == 'E03', at)

    t1.call('/txn/deposit', {'account_id': aid_p, 'amount': '0.01'})
    dc, _ = done_codes_of(t1, aid_e3)
    check('C2 0.01 元小额存款不勾选 DEPOSIT 也不勾 VOUCHER_USE', 'DEPOSIT' not in dc and 'VOUCHER_USE' not in dc, dc)
    t1.call('/txn/deposit', {'account_id': aid_p, 'amount': '500', 'memo': 'E03练习'})
    dc, r_e3a = done_codes_of(t1, aid_e3)
    check('C3 500 元达标存款勾选 DEPOSIT 与 VOUCHER_USE', 'DEPOSIT' in dc and 'VOUCHER_USE' in dc, dc)
    e3_done_before = sorted(dc)

    st, r5 = t1.call('/tasks/%d/start' % e5_id, {})
    aid_e5 = r5['assignment_id']
    st, at = t1.call('/my/active-task')
    check('C4 切换开始 E05 后当前跟做唯一变为 E05', at.get('item') and at['item']['task_code'] == 'E05', at)
    st, wr5 = t1.call('/txn/transfer', {'from_account_id': aid_p, 'to_account_no': acno_other, 'amount': '300', 'memo': 'E05转账练习'})
    dc5, _ = done_codes_of(t1, aid_e5)
    dc_e3_after, _ = done_codes_of(t1, aid_e3)
    check('C5 E05 转账计入 E05 但不再串勾非聚焦 E03', st == 200 and 'TRANSFER' in dc5 and sorted(dc_e3_after) == e3_done_before, (st, wr5.get('error') if st != 200 else dc5, dc_e3_after))

    st, prep = t1.call('/tasks/%d/prepare' % e3_id)
    check('C6 /tasks/<id>/prepare 返回可用练习账号与建议金额', st == 200 and len(prep.get('accounts', [])) > 0
          and prep['accounts'][0].get('account_no') and prep.get('suggest_amount', 0) >= 100, prep)

    print('=== D. 全部完成进 SUBMITTED → 老师复核 SCORED → 报告留痕 → 重做保护 ===')
    # 把 E03 剩余步骤补齐（按真实动作逐一完成）
    for _ in range(6):
        dc, rdet = done_codes_of(t1, aid_e3)
        undone = [s for s in rdet['steps'] if not s['done']]
        if not undone:
            break
        stp = undone[0]
        code = stp['code']
        t1.call('/tasks/%d/start' % e3_id, {})  # 重新聚焦 E03 再补步
        if code == 'DEPOSIT':
            t1.call('/txn/deposit', {'account_id': aid_p, 'amount': '600'})
        elif code == 'WITHDRAW':
            t1.call('/txn/withdraw', {'account_id': aid_p, 'amount': '200'})
        elif code == 'TRANSFER':
            t1.call('/txn/transfer', {'from_account_id': aid_p, 'to_account_no': prep['accounts'][-1]['account_no'] if prep['accounts'][-1]['account_no'] != acno_p else acno_p, 'amount': '150'})
        elif code == 'CUSTOMER_QUERY':
            t1.call('/customers/%d' % cust_id)
        elif code == 'VOUCHER_USE':
            t1.call('/txn/deposit', {'account_id': aid_p, 'amount': '600'})
        elif code == 'CASH_COUNT':
            st, de = t1.call('/dayend')
            t1.call('/dayend/count', {'counted': de.get('cashbox_balance', 0)})
        elif code == 'DAYEND':
            t1.call('/dayend/close', {})
            t1.call('/teller/checkin', {})
            t1.call('/teller/cashbox', {'amount': 50000, 'direction': 'IN'})
        else:
            t1.call('/customers/%d' % cust_id)
    dc, rdet = done_codes_of(t1, aid_e3)
    check('D1 E03 全部步骤完成后进入 SUBMITTED（待老师复核，而非自动 SCORED）', rdet['status'] == 'SUBMITTED', (rdet['status'], dc))

    st, bd = teacher.call('/tasks/board?status=SUBMITTED')
    check('D2 教师看板 ?status=SUBMITTED 能查到该生提交记录', st == 200 and any(x.get('assignment_id') == aid_e3 for x in bd.get('items', [])), bd.get('summary'))
    st, adjr = teacher.call('/score/adjust', {'assignment_id': aid_e3, 'adjust': 5, 'comment': '复核通过：操作规范'})
    auto_sc = rdet['auto_score']
    check('D3 教师复核评分后状态为 SCORED 且总分=自动分+5', st == 200 and adjr.get('status') == 'SCORED' and abs(adjr.get('score', 0) - min(100, auto_sc + 5)) < 0.01, (st, adjr))
    st, rep = teacher.call('/reports/%d' % aid_e3)
    check('D4 实训报告岗位为中文、步骤含 note 字段、含评分历史', st == 200 and rep.get('role') not in ('TELLER', 'TELLER_SUPER')
          and all('note' in s for s in rep['steps']) and len(rep.get('score_reviews', [])) >= 1, (rep.get('role'), rep.get('score_reviews')))

    st, r_st_scored = t1.call('/tasks/%d/start' % e3_id, {})
    dc_keep, r_st_scored2 = done_codes_of(t1, aid_e3)
    check('D5 已评分任务点开始不会静默清分（need_retry=True）', r_st_scored.get('need_retry') is True and r_st_scored2['status'] == 'SCORED', r_st_scored)

    print('=== E. J05 部分完成手动提交 / 可视化建任务校验 / 上下架 / 重做 ===')
    st, bad = teacher.call('/tasks', {'code': 'BADX1', 'name': '坏动作测试', 'role': 'TELLER', 'steps': [{'code': 'NOT_A_REAL_CODE', 'title': 'x', 'weight': 100}]})
    check('E1 教师创建含不存在动作码的任务被拒绝（400）', st == 400, (st, bad))
    st, normt = teacher.call('/tasks', {'code': 'UXN1', 'name': '动作规范化测试', 'role': 'TELLER_SUPER', 'steps': [{'code': 'LOAN_DISBURSE', 'title': '放款', 'weight': 50}, {'code': 'CUSTOMER_QUERY', 'title': '查客户', 'weight': 30}]})
    norm_codes = [s['code'] for s in normt.get('steps', [])] if isinstance(normt.get('steps'), list) else json.loads(normt.get('steps', '[]'))
    norm_codes = [s['code'] if isinstance(s, dict) else s for s in norm_codes]
    check('E2 LOAN_DISBURSE 自动规范化为 LOAN_ISSUE 且权重合计 100', st == 200 and 'LOAN_ISSUE' in norm_codes and abs(sum(s['weight'] for s in (normt.get('steps') if isinstance(normt.get('steps'), list) else json.loads(normt.get('steps')))) - 100) < 0.1, (st, normt))

    st, ct = teacher.call('/tasks', {'code': 'UXV1', 'name': '可视化部分提交测试', 'course': '柜面体验测试', 'chapter': '第1章', 'role': 'TELLER',
                                     'steps': [{'code': 'CUSTOMER_QUERY', 'title': '查询客户详情', 'weight': 50}, {'code': 'DEPOSIT', 'title': '现金存款500', 'weight': 50}]})
    ct_id = ct.get('id') or ct.get('task', {}).get('id')
    check('E3 中文可视化步骤建任务成功', st == 200 and bool(ct_id), (st, ct))
    st, sr = t1.call('/tasks/%d/start' % ct_id, {})
    ctaid = sr['assignment_id']
    t1.call('/customers/%d' % cust_id)
    dc_ct, r_ct = done_codes_of(t1, ctaid)
    check('E4 部分完成（1/2）保持 IN_PROGRESS 不自动交卷', r_ct['status'] == 'IN_PROGRESS' and 'CUSTOMER_QUERY' in dc_ct, (r_ct['status'], dc_ct))
    st, sub_r = t1.call('/assignments/%d/submit' % ctaid, {})
    check('E5 部分完成可手动提交 → SUBMITTED', st == 200 and sub_r.get('status') == 'SUBMITTED', (st, sub_r))
    st, adj_p = teacher.call('/score/adjust', {'assignment_id': ctaid, 'adjust': 2, 'comment': '部分步骤未完成'})
    check('E6 部分完成任务老师可给过程分并落库', st == 200 and adj_p.get('status') == 'SCORED' and adj_p.get('score', 0) < 100, (st, adj_p))

    st, rr = t1.call('/assignments/%d/retry' % ctaid, {})
    dc_rr, r_rr = done_codes_of(t1, ctaid)
    check('E7 重新挑战清空本任务日志并回到 IN_PROGRESS（done=0）', st == 200 and r_rr['status'] == 'IN_PROGRESS' and len(dc_rr) == 0, (st, dc_rr))

    st, pr = teacher.call('/tasks/%d/publish' % ct_id, {'published': False})
    st, tl_after_unpub = t1.call('/tasks')
    check('E8 下架任务后学生任务列表不再显示', st == 200 and all(x['id'] != ct_id for x in tl_after_unpub['items']), pr)
    st, pr = teacher.call('/tasks/%d/publish' % ct_id, {'published': True})
    st, tl_after_pub = t1.call('/tasks')
    check('E9 重新上架后学生再次可见', st == 200 and any(x['id'] == ct_id for x in tl_after_pub['items']))

    print('=== F. J05 批量布置与进度矩阵 ===')
    st, asr = teacher.call('/tasks/assign', {'task_ids': [tmap['E15']['id']], 'all_branch': True, 'note': '第2课当堂完成'})
    check('F1 按本网点全部学生批量布置 E15 成功', st == 200 and asr.get('student_count', 0) >= 2 and asr.get('task_count') == 1, (st, asr))
    st, tl_a = t1.call('/tasks')
    e15_row = next((x for x in tl_a['items'] if x['code'] == 'E15'), None)
    check('F2 学生任务列表出现老师布置的 E15 与课堂要求，且状态未自动变成已开始', e15_row and e15_row.get('assignment_id') and e15_row.get('my_status') in (None, 'PENDING'), e15_row)
    st, nb = teacher.call('/tasks/board')
    check('F3 看板返回含未开始学生的矩阵与 summary 统计', st == 200 and nb.get('summary', {}).get('student_count', 0) >= 2, nb.get('summary'))

    print('=== G. J03 修正后 E15/E17/E16/E18 按真实操作闭环全部完成 ===')
    def ensure_in_progress(tid):
        st, r = t1.call('/tasks/%d/start' % tid, {})
        return r['assignment_id']

    # E15 支票出售 → 取消出售
    e15_id = tmap['E15']['id']
    aid15 = ensure_in_progress(e15_id)
    t1.call('/voucher-mgmt/account-info?account_id=%d' % aid_cb)
    st, s1 = t1.call('/voucher-mgmt/chq-action', {'action': 'SELL', 'account_id': aid_cb, 'type_code': 'CHQ_CASH', 'qty': 25, 'id_verified': True, 'seal_verified': True, 'fee_method': 'ACCOUNT', 'idem_key': next_ik('sell15')})
    check('G1 E15 中出售 25 份支票成功', st == 200 and s1.get('txn_id'), (st, s1))
    st, sc1 = t1.call('/voucher-mgmt/chq-action', {'action': 'SELL_CANCEL', 'account_id': aid_cb, 'original_txn_id': s1['txn_id'], 'reason': '客户领购本数填写错误',
                                                  'paper_returned': True, 'disposition': 'STOCK', 'supervisor_username': 'chief01', 'supervisor_password': 'Bank@123', 'idem_key': next_ik('sc15')})
    check('G2 E15 中主管授权取消出售成功', st == 200, (st, sc1))
    dc15, r15d = done_codes_of(t1, aid15)
    check('G3 E15 四步全部完成并自动进入待复核', set(['VM_QUERY', 'CHQ_SELL', 'CHQ_SELL_CANCEL', 'VM_RECEIPT']).issubset(set(dc15)) and r15d['status'] == 'SUBMITTED', (dc15, r15d['status']))

    # E17 支票挂失 → 试算拦截 → 销户缴回注销核销
    aid17 = ensure_in_progress(tmap['E17']['id'])
    st, s17 = t1.call('/voucher-mgmt/chq-action', {'action': 'SELL', 'account_id': aid_cb, 'type_code': 'CHQ_TRANS', 'qty': 25, 'id_verified': True, 'seal_verified': True, 'fee_method': 'ACCOUNT', 'idem_key': next_ik('sell17')})
    loss_no = str(s17.get('start_no') or (s17.get('voucher_nos') or [''])[0]) if st == 200 else ''
    check('G3b E17 预备出售 10 份转账支票成功取得号码', st == 200 and bool(loss_no), (st, s17))
    st, l17 = t1.call('/voucher-mgmt/chq-action', {'action': 'LOSS', 'account_id': aid_cb, 'voucher_no': loss_no, 'voucher_nos': [loss_no], 'id_verified': True, 'fee_method': 'ACCOUNT', 'idem_key': next_ik('loss17')})
    check('G4 E17 中支票挂失登记成功', st == 200, (st, l17))
    st, chk = t1.call('/voucher-mgmt/cheque-check', {'voucher_no': loss_no})
    check('G5 兑付资格试算对挂失支票返回 payable=False 拒付拦截', st == 200 and chk.get('payable') is False, (st, chk))
    st, v17 = t1.call('/voucher-mgmt/chq-action', {'action': 'VERIFY', 'account_id': aid_cb, 'voucher_no': loss_no, 'voucher_nos': [loss_no], 'verify_reason': 'ACCOUNT_CLOSE', 'idem_key': next_ik('ver17')})
    check('G6 挂失支票按「销户缴回注销」特殊核销成功', st == 200, (st, v17))
    dc17, r17d = done_codes_of(t1, aid17)
    check('G7 E17 四步全部完成并进入 SUBMITTED', set(['CHQ_LOSS', 'CHQ_STOP_PAY', 'CHQ_VERIFY', 'VM_RECEIPT']).issubset(set(dc17)) and r17d['status'] == 'SUBMITTED', (dc17, r17d['status']))

    # E16 介质挂失 → 解挂换发 → 重新查询核对继承
    aid16 = ensure_in_progress(tmap['E16']['id'])
    st, fi0 = t1.call('/voucher-mgmt/account-info?account_id=%d' % aid_fix)
    m0 = next((m for m in fi0.get('media', []) if m['status'] == 'NORMAL'), None)
    check('G8 定期账户具备正常介质用于 E16 演示', bool(m0), fi0.get('media'))
    if m0:
        st, ml = t1.call('/voucher-mgmt/media-action', {'action': 'LOSS', 'account_id': aid_fix, 'media_id': m0['id'], 'id_verified': True, 'fee_waived': True, 'fee_method': 'CASH', 'idem_key': next_ik('ml16')})
        st, mr = t1.call('/voucher-mgmt/media-action', {'action': 'UNLOSS_REPLACE', 'account_id': aid_fix, 'media_id': m0['id'], 'fee': 5, 'fee_method': 'CASH', 'idem_key': next_ik('mr16')})
        st, fi1 = t1.call('/voucher-mgmt/account-info?account_id=%d' % aid_fix)
        dc16, r16d = done_codes_of(t1, aid16)
        check('G9 E16 挂失/换发/换发后查询三步依次勾选且最终进入 SUBMITTED', set(['MEDIA_LOSS', 'MEDIA_UNLOSS_REPLACE', 'MEDIA_INHERIT_CHECK', 'VM_RECEIPT']).issubset(set(dc16)) and r16d['status'] == 'SUBMITTED', (dc16, r16d['status']))

    # E18 卡挂失 → 不换号解挂 → 密码修改
    aid18 = ensure_in_progress(tmap['E18']['id'])
    st, cl = t1.call('/voucher-mgmt/card-action', {'action': 'LOSS', 'card_id': card_id, 'fee_method': 'ACCOUNT', 'idem_key': next_ik('cl18')})
    st, cuk = t1.call('/voucher-mgmt/card-action', {'action': 'UNLOSS_KEEP', 'card_id': card_id, 'old_password': '111111', 'fee_method': 'ACCOUNT', 'idem_key': next_ik('cuk18')})
    check('G10 E18 卡挂失与不换号解挂（验原密码）成功', st == 200, (st, cuk))
    st, pc = t1.call('/voucher-mgmt/card-action', {'action': 'PWD_CHANGE', 'card_id': card_id, 'old_password': '111111', 'new_password': '369258', 'confirm_password': '369258', 'idem_key': next_ik('pc18')})
    check('G11 E18 强密码修改成功（触发 CARD_PWD_SAFE）', st == 200 and pc.get('action') == 'PWD_CHANGE', (st, pc))
    dc18, r18d = done_codes_of(t1, aid18)
    check('G12 E18 四步全部完成并进入 SUBMITTED', set(['CARD_LOSS_V2', 'CARD_UNLOSS_OR_REPLACE', 'CARD_PWD_SAFE', 'VM_RECEIPT']).issubset(set(dc18)) and r18d['status'] == 'SUBMITTED', (dc18, r18d['status']))

    print('=== H. 教师开启下一营业日（自动顺延）与页面版本 ===')
    st, de_all = teacher.call('/dayend/close', {})
    st, d_closed = teacher.call('/day')
    check('H1 教师全网点日终结账后网点状态 CLOSED_DAYEND', st == 200 and d_closed.get('day_status') == 'CLOSED_DAYEND', d_closed)
    st, o_next = teacher.call('/day/open', {})
    check('H2 教师点开门不传日期自动顺延到下一营业日', st == 200 and o_next.get('day_status') == 'OPEN' and o_next.get('business_date') != bd0, (st, o_next))
    st, html = teacher.raw('/')
    check('H3 首页引用 app.js?v=16.0 与 style.css?v=16.0', st == 200 and 'app.js?v=16.0' in html and 'style.css?v=16.0' in html, st)

    if srv:
        srv.shutdown()
    print('\n===== v1.6 师生体验迭代专项结果 =====')
    print('通过 %d 项 / 失败 %d 项' % (len(PASS), len(FAIL)))
    if FAIL:
        print('失败项：', FAIL)
        sys.exit(1)
    print('ALL v1.6 UX HTTP CHECKS PASSED')


if __name__ == '__main__':
    main()
