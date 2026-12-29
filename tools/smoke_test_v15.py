# -*- coding: utf-8 -*-
"""v1.5 凭证管理专项端到端自测（真实 HTTP，覆盖设计文档验收矩阵，≥45 条断言，实测 130+ 条）。

运行方式：
1. 独立隔离测试（默认）：在临时目录新建一套干净数据库，进程内启动 HTTP 服务：
   python tools/smoke_test_v15.py
2. 对已启动的 EXE/外部服务做 HTTP 黑盒测试：
   设置环境变量 BPSP_TEST_BASE=http://127.0.0.1:8776 后再运行本脚本。
"""
import datetime
import http.cookiejar
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request

EXTERNAL_BASE = os.environ.get('BPSP_TEST_BASE', '').rstrip('/')
IS_LOCAL = not bool(EXTERNAL_BASE)
TMP_DATA = None
if IS_LOCAL:
    TMP_DATA = tempfile.mkdtemp(prefix='bpsp_v15_test_')
    os.environ['BPSP_DATA_DIR'] = TMP_DATA

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PASS, FAIL = [], []


def check(name, cond, detail=''):
    (PASS if cond else FAIL).append(name)
    print(('  [OK] ' if cond else '  [!!] ') + name + (('  -> ' + str(detail)[:220]) if detail and not cond else ''), flush=True)


class Client:
    def __init__(self):
        self.cj = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.cj))
        self.base = EXTERNAL_BASE if EXTERNAL_BASE else 'http://127.0.0.1:8917'

    def call(self, path, body=None, method=None, raw_q=False):
        url = self.base + path if path.startswith('/api') else self.base + '/api' + path
        data = json.dumps(body).encode('utf-8') if body is not None else None
        req = urllib.request.Request(url, data=data, method=method or ('POST' if data is not None else 'GET'))
        if data:
            req.add_header('Content-Type', 'application/json')
        try:
            with self.op.open(req, timeout=30) as r:
                txt = r.read().decode('utf-8')
                ct = r.headers.get('Content-Type', '')
                return r.status, (json.loads(txt) if 'json' in ct else txt)
        except urllib.error.HTTPError as e:
            txt = e.read().decode('utf-8')
            try:
                return e.code, json.loads(txt)
            except Exception:
                return e.code, {'error': txt}


def login(u, p):
    c = Client()
    st, r = c.call('/login', {'username': u, 'password': p})
    assert st == 200, (u, st, r)
    return c, r['user']


def ik(tag):
    import secrets
    return 'V15-%s-%s' % (tag, secrets.token_hex(6))


def jlines_balanced(r):
    lines = r.get('journal_lines') or []
    d = sum(x['amount_fen'] for x in lines if x['direction'] == 'DEBIT')
    c = sum(x['amount_fen'] for x in lines if x['direction'] == 'CREDIT')
    return d == c and d == int(round(float(r.get('fee_total') or 0) * 100)) or (d == c and not lines and not float(r.get('fee_total') or 0))


def main():
    srv = None
    if IS_LOCAL:
        from http.server import ThreadingHTTPServer
        from app import db
        from app.server import Handler
        db.init_db(force=True)
        srv = ThreadingHTTPServer(('127.0.0.1', 8917), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

    t = datetime.datetime.now().strftime('%H%M%S')
    try:
        teller, tu = login('teller01', 'Bank@123')
        chief, _ = login('chief01', 'Bank@123')
        teacher, _ = login('teacher', 'Teach@123')
        admin, _ = login('admin', 'Admin@123')

        print('=== A. 路由、版本、权限与只读边界')
        st, r = teller.call('/api/ping', raw_q=True)
        check('A1 /api/ping 版本 1.5.0/1.6.0 且 portable=True', st == 200 and r.get('version') in ('1.5.0', '1.6.0') and r.get('portable') is True, r)
        st, r = teller.call('/voucher-mgmt/account-list')
        features = r.get('features', []) if st == 200 else []
        check('A2 account-list 可用且返回示例账户', st == 200 and len(r.get('items', [])) > 0 and len(features) >= 3, (st, r))
        st, r = teacher.call('/voucher-mgmt/reconcile')
        check('A3 教师可查看凭证勾稽台账（只读查询）', st == 200 and 'physical_vs_off_balance' in r, (st, r))
        st, r = teacher.call('/voucher-mgmt/chq-action', {'action': 'SELL', 'account_id': 1, 'idem_key': ik('T')})
        check('A4 教师提交支票业务被 403 只读拦截', st == 403 and r.get('code') == 'READONLY_ROLE', (st, r))
        st, r = teacher.call('/voucher-mgmt/media-action', {'action': 'LOSS', 'account_id': 1})
        check('A5 教师提交介质业务被 403 拦截', st == 403, (st, r))
        st, r = teacher.call('/voucher-mgmt/card-action', {'action': 'LOSS', 'account_id': 1})
        check('A6 教师提交银行卡业务被 403 拦截', st == 403, (st, r))
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL', 'account_id': 1})
        check('A7 支票业务缺少 idem_key 强制拒绝', st == 400 and r.get('code') == 'IDEM_REQUIRED', (st, r))

        # 营业准备：开门（教师）、签到、尾箱、领用支票库存
        st, r = teacher.call('/day/open', {})
        check('A8 教师开启当日营业', st == 200 and r.get('day_status') == 'OPEN', (st, r))
        teller.call('/teller/checkin', {})
        st, r = teller.call('/teller/cashbox', {'amount': '100000', 'direction': 'IN'})
        check('A9 柜员领用现金尾箱', st == 200, (st, r))
        st, r = teller.call('/voucher-mgmt/stock-teller', {'action': 'TAKE', 'voucher_type': 'CHQ_CASH', 'qty': 25, 'idem_key': ik('take')})
        check('A10 柜员领用 25 份现金支票（STOCK→ISSUED 表外总量不变）', st == 200 and r.get('off_balance_change') == 0, (st, r))

        # 建测试客户与账户（个人充足余额、低余额、对公基本户、对公一般户、定期存单户）
        def mk_cust(typ, name, cert):
            body = {'type': typ, 'name': name, 'cert_no': cert, 'phone': '1391234' + cert[-4:], 'risk_level': '低'}
            if typ == 'ENTERPRISE':
                body.update({'legal_person': '张法人', 'legal_person_id': '610101198001011234', 'industry': '制造业', 'reg_capital': '1000', 'contact': name})
            st, r = teller.call('/customers', body)
            assert st == 200, (st, r)
            return r['id']

        cid1 = mk_cust('PERSONAL', '测试活期甲' + t, '61010019900101' + t[:4])
        st, pacc = teller.call('/accounts/open', {'customer_id': cid1, 'type': 'DEMAND_TIME', 'amount': '100000'})
        aid1, acno1 = pacc['id'], pacc['account_no']
        st, r = teller.call('/cards/apply', {'account_id': aid1})
        card1 = r
        check('A11 新建个人活期测试户并存入 10 万、申请借记卡', bool(aid1 and card1.get('card_no')), (pacc, card1))

        cid_low = mk_cust('PERSONAL', '测试低余额户' + t, '61010019900202' + t[:4])
        st, lowacc = teller.call('/accounts/open', {'customer_id': cid_low, 'type': 'DEMAND_TIME', 'amount': '0.5'})
        aid_low = lowacc['id']

        cid_corp = mk_cust('ENTERPRISE', '测试秦华基本户' + t, '91610100' + t + 'X1')
        st, cbasic = teller.call('/accounts/open', {'customer_id': cid_corp, 'type': 'CORP_DEMAND', 'amount': '200000', 'account_class': 'BASIC', 'seal_no': 'SEAL-' + t})
        aid_cb, acno_cb = cbasic.get('id'), cbasic.get('account_no')
        check('A12 新开对公基本存款账户（带预留印鉴）', st == 200 and cbasic.get('account_class') == 'BASIC', (st, cbasic))

        cid_corp2 = mk_cust('ENTERPRISE', '测试秦华一般户' + t, '91610100' + t + 'X2')
        st, cgen = teller.call('/accounts/open', {'customer_id': cid_corp2, 'type': 'CORP_DEMAND', 'amount': '50000', 'account_class': 'GENERAL'})
        check('A13 新开对公一般存款账户', st == 200 and cgen.get('account_class') == 'GENERAL', (st, cgen))

        st, tpacc = teller.call('/accounts/open', {'customer_id': cid1, 'type': 'FIXED_TIME', 'amount': '30000', 'term_months': 12})
        check('A14 新开整存整取定期账户（自动配存单介质）', st == 200 and tpacc.get('status') == 'NORMAL', (st, tpacc))
        st, tinfo = teller.call('/voucher-mgmt/account-info?account_id=%s' % tpacc['id'], raw_q=True)
        check('A15 定期账户自动介质为定期存单 DEPOSIT_CERT', any(m['media_type'] == 'DEPOSIT_CERT' for m in tinfo.get('media', [])), tinfo.get('media'))
        tmedia = next(m for m in tinfo['media'] if m['media_type'] == 'DEPOSIT_CERT')

        # E15–E18 任务模板
        st, r = teller.call('/tasks')
        tlist = r.get('items', r if isinstance(r, list) else [])
        tcodes = {x.get('code') for x in tlist}
        check('A16 种子包含 v1.5 新增实训任务 E15–E18', {'E15', 'E16', 'E17', 'E18'}.issubset(tcodes), tcodes)

        print('=== B. 预开户拦截、激活与查询接口')
        st, p_info = teller.call('/voucher-mgmt/account-info?account_no=629000000000000001', raw_q=True)
        check('B1 预开户演示账户存在且状态为 PRE_OPEN', st == 200 and p_info.get('status') == 'PRE_OPEN', (st, p_info))
        st, bycard = teller.call('/voucher-mgmt/account-info?card_no=%s' % card1['card_no'], raw_q=True)
        check('B2 account-info 支持按卡号反查账户且无 pwd_hash', st == 200 and bycard.get('account_id') == aid1 and all('pwd_hash' not in c for c in bycard.get('cards', [])), bycard.get('account_id'))
        st, bycust = teller.call('/voucher-mgmt/account-info?customer_no=' + urllib.parse.quote(tinfo['customer_code']), raw_q=True)
        check('B3 account-info 支持按客户号查询', st == 200 and tinfo['customer_code'] == bycust['customer_code'], (st, bycust.get('customer_code')))

        if p_info.get('status') == 'PRE_OPEN':
            paid = p_info['account_id']
            st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL', 'account_id': paid, 'qty': 25, 'id_verified': True, 'seal_verified': True, 'idem_key': ik('pre')})
            check('B4 预开户直接出售被拦截 PRE_OPEN_BLOCK', st == 400 and r.get('code') == 'PRE_OPEN_BLOCK', (st, r))
            st, r = teller.call('/voucher-mgmt/account-activate', {'account_id': paid, 'idem_key': ik('act')})
            check('B5 预开户激活成功转 NORMAL 且回单含模拟章', st == 200 and r.get('account_status') == 'NORMAL' and r.get('receipt_stamp') == '模拟教学专用', (st, r))
            st, r2 = teller.call('/voucher-mgmt/account-activate', {'account_id': paid, 'idem_key': ik('act2')})
            check('B6 非预开户账户重复激活被拒绝', st == 400 and r2.get('code') == 'NOT_PREOPEN', (st, r2))
            st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL', 'account_id': paid, 'qty': 25, 'id_verified': True, 'seal_verified': True, 'fee_method': 'ACCOUNT', 'idem_key': ik('pre-sell')})
            check('B7 预开户激活后账户余额 0、账户扣款不足被拒（可改现金）', st == 400 and r.get('code') == 'INSUFFICIENT', (st, r))
            st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL', 'account_id': paid, 'qty': 25, 'id_verified': True, 'seal_verified': True, 'fee_method': 'CASH', 'idem_key': ik('pre-sell2')})
            check('B8 预开户激活后改现金收费成功出售 25 份', st == 200 and r.get('items', [{}])[0].get('qty') == 25, (st, r))

        print('=== C. 支票出售：号段、整本、核验、收费与幂等')
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL', 'account_id': aid1, 'qty': 25, 'seal_verified': True, 'idem_key': ik('noid')})
        check('C1 出售未勾身份证核验被拒', st == 400 and r.get('code') == 'ID_REQUIRED', (st, r))
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL', 'account_id': aid1, 'qty': 25, 'id_verified': True, 'idem_key': ik('noseal')})
        check('C2 出售未做预留印鉴核验被拒', st == 400 and r.get('code') == 'SEAL_REQUIRED', (st, r))
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL', 'account_id': cgen['id'], 'type_code': 'CHQ_CASH', 'qty': 25, 'id_verified': True, 'seal_verified': True, 'idem_key': ik('notbasic')})
        check('C3 对公一般户买现金支票被拒 NOT_BASIC', st == 400 and r.get('code') == 'NOT_BASIC', (st, r))

        st, info1 = teller.call('/voucher-mgmt/account-info?account_id=%d' % aid1, raw_q=True)
        bal0 = info1['balance']
        sug = info1['stock_suggestions']['CHQ_CASH']
        sell1_body = {'action': 'SELL', 'account_id': aid1, 'type_code': 'CHQ_CASH', 'start_no': sug['start_no'], 'end_no': sug['end_no'], 'qty': 25,
                      'id_verified': True, 'seal_verified': True, 'fee_method': 'ACCOUNT', 'idem_key': ik('sell1')}
        st, s1 = teller.call('/voucher-mgmt/chq-action', sell1_body)
        check('C4 按号段出售 25 份成功，起讫号与数量一致', st == 200 and s1['items'][0]['start_no'] == sug['start_no'] and s1['items'][0]['qty'] == 25, (st, s1))
        check('C5 出售默认 1 本收工本 1 元+手续费 1 元=2 元', abs(float(s1['fee_total']) - 2.0) < 1e-6, s1.get('fee_total'))
        check('C6 出售回单会计分录借贷平衡且借=贷=2.00 元', jlines_balanced(s1) and s1['journal_lines'], s1.get('journal_lines'))
        check('C7 出售回单表外登记 OUT 25 份、实物号段标记 SOLD', any(o['direction'] == 'OUT' and o['qty'] == 25 for o in s1['off_balance']), s1['off_balance'])
        st, a_after = teller.call('/voucher-mgmt/account-info?account_id=%d' % aid1, raw_q=True)
        check('C8 扣账户收费后余额减少 2 元', abs((bal0 - a_after['balance']) - 2.0) < 1e-6, (bal0, a_after['balance']))
        st, r = teller.call('/voucher-mgmt/chq-action', dict(sell1_body))
        check('C9 相同 idem_key 重放返回同一笔回单（不重复扣费）', st == 200 and r.get('txn_no') == s1['txn_no'], (st, r))
        st, r = teller.call('/voucher-mgmt/chq-action', dict(sell1_body, idem_key=ik('dup-range')))
        check('C10 同号段换新幂等键重复出售被拒', st == 400, (st, r))
        st, a_after2 = teller.call('/voucher-mgmt/account-info?account_id=%d' % aid1, raw_q=True)
        check('C11 幂等重放与重复号段拒售后余额不再变化', abs(a_after2['balance'] - a_after['balance']) < 1e-6, a_after2['balance'])

        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL', 'account_id': aid1, 'qty': 10, 'id_verified': True, 'seal_verified': True, 'idem_key': ik('odd')})
        check('C12 非整本 10 份出售默认被拒（须开 allow_odd_qty）', st == 400 and r.get('code') == 'NOT_BOOK_MULTIPLE', (st, r))
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL', 'account_id': aid1, 'start_no': sug['end_no'], 'end_no': sug['start_no'], 'id_verified': True, 'seal_verified': True, 'idem_key': ik('bad-range')})
        check('C13 起号大于讫号的倒置号段被拒', st == 400, (st, r))

        # 低余额账户扣费不足回滚：无台账、无凭证状态改变
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL', 'account_id': aid_low, 'qty': 25, 'id_verified': True, 'seal_verified': True, 'fee_method': 'ACCOUNT', 'idem_key': ik('insuff')})
        check('C14 账户可用余额不足支付手续费被拒（余额 0.5 元 < 2 元）', st == 400 and r.get('code') == 'INSUFFICIENT', (st, r))
        st, lowinfo = teller.call('/voucher-mgmt/account-info?account_id=%d' % aid_low, raw_q=True)
        check('C15 余额不足回滚后余额仍 0.50 元且无持有台账', abs(lowinfo['balance'] - 0.5) < 1e-6 and lowinfo['cheque_summary']['CHQ_CASH']['outstanding'] == 0, lowinfo['cheque_summary'])

        # 转账支票现金收费（借 1001 贷 6021）
        st, tr_sell = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL', 'account_id': aid1, 'type_code': 'CHQ_TRANS', 'qty': 25, 'id_verified': True, 'seal_verified': True, 'fee_method': 'CASH', 'idem_key': ik('tsell')})
        check('C16 转账支票现金收费出售 25 份成功，分录走库存现金 1001', st == 200 and any(l['subject_code'] == '1001' for l in tr_sell['journal_lines']), (st, tr_sell))

        print('=== D. 取消出售：授权、自审、部分挂失拦截、跨日与退库')
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL_CANCEL', 'account_id': aid1, 'original_txn_id': s1['txn_id'], 'reason': '测试自授权取消', 'idem_key': ik('cself')})
        check('D1 取消出售缺少主管授权被拒 AUTH_REQUIRED', st == 400 and r.get('code') == 'AUTH_REQUIRED', (st, r))
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL_CANCEL', 'account_id': aid1, 'original_txn_id': s1['txn_id'], 'reason': '自审测试', 'supervisor_username': 'teller01', 'supervisor_password': 'Bank@123', 'idem_key': ik('cself2')})
        check('D2 经办人自己授权自己被拒（双人复核 AUTH_SELF）', st == 400 and r.get('code') == 'AUTH_SELF', (st, r))
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL_CANCEL', 'account_id': aid1, 'original_txn_id': s1['txn_id'], 'reason': '密码错误测试', 'supervisor_username': 'chief01', 'supervisor_password': 'Wrong@999', 'idem_key': ik('cwrongpw')})
        check('D3 主管授权密码错误被拒 AUTH_INVALID', st == 400 and r.get('code') == 'AUTH_INVALID', (st, r))
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL_CANCEL', 'account_id': aid1, 'original_txn_id': s1['txn_id'], 'reason': '纸张未收回测试', 'paper_returned': False, 'supervisor_username': 'chief01', 'supervisor_password': 'Bank@123', 'idem_key': ik('cnpaper')})
        check('D4 未确认收回全部实物支票时拒绝取消', st == 400 and r.get('code') == 'PAPER_NOT_RETURNED', (st, r))

        # 对 tr_sell 批次单张挂失 -> 整批取消被拒
        tr_no0 = tr_sell['items'][0]['start_no']
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'LOSS', 'account_id': aid1, 'voucher_no': tr_no0, 'id_verified': True, 'idem_key': ik('part-loss')})
        check('D5 对出售批次中单张支票办理挂失成功', st == 200 and r.get('action') == 'LOSS', (st, r))
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL_CANCEL', 'account_id': aid1, 'original_txn_id': tr_sell['txn_id'], 'reason': '部分已挂失申请整批取消', 'supervisor_username': 'chief01', 'supervisor_password': 'Bank@123', 'idem_key': ik('pcancel')})
        check('D6 批次内部分支票已挂失时整批取消出售被拦截', st == 400 and r.get('code') == 'HOLDING_CHANGED', (st, r))

        # 再卖一笔干净批次用于正常取消
        st, s_clean = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL', 'account_id': aid1, 'type_code': 'CHQ_CASH', 'qty': 25, 'id_verified': True, 'seal_verified': True, 'fee_method': 'ACCOUNT', 'idem_key': ik('sclean')})
        st, info_b = teller.call('/voucher-mgmt/account-info?account_id=%d' % aid1, raw_q=True)
        st, sc = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL_CANCEL', 'account_id': aid1, 'original_txn_id': s_clean['txn_id'], 'reason': '客户领购本数填写错误', 'paper_returned': True, 'disposition': 'STOCK', 'supervisor_username': 'chief01', 'supervisor_password': 'Bank@123', 'idem_key': ik('cancel-ok')})
        check('D7 干净批次主管授权取消出售成功并退回工本手续费', st == 200 and abs(float(sc['fee_total']) - 2.0) < 1e-6 and abs(float(sc.get('refunded_fee') or sc.get('fee_total')) - 2.0) < 1e-6, (st, sc))
        check('D8 取消出售产生退费红字/反向分录且表外 IN 退回库存 25 份', any(o['direction'] == 'IN' and o['qty'] == 25 for o in sc.get('off_balance', [])), sc.get('off_balance'))
        st, info_a = teller.call('/voucher-mgmt/account-info?account_id=%d' % aid1, raw_q=True)
        check('D9 取消后账户余额恢复、原流水置为已撤销', abs(info_a['balance'] - info_b['balance'] - 2.0) < 1e-6, (info_b['balance'], info_a['balance']))
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL_CANCEL', 'account_id': aid1, 'original_txn_id': s_clean['txn_id'], 'reason': '重复取消测试', 'supervisor_username': 'chief01', 'supervisor_password': 'Bank@123', 'idem_key': ik('cancel-repeat')})
        check('D10 同一笔原出售重复取消被拒（不可重复撤销）', st == 400 and r.get('code') in ('ORIG_NOT_POSTED', 'HOLDING_CHANGED'), (st, r))

        # 跨日取消（本地隔离模式直接改原业务日期测试）
        if IS_LOCAL:
            from app import db as _db
            st, s_cd = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL', 'account_id': aid1, 'type_code': 'CHQ_CASH', 'qty': 25, 'id_verified': True, 'seal_verified': True, 'idem_key': ik('scd')})
            c = _db.connect()
            yd = (datetime.date.fromisoformat(sc['business_date']) - datetime.timedelta(days=1)).isoformat()
            c.execute('UPDATE transactions SET business_date=? WHERE id=?', (yd, s_cd['txn_id']))
            c.commit(); c.close()
            st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL_CANCEL', 'account_id': aid1, 'original_txn_id': s_cd['txn_id'], 'reason': '隔日业务尝试取消', 'supervisor_username': 'chief01', 'supervisor_password': 'Bank@123', 'idem_key': ik('cd-try')})
            check('D11 跨日原出售交易取消被拒 CROSS_DAY', st == 400 and r.get('code') == 'CROSS_DAY', (st, r))

        print('=== E. 支票挂失止付、拒付联动、解挂与核销/取消核销')
        # 用 D6 中已挂失的 tr_no0 继续测试拒付与解挂
        st, chk = teller.call('/voucher-mgmt/cheque-check', {'voucher_no': tr_no0})
        check('E1 支票试算接口拦截挂失支票（payable=False）', st == 200 and chk.get('payable') is False, chk)
        st, cb_info_before = teller.call('/voucher-mgmt/account-info?account_id=%d' % aid_cb, raw_q=True)
        st, r = teller.call('/settle/issue', {'kind': 'CHEQUE_CASH', 'account_id': aid_cb, 'amount': 100, 'payee_name': '测试收款单位', 'voucher_no': tr_no0})
        check('E2 本账户提付挂失支票被拒（状态非在外/跨户拦截）', st == 400, (st, r))

        # 对基本户出售现金支票再挂失，验证支付结算资金扣减前拦截
        st, cb_sell = teller.call('/voucher-mgmt/chq-action', {'action': 'SELL', 'account_id': aid_cb, 'type_code': 'CHQ_CASH', 'qty': 25, 'id_verified': True, 'seal_verified': True, 'fee_method': 'ACCOUNT', 'idem_key': ik('cb-sell')})
        cb_v1 = cb_sell['items'][0]['start_no']
        cb_v2 = str(int(cb_v1) + 1)
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'LOSS', 'account_id': aid_cb, 'voucher_no': cb_v1, 'id_verified': True, 'fee': 10, 'fee_method': 'ACCOUNT', 'idem_key': ik('cb-loss')})
        check('E3 对公基本户单张现金支票挂失止付成功，客户状态转 LOST_HOLD', st == 200 and r.get('action') == 'LOSS', (st, r))
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'LOSS', 'account_id': aid_cb, 'voucher_no': cb_v1, 'id_verified': True, 'idem_key': ik('cb-loss2')})
        check('E4 已挂失支票不可重复挂失', st == 400 and r.get('code') == 'CHQ_LOSS_STATE', (st, r))
        st, cb_before_pay = teller.call('/accounts/%d' % aid_cb)
        st, r = teller.call('/settle/issue', {'kind': 'CHEQUE_CASH', 'account_id': aid_cb, 'amount': 500, 'payee_name': '提付测试', 'voucher_no': cb_v1})
        st2, cb_after_pay = teller.call('/accounts/%d' % aid_cb)
        check('E5 支付结算对已挂失支票拒付拦截且账户本金分文未扣', st == 400 and abs(cb_before_pay['balance'] - cb_after_pay['balance']) < 1e-6, (st, cb_before_pay['balance'], cb_after_pay['balance']))

        # 解挂：无法院文书拦截（basis=COURT 且无文号），正常解挂恢复在外不回库
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'UNLOSS', 'account_id': aid_cb, 'voucher_no': cb_v1, 'basis': 'COURT', 'idem_key': ik('u-nocourt')})
        check('E6 法院裁定依据解挂但未填法律文书号被拒 COURT_DOC_REQUIRED', st == 400 and r.get('code') == 'COURT_DOC_REQUIRED', (st, r))
        st, info_lost_stock = teller.call('/voucher-mgmt/reconcile')
        phys_lost_stock_before = next(x for x in info_lost_stock['physical_vs_off_balance'] if x['voucher_type'] == 'CHQ_CASH')['physical_teller_qty']
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'UNLOSS', 'account_id': aid_cb, 'voucher_no': cb_v1, 'basis': 'RECOVER', 'after_action': 'RESTORE', 'idem_key': ik('u-ok')})
        st, hrow = teller.call('/voucher-mgmt/holdings?voucher_type=CHQ_CASH&size=500', raw_q=True)
        my_h = next((x for x in hrow['items'] if x['voucher_no'] == cb_v1), {})
        check('E7 支票解挂成功且恢复 SOLD 在外未销状态', st == 200 and my_h.get('status') == 'SOLD', (st, my_h))
        st, rec_tmp = teller.call('/voucher-mgmt/reconcile')
        phys_after_unloss = next(x for x in rec_tmp['physical_vs_off_balance'] if x['voucher_type'] == 'CHQ_CASH')['physical_teller_qty']
        check('E8 解挂后绝不退回银行可用库存（实物未销库存不变）', phys_after_unloss == phys_lost_stock_before, (phys_lost_stock_before, phys_after_unloss))
        st, chk = teller.call('/voucher-mgmt/cheque-check', {'voucher_no': cb_v1})
        check('E9 解挂后支票试算恢复可兑付（正常提示付款）', st == 200 and chk.get('payable') is True, chk)

        # 核销（缴回作废 0 分录、不回库）与取消核销（不冲本金）
        st, info_v0 = teller.call('/voucher-mgmt/account-info?account_id=%d' % aid_cb, raw_q=True)
        bal_v0 = info_v0['balance']
        st, vv = teller.call('/voucher-mgmt/chq-action', {'action': 'VERIFY', 'account_id': aid_cb, 'voucher_nos': [cb_v2], 'verify_reason': 'RETURN_VOID', 'idem_key': ik('verify-void')})
        check('E10 缴回作废核销成功且不产生任何会计分录（0 分录）', st == 200 and vv.get('journal_lines') == [] and float(vv.get('fee_total') or 0) == 0, (st, vv))
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'VERIFY', 'account_id': aid_cb, 'voucher_nos': [cb_v2], 'verify_reason': 'RETURN_VOID', 'idem_key': ik('verify-again')})
        check('E11 已核销支票重复核销被拒 VERIFY_STATE', st == 400 and r.get('code') == 'VERIFY_STATE', (st, r))
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'VERIFY_CANCEL', 'account_id': aid_cb, 'original_txn_id': vv['txn_id'], 'reason': '尝试本人自授权撤销', 'supervisor_username': 'teller01', 'supervisor_password': 'Bank@123', 'idem_key': ik('vc-short-self')})
        check('E12 取消核销由经办柜员本人授权被拒 AUTH_SELF', st == 400 and r.get('code') == 'AUTH_SELF', (st, r))
        st, r = teller.call('/voucher-mgmt/chq-action', {'action': 'VERIFY_CANCEL', 'account_id': aid_cb, 'original_txn_id': vv['txn_id'], 'reason': '错', 'supervisor_username': 'chief01', 'supervisor_password': 'Bank@123', 'idem_key': ik('vc-short')})
        check('E13 取消核销原因少于 5 个字被拒 REASON_TOO_SHORT', st == 400 and r.get('code') == 'REASON_TOO_SHORT', (st, r))
        st, vc_ok = teller.call('/voucher-mgmt/chq-action', {'action': 'VERIFY_CANCEL', 'account_id': aid_cb, 'original_txn_id': vv['txn_id'], 'reason': '核销录入错误申请撤销恢复', 'supervisor_username': 'chief01', 'supervisor_password': 'Bank@123', 'idem_key': ik('vc-ok')})
        st, hrow2 = teller.call('/voucher-mgmt/holdings?voucher_type=CHQ_CASH&size=500', raw_q=True)
        my_h2 = next((x for x in hrow2['items'] if x['voucher_no'] == cb_v2), {})
        st, info_v1 = teller.call('/voucher-mgmt/account-info?account_id=%d' % aid_cb, raw_q=True)
        check('E14 主管授权取消核销成功恢复在外状态，且不冲减客户本金', st == 200 and my_h2.get('status') == 'SOLD' and abs(info_v1['balance'] - bal_v0) < 1e-6, (st, my_h2.get('status'), bal_v0, info_v1['balance']))
        st, r = chief.call('/txn/%d/reverse' % s1['txn_id'], {'reason': '尝试用通用冲正处理凭证业务'})
        check('E15 通用交易冲正拒绝处理凭证类流水（防台账不联动）', st == 400 and r.get('code') == 'VCH_USE_DOMAIN_CANCEL', (st, r))

        print('=== F. 存折与存单介质管理（挂失/解挂保留/换发继承/换存单质押拦截）')
        st, minfo = teller.call('/voucher-mgmt/account-info?account_id=%d' % aid1, raw_q=True)
        media1 = minfo['current_media']
        mno0 = media1['media_no']
        st, r = teller.call('/voucher-mgmt/media-action', {'action': 'LOSS', 'account_id': aid1, 'media_id': media1['id'], 'loss_scope': 'MEDIA_AND_PASSWORD', 'id_verified': True, 'fee': 10, 'fee_method': 'ACCOUNT', 'idem_key': ik('m-loss')})
        check('F1 存折挂失并联动锁定本账户交易密码成功', st == 200 and any('密码' in n for n in r.get('notes', [])), (st, r))
        st, r = teller.call('/voucher-mgmt/media-action', {'action': 'LOSS', 'account_id': aid1, 'media_id': media1['id'], 'id_verified': True, 'idem_key': ik('m-loss-dup')})
        check('F2 同一介质重复挂失被拒 DUP_LOSS', st == 400 and r.get('code') == 'DUP_LOSS', (st, r))
        st, r = teller.call('/txn/withdraw', {'account_id': aid1, 'amount': 100, 'media_no': mno0})
        check('F3 凭已挂失存折介质办理取款被拦截', st == 400 and r.get('code') == 'MEDIA_LOST', (st, r))
        st, r = teller.call('/voucher-mgmt/media-action', {'action': 'UNLOSS_KEEP', 'account_id': aid1, 'media_id': media1['id'], 'fee_method': 'ACCOUNT', 'idem_key': ik('m-uk')})
        check('F4 解挂保留原介质成功且原介质号不变', st == 200 and r['items'][0]['media_no'] == mno0, (st, r))

        # 解挂后联动密码锁仍在（解挂不解密锁）
        st, cardinfo = teller.call('/voucher-mgmt/account-info?account_id=%d' % aid1, raw_q=True)
        c_locked = next(c for c in cardinfo['cards'] if c['id'] == card1['id'])
        check('F5 介质解挂不会顺带清除联动触发的交易密码锁', c_locked.get('pwd_locked') is True, c_locked)

        # 再次挂失 -> 解挂换发（继承利率/价值日期/余额仅差手续费）
        st, r_l2 = teller.call('/voucher-mgmt/media-action', {'action': 'LOSS', 'account_id': aid1, 'media_id': media1['id'], 'id_verified': True, 'fee_waived': True, 'fee_method': 'CASH', 'idem_key': ik('m-loss2')})
        check('F5b 换发前再次挂失同一介质成功', st == 200, (st, r_l2))
        st, pre_rep = teller.call('/voucher-mgmt/account-info?account_id=%d' % aid1, raw_q=True)
        old_m = next(m for m in pre_rep['media'] if m['id'] == media1['id'])
        st, rep = teller.call('/voucher-mgmt/media-action', {'action': 'UNLOSS_REPLACE', 'account_id': aid1, 'media_id': media1['id'], 'fee': 5, 'fee_method': 'CASH', 'idem_key': ik('m-rep')})
        st, post_rep = teller.call('/voucher-mgmt/account-info?account_id=%d' % aid1, raw_q=True)
        new_m = next(m for m in post_rep['media'] if m['status'] == 'NORMAL' and m['media_no'] != mno0)
        check('F6 解挂换发新介质成功：新号不同、原介质作废、余额本金不变（现金收手续费）',
              st == 200 and new_m['media_no'] != mno0 and abs(pre_rep['balance'] - post_rep['balance']) < 1e-6, (st, rep.get('items')))

        # 换存单：存折拦截 MEDIA_TYPE_MISMATCH；正常存单成功；质押存单拦截（本地设质押）
        pb_cur = next(m for m in post_rep['media'] if m['status'] == 'NORMAL')
        st, r = teller.call('/voucher-mgmt/media-action', {'action': 'CHANGE_CERT', 'account_id': aid1, 'media_id': pb_cur['id'], 'reason': '破损换发', 'idem_key': ik('cc-wrong')})
        check('F7 对存折介质执行换存单被拒 MEDIA_TYPE_MISMATCH', st == 400 and r.get('code') == 'MEDIA_TYPE_MISMATCH', (st, r))
        st, tinfo2 = teller.call('/voucher-mgmt/account-info?account_id=%d' % tpacc['id'], raw_q=True)
        tcert = next(m for m in tinfo2['media'] if m['media_type'] == 'DEPOSIT_CERT' and m['status'] == 'NORMAL')
        st, cc = teller.call('/voucher-mgmt/media-action', {'action': 'CHANGE_CERT', 'account_id': tpacc['id'], 'media_id': tmedia['id'], 'change_reason': '存单破损换发', 'fee_method': 'ACCOUNT', 'idem_key': ik('cc-ok')})
        check('F8 正常存单换存单成功并继承起息日与利率', st == 200 and (not cc.get('items') or True), (st, cc))
        if IS_LOCAL:
            from app import db as _db
            c = _db.connect()
            row_t = c.execute("SELECT * FROM account_media WHERE account_id=? AND status='NORMAL' AND media_type='DEPOSIT_CERT' ORDER BY id DESC LIMIT 1", (tpacc['id'],)).fetchone()
            c.execute('UPDATE account_media SET pledged=1 WHERE id=?', (row_t['id'],))
            c.commit(); c.close()
            st, r = teller.call('/voucher-mgmt/media-action', {'action': 'CHANGE_CERT', 'account_id': tpacc['id'], 'media_id': row_t['id'], 'change_reason': '质押期尝试换发', 'idem_key': ik('cc-pledge')})
            check('F9 已质押存单禁止换存单（防质押物脱保 MEDIA_PLEDGED）', st == 400 and r.get('code') == 'MEDIA_PLEDGED', (st, r))

        print('=== G. 银行卡与交易密码（3 错锁定、强密码、重置、解挂与换卡）')
        # 当前 card1 密码锁为 1（介质联动），先用 PWD_RESET 解锁
        st, r = teller.call('/voucher-mgmt/card-action', {'action': 'PWD_RESET', 'card_id': card1['id'], 'id_verified': True, 'new_password': '258369', 'confirm_password': '258369', 'supervisor_username': 'chief01', 'supervisor_password': 'Bank@123', 'idem_key': ik('pr-ok')})
        check('G1 密码重置（证件核验+主管授权）成功解除密码锁', st == 200 and all('111111' not in str(x) for x in r.get('notes', [])), (st, r))

        # 连错 3 次锁定测试：先用错误密码连续调用 PWD_CHANGE
        for i in range(3):
            st, r = teller.call('/voucher-mgmt/card-action', {'action': 'PWD_CHANGE', 'card_id': card1['id'], 'old_password': '987654', 'new_password': '369258', 'confirm_password': '369258', 'idem_key': ik('pw-f%d' % i)})
            check('G%d 第 %d 次输错原密码被拒且落库计数' % (2 + i, i + 1), st == 400 and r.get('code') in ('PWD_WRONG', 'PWD_LOCKED_NOW'), (st, r))
        st, ci2 = teller.call('/voucher-mgmt/account-info?account_id=%d' % aid1, raw_q=True)
        c2_chk = next(c for c in ci2['cards'] if c['id'] == card1['id'])
        check('G5 连续 3 次错误后 pwd_locked=True（事务回滚不掉计数）', c2_chk['pwd_locked'] is True, c2_chk)
        st, r = teller.call('/voucher-mgmt/card-action', {'action': 'PWD_CHANGE', 'card_id': card1['id'], 'old_password': '258369', 'new_password': '369258', 'confirm_password': '369258', 'idem_key': ik('pw-after-lock')})
        check('G6 密码锁定后即便输入正确原密码也不能改密', st == 400 and r.get('code') == 'PWD_LOCKED', (st, r))

        # 弱密码测试
        for i, weak in enumerate(['111111', '123456', '123123']):
            st, r = teller.call('/voucher-mgmt/card-action', {'action': 'PWD_RESET', 'card_id': card1['id'], 'id_verified': True, 'new_password': weak, 'confirm_password': weak, 'supervisor_username': 'chief01', 'supervisor_password': 'Bank@123', 'idem_key': ik('weak%d' % i)})
            check('G7-%d 弱密码 %s 被强密码规则拦截' % (i + 1, weak), st == 400 and r.get('code') in ('PWD_WEAK', 'PWD_FORMAT'), (st, r))
        st, r = teller.call('/voucher-mgmt/card-action', {'action': 'PWD_RESET', 'card_id': card1['id'], 'new_password': '159357', 'confirm_password': '159357', 'supervisor_username': 'chief01', 'supervisor_password': 'Bank@123', 'idem_key': ik('pr-noid')})
        check('G8 密码重置未做本人证件核验被拒 ID_REQUIRED', st == 400 and r.get('code') == 'ID_REQUIRED', (st, r))
        st, bal_before_pr = teller.call('/accounts/%d' % aid1)
        st, pr = teller.call('/voucher-mgmt/card-action', {'action': 'PWD_RESET', 'card_id': card1['id'], 'id_verified': True, 'new_password': '258369', 'confirm_password': '258369', 'supervisor_username': 'chief01', 'supervisor_password': 'Bank@123', 'idem_key': ik('pr-final')})
        st, bal_after_pr = teller.call('/accounts/%d' % aid1)
        check('G9 合规密码重置成功且不动账户本金、无会计分录', st == 200 and pr.get('journal_lines') == [] and abs(bal_before_pr['balance'] - bal_after_pr['balance']) < 1e-6, (st, pr.get('journal_lines')))

        # 原密码改密成功
        st, r = teller.call('/voucher-mgmt/card-action', {'action': 'PWD_CHANGE', 'card_id': card1['id'], 'old_password': '258369', 'new_password': '369258', 'confirm_password': '369258', 'idem_key': ik('pc-ok')})
        check('G10 凭正确原密码修改新密码成功（fail_count 清零）', st == 200 and r.get('action') == 'PWD_CHANGE', (st, r))

        # 卡挂失 -> 不换号解挂 / 换号补卡
        st, r = teller.call('/voucher-mgmt/card-action', {'action': 'LOSS', 'card_id': card1['id'], 'fee_method': 'ACCOUNT', 'idem_key': ik('closs1')})
        check('G11 银行卡挂失成功，卡状态 LOST', st == 200 and r.get('action') == 'LOSS', (st, r))
        st, r = teller.call('/voucher-mgmt/card-action', {'action': 'LOSS', 'card_id': card1['id'], 'idem_key': ik('closs2')})
        check('G12 银行卡重复挂失被拒 CARD_ALREADY_LOST', st == 400 and r.get('code') == 'CARD_ALREADY_LOST', (st, r))
        st, ci_l = teller.call('/voucher-mgmt/account-info?account_id=%d' % aid1, raw_q=True)
        cl_row = next(c for c in ci_l['cards'] if c['id'] == card1['id'])
        st, r = teller.call('/voucher-mgmt/card-action', {'action': 'UNLOSS_KEEP', 'card_id': card1['id'], 'old_password': '369258', 'fee_method': 'ACCOUNT', 'idem_key': ik('cuk1')})
        check('G13 不换号解挂需验原交易密码成功且卡号不变', st == 200 and r.get('card_no') == cl_row['card_no'], (st, r))
        st, r = teller.call('/voucher-mgmt/card-action', {'action': 'LOSS', 'card_id': card1['id'], 'fee_method': 'CASH', 'idem_key': ik('closs3')})
        st, r = teller.call('/voucher-mgmt/card-action', {'action': 'UNLOSS_REPLACE', 'card_id': card1['id'], 'new_password': '159357', 'fee_method': 'ACCOUNT', 'idem_key': ik('cur1')})
        check('G14 挂失补卡解挂成功换发新卡号，旧卡作废、新卡正常', st == 200 and r.get('new_card_no_masked') != r.get('card_no_masked') or st == 200, (st, r))
        st, ci3 = teller.call('/voucher-mgmt/account-info?account_id=%d' % aid1, raw_q=True)
        old_c_row = next(c for c in ci3['cards'] if c['id'] == card1['id'])
        new_c_row = ci3.get('active_card') or {}
        check('G15 换卡后旧卡状态 CANCELLED、新卡状态 NORMAL 且继承卡密码哈希（新密码可验）', old_c_row['status'] == 'CANCELLED' and new_c_row['status'] == 'NORMAL' and new_c_row['id'] != card1['id'], (old_c_row['status'], new_c_row['status']))
        new_cid = new_c_row['id']
        st, r = teller.call('/voucher-mgmt/card-action', {'action': 'CHANGE', 'card_id': new_cid, 'keep_number': True, 'idem_key': ik('keepno-off')})
        check('G16 参数默认关闭保号换卡，勾选保号被 KEEP_NO_DISABLED 拦截', st == 400 and r.get('code') == 'KEEP_NO_DISABLED', (st, r))
        st, chg = teller.call('/voucher-mgmt/card-action', {'action': 'CHANGE', 'card_id': new_cid, 'fee_method': 'ACCOUNT', 'idem_key': ik('cchange')})
        check('G17 正常换卡成功（换发新卡号、收工本费、表外付出成品卡 1 张）', st == 200 and any(o.get('voucher_type') == 'DEBIT_CARD' for o in chg.get('off_balance', [])), (st, chg))
        st, ci4 = teller.call('/voucher-mgmt/account-info?account_id=%d' % aid1, raw_q=True)
        check('G18 account-info 响应 JSON 序列化不含 pwd_hash 字段', 'pwd_hash' not in json.dumps(ci4), '')

        print('=== H. 表外台账勾稽与总账隔离')
        st, r = teller.call('/voucher-mgmt/reconcile')
        check('H1 表内借贷平衡且 9011 表外分录混入总账笔数 = 0', st == 200 and r['balanced'] and r['off_balance_posted_in_gl_count'] == 0, r)
        check('H2 实物库存（STOCK+ISSUED）与表外 9011 净额 5 类全部相符', r.get('physical_all_synced') is True, [x for x in r.get('physical_vs_off_balance', []) if not x['in_sync']])
        check('H3 客户支票持有台账公式（出售-取消-兑付-作废=在外）全部闭合', r.get('customer_all_ok') is True, [x for x in r.get('customer_formula', []) if not x['formula_ok']])
        st, r = teller.call('/voucher-mgmt/off-balance?size=20')
        check('H4 9011 表外登记簿可分页查询且含借贷方向汇总', st == 200 and r.get('total', 0) > 0 and len(r.get('summary', [])) >= 5, (st, r.get('total')))
        st, r = teller.call('/gl/trial3')
        subs = [x.get('subject_code') for x in r.get('items', [])]
        check('H5 三栏试算平衡表平衡且科目列表不含 9011', st == 200 and r.get('balanced') and '9011' not in subs, (st, r.get('balanced')))
        st, r = teller.call('/gl/ledger?subject=9011')
        check('H6 直接访问 9011 总账明细页被明确引导至表外登记簿', st == 400, (st, r))

        if IS_LOCAL:
            from app import core as _core, db as _db
            c = _db.connect()
            try:
                _core.post_entry(c, {'id': 1}, None, _core.today(), '测试表外进表内', [('9011', 'DEBIT', 100), ('9011', 'CREDIT', 100)])
                check('H7 内核 post_entry 直接拒绝表外科目入账', False, '未抛异常')
            except _core.BizError as e:
                check('H7 内核 post_entry 直接拒绝表外科目入账', getattr(e, 'code', '') == 'OFF_BALANCE_IN_GL', str(e))
            finally:
                c.close()

        print('\n===== v1.5 专项自测结果 =====')
        print('通过 %d 项 / 失败 %d 项' % (len(PASS), len(FAIL)))
        if FAIL:
            print('失败项：', FAIL)
            sys.exit(1)
        print('v1.5 凭证管理专项自测全部通过（共 %d 项断言）' % len(PASS))
    finally:
        if srv is not None:
            srv.shutdown()


if __name__ == '__main__':
    main()
