# -*- coding: utf-8 -*-
"""打包产物自测：启动 dist 下的 EXE，验证页面、登录、业务接口，然后退出。"""
import json
import os
import subprocess
import sys
import time
import urllib.request

DIST = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(os.path.dirname(DIST), 'dist')
EXE = os.path.join(DIST, '商业银行综合业务仿真实训平台-v1.6-便携版.exe')
PORT = 8901
BASE = 'http://127.0.0.1:%d' % PORT


def req(path, data=None, cookie=''):
    body = json.dumps(data).encode() if data is not None else None
    r = urllib.request.Request(BASE + path, data=body, method='POST' if body else 'GET')
    r.add_header('Content-Type', 'application/json')
    if cookie:
        r.add_header('Cookie', cookie)
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            raw = resp.read()
            ck = resp.headers.get('Set-Cookie', '')
            return resp.status, json.loads(raw) if raw[:1] in b'{[' else raw.decode(), ck
    except urllib.error.HTTPError as e:
        raw = e.read()
        return e.code, json.loads(raw) if raw[:1] in b'{[' else raw.decode(), ''


def main():
    if not os.path.exists(EXE):
        print('EXE 不存在：%s' % EXE)
        sys.exit(1)
    print('启动 %s（%.1f MB）' % (EXE, os.path.getsize(EXE) / 1048576))
    env = dict(os.environ, BPSP_PORT=str(PORT))
    p = subprocess.Popen([EXE], cwd=DIST, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    ok = 0
    fail = 0
    try:
        for _ in range(90):
            time.sleep(1)
            try:
                st, body, _ = req('/')
                if st == 200 and '实训' in body:
                    print('[OK] 首页可访问，长度 %d' % len(body))
                    ok += 1
                    break
            except Exception:
                continue
        else:
            print('[!!] 服务未在 90 秒内就绪')
            fail += 1

        st, r, ck = req('/api/login', {'username': 'teller01', 'password': 'Bank@123'})
        c = [x.split(';')[0] for x in ck.split(',') if 'bpsp_sid' in x]
        cookie = c[0] if c else ''
        if st == 200 and r.get('user', {}).get('username') == 'teller01' and cookie:
            print('[OK] EXE 内登录成功，会话 Cookie 正常')
            ok += 1
        else:
            print('[!!] 登录失败：%s %s' % (st, str(r)[:200]))
            fail += 1

        st, r, _ = req('/api/market/rank?metric=roa&year=2025', cookie=cookie)
        items = r.get('items', []) if isinstance(r, dict) else []
        if st == 200 and len(items) >= 40 and items[0]['name'].startswith('招商'):
            print('[OK] 面板数据随包生效：ROA 榜首 %s %.4f%%（样本 %d 家）'
                  % (items[0]['name'], items[0]['value'], len(items)))
            ok += 1
        else:
            print('[!!] 面板数据异常：%s %s' % (st, str(r)[:200]))
            fail += 1

        st, r, _ = req('/api/dashboard', cookie=cookie)
        if st == 200:
            print('[OK] 工作台接口正常：%s' % list(r.keys())[:6])
            ok += 1
        else:
            print('[!!] 工作台接口失败：%s' % st)
            fail += 1

        # v1.1 新增模块：贷款 / 反洗钱 / 对账 / 结息
        st, r, _ = req('/api/loans/products', cookie=cookie)
        prods = r.get('items', []) if isinstance(r, dict) else []
        if st == 200 and len(prods) == 3:
            print('[OK] v1.1 贷款产品随包生效：%s' % '、'.join(p['name'] for p in prods))
            ok += 1
        else:
            print('[!!] 贷款产品异常：%s %s' % (st, str(r)[:200]))
            fail += 1

        ok_v11 = True
        for path in ('/api/aml', '/api/recon', '/api/interest/accruals'):
            st, r, _ = req(path, cookie=cookie)
            if st != 200:
                ok_v11 = False
                print('[!!] %s 失败：%s' % (path, st))
        if ok_v11:
            print('[OK] v1.1 合规接口正常：反洗钱 / 对账 / 结息明细')
            ok += 1
        else:
            fail += 1

        # v1.2 新增模块：票据 / 贷记卡 / 教学模式
        st, r, _ = req('/api/bills/summary', cookie=cookie)
        if st == 200 and 'total_amount' in r:
            print('[OK] v1.2 票据产品随包生效：票面合计 %s 元' % r['total_amount'])
            ok += 1
        else:
            print('[!!] 票据接口异常：%s %s' % (st, str(r)[:200]))
            fail += 1

        st, r, _ = req('/api/credit/summary', cookie=cookie)
        if st == 200 and 'limit_total' in r:
            print('[OK] v1.2 贷记卡模块正常：发卡 %d 张' % r['count'])
            ok += 1
        else:
            print('[!!] 贷记卡接口异常：%s %s' % (st, str(r)[:200]))
            fail += 1

        st, r, _ = req('/api/teller/vouchers', cookie=cookie)
        if st == 200 and 'items' in r:
            print('[OK] v1.2 重要空白凭证台账正常：持票 %d 张' % len(r['items']))
            ok += 1
        else:
            print('[!!] 凭证台账异常：%s %s' % (st, str(r)[:200]))
            fail += 1

        st, mode, _ = req('/api/teaching/mode', cookie=cookie)
        st2, an, ck2 = req('/api/login', {'username': 'teacher', 'password': 'Teach@123'})
        tcookie = ([x.split(';')[0] for x in ck2.split(',') if 'bpsp_sid' in x] or [''])[0]
        st3, an, _ = req('/api/teaching/analysis', cookie=tcookie)
        if st == 200 and mode.get('mode') in ('PRACTICE', 'TEST') and st3 == 200 and 'tasks' in an:
            print('[OK] v1.2 教学模式与成绩分析正常：模式 %s，任务 %d 个'
                  % (mode.get('label'), len(an['tasks'])))
            ok += 1
        else:
            print('[!!] 教学接口异常：%s/%s %s' % (st, st3, str(an)[:200]))
            fail += 1

        # v1.3 新增模块：支付结算 / 教学组织 / 报表中心
        st, r, _ = req('/api/settle/summary', cookie=cookie)
        if st == 200 and 'items' in r:
            print('[OK] v1.3 支付结算随包生效：业务种类 %d 个' % len(r['items']))
            ok += 1
        else:
            print('[!!] 支付结算接口异常：%s %s' % (st, str(r)[:200]))
            fail += 1

        st, r, _ = req('/api/clearing/list', cookie=cookie)
        if st == 200 and 'items' in r:
            print('[OK] v1.3 同城票据交换接口正常')
            ok += 1
        else:
            print('[!!] 交换接口异常：%s %s' % (st, str(r)[:200]))
            fail += 1

        st, r, _ = req('/api/term/list', cookie=cookie)
        st2, r2, ck3 = req('/api/login', {'username': 'teller02', 'password': 'Bank@123'})
        supcookie = ([x.split(';')[0] for x in ck3.split(',') if 'bpsp_sid' in x] or [''])[0]
        stq, rq, _ = req('/api/class/list', cookie=tcookie)
        if st == 200 and 'items' in r and stq == 200 and 'items' in rq:
            print('[OK] v1.3 单位定期与大额存单、班级管理接口正常：班级 %d 个' % len(rq['items']))
            ok += 1
        else:
            print('[!!] 定期/班级接口异常：%s/%s' % (st, stq))
            fail += 1

        st, r, _ = req('/api/quiz/questions?size=50', cookie=tcookie)
        st2, r2, _ = req('/api/leaderboard', cookie=tcookie)
        if st == 200 and len(r.get('items', [])) >= 8 and st2 == 200 and 'items' in r2:
            print('[OK] v1.3 题库与排行榜正常：题目 %d 道，排行 %d 人'
                  % (len(r['items']), len(r2['items'])))
            ok += 1
        else:
            print('[!!] 题库/排行榜异常：%s/%s' % (st, st2))
            fail += 1

        st, r, _ = req('/api/reports/turnover', cookie=cookie)
        st2, r2, _ = req('/api/reports/balance', cookie=cookie)
        if st == 200 and 'balanced' in r and st2 == 200 and 'assets' in r2:
            print('[OK] v1.3 报表中心正常：发生额%s，资产负债表%s'
                  % ('平衡' if r['balanced'] else '不平', '平衡' if r2.get('balanced') else '不平'))
            ok += 1
        else:
            print('[!!] 报表接口异常：%s/%s' % (st, st2))
            fail += 1

        st, r, _ = req('/api/gl/opening', cookie=cookie)
        st2, r2, _ = req('/api/gl/trial3', cookie=cookie)
        if st == 200 and r.get('balanced') and st2 == 200 and r2.get('balanced'):
            print('[OK] v1.4 总账与三栏试算平衡：期初%s，试算%s'
                  % ('平衡' if r['balanced'] else '不平', '平衡' if r2['balanced'] else '不平'))
            ok += 1
        else:
            print('[!!] 总账接口异常：%s/%s' % (st, st2))
            fail += 1

        st, r, _ = req('/api/gl/statement', cookie=cookie)
        st2, r2, _ = req('/api/loans/aging', cookie=cookie)
        if st == 200 and 'sections' in r and st2 == 200 and len(r2.get('buckets', [])) == 5:
            print('[OK] v1.4 资产负债及损益报表与逾期分层五档正常')
            ok += 1
        else:
            print('[!!] 报表/分层接口异常：%s/%s' % (st, st2))
            fail += 1

        sta, ra, cka = req('/api/login', {'username': 'admin', 'password': 'Admin@123'})
        ca = [x.split(';')[0] for x in cka.split(',') if 'bpsp_sid' in x]
        acookie = ca[0] if ca else cookie
        st, r, _ = req('/api/risk/rules', cookie=acookie)
        st2, r2, _ = req('/api/reports/snapshots', {'kind': 'statement'}, acookie)
        if st == 200 and len(r.get('items', [])) >= 3 and st2 == 200 and r2.get('snap_no', '').startswith('RPT-'):
            print('[OK] v1.4 风险规则 %d 条，报表快照 %s' % (len(r['items']), r2.get('snap_no')))
            ok += 1
        else:
            print('[!!] 风险规则/快照异常：%s/%s' % (st, st2))
            fail += 1

        st, r, _ = req('/api/tenants/public')
        st2, r2, _ = req('/api/tenants', cookie=acookie)
        if st == 200 and r.get('items') and st2 == 200 and 'data_dir' in r2:
            print('[OK] v1.4 教学环境（登录页可选环境）正常')
            ok += 1
        else:
            print('[!!] 教学环境接口异常：%s/%s' % (st, st2))
            fail += 1

        st, r, _ = req('/', cookie=cookie)
        if st == 200 and 'v1.6' in r and 'tenantSel' in r:
            print('[OK] 版本串已更新为 v1.6，登录页含教学环境下拉')
            ok += 1
        else:
            print('[!!] 版本串或登录页未更新')
            fail += 1

        # v1.5 便携版与凭证管理接口自测
        st, r, _ = req('/api/ping')
        if st == 200 and r.get('version') == '1.6.0' and r.get('portable') is True:
            print('[OK] /api/ping 报告 v1.6.0 便携实例')
            ok += 1
        else:
            print('[!!] /api/ping 版本异常：%s' % str(r)[:120])
            fail += 1
        st, r, _ = req('/api/voucher-mgmt/account-info?account_no=629000000000000001', cookie=cookie)
        if st == 200 and r.get('status') == 'PRE_OPEN' and 'cards' in r and all('pwd_hash' not in c for c in r.get('cards', [])):
            print('[OK] 预开户演示账户可查询，银行卡响应不含 pwd_hash')
            ok += 1
        else:
            print('[!!] 凭证管理 account-info 异常：%s %s' % (st, str(r)[:200]))
            fail += 1
        st, r, _ = req('/api/voucher-mgmt/reconcile', cookie=cookie)
        if st == 200 and r.get('balanced') and r.get('physical_all_synced') and r.get('customer_all_ok'):
            print('[OK] 凭证管理 9011 表外/实物/客户持有勾稽全部相符')
            ok += 1
        else:
            print('[!!] 凭证管理勾稽异常：%s %s' % (st, str(r)[:200]))
            fail += 1

    finally:
        subprocess.run(['taskkill', '/F', '/T', '/PID', str(p.pid)], capture_output=True)
        try:
            p.wait(timeout=10)
        except Exception:
            pass
    print('===== EXE 自测：通过 %d / 失败 %d =====' % (ok, fail))
    sys.exit(0 if fail == 0 else 1)


if __name__ == '__main__':
    main()




