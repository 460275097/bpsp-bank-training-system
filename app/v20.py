# -*- coding: utf-8 -*-
"""BPSP v2.0 P3 迭代：企业综合营销 N-MKT-02 + 经营学题库/OCR 补库 + 全员普惠活动策划。

本版本不新增前端页面，全部复用既有成熟通道：
1. migrate_v20：
   - 合并学习手册第 15/16 章（企业综合营销方案、全员营销活动策划与客户经营）；
   - upsert MKT2 企业综合营销分支情景；
   - 补种 Q321 起 v2.0 题目（营销/活动/财务 + OCR 校对后的经营学题）；
   - 插入 E30 任务（MKT2 情景 60% + 第15章阅读 20% + 第16章阅读 20%）；
   - 注册 MKT2 情景及格回写 E30，并向 v19 学习中心注入两章阅读回写。
2. 不设任何 VIP/付费门槛：无新表、无价格字段，05 活动素材仅做全员教学化改写。
"""
import json

from . import db
from . import v17

ROUTES_V20 = []


def route20(method, pattern):
    def deco(fn):
        import re
        ROUTES_V20.append((method, re.compile('^' + pattern + '$'), fn))
        return fn
    return deco


# 第15/16章阅读 -> E30 步骤回写（注入 v19 学习中心的 CHAPTER_STEP）
LEARN_STEPS = {
    'hb-mkt2': ('E30', 'LEARN_READ_MKT2',
                '阅读《第15章 企业客户综合营销与金融服务方案》并标记已学'),
    'hb-event': ('E30', 'LEARN_READ_EVENT',
                 '阅读《第16章 网点营销活动策划与客户经营（全员适用）》并标记已学'),
}


def _install_handbook():
    try:
        from .handbook_v20 import install_handbook_v20
        return install_handbook_v20()
    except Exception as exc:
        print('v2.0 手册合并失败：%s' % exc)
        return None


def _register_maps():
    """情景及格回写 + 学习阅读回写（幂等，可在迁移与注册期重复调用）。"""
    v17.SCENARIO_TASK_MAP.update({
        'MKT2': ('E30', 'SC_MKT2_DONE'),
    })
    try:
        from . import v19
        v19.CHAPTER_STEP.update(LEARN_STEPS)
    except Exception as exc:
        print('v2.0 学习回写注入失败：%s' % exc)


def migrate_v20(conn):
    ts = db.now()

    # 1) 手册两章合并进运行时注册表
    _install_handbook()

    # 2) MKT2 企业综合营销情景 upsert（内置内容随版本更新，enabled 保持 1）
    try:
        from .scenarios_v20 import SCENARIOS_V20
        for code, sc in SCENARIOS_V20.items():
            row = conn.execute('SELECT code FROM scenarios WHERE code=?', (code,)).fetchone()
            if row:
                conn.execute(
                    'UPDATE scenarios SET title=?,category=?,role=?,brief=?,goals=?,nodes=?,'
                    'pass_score=?,enabled=1,updated_at=? WHERE code=?',
                    (sc['title'], sc.get('category', ''), sc.get('role', 'TELLER'), sc['brief'],
                     json.dumps(sc.get('goals', []), ensure_ascii=False),
                     json.dumps(sc['nodes'], ensure_ascii=False), sc.get('pass_score', 60), ts, code))
            else:
                conn.execute(
                    'INSERT INTO scenarios(code,title,category,role,brief,goals,nodes,pass_score,'
                    'enabled,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,1,?,?)',
                    (code, sc['title'], sc.get('category', ''), sc.get('role', 'TELLER'), sc['brief'],
                     json.dumps(sc.get('goals', []), ensure_ascii=False),
                     json.dumps(sc['nodes'], ensure_ascii=False), sc.get('pass_score', 60), ts, ts))
    except Exception as exc:
        print('v2.0 情景补种失败：%s' % exc)

    # 3) 题库补种
    try:
        from .quiz_seed_v20 import seed_quiz_v20
        nq = seed_quiz_v20(conn, ts)
        if nq:
            print('v2.0 题库新增 %s 题' % nq)
    except Exception as exc:
        print('v2.0 题库补种失败：%s' % exc)

    # 4) E30 企业综合营销任务（幂等，不覆盖教师修改）
    exists = conn.execute('SELECT id FROM tasks WHERE code=?', ('E30',)).fetchone()
    if not exists:
        steps = [
            {'code': 'SC_MKT2_DONE',
             'title': '完成《企业客户综合金融服务方案》情景（≥60分）', 'weight': 60},
            {'code': 'LEARN_READ_MKT2',
             'title': '阅读第15章 企业客户综合营销与金融服务方案', 'weight': 20},
            {'code': 'LEARN_READ_EVENT',
             'title': '阅读第16章 网点营销活动策划与客户经营（全员适用）', 'weight': 20},
        ]
        conn.execute(
            'INSERT INTO tasks(code,name,course,role,objective,steps,total_points,deadline,'
            'allow_retry,published,created_by,created_at) VALUES(?,?,?,?,?,?,100,NULL,1,1,NULL,?)',
            ('E30', '企业客户综合金融服务方案实训（N-MKT-02）', '营销实训', 'TELLER',
             '以脱敏广电网络企业为蓝本，完成需求诊断、项目融资、资金归集、委托代收、年金代发与'
             '营销组织的综合方案实训：通关 MKT2 情景，并学习第15、16章；全员开放，无 VIP 门槛。',
             json.dumps(steps, ensure_ascii=False), ts))

    # 5) 回写映射（迁移期也注册，保证只 init_db 的种子脚本生效）
    _register_maps()


# ================================================================ 注册
def register(routes):
    _install_handbook()
    _register_maps()
    for m, rx, fn in ROUTES_V20:
        routes.append((m, rx, fn))
