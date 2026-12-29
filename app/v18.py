# -*- coding: utf-8 -*-
"""BPSP v1.8 P1 迭代：控制变量精简样本「行业全景分析」+ 贷后/信用卡/营销情景 + E23-E26。

1. migrate_v18：
   - bank_control_sample 表并从 app/control_seed.csv 幂等导入 120 家分层样本（2009-2024）；
   - panorama_reports 学生分析报告表；
   - 补种 48 题（Q201-Q248）、4 个分支情景、E23-E26 任务；合并学习手册 3 章。
2. /api/v18/panorama/* ：元数据、分组/年度聚合、明细分页、120 家清单、CSV 导出、
   查阅步骤回写与分析报告提交（回写 E26）。
3. register() 由 api.py 末尾调用，并把新情景注册进 v17 的情景及格回写映射。
"""
import os
import sys
import csv
import io
import json

from . import db
from .core import BizError
from . import v17

ROUTES_V18 = []


def route18(method, pattern):
    def deco(fn):
        ROUTES_V18.append((method, __import__('re').compile('^' + pattern + '$'), fn))
        return fn
    return deco


# ---------------------------------------------------------------- 指标词典
# key -> (中文名, 单位, 说明, 教学参考/监管口径)
METRICS = [
    ('ln_size', '规模对数 LnSize', '', '总资产的自然对数，衡量银行规模（源口径）。', '数值越大规模越大'),
    ('total_assets_yi', '总资产', '亿元', '银行资产总额（由元换算为亿元）。', '规模指标'),
    ('total_loans_yi', '各项贷款', '亿元', '各项贷款余额（由元换算为亿元）。', '规模指标'),
    ('total_deposits_yi', '各项存款', '亿元', '各项存款余额（由元换算为亿元）。', '规模指标'),
    ('net_profit_yi', '净利润', '亿元', '当年净利润（由元换算为亿元）。', '盈利规模'),
    ('loan_growth_pct', '贷款增长率', '%', '贷款余额同比增长（源为小数，已×100）。', '成长能力'),
    ('deposit_growth_pct', '存款增长率', '%', '存款余额同比增长（源为小数，已×100）。', '成长能力'),
    ('car_pct', '资本充足率 CAR', '%', '资本净额与风险加权资产之比。', '最低监管要求通常为 8%，另有储备/附加资本'),
    ('provision_cov_pct', '拨备覆盖率', '%', '贷款损失准备 ÷ 不良贷款余额。', '通常越高风险抵补能力越强，教学参考 ≥150% 为稳健'),
    ('npl_pct', '不良贷款率', '%', '(次级+可疑+损失) ÷ 各项贷款 ×100%。', '越低越好，关注趋势与真实性'),
    ('npl_balance_yi', '不良贷款余额', '亿元', '次级+可疑+损失类贷款余额。', '资产质量规模'),
    ('overdue_loan_yi', '逾期贷款', '亿元', '逾期贷款余额（由元换算为亿元）。', '不良前瞻指标'),
    ('liquidity_pct', '流动性比例', '%', '流动性资产 ÷ 流动性负债。', '教学参考监管下限 25%'),
    ('ldr_pct', '存贷比 LDR', '%', '各项贷款 ÷ 各项存款。', '已由硬性监管指标转为流动性监测参考指标'),
    ('roa_pct', '总资产收益率 ROA', '%', '净利润 ÷ 平均总资产（源为小数，已×100）。', '盈利效率，通常越高越好'),
    ('cost_income_pct', '成本收入比', '%', '业务及管理费 ÷ 营业收入。', '越低通常经营效率越高'),
    ('top1_pct', '第一大股东持股比例', '%', '第一大股东持股数量 ÷ 总股数。', '反映股权集中度'),
    ('single_loan_pct', '单一最大客户贷款占比', '%', '单一最大客户贷款 ÷ 资本净额（源 Sldra）。', '教学参考上限 10%'),
]
METRIC_KEYS = [m[0] for m in METRICS]
METRIC_MAP = {m[0]: {'key': m[0], 'label': m[1], 'unit': m[2], 'desc': m[3], 'ref': m[4]} for m in METRICS}

SAMPLE_NOTE = ('本模块为教学用精简分层样本：从源库 502 家银行中按国有大型、政策性、股份制、城市商业、'
               '农村商业、农村合作、外资、农村信用社、村镇银行分层，层内按上市优先、核心指标完整率、'
               '有效年数与规模排序抽取约 120 家（实际 120 家，含全部 42 家上市银行），口径 2009—2024 年；'
               '并非全量 502 家统计。比率单位为 %，金额单位为亿元，缺失值留空、未做填充，结论仅供教学模拟。')

_DDL_COLS = [
    ('bankcd', 'TEXT'), ('name', 'TEXT'), ('bnature_code', 'TEXT'), ('bnature_cn', 'TEXT'),
    ('stkcd', 'TEXT'), ('is_listed', 'INTEGER'), ('year', 'INTEGER'),
    ('ln_size', 'REAL'), ('total_assets_yi', 'REAL'), ('total_loans_yi', 'REAL'),
    ('total_deposits_yi', 'REAL'), ('net_profit_yi', 'REAL'), ('loan_growth_pct', 'REAL'),
    ('deposit_growth_pct', 'REAL'), ('car_pct', 'REAL'), ('provision_cov_pct', 'REAL'),
    ('npl_pct', 'REAL'), ('npl_balance_yi', 'REAL'), ('overdue_loan_yi', 'REAL'),
    ('liquidity_pct', 'REAL'), ('ldr_pct', 'REAL'), ('roa_pct', 'REAL'),
    ('cost_income_pct', 'REAL'), ('top1_pct', 'REAL'), ('single_loan_pct', 'REAL'),
]


def _seed_csv_path():
    rel = os.path.join('app', 'control_seed.csv')
    if getattr(sys, 'frozen', False):
        p = os.path.join(getattr(sys, '_MEIPASS', ''), rel)
        if os.path.exists(p):
            return p
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), 'control_seed.csv')


# ================================================================ 迁移
def migrate_v18(conn):
    ts = db.now()
    col_def = ', '.join('%s %s' % (c, t) for c, t in _DDL_COLS)
    conn.executescript('''
CREATE TABLE IF NOT EXISTS bank_control_sample(%s, UNIQUE(bankcd, year));
CREATE INDEX IF NOT EXISTS idx_bcs_type_year ON bank_control_sample(bnature_code, year);
CREATE TABLE IF NOT EXISTS panorama_reports(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  assignment_id INTEGER, student_id INTEGER NOT NULL,
  content TEXT, status TEXT DEFAULT 'DRAFT',
  created_at TEXT, updated_at TEXT, submitted_at TEXT,
  UNIQUE(assignment_id));
''' % col_def)

    # 1) 导入控制变量样本（仅空表导入，避免覆盖教学库；种子由构建期保证）
    cnt = conn.execute('SELECT COUNT(*) c FROM bank_control_sample').fetchone()['c']
    if not cnt:
        path = _seed_csv_path()
        n_in = 0
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8-sig', newline='') as f:
                rdr = csv.DictReader(f)
                cols = [c for c, _ in _DDL_COLS]
                placeholders = ','.join('?' for _ in cols)
                sql = 'INSERT OR IGNORE INTO bank_control_sample(%s) VALUES(%s)' % (
                    ','.join(cols), placeholders)
                for row in rdr:
                    vals = []
                    for c in cols:
                        v = (row.get(c) or '').strip()
                        if v == '':
                            vals.append(None)
                        elif c in ('is_listed', 'year'):
                            try:
                                vals.append(int(float(v)))
                            except ValueError:
                                vals.append(None)
                        elif c in ('bankcd', 'name', 'bnature_code', 'bnature_cn', 'stkcd'):
                            vals.append(v)
                        else:
                            try:
                                vals.append(float(v))
                            except ValueError:
                                vals.append(None)
                    conn.execute(sql, vals)
                    n_in += 1
        print('v1.8 控制变量样本导入 %s 行（%s）' % (n_in, path))

    # 2) 题库 48 题
    try:
        from .quiz_seed_v18 import seed_quiz_v18
        seed_quiz_v18(conn, ts)
    except Exception as exc:
        print('v1.8 题库补种失败：%s' % exc)

    # 3) 四个情景 upsert
    try:
        from .scenarios_v18 import SCENARIOS_V18
        for code, sc in SCENARIOS_V18.items():
            conn.execute(
                'INSERT INTO scenarios(code,title,category,role,brief,goals,nodes,pass_score,enabled,created_at,updated_at) '
                'VALUES(?,?,?,?,?,?,?,?,1,?,?) ON CONFLICT(code) DO UPDATE SET '
                'title=excluded.title,category=excluded.category,role=excluded.role,brief=excluded.brief,'
                'goals=excluded.goals,nodes=excluded.nodes,pass_score=excluded.pass_score,updated_at=excluded.updated_at',
                (code, sc['title'], sc.get('category'), sc.get('role'), sc.get('brief'),
                 json.dumps(sc.get('goals', []), ensure_ascii=False),
                 json.dumps(sc['nodes'], ensure_ascii=False), sc.get('pass_score', 60), ts, ts))
    except Exception as exc:
        print('v1.8 情景补种失败：%s' % exc)

    # 4) 手册三章合并（运行时注册表）
    try:
        from .handbook_v18 import install_handbook_v18
        install_handbook_v18()
    except Exception as exc:
        print('v1.8 手册合并失败：%s' % exc)

    # 5) E23-E26 任务（INSERT OR IGNORE，不覆盖教师改动；统一 TELLER 角色，学生可见、无门槛）
    templates = [
        ('E23', '情景实训：贷后检查预警与不良资产处置', '情景实训', 'TELLER', 25,
         '通过两个分支情景完成贷后资金用途监控、风险预警、分类建议，以及不良认定、处置比选、抵债核销与诉讼时效决策，情景及格即完成对应步骤。',
         [('SC_POSTLOAN_DONE', '完成贷后检查与风险预警情景（≥60 分）', 50),
          ('SC_NPL_DONE', '完成不良贷款认定与处置情景（≥60 分）', 50)]),
        ('E24', '情景实训：信用卡受理、分期与用卡风险', '情景实训', 'TELLER', 20,
         '通过分支情景完成三亲见、合理授信、息费与年化成本告知、套现识别、反诈劝阻与持卡人责任判断。',
         [('SC_CARD_DONE', '完成信用卡业务情景（≥60 分）', 100)]),
        ('E25', '情景实训：柜面合规营销、适当性与投诉处理', '情景实训', 'TELLER', 20,
         '通过分支情景完成需求识别、风险测评与适当性匹配、双录与风险揭示、存款保险解释及投诉处理四步法。',
         [('SC_MKT_DONE', '完成柜面营销与投诉情景（≥60 分）', 100)]),
        ('E26', '行业全景：120 家银行控制变量数据分析', '行业全景分析', 'TELLER', 30,
         '在「行业全景分析」中查阅 120 家分层样本（2009—2024）的资本、资产质量、流动性、盈利与集中度指标，完成分组/趋势对比并提交不少于 30 字的分析报告。',
         [('PANORAMA_VIEW', '查阅行业全景与指标词典', 40),
          ('PANORAMA_REPORT', '提交行业全景分析报告（≥30 字）', 60)]),
    ]
    for code, name, course, role, dur, obj, steps in templates:
        conn.execute(
            'INSERT OR IGNORE INTO tasks(code,name,course,role,objective,steps,total_points,published,'
            'allow_retry,created_by,created_at) VALUES(?,?,?,?,?,?,100,1,1,?,?)',
            (code, name, course, role, obj,
             json.dumps([{'code': c, 'title': t, 'weight': w} for c, t, w in steps], ensure_ascii=False), 7, ts))


# ================================================================ 辅助
def _filters(ctx):
    bnature = (ctx.q('bnature') or '').strip()
    year = (ctx.q('year') or '').strip()
    where, args = ' WHERE 1=1', []
    if bnature:
        where += ' AND bnature_code=?'
        args.append(bnature)
    if year.isdigit():
        where += ' AND year=?'
        args.append(int(year))
    return where, args, bnature, year


def _avg_block(conn, group_col, where, args):
    avg_cols = ', '.join('AVG(%s) AS %s' % (k, k) for k in METRIC_KEYS)
    sql = ('SELECT %s AS gk, COUNT(*) rows, COUNT(DISTINCT bankcd) banks, %s '
           'FROM bank_control_sample %s GROUP BY %s ORDER BY %s'
           % (group_col, avg_cols, where, group_col, group_col))
    out = []
    for r in conn.execute(sql, args).fetchall():
        d = {'key': r['gk'], 'rows': r['rows'], 'banks': r['banks'], 'avg': {}}
        for k in METRIC_KEYS:
            v = r[k]
            d['avg'][k] = round(v, 2) if v is not None else None
        out.append(d)
    return out


# ================================================================ 行业全景 API
@route18('GET', r'/api/v18/panorama/meta')
def v18_panorama_meta(ctx):
    layers = [dict(r) for r in ctx.conn.execute(
        "SELECT bnature_code code, bnature_cn name, COUNT(DISTINCT bankcd) banks, COUNT(*) rows, "
        "SUM(is_listed) listed_rows FROM bank_control_sample GROUP BY bnature_code ORDER BY bnature_code")]
    # listed 银行数需按银行去重，单独算
    for ly in layers:
        row = ctx.conn.execute(
            "SELECT COUNT(*) c FROM (SELECT bankcd FROM bank_control_sample WHERE bnature_code=? AND is_listed=1 GROUP BY bankcd)",
            (ly['code'],)).fetchone()
        ly['listed_banks'] = row['c']
    years = [r['year'] for r in ctx.conn.execute(
        'SELECT DISTINCT year FROM bank_control_sample ORDER BY year')]
    total = ctx.conn.execute(
        'SELECT COUNT(*) rows, COUNT(DISTINCT bankcd) banks, MIN(year) y0, MAX(year) y1, '
        'SUM(CASE WHEN is_listed=1 THEN 1 ELSE 0 END) listed_rows FROM bank_control_sample').fetchone()
    listed_banks = ctx.conn.execute(
        'SELECT COUNT(*) c FROM (SELECT bankcd FROM bank_control_sample WHERE is_listed=1 GROUP BY bankcd)').fetchone()['c']
    return {'metrics': METRICS, 'layers': layers, 'years': years, 'note': SAMPLE_NOTE,
            'overview': {'rows': total['rows'], 'banks': total['banks'], 'year_min': total['y0'],
                         'year_max': total['y1'], 'listed_banks': listed_banks}}


@route18('GET', r'/api/v18/panorama/data')
def v18_panorama_data(ctx):
    where, args, bnature, year = _filters(ctx)
    metric = (ctx.q('metric') or 'npl_pct').strip()
    if metric not in METRIC_MAP:
        metric = 'npl_pct'
    groups = _avg_block(ctx.conn, 'bnature_code', where, args)
    # 分组结果补中文名
    name_map = {r['bnature_code']: r['bnature_cn'] for r in ctx.conn.execute(
        'SELECT DISTINCT bnature_code, bnature_cn FROM bank_control_sample')}
    for g in groups:
        g['name'] = name_map.get(g['key'], g['key'])
    # 年度趋势始终跨年展示：只保留类型筛选，忽略单一年份（年份筛选作用于分组柱与明细表）
    t_where, t_args = ' WHERE 1=1', []
    if bnature:
        t_where += ' AND bnature_code=?'
        t_args.append(bnature)
    trend = _avg_block(ctx.conn, 'year', t_where, t_args)
    for t in trend:
        t['year'] = t['key']
    return {'metric': metric, 'metric_meta': METRIC_MAP[metric],
            'bnature': bnature, 'year': year, 'groups': groups, 'trend': trend}


@route18('GET', r'/api/v18/panorama/rows')
def v18_panorama_rows(ctx):
    where, args, _, _ = _filters(ctx)
    q = (ctx.q('q') or '').strip()
    if q:
        where += ' AND (name LIKE ? OR bankcd LIKE ? OR stkcd LIKE ?)'
        args += ['%' + q + '%', '%' + q + '%', '%' + q + '%']
    metric = (ctx.q('metric') or 'npl_pct').strip()
    order = (ctx.q('order') or 'desc').strip().lower()
    sort_col = metric if metric in METRIC_MAP else 'year'
    direction = 'ASC' if order == 'asc' else 'DESC'
    try:
        limit = max(1, min(500, int(ctx.q('limit') or 200)))
        offset = max(0, int(ctx.q('offset') or 0))
    except ValueError:
        limit, offset = 200, 0
    total = ctx.conn.execute('SELECT COUNT(*) c FROM bank_control_sample ' + where, args).fetchone()['c']
    rows = ctx.conn.execute(
        'SELECT * FROM bank_control_sample ' + where +
        ' ORDER BY %s %s, bankcd, year LIMIT ? OFFSET ?' % (sort_col, direction),
        args + [limit, offset]).fetchall()
    return {'total': total, 'limit': limit, 'offset': offset,
            'rows': [dict(r) for r in rows], 'metric': sort_col}


@route18('GET', r'/api/v18/panorama/banks')
def v18_panorama_banks(ctx):
    rows = ctx.conn.execute(
        "SELECT bankcd, name, bnature_code, bnature_cn, stkcd, is_listed, "
        "COUNT(year) n_years, MIN(year) y0, MAX(year) y1, "
        "ROUND(AVG(CASE WHEN npl_pct IS NOT NULL THEN 1.0 ELSE 0 END),3) npl_fill "
        "FROM bank_control_sample GROUP BY bankcd ORDER BY bnature_code, is_listed DESC, bankcd").fetchall()
    return {'items': [dict(r) for r in rows]}


@route18('GET', r'/api/v18/panorama/export.csv')
def v18_panorama_export(ctx):
    where, args, _, _ = _filters(ctx)
    rows = ctx.conn.execute(
        'SELECT * FROM bank_control_sample ' + where + ' ORDER BY bnature_code, bankcd, year', args).fetchall()
    cols = [c for c, _ in _DDL_COLS]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in rows:
        w.writerow([r[c] for c in cols])
    fname = 'BPSP行业全景样本_%s.csv' % (db.now()[:10])
    return ('\ufeff' + buf.getvalue(), 'text/csv; charset=utf-8', fname)


@route18('POST', r'/api/v18/panorama/view')
def v18_panorama_view(ctx):
    aid = v17._mark_task_step(
        ctx.conn, ctx.user, 'E26', 'PANORAMA_VIEW',
        '查阅行业全景分析与指标词典（120 家分层样本，2009—2024）',
        {'panorama': 'view'})
    ctx.conn.commit()
    return {'ok': True, 'linked_assignment': aid}


def _get_e26_assignment(ctx, include_scored=True):
    return v17._resolve_assignment(ctx.conn, ctx.user, 'E26', None, include_scored=include_scored)


@route18('GET', r'/api/v18/panorama/report')
def v18_panorama_report_get(ctx):
    a = _get_e26_assignment(ctx)
    if not a:
        return {'assignment': None, 'report': None, 'view_done': False}
    rep = ctx.conn.execute(
        'SELECT * FROM panorama_reports WHERE assignment_id=?', (a['id'],)).fetchone()
    vrow = ctx.conn.execute(
        "SELECT 1 FROM task_step_logs WHERE assignment_id=? AND step_code='PANORAMA_VIEW' AND ok=1 LIMIT 1",
        (a['id'],)).fetchone()
    return {'assignment': {'id': a['id'], 'status': a['status'], 'score': a['score'],
                           'teacher_score': a['score'],
                           'teacher_comment': a['teacher_comment']},
            'report': dict(rep) if rep else None,
            'view_done': bool(vrow)}


@route18('POST', r'/api/v18/panorama/report')
def v18_panorama_report_save(ctx):
    content = (ctx.body.get('content') or '').strip()
    submit = bool(ctx.body.get('submit'))
    a = _get_e26_assignment(ctx, include_scored=False)
    if not a:
        raise BizError('未找到 E26 任务记录，请先在「实训任务」中开始“行业全景”任务后再提交报告。',
                       'NO_ASSIGNMENT', 404)
    if a['status'] == 'SCORED':
        raise BizError('报告已由教师评分锁定，如需修改请联系教师退回')
    if submit and len(content) < 30:
        raise BizError('分析报告不少于 30 个字，请结合分组对比或年度趋势写出你的发现。')
    rep = ctx.conn.execute(
        'SELECT * FROM panorama_reports WHERE assignment_id=?', (a['id'],)).fetchone()
    ts = db.now()
    if not rep:
        cur = ctx.conn.execute(
            'INSERT INTO panorama_reports(assignment_id,student_id,content,status,created_at,updated_at) '
            'VALUES(?,?,?,?,?,?)', (a['id'], ctx.user['id'], content,
                                    'SUBMITTED' if submit else 'DRAFT', ts, ts))
        rid = cur.lastrowid
    else:
        rid = rep['id']
        new_status = 'SUBMITTED' if submit else rep['status']
        ctx.conn.execute(
            'UPDATE panorama_reports SET content=?,status=?,updated_at=?,'
            'submitted_at=CASE WHEN ?=1 THEN ? ELSE submitted_at END WHERE id=?',
            (content, new_status, ts, 1 if submit else 0, ts, rid))
    linked = None
    if submit:
        linked = v17._mark_task_step(
            ctx.conn, ctx.user, 'E26', 'PANORAMA_REPORT',
            '提交行业全景分析报告（%d 字）：%s' % (len(content), content[:80]),
            {'panorama': 'report', 'length': len(content)}, a['id'])
    ctx.conn.commit()
    return {'ok': True, 'report_id': rid, 'status': 'SUBMITTED' if submit else 'DRAFT',
            'linked_assignment': linked}


# ================================================================ 注册
def register(routes):
    # 新情景及格 -> E23/E24/E25 步骤回写
    v17.SCENARIO_TASK_MAP.update({
        'POSTLOAN': ('E23', 'SC_POSTLOAN_DONE'),
        'NPL': ('E23', 'SC_NPL_DONE'),
        'CARD': ('E24', 'SC_CARD_DONE'),
        'MKT': ('E25', 'SC_MKT_DONE'),
    })
    # 确保手册三章在路由进程内已合并
    try:
        from .handbook_v18 import install_handbook_v18
        install_handbook_v18()
    except Exception:
        pass
    for m, rx, fn in ROUTES_V18:
        routes.append((m, rx, fn))
