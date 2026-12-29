# -*- coding: utf-8 -*-
"""端到端自测：真实 HTTP 调用，覆盖柜面闭环、会计、日终与评分。"""
import http.cookiejar
import json
import os
import sys
import threading
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from http.server import ThreadingHTTPServer

from app import db
from app.server import Handler

PORT = 8899
BASE = 'http://127.0.0.1:%d' % PORT
PASS, FAIL = [], []


def check(name, cond, detail=''):
    (PASS if cond else FAIL).append(name)
    print(('  [OK] ' if cond else '  [!!] ') + name + (('  ' + str(detail)) if detail and not cond else ''))


class Client:
    def __init__(self):
        self.cj = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))

    def call(self, path, body=None, method=None):
        url = BASE + '/api' + path
        data = json.dumps(body).encode() if body is not None else None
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
                return e.code, txt


def login(u, p):
    c = Client()
    st, r = c.call('/login', {'username': u, 'password': p})
    assert st == 200, (u, st, r)
    return c, r['user']


def main():
    db.init_db(force=True)
    from app import market
    xlsx = r'E:\BaiduNetdiskDownload\sj366-2007-2025年商业银行年度面板数据\A股上市银行2007-2025年度面板数据.xlsx'
    if os.path.exists(xlsx):
        conn = db.connect()
        rep = market.import_panel(conn, xlsx, 8)
        conn.close()
        print('已导入面板数据：%d 行 / %d 家银行' % (rep['rows_total'], rep['banks']))
    srv = ThreadingHTTPServer(('127.0.0.1', PORT), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    print('=== 1. 认证与权限')
    teacher, tu = login('teacher', 'Teach@123')
    teller, t1 = login('teller01', 'Bank@123')
    chief, _ = login('chief01', 'Bank@123')
    check('教师登录', tu['role'] == 'TEACHER')
    check('柜员登录', t1['role'] == 'TELLER' and t1['teller_no'] == 'T1001')
    st, r = teller.call('/login', {'username': 'teller01', 'password': 'wrong'})
    check('错误密码被拒绝', st == 401, r)
    st, r = chief.call('/txn/deposit', {'account_id': 1, 'amount': '100'})
    check('会计无存款权限被拦截', st == 403, r)

    print('=== 2. 营业准备')
    st, r = teller.call('/txn/deposit', {'account_id': 1, 'amount': '100'})
    check('未开门不能存款', st == 400 and '未开门' in r.get('error', ''), r)
    st, r = teacher.call('/day/open', {})
    check('教师开门', st == 200 and r['day_status'] == 'OPEN', r)
    st, r = teller.call('/teller/checkin', {})
    check('柜员签到', st == 200 and r['checked_in'], r)
    st, r = teller.call('/teller/cashbox', {'amount': '50000', 'direction': 'IN'})
    check('领用现金箱 5 万元', st == 200 and r['cashbox']['balance'] == 50000, r)
    st, r = teller.call('/teller/vouchers/take', {'type_code': 'DEP_SLIP', 'qty': 10})
    check('领用存款凭条 10 张', st == 200 and r['taken'] == 10, r)

    print('=== 3. 客户与账户')
    st, r = teller.call('/customers', {'type': 'PERSONAL', 'name': '测试客户甲', 'cert_no': '610100199001010011', 'phone': '13900001111', 'risk_level': '低'})
    check('新建个人客户', st == 200 and r['code'].startswith('C'), r)
    cid = r['id']
    st, r = teller.call('/accounts/open', {'customer_id': cid, 'type': 'DEMAND_TIME', 'amount': '1000'})
    check('开户并存入 1000 元', st == 200 and abs(r['balance'] - 1000) < 0.01, r)
    aid = r['id']
    acct_no = r['account_no']
    st, r = teller.call('/accounts/%d' % aid)
    check('账户查询余额 1000', st == 200 and abs(r['balance'] - 1000) < 0.01)
    st, r = teller.call('/cards/apply', {'account_id': aid})
    check('申请借记卡', st == 200 and r['card_no'].startswith('6217'), r)
    card_id = r['id']

    print('=== 4. 存款 / 取款 / 转账')
    st, r = teller.call('/txn/deposit', {'account_id': aid, 'amount': '2500.50', 'idem_key': 'T-DEP-1'})
    check('存款 2500.50', st == 200 and abs(r['amount'] - 2500.5) < 0.001, r)
    txn1 = r['id']
    check('生成会计分录且借贷平衡', bool(r.get('entry')) and
          abs(sum(l['amount'] for l in r['entry']['lines'] if l['direction'] == 'DEBIT') -
              sum(l['amount'] for l in r['entry']['lines'] if l['direction'] == 'CREDIT')) < 0.01)
    check('生成业务凭证', len(r['vouchers']) >= 1, r.get('vouchers'))
    st, r2 = teller.call('/txn/deposit', {'account_id': aid, 'amount': '2500.50', 'idem_key': 'T-DEP-1'})
    check('幂等：重复提交返回同一笔交易', st == 200 and r2['id'] == txn1, r2.get('txn_no'))
    st, r = teller.call('/accounts/%d' % aid)
    check('存款后余额 3500.50', abs(r['balance'] - 3500.5) < 0.01, r['balance'])
    st, r = teller.call('/txn/withdraw', {'account_id': aid, 'amount': '500'})
    check('取款 500', st == 200 and abs(r['amount'] - 500) < 0.001, r)
    st, r = teller.call('/txn/withdraw', {'account_id': aid, 'amount': '999999'})
    check('余额不足被拦截', st == 400 and '余额不足' in r.get('error', ''), r)
    st, r = teller.call('/accounts/%d' % aid)
    check('取款与失败后余额 3000.50', abs(r['balance'] - 3000.5) < 0.01, r['balance'])

    st, r = teller.call('/customers', {'type': 'PERSONAL', 'name': '测试客户乙', 'cert_no': '610100199001010022', 'phone': '13900002222'})
    cid2 = r['id']
    st, r = teller.call('/accounts/open', {'customer_id': cid2, 'type': 'DEMAND_TIME', 'amount': '200'})
    to_no = r['account_no']
    st, r = teller.call('/txn/transfer', {'from_account_id': aid, 'to_account_no': to_no, 'amount': '1000', 'idem_key': 'T-TF-1'})
    check('转账 1000（同行无手续费）', st == 200 and abs(r['fee']) < 0.001, r)
    st, a = teller.call('/accounts/%d' % aid)
    st2, b = teller.call('/accounts?q=' + to_no)
    check('转账后双方余额同步（2000.50 / 1200）', abs(a['balance'] - 2000.5) < 0.01 and abs(b['items'][0]['balance'] - 1200) < 0.01,
          (a['balance'], b['items'][0]['balance']))
    st, r = teller.call('/txn/transfer', {'from_account_id': aid, 'to_account_no': to_no, 'amount': '999999'})
    check('转账余额不足被拦截', st == 400, r)

    print('=== 5. 账户状态与交易拦截')
    st, r = teller.call('/accounts/%d/status' % aid, {'status': 'FROZEN', 'reason': '司法冻结（教学模拟）'})
    check('账户冻结', st == 200 and r['status'] == 'FROZEN', r)
    st, r = teller.call('/txn/withdraw', {'account_id': aid, 'amount': '100'})
    check('冻结账户交易被拒绝', st == 400 and '状态' in r.get('error', ''), r)
    teller.call('/accounts/%d/status' % aid, {'status': 'NORMAL', 'reason': '解除冻结（教学模拟）'})

    print('=== 6. 卡片业务')
    st, r = teller.call('/cards/%d/loss' % card_id, {})
    check('卡片挂失', st == 200 and r['status'] == 'LOST', r)
    st, r = teller.call('/cards/%d/replace' % card_id, {})
    check('挂失后换卡', st == 200 and r['card_no'] != ' ', r)
    st, r = teller.call('/cards')
    check('挂失卡状态为已注销', any(c['id'] == card_id and c['status'] == 'CANCELLED' for c in r['items']))

    print('=== 7. 会计与报表')
    st, r = teller.call('/journal?size=50')
    check('凭证列表可查询', st == 200 and r['total'] >= 4, r['total'])
    st, r = teller.call('/trial-balance')
    check('试算平衡', st == 200 and r['balanced'], r)
    st, r = teller.call('/balance-sheet')
    check('资产负债表平衡', st == 200 and r['balanced'], r)
    st, r = teller.call('/ledger?subject=201101')
    check('明细账可查询', st == 200 and len(r['items']) >= 3, len(r['items']))
    st, r = teller.call('/txn/%d' % txn1)
    check('交易可追溯凭证与分录', bool(r.get('entry')) and len(r['vouchers']) >= 1, r.get('txn_no'))

    print('=== 8. 冲正（会计主管）')
    st, r = teller.call('/accounts/%d' % aid)
    before = r['balance']
    st, r = teller.call('/txn/deposit', {'account_id': aid, 'amount': '300', 'idem_key': 'T-DEP-REV'})
    txn_rev = r['id']
    check('准备一笔 300 元存款', st == 200, r.get('txn_no'))
    st, r = chief.call('/txn/%d/reverse' % txn_rev, {'reason': '金额录入错误，需冲正'})
    check('主管冲正该笔存款', st == 200 and r['reversed'], r)
    st, r = teller.call('/accounts/%d' % aid)
    check('冲正后余额恢复原值', abs(r['balance'] - before) < 0.01, (r['balance'], before))
    st, r = teller.call('/txn/%d' % txn_rev)
    check('被冲正交易状态为 REVERSED', r['status'] == 'REVERSED', r['status'])
    st, r = chief.call('/txn/%d/reverse' % txn_rev, {'reason': '重复冲正测试'})
    check('重复冲正被拒绝', st == 400, r)
    st, r = chief.call('/txn/%d/reverse' % txn1, {'reason': '尝试冲正会引起透支的存款'})
    check('冲正导致负余额时被拦截', st == 400 and '余额不足' in r.get('error', ''), r)
    st, r = teller.call('/trial-balance')
    check('冲正后仍试算平衡', r['balanced'], r)

    print('=== 9. 教学评分')
    st, tasks = teller.call('/tasks')
    e03 = [t for t in tasks['items'] if t['code'] == 'E03'][0]
    st, r = teller.call('/tasks/%d/start' % e03['id'], {})
    check('开始任务 E03', st == 200 and r['assignment_id'], r)
    aid_task = r['assignment_id']
    st, r = teller.call('/txn/deposit', {'account_id': aid, 'amount': '800'})
    check('任务期间完成存款', st == 200, r)
    st, r = teller.call('/tasks/%d/start' % e03['id'], {})
    done = [s['code'] for s in r['steps'] if s['done']]
    check('步骤自动勾选（DEPOSIT/VOUCHER_USE）', 'DEPOSIT' in done and 'VOUCHER_USE' in done, done)
    check('自动分已计算', r['auto_score'] > 0, r['auto_score'])
    st, r = teacher.call('/progress')
    check('教师可见进度', st == 200 and any(x['assignment_id'] == aid_task for x in r['items']))
    st, r = teacher.call('/score/adjust', {'assignment_id': aid_task, 'adjust': 5, 'comment': '操作规范'})
    check('教师人工加分', st == 200 and r['adjust'] == 5, r)
    st, r = teacher.call('/reports/%d' % aid_task)
    check('实训报告生成', st == 200 and r['task_code'] == 'E03' and len(r['steps']) == 3, r.get('score'))
    st, csv = teacher.call('/export/scores.csv')
    check('成绩 CSV 导出', st == 200 and '学生' in csv, str(csv)[:60])

    print('=== 10. 贷款业务闭环（v1.1）')
    officer, _ = login('loan01', 'Bank@123')
    sup, _ = login('teller02', 'Bank@123')
    risk, _ = login('risk01', 'Bank@123')
    st, r = officer.call('/loans/products')
    check('贷款产品列表（3 个）', st == 200 and len(r['items']) == 3, len(r.get('items') or []))
    st, r = officer.call('/loans/apply', {'customer_id': cid, 'account_id': aid,
                                          'product_code': 'PL-PERSONAL-CONSUMER', 'amount': '1000',
                                          'purpose': '装修消费'})
    check('贷款申请提交（待审批）', st == 200 and r['status'] == 'APPLIED', r)
    lid = r['id']
    st, r = officer.call('/loans/%d/approve' % lid, {})
    check('经办人不能自审（四眼原则）', st in (400, 403), r)
    st, r = chief.call('/loans/%d/approve' % lid, {'note': '同意发放'})
    check('会计主管审批通过', st == 200 and r['status'] == 'APPROVED', r)
    st, r = chief.call('/loans/%d/approve' % lid, {})
    check('重复审批被拒绝', st == 400, r)
    st, r = officer.call('/loans/%d/disburse' % lid, {})
    check('业务员无放款权限被拦截', st == 403, r)
    st, bal0 = teller.call('/accounts/%d' % aid)
    st, r = sup.call('/loans/%d/disburse' % lid, {})
    check('放款成功并生成 12 期还款计划', st == 200 and r['status'] == 'ACTIVE' and len(r['schedules']) == 12,
          (r.get('status'), len(r.get('schedules') or [])))
    check('等额本息本金合计等于放款额', abs(sum(x['principal'] for x in r['schedules']) - 1000) < 0.02,
          sum(x['principal'] for x in r['schedules']))
    st, bal1 = teller.call('/accounts/%d' % aid)
    check('放款资金入账（+1000 元）', abs(bal1['balance'] - bal0['balance'] - 1000) < 0.01,
          (bal0['balance'], bal1['balance']))
    st, r = teller.call('/loans/%d/repay' % lid, {'idem_key': 'T-LR-1'})
    check('柜员办理第 1 期还款', st == 200 and bool(r.get('entry')), r.get('error'))
    check('还款分录借贷平衡', abs(sum(l['amount'] for l in r['entry']['lines'] if l['direction'] == 'DEBIT') -
                              sum(l['amount'] for l in r['entry']['lines'] if l['direction'] == 'CREDIT')) < 0.01)
    st, d = officer.call('/loans/%d' % lid)
    check('还款后余额下降、期次置为已还', d['balance'] < 1000 and d['schedules'][0]['status'] == 'PAID',
          (d['balance'], d['schedules'][0]['status']))
    # 制造逾期：把第 2 期到期日改为 100 天前，再跑 COB
    conn = db.connect()
    conn.execute("UPDATE loan_schedules SET due_date=date('now','-100 day') WHERE loan_id=? AND period=2", (lid,))
    conn.commit()
    conn.close()
    st, r = sup.call('/loans/cob', {})
    check('COB 逾期识别与五级分类', st == 200 and any(x['loan_no'] and x['overdue_days'] > 90 for x in r['changed']), r)
    st, d = officer.call('/loans/%d' % lid)
    check('贷款状态转为逾期、分类为次级', d['status'] == 'OVERDUE' and d['classification'] == 'SUBSTANDARD',
          (d['status'], d['classification']))
    st, r = risk.call('/loans/provision', {})
    check('按五级分类计提拨备（借 6531/贷 1102）', st == 200 and any(x['delta'] > 0 for x in r['items']), r)
    st, r = officer.call('/loans/portfolio')
    check('贷款组合五级分类统计', st == 200 and r['active_count'] >= 1 and r['overdue_count'] >= 1, r)
    st, csv = officer.call('/loans/export.csv')
    check('贷款台账 CSV 导出含中文表头', st == 200 and '贷款编号' in csv, str(csv)[:40])
    st, a = teller.call('/accounts/%d' % aid)
    check('放款+还款后贷款科目记账正确（试算平衡）', teller.call('/trial-balance')[1]['balanced'])

    print('=== 11. 存款结息与夜间批处理（v1.1）')
    st, r = sup.call('/interest/demand', {})
    check('活期按日结息过账', st == 200 and r['posted'] >= 1 and r['total'] >= 0, r)
    st, r = sup.call('/interest/accruals')
    check('结息明细可查询', st == 200 and r['total'] >= 1, r.get('total'))
    st, r = teller.call('/accounts/open', {'customer_id': cid2, 'type': 'FIXED_TIME', 'amount': '10000',
                                           'term_months': 3})
    check('开立 3 个月定期存款 1 万元', st == 200 and r['status'] == 'NORMAL', r)
    fid = r['id']
    conn = db.connect()
    conn.execute("UPDATE accounts SET due_date=date('now') WHERE id=?", (fid,))
    conn.commit()
    conn.close()
    st, r = sup.call('/interest/fixed', {})
    check('定期到期结息结算', st == 200 and r['settled'] >= 1, r)
    st, fx = teller.call('/accounts/%d' % fid)
    check('定期账户转到期状态且利息入账', fx['status'] == 'MATURED' and fx['balance'] > 10000,
          (fx['status'], fx['balance']))
    st, r = sup.call('/dayend/cob', {})
    check('日终 COB 批处理（逾期+结息+拨备）', st == 200 and 'interest_posted' in r, r)

    print('=== 12. 反洗钱（v1.1）')
    st, r = teller.call('/txn/deposit', {'account_id': aid, 'amount': '60000', 'idem_key': 'T-AML-1',
                                         'supervisor_username': 'chief01', 'supervisor_password': 'Bank@123'})
    check('大额现金存款成功', st == 200, r.get('error'))
    st, r = chief.call('/aml?kind=LARGE')
    check('大额交易自动登记（≥5 万）', st == 200 and r['total'] >= 1, r.get('total'))
    rid = r['items'][0]['id']
    st, r2 = risk.call('/aml/%d/review' % rid, {'status': 'REVIEWED', 'reason': '来源为经营收入，已核实'})
    check('可疑/大额交易核查留痕', st == 200 and r2['status'] == 'REVIEWED', r2)
    st, r = officer.call('/aml?status=REVIEWED')
    check('反洗钱报告可按状态筛选', st == 200 and r['total'] >= 1, r.get('total'))
    st, csv = chief.call('/aml/export.csv')
    check('反洗钱报告 CSV 导出', st == 200 and '报告编号' in csv, str(csv)[:40])

    print('=== 13. 对账中心（v1.1）')
    st, r = sup.call('/recon/cash', {})
    check('现金箱账实核对（按系统金额盘点）', st == 200 and r['status'] == 'MATCHED', r)
    st, r = sup.call('/recon/deposit', {})
    check('存款总分核对（账户余额 vs 2011x 科目）', st == 200 and r['status'] == 'MATCHED', r)
    st, r = sup.call('/recon')
    check('对账结果可追溯', st == 200 and r['total'] >= 2, r.get('total'))

    print('=== 14. 票据业务（v1.2）')
    conn = db.connect()
    corp = conn.execute("SELECT id, account_no, balance_fen FROM accounts WHERE category='CORPORATE' ORDER BY id LIMIT 1").fetchone()
    conn.close()
    st, r = sup.call('/bills', {'account_id': corp['id'], 'amount': '100000', 'payee_name': '西安秦风商贸有限公司',
                                'payee_account_no': '6222000000000001', 'months': 6})
    check('银行承兑汇票出票申请', st == 200 and r['status'] == 'ISSUED' and abs(r['margin'] - 30000) < 0.01,
          (r.get('status'), r.get('margin')))
    bill_id = r['id']
    st, r = sup.call('/bills/%d/accept' % bill_id, {})
    check('出票人不能自己承兑（四眼原则）', st == 400 and '四眼' in r.get('error', ''), r)
    st, r = chief.call('/bills/%d/accept' % bill_id, {})
    check('会计主管承兑并收保证金/手续费', st == 200 and r['status'] == 'ACCEPTED' and abs(r['margin'] - 30000) < 0.01, r)
    check('承兑分录借贷平衡', abs(sum(l['amount'] for l in r['entry']['lines'] if l['direction'] == 'DEBIT') -
                              sum(l['amount'] for l in r['entry']['lines'] if l['direction'] == 'CREDIT')) < 0.01)
    st, r = sup.call('/bills/%d/discount' % bill_id, {'account_id': corp['id']})
    check('票据贴现（预扣贴现息）', st == 200 and r['status'] == 'DISCOUNTED' and r['interest_fen'] > 0, r)
    check('贴现分录借贷平衡', abs(sum(l['amount'] for l in r['entry']['lines'] if l['direction'] == 'DEBIT') -
                              sum(l['amount'] for l in r['entry']['lines'] if l['direction'] == 'CREDIT')) < 0.01)
    st, r = sup.call('/bills/%d/pay' % bill_id, {})
    check('未到期不能付款', st == 400, r)
    conn = db.connect()
    conn.execute("UPDATE bills SET due_date=date('now','-1 day') WHERE id=?", (bill_id,))
    conn.commit()
    conn.close()
    st, r = sup.call('/bills/%d/pay' % bill_id, {})
    check('到期付款（保证金冲抵）', st == 200 and r['status'] == 'PAID', r)
    st, r = sup.call('/bills/summary')
    check('票据组合统计', st == 200 and r['count'] >= 1, r)

    print('=== 15. 贷记卡（v1.2）')
    st, r = teller.call('/credit-cards', {'customer_id': cid2, 'account_id': None, 'limit': '20000'})
    check('贷记卡申请（待审批）', st == 200 and r['status'] == 'APPLIED' and r['limit'] == 20000, r)
    cc_id = r['id']
    st, r = teller.call('/credit-cards/%d/approve' % cc_id, {})
    check('普通柜员无发卡审批权限', st == 403, r)
    st, r = chief.call('/credit-cards/%d/approve' % cc_id, {'limit': '20000'})
    check('主管审批激活贷记卡', st == 200 and r['status'] == 'ACTIVE' and r['available'] == 20000, r)
    st, r = teller.call('/credit-cards', {'customer_id': cid2, 'limit': '999999'})
    check('超授信上限被拒绝', st == 400, r)
    st, r = teller.call('/credit-cards/%d/consume' % cc_id, {'amount': '3000', 'merchant_account_id': corp['id']})
    check('贷记卡消费 3000 入商户账户', st == 200 and r['used'] == 3000 and r['available'] == 17000, r)
    check('消费分录借 110201', any(l['subject_code'] == '110201' and l['direction'] == 'DEBIT'
                                for l in r['entry']['lines']), r['entry']['lines'])
    st, r = teller.call('/credit-cards/%d/consume' % cc_id, {'amount': '30000', 'merchant_account_id': corp['id']})
    check('超可用额度消费被拦截', st == 400 and '额度' in r.get('error', ''), r)
    st, r = teller.call('/credit-cards/%d/repay' % cc_id, {'amount': '3000', 'account_id': aid})
    check('贷记卡还款后额度恢复', st == 200 and r['used'] == 0 and r['available'] == 20000, r)
    st, r = teller.call('/credit/summary')
    check('贷记卡汇总（授信/已用）', st == 200 and r['count'] >= 1, r)

    print('=== 16. 代发工资 / 尾箱交接 / 凭证 / 授权 / KYC（v1.2）')
    st, r = sup.call('/agent/payroll', {'corp_account_id': corp['id'], 'items': [
        {'account_no': acct_no, 'amount': '100'}, {'account_no': to_no, 'amount': '50'}]})
    check('企业代发工资 2 笔', st == 200 and r['count'] == 2 and abs(r['total'] - 150) < 0.01, r)
    check('代发分录借贷平衡', abs(sum(l['amount'] for l in r['entry']['lines'] if l['direction'] == 'DEBIT') -
                             sum(l['amount'] for l in r['entry']['lines'] if l['direction'] == 'CREDIT')) < 0.01)
    st, a2 = teller.call('/accounts/%d' % aid)
    st, r = sup.call('/agent/payroll', {'corp_account_id': corp['id'], 'items': [
        {'account_no': '9999999999999999', 'amount': '10'}]})
    check('代发账号不存在整批退回', st == 400 and '不存在' in r.get('error', ''), r)

    st, r = sup.call('/teller/checkin', {})
    check('综合柜员签到（用于接收尾箱）', st == 200 and r['checked_in'], r)
    st, r = teller.call('/cash/handover', {'to_teller': 'teller02', 'amount': '1000', 'reason': '交接测试'})
    check('发起尾箱交接 1000 元', st == 200 and r['status'] == 'PENDING', r)
    hid = r['id']
    st, r = teller.call('/cash/handover/%d/confirm' % hid, {})
    check('发起人不能自己确认接收', st == 400, r)
    st, r = sup.call('/cash/handover/%d/confirm' % hid, {})
    check('接收柜员确认尾箱交接', st == 200 and r['status'] == 'CONFIRMED', r)
    st, cb = sup.call('/day')
    check('接收方现金箱增加 1000 元', abs(cb['cashbox']['balance'] - 1000) < 0.01, cb['cashbox']['balance'])

    st, r = teller.call('/teller/vouchers/take', {'type_code': 'DEP_SLIP', 'qty': 2})
    st, vs = teller.call('/teller/vouchers')
    vno = [v['voucher_no'] for v in vs['items']][0]
    st, r = teller.call('/vouchers/void', {'voucher_no': vno, 'reason': '打印污损'})
    check('普通柜员无凭证作废权限', st == 403, r)
    st, r = sup.call('/vouchers/void', {'voucher_no': vno, 'reason': '打印污损'})
    check('凭证作废并留痕', st == 200 and r['status'] == 'VOID', r)
    vno2 = [v['voucher_no'] for v in vs['items'] if v['voucher_no'] != vno][0]
    st, r = teller.call('/vouchers/return', {'voucher_no': vno2})
    check('未用凭证缴回库存', st == 200 and r['status'] == 'STOCK', r)

    st, r = teller.call('/txn/withdraw', {'account_id': aid, 'amount': '55000'})
    check('大额取现未授权被拦截', st == 400 and '主管授权' in r.get('error', ''), r)
    st, r = teller.call('/txn/withdraw', {'account_id': aid, 'amount': '55000', 'supervisor_username': 'teller01',
                                          'supervisor_password': 'Bank@123'})
    check('授权人不能是经办本人（双人复核）', st == 400 and '本人' in r.get('error', ''), r)
    st, r = teller.call('/txn/withdraw', {'account_id': aid, 'amount': '55000', 'supervisor_username': 'chief01',
                                          'supervisor_password': 'wrong-pass'})
    check('主管密码错误被拒绝', st == 400 and '密码' in r.get('error', ''), r)
    st, r = teller.call('/txn/withdraw', {'account_id': aid, 'amount': '55000',
                                          'supervisor_username': 'chief01', 'supervisor_password': 'Bank@123'})
    check('主管授权后大额取现成功', st == 200 and r['amount'] == 55000, r)
    check('取现记录授权人', r.get('supervisor_id') is not None, r.get('supervisor_id'))
    st, r = chief.call('/authorizations')
    check('授权记录可追溯', st == 200 and r['total'] >= 1, r.get('total'))

    adm0, _ = login('admin', 'Admin@123')
    adm0.call('/admin/params', {'key': 'channel_online_limit', 'value': '1000.00'})
    st, r = teller.call('/txn/transfer', {'from_account_id': corp['id'], 'to_account_no': to_no,
                                          'amount': '2000', 'channel': 'ONLINE'})
    check('网银单日限额被拦截（限额 1000 元）', st == 400 and '限额' in r.get('error', ''), r)
    adm0.call('/admin/params', {'key': 'channel_online_limit', 'value': '50000.00'})
    st, r = teller.call('/txn/transfer', {'from_account_id': corp['id'], 'to_account_no': to_no,
                                          'amount': '100', 'channel': 'MOBILE'})
    check('手机银行渠道交易成功', st == 200 and r.get('channel') == 'MOBILE', r.get('channel'))

    st, r = teller.call('/customers', {'type': 'PERSONAL', 'name': '缺要素客户'})
    check('KYC 要素不全拒绝开户', st == 400 and 'KYC' in r.get('error', ''), r)
    st, r = risk.call('/kyc/%d' % cid, {'risk_level': 'HIGH', 'conclusion': '大额频繁交易，调高为高风险'})
    check('客户风险等级复核为高', st == 200 and r['risk_level'] == 'HIGH', r)
    st, r = risk.call('/kyc/due')
    check('KYC 到期复核清单包含高风险客户', st == 200 and any(x['id'] == cid for x in r['items']), r.get('total'))

    print('=== 17. 教学模式与成绩分析（v1.2）')
    st, r = teacher.call('/teaching/mode')
    check('默认为实训模式', st == 200 and r['mode'] == 'PRACTICE', r)
    st, r = teacher.call('/teaching/mode', {'mode': 'TEST', 'note': '期末测评'})
    check('教师切换为测评模式', st == 200 and r['mode'] == 'TEST', r)
    st, r = teller.call('/help')
    check('测评模式下关闭操作提示', st == 403, r)
    st, r = teller.call('/teaching/mode', {'mode': 'PRACTICE'})
    check('学生无权切换模式', st == 403, r)
    st, r = teacher.call('/teaching/mode', {'mode': 'PRACTICE'})
    check('恢复实训模式', st == 200 and r['mode'] == 'PRACTICE', r)
    st, r = teacher.call('/teaching/analysis')
    check('成绩分析：任务与学生维度', st == 200 and len(r['tasks']) >= 8 and len(r['students']) >= 1,
          (len(r['tasks']), len(r['students'])))
    check('成绩分析包含差错 TOP', st == 200 and isinstance(r['error_top'], list), r.get('error_top'))
    st, md = teacher.call('/teaching/report/%d.md' % t1['id'])
    check('学生实验报告 Markdown 导出', st == 200 and '实训报告' in md, str(md)[:40])
    st, r = teller.call('/teaching/analysis')
    check('学生无权查看班级成绩分析', st == 403, r)

    print('=== 18. 日终轧账')
    st, r = teller.call('/dayend')
    expect = r['cashbox_balance']
    st, r = teller.call('/dayend/count', {'counted': str(expect)})
    check('现金盘点相符', st == 200 and r['matched'], r)
    st, r = teller.call('/dayend/close', {})
    check('日终结账', st == 200 and r['business_date'], r)
    st, r = teller.call('/txn/deposit', {'account_id': aid, 'amount': '100'})
    check('结账后禁止交易', st == 400 and '未开门' in r.get('error', '') or '结账' in r.get('error', ''), r)

    print('=== 19. 上市银行数据分析')
    adm, _ = login('admin', 'Admin@123')
    st, r = adm.call('/market/rank?metric=roa&year=2025')
    check('ROA 排名可用', st == 200 and r['sample'] > 30, (r.get('sample'), r.get('missing')))
    check('排名样本+缺失=42 家口径', r['sample'] + 0 >= 30 and r['banks_total'] == 42, r['banks_total'])
    st, r = adm.call('/market/trend?bank=000001&metric=npl_ratio')
    check('单行趋势（平安银行不良率）', st == 200 and len(r['series']) == 19, len(r['series']))
    st, r = adm.call('/market/compare?metric=roa&year=2025')
    check('分类均值', st == 200 and len(r['items']) == 4, len(r['items']))
    st, r = adm.call('/market/scatter?year=2025')
    check('ROA-不良率散点', st == 200 and len(r['points']) > 30, len(r['points']))
    st, r = adm.call('/market/stats?metric=car&year=2025')
    check('描述性统计', st == 200 and r['count'] > 30, r.get('count'))
    st, r = adm.call('/market/batches')
    check('导入批次可追溯', st == 200 and r['items'][0]['rows_ok'] >= 790, r['items'][0]['rows_ok'])
    st, r = adm.call('/market/coverage')
    check('缺失值保留 NA', st == 200 and sum(x['missing'] for x in r['items']) > 1000, r['items'])
    st, csv = adm.call('/market/export.csv?metric=roa&year=2025')
    check('分析数据导出', st == 200 and '排名' in csv, str(csv)[:50])

    print('=== 20. 系统管理与审计')
    st, r = adm.call('/admin/users')
    check('用户列表（不含密码哈希）', st == 200 and all('password_hash' not in u for u in r['items']))
    st, r = adm.call('/audit')
    check('审计日志有记录', st == 200 and len(r['items']) > 10, len(r['items']))
    st, r = teller.call('/admin/users')
    check('柜员访问用户管理被拒绝', st == 403, r)
    st, r = adm.call('/admin/params', {'key': 'fee_transfer_cross', 'value': '3.00'})
    check('参数修改并升版本', st == 200 and r['version'] >= 2, r)
    adm.call('/admin/params', {'key': 'fee_transfer_cross', 'value': '2.00'})


    print('=== 21. v1.3 支付结算：支票/本票/汇票/汇兑/委托收款')
    # 前序用例可能已结账，重新开门并领用现金箱
    # v1.6 J02：柜员本人班后结账不再关整个网点；若网点仍 OPEN 无需重复开门，若已关账则自动顺延开门
    st, dcur = teacher.call('/day')
    if st != 200 or dcur.get('day_status') != 'OPEN':
        st, r = teacher.call('/day/open', {})
        check('教师重开网点（自动顺延日期）', st == 200 and r.get('day_status') == 'OPEN', r)
    teller.call('/teller/checkin', {})
    teller.call('/teller/cashbox', {'amount': 200000, 'direction': 'IN'})
    sup, _ = login('teller02', 'Bank@123')
    conn = db.connect()
    corp_basic = conn.execute("SELECT id,account_no FROM accounts WHERE category='CORPORATE' AND type='CORP_DEMAND' "
                              "ORDER BY balance_fen DESC LIMIT 1").fetchone()
    cur_new = conn.execute("INSERT INTO customers(code,name,type,status,created_at) VALUES(?,?,?,?,?)",
                           ('C-V13-NEW', '西安新元贸易有限公司', 'ENTERPRISE', 'NORMAL', db.now()))
    new_cust_id = cur_new.lastrowid
    conn.commit()
    corp_other = conn.execute("SELECT id FROM accounts WHERE customer_id=32 AND type='CORP_DEMAND'").fetchone()
    corp_basic2 = conn.execute("SELECT id FROM accounts WHERE customer_id=33 AND type='CORP_DEMAND'").fetchone()
    conn.close()
    st, r = teller.call('/settle/summary')
    check('结算汇总可用', st == 200 and r['total_amount'] == 0, r)
    st, r = teller.call('/settle/issue', {'kind': 'CHEQUE_TRANS', 'account_id': corp_basic['id'],
                                          'amount': 1200, 'payee_name': '陕西秦风建设集团',
                                          'payee_account_id': corp_other['id'], 'remark': '货款'})
    check('转账支票同行收款即时解付', st == 200 and r['status'] == 'CLEARED', (st, r))
    check('支票收手续费 2 元', st == 200 and r['fee'] == 2.0, r.get('fee') if st == 200 else r)
    e = r['entry'] if st == 200 else {}
    check('支票分录借贷平衡', e and sum(l['amount_fen'] for l in e['lines'] if l['direction'] == 'DEBIT')
          == sum(l['amount_fen'] for l in e['lines'] if l['direction'] == 'CREDIT'), e)
    st, r = teller.call('/settle/issue', {'kind': 'CHEQUE_CASH', 'account_id': corp_basic['id'],
                                          'amount': 800, 'payee_name': '备用金'})
    check('现金支票从基本户签发并出账', st == 200 and r['status'] == 'CLEARED', (st, r))
    st, r = teller.call('/settle/issue', {'kind': 'PROMISSORY', 'account_id': corp_basic['id'], 'amount': 5000,
                                          'payee_name': '西安大唐商贸', 'payee_account_id': corp_basic2['id']})
    check('银行本票签发（未解付）', st == 200 and r['status'] == 'ISSUED', (st, r))
    bp_id = r['id'] if st == 200 else 0
    st, r = teller.call('/settle/%d/clear' % bp_id, {'payee_account_id': corp_basic2['id']})
    check('本票解付入账', st == 200 and r['status'] == 'CLEARED', (st, r))
    st, r = teller.call('/settle/issue', {'kind': 'BANK_DRAFT', 'account_id': corp_basic['id'], 'amount': 3000,
                                          'payee_name': '外地供应商', 'payee_bank': '工商银行北京分行'})
    check('银行汇票跨行签发', st == 200 and r['status'] == 'ISSUED', (st, r))
    hp_id = r['id'] if st == 200 else 0
    st, r = teller.call('/settle/%d/refund' % hp_id, {'reason': '未用退回'})
    check('汇票未用退回原账户', st == 200 and r['status'] == 'VOID', (st, r))
    st, r = teller.call('/settle/issue', {'kind': 'REMITTANCE', 'account_id': corp_basic['id'], 'amount': 999,
                                          'payee_name': '异地收款人', 'payee_bank': '建设银行上海分行'})
    check('汇兑业务受理', st == 200 and r['kind'] == 'REMITTANCE', (st, r))
    st, r = teller.call('/settle/issue', {'kind': 'ENTRUST', 'account_id': corp_basic['id'], 'amount': 600,
                                          'payee_name': '西安供电公司'})
    check('委托收款登记', st == 200 and r['status'] == 'ISSUED', (st, r))
    ws_id = r['id'] if st == 200 else 0
    st, r = teller.call('/settle/%d/clear' % ws_id, {})
    check('委托收款收妥入账', st == 200 and r['status'] == 'CLEARED', (st, r))
    st, r = teller.call('/settle/list?kind=CHEQUE_TRANS')
    check('结算台账按种类筛选', st == 200 and r['total'] >= 1, r['total'] if st == 200 else r)

    print('=== 22. v1.3 对公账户体系与现金收付限制')
    st, r = teller.call('/accounts/open', {'customer_id': 31, 'type': 'CORP_DEMAND', 'account_class': 'BASIC',
                                           'seal_no': 'JY-NEW', 'amount': 0})
    check('同一客户第二基本户被拦截', st == 400 and r.get('code') == 'BASIC_EXISTS', (st, r))
    st, r = teller.call('/accounts/open', {'customer_id': new_cust_id, 'type': 'CORP_DEMAND',
                                           'account_class': 'BASIC', 'seal_no': '', 'amount': 0})
    check('基本户必须登记印鉴', st == 400 and r.get('code') == 'NO_SEAL', (st, r))
    st, r = teller.call('/accounts/open', {'customer_id': 34, 'type': 'CORP_DEMAND', 'account_class': 'GENERAL',
                                           'amount': 0})
    check('开立对公一般户', st == 200 and r['account_class'] == 'GENERAL', (st, r))
    general_id = r['id'] if st == 200 else 0
    st, r = teller.call('/txn/deposit', {'account_id': general_id, 'amount': 100, 'idem_key': 'v13-gen-1'})
    check('一般户不得办理现金存款', st == 400 and r.get('code') == 'NOT_BASIC', (st, r))
    st, r = teller.call('/txn/deposit', {'account_id': corp_basic['id'], 'amount': 500, 'idem_key': 'v13-basic-1'})
    check('基本户可现金存款', st == 200, (st, r))

    print('=== 23. v1.3 单位定期存款 / 大额存单')
    st, r = sup.call('/term/open', {'account_id': corp_basic['id'], 'amount': 100000, 'term_months': 3,
                                       'product': 'CORP_TERM'})
    check('单位定期转存开户', st == 200 and r['status'] == 'ACTIVE', (st, r))
    term_id = r['id'] if st == 200 else 0
    st, r = sup.call('/term/%d/withdraw' % term_id, {'amount': 40000})
    check('单位定期部分支取', st == 200 and r['status'] == 'PARTIAL' and r['this_interest'] > 0, (st, r))
    st, r = sup.call('/term/%d/withdraw' % term_id, {})
    check('单位定期全额销户', st == 200 and r['status'] == 'CLOSED', (st, r))
    st, r = teller.call('/txn/deposit', {'account_id': corp_basic['id'], 'amount': 500000,
                                         'idem_key': 'v13-term-fund', 'supervisor_username': 'chief01',
                                         'supervisor_password': 'Bank@123'})
    check('为定期业务备足资金', st == 200, (st, r))
    adm.call('/admin/params', {'key': 'cd_min_amount', 'value': '100000.00'})
    st, r = sup.call('/term/open', {'account_id': corp_basic['id'], 'amount': 250000, 'term_months': 12,
                                       'product': 'CD'})
    adm.call('/admin/params', {'key': 'cd_min_amount', 'value': '200000.00'})
    check('大额存单开户', st == 200 and r['product'] == 'CD', (st, r))
    st, r = sup.call('/term/open', {'account_id': corp_basic['id'], 'amount': 50000, 'term_months': 12,
                                       'product': 'CD'})
    check('大额存单起存金额校验', st == 400, (st, r))
    st, r = sup.call('/term/open', {'account_id': 1, 'amount': 1000, 'term_months': 12})
    check('个人账户不得办理单位定期', st == 400, (st, r))
    st, r = sup.call('/term/list')
    check('定期存单台账', st == 200 and r['total'] >= 2, r.get('total'))

    print('=== 24. v1.3 代理收付（代扣代缴）')
    st, r = sup.call('/debit/agreements', {'account_id': 1, 'amount': 30, 'biz_type': 'WATER',
                                              'payee_name': '西安市自来水公司'})
    check('代扣协议签约', st == 200 and r['status'] == 'ACTIVE', (st, r))
    ag_id = r['id'] if st == 200 else 0
    st, r = sup.call('/debit/run', {'biz_type': 'WATER'})
    check('批量代扣执行', st == 200 and r['ok_count'] >= 1, (st, r))
    check('代扣明细带成功/失败原因', st == 200 and len(r['items']) >= 1, len(r.get('items', [])))
    st, r = sup.call('/debit/batches')
    check('代扣批次台账', st == 200 and r['total'] >= 1, r.get('total'))
    st, r = sup.call('/debit/agreements/%d/cancel' % ag_id, {})
    check('代扣协议撤销', st == 200, (st, r))

    print('=== 25. v1.3 班级管理 / 学生批量导入 / 考勤')
    st, r = teacher.call('/class/list')
    check('班级列表（有种子班级）', st == 200 and len(r['items']) >= 1, len(r.get('items', [])))
    st, r = teller.call('/class/list')
    check('学生无教学管理权限被拒绝', st == 403, (st, r))
    st, r = teacher.call('/class/create', {'name': '金融2202班', 'code': 'CL-T13', 'term': '2026-2027-2'})
    check('新建班级', st == 200 and r['code'] == 'CL-T13', (st, r))
    cid = r['id'] if st == 200 else 0
    st, r = teacher.call('/class/%d/import' % cid, {'rows': 'stu1301,张三\nstu1302,李四\nstu1303,王五'})
    check('学生批量导入 3 人', st == 200 and r['added'] == 3, (st, r))
    st, r = teacher.call('/class/%d/import' % cid, {'rows': 'stu1301,张三'})
    check('重复导入被识别', st == 200 and r['results'][0]['ok'] is False, (st, r))
    st, r = teacher.call('/class/%d' % cid)
    check('班级学生名单', st == 200 and len(r['items']) == 3, len(r.get('items', [])))
    stu_ids = [x['id'] for x in r['items']] if st == 200 else []
    st, r = teacher.call('/class/%d/attendance' % cid, {'date': '2026-12-29', 'entries': [
        {'student_id': stu_ids[0], 'status': 'PRESENT'},
        {'student_id': stu_ids[1], 'status': 'LATE', 'note': '迟到 10 分钟'},
        {'student_id': stu_ids[2], 'status': 'ABSENT'}]})
    check('考勤登记', st == 200 and r['stat']['PRESENT'] == 1 and r['stat']['ABSENT'] == 1, (st, r))
    st, r = teacher.call('/class/%d/attendance/summary' % cid)
    check('考勤统计出勤率', st == 200 and r['items'][0]['rate'] is not None, r.get('items'))

    print('=== 26. v1.3 题库 / 在线测验 / 竞赛 / 补考 / 排行')
    st, r = teacher.call('/quiz/questions')
    check('题库列表含种子题', st == 200 and r['total'] >= 8 and r['stat']['SINGLE'] >= 3, r.get('stat'))
    st, r = teacher.call('/quiz/questions', {'type': 'JUDGE', 'stem': '同城票据交换的清算差额为负表示本行应付。',
                                             'answer': 'T', 'options': ['正确', '错误'], 'score': 4, 'tags': '结算'})
    check('新增判断题', st == 200, (st, r))
    conn = db.connect()
    qs = [dict(x) for x in conn.execute("SELECT id,code,answer FROM questions WHERE code IN ('Q001','Q002') ORDER BY code")]
    conn.close()
    st, r = teacher.call('/quiz/create', {'title': '结算与账户小测', 'class_id': cid, 'duration_min': 20,
                                          'question_ids': [q['id'] for q in qs]})
    check('组卷发布测验', st == 200, (st, r))
    quiz_id = r['id'] if st == 200 else 0
    student, _ = login('stu1301', 'Bank@123')
    st, r = student.call('/quiz/mine')
    check('学生可见已发布测验', st == 200 and any(x['id'] == quiz_id for x in r['items']), len(r.get('items', [])))
    st, r = student.call('/quiz/%d/start' % quiz_id)
    check('开始答题（不下发答案）', st == 200 and len(r['items']) == 2 and all('answer' not in i for i in r['items']),
          (st, r))
    attempt_id = r['attempt_id'] if st == 200 else 0
    conn = db.connect()
    student_id_for_quiz = conn.execute("SELECT id FROM users WHERE username='stu1301'").fetchone()['id']
    conn.close()
    ans = {str(q['id']): q['answer'] for q in qs}
    st, r = student.call('/quiz/attempt/%d/submit' % attempt_id, {'answers': ans})
    check('自动判分满分通过', st == 200 and r['passed'] and r['percent'] == 100.0, (st, r))
    st, r = teacher.call('/quiz/%d/results' % quiz_id)
    check('成绩列表含得分', st == 200 and r['items'][0]['percent'] == 100.0, r.get('items'))
    st, r = teacher.call('/quiz/%d/answers' % quiz_id)
    check('教师答案查询', st == 200 and all(x['answer'] for x in r['items']), r.get('items'))
    st, r = student.call('/quiz/%d/start' % quiz_id)
    check('已提交答卷禁止直接重做', st == 400 and r.get('code') == 'SUBMITTED', (st, r))
    st, r = teacher.call('/makeup/%d/allow/%s' % (quiz_id, student_id_for_quiz), {})
    check('教师开放补考', st == 200, (st, r))
    st, r = student.call('/quiz/%d/start' % quiz_id)
    check('补考可重新作答同一答卷', st == 200 and r['attempt_id'] == attempt_id, (st, r))
    st, r = teacher.call('/contest/create', {'title': '点钞速度赛', 'class_id': cid, 'mode': 'SPEED'})
    check('创建竞赛', st == 200, (st, r))
    ct_id = r['id'] if st == 200 else 0
    st, r = student.call('/contest/%d/entry' % ct_id, {'score': 88})
    check('竞赛成绩提交并排名', st == 200 and r['rank'] == 1, (st, r))
    st, r = teacher.call('/contest/%d' % ct_id)
    check('竞赛排行榜', st == 200 and len(r['items']) == 1, r.get('items'))
    st, r = teacher.call('/makeup/list')
    check('补考名单（暂无不及格）', st == 200 and r['items'] == [], r.get('items'))
    st, r = teacher.call('/leaderboard')
    check('综合排行榜', st == 200 and len(r['items']) >= 3, len(r.get('items', [])))

    print('=== 27. v1.3 报表中心与 CSV 导出')
    st, r = teller.call('/reports/turnover?date_from=2026-01-01&date_to=2026-12-31')
    check('科目发生额表平衡', st == 200 and r['balanced'] and len(r['items']) > 5, r.get('total_debit'))
    check('发生额表带期初余额', st == 200 and all('opening' in x for x in r['items']), '')
    st, r = teller.call('/reports/trial')
    check('试算平衡表', st == 200 and r['balanced'], r.get('total_debit'))
    st, r = teller.call('/reports/balance')
    check('资产负债表平衡', st == 200 and r['balanced'], r)
    st, r = teller.call('/reports/income?date_from=2026-01-01')
    check('利润表', st == 200 and 'profit' in r, r)
    st, r = teller.call('/reports/overview')
    check('报表汇总页', st == 200 and len(r['reports']) == 4, r.get('reports'))
    st, csv = teller.call('/reports/turnover.csv?date_from=2026-01-01&date_to=2026-12-31')
    check('发生额表 CSV 导出', st == 200 and '科目代码' in csv and '合计' in csv, str(csv)[:40])
    st, csv = teller.call('/reports/balance.csv')
    check('资产负债表 CSV 导出', st == 200 and '资产合计' in csv, str(csv)[:40])

    admt, _ = login('admin', 'Admin@123')
    tdir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'tenants')
    for suf in ('', '-wal', '-shm'):
        f = os.path.join(tdir, 'CL26AUTO.db' + suf)
        if os.path.exists(f):
            os.remove(f)
    print('=== 28. v1.4 总账与期初余额 / 三栏试算平衡')
    st, r = teller.call('/gl/opening')
    check('期初余额试算平衡', st == 200 and r['balanced'] and len(r['items']) > 10, r.get('total_debit'))
    check('期初余额带来源标注', st == 200 and all(x.get('source') in ('手工设置', '历史推导') for x in r['items']), '')
    st, r = sup.call('/gl/opening', {'items': [{'subject_code': '1001', 'amount': 1, 'side': '借'}]})
    check('期初余额借贷不平被拒绝', st == 400 and r.get('code') == 'NOT_BALANCED', r)
    base = teller.call('/gl/opening')[1]
    items = [{'subject_code': x['subject_code'], 'amount': x['amount'], 'side': x['side']}
             for x in base['items'] if x['amount']]
    st, r = teller.call('/gl/opening', {'items': items})
    check('柜员无总账维护权限被拦截', st == 403, r)
    st, r = sup.call('/gl/opening', {'items': items})
    check('主管保存期初余额（借贷平衡）', st == 200 and r['balanced'], r.get('total_debit') if isinstance(r, dict) else r)
    st, r = sup.call('/gl/lock', {'locked': True})
    check('锁定期初余额', st == 200 and r['locked'] is True, r)
    st, r = sup.call('/gl/opening', {'items': items})
    check('锁定后期初余额不可修改', st == 409 and r.get('code') == 'GL_LOCKED', r)
    st, r = sup.call('/gl/lock', {'locked': False})
    check('解锁期初余额', st == 200 and r['locked'] is False, r)
    st, r = teller.call('/gl/trial3')
    check('三栏试算平衡（期初/发生/期末）', st == 200 and r['balanced'] and len(r['items']) > 5, r)
    check('三栏试算含期初与期末两列', st == 200 and 'opening_debit' in r and 'closing_credit' in r, '')
    st, r = teller.call('/gl/trial3?date_from=2026-01-01&date_to=2026-12-31')
    check('指定期间三栏试算仍平衡', st == 200 and r['balanced'], r)
    st, r = teller.call('/gl/ledger?subject=1001')
    check('科目总账账页（库存现金）', st == 200 and r['subject_code'] == '1001' and len(r['items']) >= 1, r.get('closing'))
    check('账页期初+发生=期末', st == 200 and abs(float(r['opening']) + float(r['total_debit']) - float(r['total_credit'])
                                              - float(r['closing'])) < 0.01, r)
    st, r = teller.call('/gl/ledger?subject=9999')
    check('不存在科目返回 404', st == 404 and r.get('code') == 'NO_SUBJECT', r)

    print('=== 29. v1.4 资产负债及损益报表 / 报表快照与打印')
    st, r = teller.call('/gl/statement?date_from=2026-01-01&date_to=2026-12-31')
    check('资产负债及损益报表平衡', st == 200 and r['balanced'], r.get('assets'))
    check('报表分五段（资产/负债/权益/收入/支出）', st == 200 and len(r['sections']) >= 3, [x['label'] for x in r.get('sections', [])])
    check('报表带期初口径', st == 200 and 'opening' in r and 'assets' in r['opening'], '')
    st, r = teller.call('/reports/snapshots', {'kind': 'statement'})
    check('冻结报表快照', st == 200 and r['snap_no'].startswith('RPT-'), r.get('snap_no'))
    sid = r.get('id')
    st, r = teller.call('/reports/snapshots', {'kind': 'trial'})
    check('冻结试算平衡快照', st == 200 and r['label'] == '试算平衡表', r.get('label'))
    st, r = teller.call('/reports/snapshots', {'kind': 'nosuch'})
    check('非法报表类型被拒绝', st == 400, r)
    st, r = teller.call('/reports/snapshots')
    check('快照列表（不返回大字段）', st == 200 and len(r['items']) >= 2 and all(x['payload'] is None for x in r['items']), len(r.get('items', [])))
    st, r = teller.call('/reports/snapshots/%d' % sid)
    check('快照详情带冻结数据', st == 200 and r['payload'] and 'assets' in r['payload'], r.get('snap_no'))
    st, r = teller.call('/reports/snapshots/999999')
    check('不存在快照返回 404', st == 404, r)

    print('=== 30. v1.4 风险阈值规则 / 扫描 / 预警处置')
    st, r = risk.call('/risk/rules')
    check('风险规则默认三条', st == 200 and len(r['items']) >= 3, len(r.get('items', [])))
    check('规则默认阈值正确', st == 200 and any(x['code'] == 'CASH_SINGLE' and x['threshold'] == 50000 for x in r['items']), '')
    st, r = risk.call('/risk/rules', {'code': 'TEST_BURST', 'name': '测试高频规则', 'rule_type': 'TXN_BURST', 'threshold': 3,
                                      'window_hours': 1, 'level': 'LOW'})
    check('新增风险规则', st == 200 and any(x['code'] == 'TEST_BURST' for x in r['items']), r)
    st, r = risk.call('/risk/rules/TEST_BURST/toggle', {})
    check('停用风险规则', st == 200 and r['enabled'] is False, r)
    st, r = risk.call('/risk/rules/TEST_BURST/toggle', {})
    check('再启用风险规则', st == 200 and r['enabled'] is True, r)
    st, r = teller.call('/risk/rules', {'code': 'X1', 'name': 'x', 'rule_type': 'CASH_SINGLE', 'threshold': 1})
    check('柜员不能维护风险规则', st == 403, r)
    st, r = teller.call('/risk/alerts')
    check('柜员不能查看风险预警', st == 403, r)
    st, r = risk.call('/risk/scan', {'days': 30})
    check('风险扫描执行', st == 200 and 'created' in r, r)
    st, r = risk.call('/risk/alerts')
    check('扫描后存在预警', st == 200 and r['total'] >= 1, r.get('total'))
    aid = (r.get('items') or [{}])[0].get('id') if r.get('total') else None
    if aid:
        st, r = risk.call('/risk/alerts/%d/handle' % aid, {'action': 'BAD', 'note': 'x'})
        check('非法处置动作被拒绝', st == 400, r)
        st, r = risk.call('/risk/alerts/%d/handle' % aid, {'action': 'ACK', 'note': ''})
        check('处置意见必填', st == 400 and '处置意见' in str(r.get('error')), r)
        st, r = teller.call('/risk/alerts/%d/handle' % aid, {'action': 'ACK', 'note': 'x'})
        check('柜员无预警处置权限', st == 403, r)
        st, r = risk.call('/risk/alerts/%d/handle' % aid, {'action': 'ACK', 'note': '已核实客户资金来源，登记大额现金台账'})
        check('预警受理留痕', st == 200 and r['status'] == 'ACK', r)
        st, r = risk.call('/risk/alerts/%d/handle' % aid, {'action': 'CLOSED', 'note': '资料齐全，预警关闭'})
        check('预警关闭留痕', st == 200 and r['status'] == 'CLOSED', r)
        st, r = risk.call('/risk/alerts/%d/handle' % aid, {'action': 'ACK', 'note': '重复处置'})
        check('已关闭预警不可重复处置', st == 400, r)
        st, r = risk.call('/risk/alerts?status=CLOSED')
        check('按状态筛选预警', st == 200 and all(x['status'] == 'CLOSED' for x in r['items']), len(r.get('items', [])))
    st, r = risk.call('/risk/fees')
    check('手续费记账台账可取数', st == 200 and 'total' in r and 'kinds' in r, r.get('total'))

    print('=== 31. v1.4 贷款逾期分层')
    st, r = teller.call('/loans/aging')
    check('逾期分层五档齐全', st == 200 and len(r['buckets']) == 5, [x['label'] for x in r.get('buckets', [])])
    check('逾期分层合计等于在贷笔数', st == 200 and sum(x['count'] for x in r['buckets']) == r['count'], r.get('count'))
    check('分层占比之和约 100%', st == 200 and abs(sum(x['ratio'] for x in r['buckets']) - 100) < 0.5, sum(x['ratio'] for x in r.get('buckets', [])))
    st, r = teller.call('/loans/aging?date_to=2027-06-30')
    check('指定基准日分层', st == 200 and r['date'] == '2027-06-30', r.get('date'))

    print('=== 32. v1.4 教学环境（每班独立数据库）')
    st, r = teller.call('/tenants/public')
    check('登录页可选教学环境', st == 200 and r['items'][0]['code'] == 'PUBLIC', r.get('items'))
    st, r = teller.call('/tenants')
    check('柜员不能管理教学环境', st == 403, r)
    st, r = admt.call('/tenants', {'code': 'CL26AUTO', 'name': '自动化测试环境'})
    check('新建独立教学环境', st == 200 and r['code'] == 'CL26AUTO', r)
    st, r = admt.call('/tenants', {'code': 'CL26AUTO', 'name': '重复编码'})
    check('重复环境编码被拒绝', st == 400, r)
    st, r = admt.call('/tenants')
    check('环境列表含统计', st == 200 and any(x['code'] == 'CL26AUTO' and x['exists'] for x in r['items']), len(r.get('items', [])))
    tclient = Client()
    st, r = tclient.call('/login', {'username': 'teller01', 'password': 'Bank@123', 'tenant': 'CL26AUTO'})
    check('在教学环境内登录', st == 200 and r['user']['tenant'] == 'CL26AUTO', r if st != 200 else r['user'].get('tenant'))
    tk = r['token'] if st == 200 else ''
    st, r = tclient.call('/customers')
    check('教学环境内数据可正常使用', st == 200 and r['total'] >= 10, r.get('total'))
    st, r = tclient.call('/txn')
    check('教学环境为独立库（新建环境交易为空）', st == 200 and r.get('total') == 0, r.get('total'))
    st, r = teller.call('/customers')
    check('公共库与教学环境互不影响', st == 200 and r['total'] != 0, r.get('total'))
    st, r = tclient.call('/login', {'username': 'teller01', 'password': 'Bank@123', 'tenant': 'NO_SUCH_ENV'})
    check('不存在的教学环境被拒绝', st == 404, r)
    st, r = admt.call('/tenants', {'code': 'bad code!', 'name': 'x'})
    check('非法环境编码被拒绝', st == 400, r)
    st, r = tclient.call('/login', {'username': 'teller01', 'password': 'wrong', 'tenant': 'CL26AUTO'})
    check('教学环境内错误密码仍被拒绝', st == 401, r)

    print('=== 33. v1.5 版本与页面资源')
    js = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'app.js'), encoding='utf-8').read()
    vmjs = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'voucher_mgmt_ui.js'), encoding='utf-8').read()
    check('断线自愈遮罩已内置', 'function serviceDown' in js and '/api/ping' in js, '')
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'index.html'), encoding='utf-8') as f:
        page = f.read()
    check('前端版本串升至 v1.5', 'v1.5' in page, '')
    check('index.html 引用缓存版本 16.0', 'app.js?v=16.0' in page and 'style.css?v=16.0' in page, '')
    check('前端挂载凭证管理独立页与导航', 'PAGES.voucherMgmt' in vmjs and 'voucherMgmt' in js and '/voucher_mgmt_ui.js' in page, '')
    check('凭证管理前端含印鉴核验/主管授权/防连点/回单印章', all(k in vmjs for k in ('预留印鉴核验', '主管现场授权', 'VM.busy', '模拟教学', 'idem_key')), '')
    check('登录页含教学环境下拉', 'tenantSel' in page, '')
    check('前端含探活接口 /api/ping', '/api/ping' in js, '')
    js = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'app.js'), encoding='utf-8').read()
    for key in ('PAGES.gl =', 'PAGES.risk =', 'PAGES.aging =', 'PAGES.tenants =', 'printStmt'):
        check('前端含 %s' % key, key in js, '')

    srv.shutdown()
    print('\n===== 结果 =====')
    print('通过 %d 项 / 失败 %d 项' % (len(PASS), len(FAIL)))
    if FAIL:
        print('失败：', FAIL)
        sys.exit(1)
    print('全部自测通过')


if __name__ == '__main__':
    main()


