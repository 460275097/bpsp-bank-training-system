# -*- coding: utf-8 -*-
"""BPSP v1.7 P0 教学化扩展。

内容：
1. migrate_v17：情景库/情景作答记录/实训报告/测验-任务关联表，补种 72 题、2 个分支情景、E19-E22 任务。
2. 分支情景引擎（后端判分、错误可重试、完成回写任务步骤）。
3. 贷前尽调（DD）与贷款审查（LR）工作台报告存取、提交与教师评分。
4. 精选学习手册只读接口。
5. 题库 CSV 模板下载与批量导入（运行端零第三方依赖）。

路由不直接 import api，而由 api.py 末尾调用 register() 挂载，规避循环导入。
"""
import re
import io
import json
import csv
import hashlib

from . import db, engine
from .core import BizError, require, audit

# ---------------------------------------------------------------- 常量
TASK_BY_KIND = {'DD': 'E19', 'LR': 'E20'}
KIND_NAME = {'DD': '小微企业贷前尽职调查', 'LR': '贷款审查审批'}
FINAL_STEP = {'DD': 'DD_REPORT', 'LR': 'LR_DECIDE'}
STAGE_STEPS = {
    'DD': {1: 'DD_ACCEPT', 2: 'DD_BASIC', 3: 'DD_FINANCE', 4: 'DD_SIDE',
           5: 'DD_GUARANTEE', 6: 'DD_JUDGE', 7: 'DD_REPORT'},
    'LR': {1: 'LR_INTAKE', 2: 'LR_RISK', 3: 'LR_REPORT', 4: 'LR_DECIDE'},
}
STAGE_TITLES = {
    'DD': {1: '受理与准入初判', 2: '企业基本信息采集', 3: '财务与现金流核查', 4: '经营与侧面调查',
           5: '担保调查', 6: '风险判断', 7: '提交尽调报告'},
    'LR': {1: '完整性合规性初审', 2: '四类风险审查', 3: '撰写审查报告', 4: '审批结论与授权'},
}
SCENARIO_STEP = {'CASH': 'SC_CASH_DONE', 'KYC': 'SC_KYC_DONE'}
# 情景及格 -> (任务码, 步骤码) 统一注册表；v1.8 起由 v18.register() 扩展 POSTLOAN/NPL/CARD/MKT
SCENARIO_TASK_MAP = {'CASH': ('E21', 'SC_CASH_DONE'), 'KYC': ('E22', 'SC_KYC_DONE')}

ROUTES_V17 = []


def route17(method, pattern):
    def deco(fn):
        ROUTES_V17.append((method, re.compile('^' + pattern + '$'), fn))
        return fn
    return deco


def register(routes):
    """由 api.py 末尾调用，把本模块路由挂到主 ROUTES（保持注册顺序）。"""
    for m, rx, fn in ROUTES_V17:
        routes.append((m, rx, fn))


# ================================================================ 迁移
def migrate_v17(conn):
    ts = db.now()
    conn.executescript('''
CREATE TABLE IF NOT EXISTS scenarios(
  code TEXT PRIMARY KEY, title TEXT, category TEXT, role TEXT, brief TEXT, goals TEXT,
  nodes TEXT, pass_score REAL DEFAULT 60, enabled INTEGER DEFAULT 1,
  created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS scenario_runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  scenario_code TEXT NOT NULL, student_id INTEGER NOT NULL, assignment_id INTEGER,
  current_node TEXT, score REAL DEFAULT 0, max_score REAL DEFAULT 100,
  status TEXT DEFAULT 'DOING', passed INTEGER DEFAULT 0, answers TEXT,
  started_at TEXT, finished_at TEXT);
CREATE TABLE IF NOT EXISTS practical_reports(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL, assignment_id INTEGER NOT NULL, student_id INTEGER NOT NULL,
  title TEXT, payload TEXT, stage INTEGER DEFAULT 0, status TEXT DEFAULT 'DRAFT',
  conclusion TEXT, teacher_score REAL, teacher_comment TEXT,
  created_at TEXT, updated_at TEXT, submitted_at TEXT, graded_at TEXT,
  UNIQUE(kind, assignment_id));
CREATE TABLE IF NOT EXISTS quiz_task_map(
  quiz_id INTEGER PRIMARY KEY, task_code TEXT NOT NULL, step_code TEXT NOT NULL,
  need_pass REAL DEFAULT 60, created_at TEXT);
CREATE INDEX IF NOT EXISTS idx_sr_student ON scenario_runs(student_id, scenario_code);
CREATE INDEX IF NOT EXISTS idx_pr_student ON practical_reports(student_id, kind);
''')

    # 1) 题库扩容（幂等）
    try:
        from .quiz_seed_v17 import seed_quiz_v17
        seed_quiz_v17(conn, ts)
    except Exception as exc:
        print('v1.7 题库补种失败：%s' % exc)

    # 2) 内置情景 upsert（代码为权威版本，便于后续批次更新脚本）
    try:
        from .scenarios_v17 import SCENARIOS
        for code, sc in SCENARIOS.items():
            conn.execute(
                'INSERT INTO scenarios(code,title,category,role,brief,goals,nodes,pass_score,enabled,created_at,updated_at) '
                'VALUES(?,?,?,?,?,?,?,?,1,?,?) ON CONFLICT(code) DO UPDATE SET '
                'title=excluded.title,category=excluded.category,role=excluded.role,brief=excluded.brief,'
                'goals=excluded.goals,nodes=excluded.nodes,pass_score=excluded.pass_score,updated_at=excluded.updated_at',
                (code, sc['title'], sc.get('category'), sc.get('role'), sc.get('brief'),
                 json.dumps(sc.get('goals', []), ensure_ascii=False),
                 json.dumps(sc['nodes'], ensure_ascii=False), sc.get('pass_score', 60), ts, ts))
    except Exception as exc:
        print('v1.7 情景补种失败：%s' % exc)

    # 3) E19-E22 任务模板（INSERT OR IGNORE，不覆盖教师改过的任务）
    templates = [
        ('E19', '小微企业贷前尽职调查（七步法）', '信贷与票据实训', 'LOAN_OFFICER', 40,
         '以小微/养殖户贷款申请为背景，完成受理准入、基本信息、财务现金流、侧面经营、担保、风险判断与尽调报告七阶段工作台，报告提交后由教师评分。',
         [('DD_ACCEPT', '尽调①受理与准入初判', 10), ('DD_BASIC', '尽调②企业基本信息采集', 15),
          ('DD_FINANCE', '尽调③财务与现金流核查', 20), ('DD_SIDE', '尽调④经营与侧面调查', 20),
          ('DD_GUARANTEE', '尽调⑤担保调查', 15), ('DD_JUDGE', '尽调⑥风险判断', 10),
          ('DD_REPORT', '尽调⑦提交尽调报告', 10)]),
        ('E20', '贷款审查审批：四类风险与审批结论', '信贷与票据实训', 'RISK_MANAGER', 35,
         '对 E19 尽调材料进行完整性合规性初审、四类风险审查，撰写审查报告并作出分级审批结论，理解审贷分离与授权。',
         [('LR_INTAKE', '审查①完整性合规性初审', 20), ('LR_RISK', '审查②四类风险审查', 35),
          ('LR_REPORT', '审查③撰写审查报告', 25), ('LR_DECIDE', '审查④审批结论与授权', 20)]),
        ('E21', '情景实训：现金收付与假币差错处置', '情景实训', 'TELLER', 25,
         '通过分支情景完成现金三核对、假币双人当面收缴、客户安抚、大额代办取款复核与日终长短款处理，情景及格即完成任务。',
         [('SC_CASH_DONE', '完成现金假币差错情景（≥60 分）', 100)]),
        ('E22', '情景实训：个人开户与身份识别合规', '情景实训', 'TELLER', 25,
         '通过分支情景完成本人开户联网核查、未成年人监护代理、异常代理与网银审核、出租出借账户风险提示，情景及格即完成任务。',
         [('SC_KYC_DONE', '完成开户身份识别情景（≥60 分）', 100)]),
    ]
    for code, name, course, role, dur, obj, steps in templates:
        conn.execute(
            'INSERT OR IGNORE INTO tasks(code,name,course,role,objective,steps,total_points,published,'
            'allow_retry,created_by,created_at) VALUES(?,?,?,?,?,?,100,1,1,?,?)',
            (code, name, course, role, obj,
             json.dumps([{'code': c, 'title': t, 'weight': w} for c, t, w in steps], ensure_ascii=False), 7, ts))


# ================================================================ 通用辅助
def _is_teacher(user):
    return user['role'] in ('TEACHER', 'ADMIN')


def _resolve_assignment(conn, user, task_code, assignment_id=None, include_submitted=True,
                        include_scored=False):
    """找到当前学生对应任务的 assignment；优先指定 id，其次聚焦进行中。"""
    if assignment_id:
        a = conn.execute('SELECT * FROM task_assignments WHERE id=? AND student_id=?',
                         (assignment_id, user['id'])).fetchone()
        if a:
            return a
    statuses = ('IN_PROGRESS', 'SUBMITTED') if include_submitted else ('IN_PROGRESS',)
    if include_scored:
        statuses = statuses + ('SCORED',)
    qmarks = ','.join('?' * len(statuses))
    return conn.execute(
        "SELECT a.* FROM task_assignments a JOIN tasks t ON t.id=a.task_id "
        "WHERE a.student_id=? AND t.code=? AND a.status IN (%s) "
        "ORDER BY a.is_focus DESC, a.id DESC LIMIT 1" % qmarks,
        [user['id'], task_code] + list(statuses)).fetchone()


def _mark_task_step(conn, user, task_code, step_code, detail, meta=None, assignment_id=None):
    """幂等写入任务步骤成功日志并复算；SCORED 任务不再改动。返回 assignment_id 或 None。"""
    a = _resolve_assignment(conn, user, task_code, assignment_id)
    if not a or a['status'] == 'SCORED':
        return None
    aid = a['id']
    existed = conn.execute(
        'SELECT 1 FROM task_step_logs WHERE assignment_id=? AND step_code=? AND ok=1 LIMIT 1',
        (aid, step_code)).fetchone()
    if not existed:
        conn.execute(
            'INSERT INTO task_step_logs(assignment_id,step_code,ok,detail,created_at,meta) VALUES(?,?,1,?,?,?)',
            (aid, step_code, str(detail or '')[:300], db.now(),
             json.dumps(meta, ensure_ascii=False) if meta else None))
        engine.recompute_score(conn, aid)
    return aid


def _scenario_row(conn, code):
    row = conn.execute('SELECT * FROM scenarios WHERE code=? AND enabled=1', (code,)).fetchone()
    if not row:
        raise BizError('情景不存在或已停用', 'NO_SCENARIO', 404)
    return row


def _nodes(sc):
    try:
        return json.loads(sc['nodes'])
    except Exception:
        return []


def _find_node(nodes, nid):
    for n in nodes:
        if n.get('id') == nid:
            return n
    return None


def _node_view(node):
    if not node:
        return None
    if node.get('ending'):
        return {'id': node['id'], 'ending': 1, 'speaker': node.get('speaker', ''),
                'text': node.get('text', ''), 'summary': node.get('summary', '')}
    return {'id': node['id'], 'speaker': node.get('speaker', ''), 'text': node.get('text', ''),
            'choices': [{'key': c['key'], 'text': c['text']} for c in node.get('choices', [])]}


# ================================================================ 学习手册
@route17('GET', r'/api/v17/handbook')
def v17_handbook_toc(ctx):
    from .handbook_v17 import handbook_toc
    return {'items': handbook_toc()}


@route17('GET', r'/api/v17/handbook/([\w-]+)')
def v17_handbook_chapter(ctx, hid):
    from .handbook_v17 import handbook_get
    h = handbook_get(hid)
    if not h:
        raise BizError('章节不存在', 'NOT_FOUND', 404)
    return h


# ================================================================ 情景实训
@route17('GET', r'/api/v17/scenarios')
def v17_scenario_list(ctx):
    rows = ctx.conn.execute('SELECT * FROM scenarios WHERE enabled=1 ORDER BY rowid').fetchall()
    items = []
    for r in rows:
        d = {'code': r['code'], 'title': r['title'], 'category': r['category'], 'role': r['role'],
             'brief': r['brief'], 'goals': json.loads(r['goals'] or '[]'), 'pass_score': r['pass_score']}
        best = ctx.conn.execute(
            "SELECT id,score,passed,status,finished_at FROM scenario_runs WHERE scenario_code=? AND student_id=? "
            "ORDER BY passed DESC, score DESC, id DESC LIMIT 1", (r['code'], ctx.user['id'])).fetchone()
        d['my_best'] = dict(best) if best else None
        if _is_teacher(ctx.user):
            st = ctx.conn.execute(
                "SELECT COUNT(*) runs, SUM(CASE WHEN status='DONE' THEN 1 ELSE 0 END) done, "
                "AVG(CASE WHEN status='DONE' THEN score END) avg_score FROM scenario_runs WHERE scenario_code=?",
                (r['code'],)).fetchone()
            d['stat'] = dict(st)
        items.append(d)
    return {'items': items, 'is_teacher': _is_teacher(ctx.user)}


@route17('POST', r'/api/v17/scenario/start')
def v17_scenario_start(ctx):
    code = (ctx.body.get('code') or '').strip().upper()
    sc = _scenario_row(ctx.conn, code)
    nodes = _nodes(sc)
    assignment_id = ctx.body.get('assignment_id')
    run = None
    if ctx.body.get('restart'):
        # 主动重新开始：放弃该情景所有未完成进度，避免残留多条 DOING
        ctx.conn.execute(
            "UPDATE scenario_runs SET status='ABANDONED', finished_at=? "
            "WHERE scenario_code=? AND student_id=? AND status='DOING'",
            (db.now(), code, ctx.user['id']))
        ctx.conn.commit()
    else:
        run = ctx.conn.execute(
            "SELECT * FROM scenario_runs WHERE scenario_code=? AND student_id=? AND status='DOING' "
            'ORDER BY id DESC LIMIT 1', (code, ctx.user['id'])).fetchone()
    if not run:
        first = nodes[0]['id'] if nodes else 'end'
        cur = ctx.conn.execute(
            'INSERT INTO scenario_runs(scenario_code,student_id,assignment_id,current_node,score,max_score,'
            "status,answers,started_at) VALUES(?,?,?,?,0,100,'DOING','{}',?)",
            (code, ctx.user['id'], assignment_id, first, db.now()))
        rid = cur.lastrowid
        ctx.conn.commit()
        run = ctx.conn.execute('SELECT * FROM scenario_runs WHERE id=?', (rid,)).fetchone()
    node = _find_node(nodes, run['current_node']) or (nodes[0] if nodes else None)
    return {'run_id': run['id'], 'scenario': {'code': code, 'title': sc['title'],
                                              'pass_score': sc['pass_score'], 'brief': sc['brief']},
            'node': _node_view(node), 'score': run['score'], 'max_score': run['max_score']}


@route17('POST', r'/api/v17/scenario/answer')
def v17_scenario_answer(ctx):
    rid = int(ctx.body.get('run_id') or 0)
    nid = (ctx.body.get('node_id') or '').strip()
    choice_key = (ctx.body.get('choice') or '').strip().upper()
    run = ctx.conn.execute('SELECT * FROM scenario_runs WHERE id=?', (rid,)).fetchone()
    if not run or run['student_id'] != ctx.user['id']:
        raise BizError('情景记录不存在', 'NO_RUN', 404)
    if run['status'] != 'DOING':
        raise BizError('该情景已完成，可重新挑战')
    sc = _scenario_row(ctx.conn, run['scenario_code'])
    nodes = _nodes(sc)
    node = _find_node(nodes, nid)
    if not node or node.get('ending'):
        raise BizError('当前节点不可作答')
    choice = next((c for c in node.get('choices', []) if str(c['key']).upper() == choice_key), None)
    if not choice:
        raise BizError('请选择一个有效选项')

    answers = json.loads(run['answers'] or '{}')
    st = answers.setdefault(nid, {'attempts': 0, 'chosen': [], 'score': 0, 'done': False})
    st['attempts'] += 1
    st['chosen'].append(choice_key)
    gained = 0.0
    if choice.get('correct') and not st['done']:
        gained = float(choice.get('score', 0)) if st['attempts'] == 1 else round(float(choice.get('score', 0)) * 0.5, 1)
        st['score'] = gained
        st['done'] = True
    st['last_feedback'] = choice.get('feedback', '')
    new_score = round(float(run['score'] or 0) + gained, 1)

    next_id = choice.get('next') or 'end'
    nxt = _find_node(nodes, next_id)
    finished = bool(nxt and nxt.get('ending')) or next_id == 'end' and nxt is None
    passed = 0
    linked_aid = None
    result = None
    if finished:
        passed = 1 if new_score >= float(sc['pass_score'] or 60) else 0
        ctx.conn.execute(
            "UPDATE scenario_runs SET current_node=?,score=?,answers=?,status='DONE',passed=?,finished_at=? WHERE id=?",
            (next_id, new_score, json.dumps(answers, ensure_ascii=False), passed, db.now(), rid))
        if passed:
            mapping = SCENARIO_TASK_MAP.get(run['scenario_code'])
            if mapping:
                task_code, step_code = mapping
                linked_aid = _mark_task_step(
                    ctx.conn, ctx.user, task_code, step_code,
                    '情景《%s》及格：%.1f 分（记录#%s）' % (sc['title'], new_score, rid),
                    {'scenario_run': rid, 'score': new_score}, run['assignment_id'])
        result = {'score': new_score, 'passed': bool(passed), 'pass_score': sc['pass_score'],
                  'summary': (nxt or {}).get('summary', ''), 'linked_assignment': linked_aid}
    else:
        ctx.conn.execute('UPDATE scenario_runs SET current_node=?,score=?,answers=? WHERE id=?',
                         (next_id, new_score, json.dumps(answers, ensure_ascii=False), rid))
    ctx.conn.commit()
    correct_key = next((str(c.get('key')) for c in node.get('choices', []) if c.get('correct')), None)
    return {'correct': 1 if choice.get('correct') else 0, 'feedback': choice.get('feedback', ''),
            'gained': gained, 'score': new_score, 'attempts': st['attempts'],
            'correct_key': correct_key,
            'node': _node_view(nxt), 'finished': finished, 'result': result}


@route17('GET', r'/api/v17/scenario/run/(\d+)')
def v17_scenario_run(ctx, rid):
    run = ctx.conn.execute('SELECT * FROM scenario_runs WHERE id=?', (int(rid),)).fetchone()
    if not run or run['student_id'] != ctx.user['id'] and not _is_teacher(ctx.user):
        raise BizError('记录不存在或无权查看', 'FORBIDDEN', 403)
    sc = _scenario_row(ctx.conn, run['scenario_code'])
    nodes = _nodes(sc)
    node = _find_node(nodes, run['current_node'])
    d = dict(run)
    d['answers'] = json.loads(run['answers'] or '{}')
    d['node'] = _node_view(node)
    d['scenario_title'] = sc['title']
    return d


@route17('GET', r'/api/v17/teacher/scenario-runs')
def v17_teacher_runs(ctx):
    require(ctx.conn, ctx.user, 'quiz.manage')
    code = ctx.q('code')
    sql = ('SELECT r.*, u.real_name, u.username FROM scenario_runs r JOIN users u ON u.id=r.student_id ')
    args = []
    if code:
        sql += 'WHERE r.scenario_code=? '
        args.append(code.upper())
    sql += 'ORDER BY r.id DESC LIMIT 500'
    return {'items': [dict(x) for x in ctx.conn.execute(sql, args).fetchall()]}


# ================================================================ 尽调 / 审查工作台
def _get_or_create_report(ctx, kind, assignment_id):
    task_code = TASK_BY_KIND[kind]
    a = _resolve_assignment(ctx.conn, ctx.user, task_code, assignment_id)
    if not a:
        raise BizError('未找到对应的实训任务记录，请先在「实训任务」中开始 %s 任务。'
                       '若老师尚未布置，请联系老师。' % task_code, 'NO_ASSIGNMENT', 404)
    rep = ctx.conn.execute('SELECT * FROM practical_reports WHERE kind=? AND assignment_id=?',
                           (kind, a['id'])).fetchone()
    if not rep:
        cur = ctx.conn.execute(
            'INSERT INTO practical_reports(kind,assignment_id,student_id,title,payload,stage,status,created_at,updated_at) '
            "VALUES(?,?,?,?,'{}',0,'DRAFT',?,?)",
            (kind, a['id'], ctx.user['id'], KIND_NAME[kind], db.now(), db.now()))
        ctx.conn.commit()
        rep = ctx.conn.execute('SELECT * FROM practical_reports WHERE id=?', (cur.lastrowid,)).fetchone()
    return a, rep


@route17('GET', r'/api/v17/practical')
def v17_practical_get(ctx):
    kind = (ctx.q('kind') or 'DD').upper()
    if kind not in TASK_BY_KIND:
        raise BizError('kind 只能为 DD/LR')
    assignment_id = ctx.q('assignment_id') or None
    a = _resolve_assignment(ctx.conn, ctx.user, TASK_BY_KIND[kind], assignment_id,
                            include_scored=True)
    if not a:
        return {'kind': kind, 'task_code': TASK_BY_KIND[kind], 'assignment': None, 'report': None,
                'stages': [{'stage': k, 'code': STAGE_STEPS[kind][k], 'title': STAGE_TITLES[kind][k]}
                           for k in sorted(STAGE_STEPS[kind])]}
    rep = ctx.conn.execute('SELECT * FROM practical_reports WHERE kind=? AND assignment_id=?',
                           (kind, a['id'])).fetchone()
    data = dict(rep) if rep else None
    if data:
        data['payload'] = json.loads(data.get('payload') or '{}')
    return {'kind': kind, 'task_code': TASK_BY_KIND[kind],
            'assignment': {'id': a['id'], 'status': a['status'], 'score': a['score'],
                           'auto_score': a['auto_score'], 'teacher_comment': a['teacher_comment']},
            'report': data,
            'stages': [{'stage': k, 'code': STAGE_STEPS[kind][k], 'title': STAGE_TITLES[kind][k]}
                       for k in sorted(STAGE_STEPS[kind])]}


@route17('POST', r'/api/v17/practical/save')
def v17_practical_save(ctx):
    kind = (ctx.body.get('kind') or 'DD').upper()
    if kind not in TASK_BY_KIND:
        raise BizError('kind 只能为 DD/LR')
    a, rep = _get_or_create_report(ctx, kind, ctx.body.get('assignment_id'))
    if rep['status'] == 'SCORED':
        raise BizError('报告已由教师评分锁定，如需修改请联系教师退回')
    payload = ctx.body.get('payload') or {}
    if not isinstance(payload, dict):
        raise BizError('payload 必须是对象')
    try:
        req_stage = max(0, min(len(STAGE_STEPS[kind]), int(ctx.body.get('stage') or 0)))
    except (TypeError, ValueError):
        req_stage = 0
    # stage 表示已到达的最高阶段，保存较早阶段不应让整体进度回退
    stage = max(int(rep['stage'] or 0), req_stage)
    # 阶段/草稿保存未显式带 conclusion 时，保留已填结论，避免被空值覆盖
    if 'conclusion' in ctx.body:
        conclusion = (ctx.body.get('conclusion') or '').strip()
    else:
        conclusion = rep['conclusion'] or ''
    ctx.conn.execute(
        'UPDATE practical_reports SET payload=?,stage=?,conclusion=?,updated_at=? WHERE id=?',
        (json.dumps(payload, ensure_ascii=False), stage, conclusion, db.now(), rep['id']))
    # 推进对应阶段步骤（保存到第 stage 阶段即标记该阶段动作码）
    aid = None
    if stage >= 1:
        code = STAGE_STEPS[kind].get(stage)
        if code:
            aid = _mark_task_step(ctx.conn, ctx.user, TASK_BY_KIND[kind], code,
                                  '%s：已完成第 %s 阶段《%s》并保存' % (KIND_NAME[kind], stage,
                                                                      STAGE_TITLES[kind][stage]),
                                  {'practical': kind, 'stage': stage}, a['id'])
    ctx.conn.commit()
    return {'ok': True, 'report_id': rep['id'], 'stage': stage, 'linked_assignment': aid}


@route17('POST', r'/api/v17/practical/submit')
def v17_practical_submit(ctx):
    kind = (ctx.body.get('kind') or 'DD').upper()
    if kind not in TASK_BY_KIND:
        raise BizError('kind 只能为 DD/LR')
    a, rep = _get_or_create_report(ctx, kind, ctx.body.get('assignment_id'))
    if rep['status'] == 'SCORED':
        raise BizError('报告已评分，不能重复提交')
    payload = ctx.body.get('payload') or {}
    if not isinstance(payload, dict):
        raise BizError('payload 必须是对象')
    conclusion = (ctx.body.get('conclusion') or '').strip()
    if len(conclusion) < 10:
        raise BizError('请填写不少于 10 个字的总体结论/审查意见后再提交')
    stage = len(STAGE_STEPS[kind])
    ctx.conn.execute(
        "UPDATE practical_reports SET payload=?,stage=?,conclusion=?,status='SUBMITTED',submitted_at=?,"
        'updated_at=? WHERE id=?',
        (json.dumps(payload, ensure_ascii=False), stage, conclusion, db.now(), db.now(), rep['id']))
    aid = _mark_task_step(ctx.conn, ctx.user, TASK_BY_KIND[kind], FINAL_STEP[kind],
                          '%s报告已提交：%s' % (KIND_NAME[kind], conclusion[:80]),
                          {'practical': kind, 'submit': True}, a['id'])
    ctx.conn.commit()
    return {'ok': True, 'status': 'SUBMITTED', 'linked_assignment': aid}


@route17('GET', r'/api/v17/practical/list')
def v17_practical_list(ctx):
    require(ctx.conn, ctx.user, 'quiz.manage')
    kind = (ctx.q('kind') or '').upper()
    sql = ('SELECT p.*, u.real_name, u.username, a.status AS assign_status, a.score, a.auto_score '
           'FROM practical_reports p JOIN users u ON u.id=p.student_id '
           'JOIN task_assignments a ON a.id=p.assignment_id WHERE 1=1 ')
    args = []
    if kind in TASK_BY_KIND:
        sql += 'AND p.kind=? '
        args.append(kind)
    sql += 'ORDER BY p.updated_at DESC LIMIT 500'
    items = []
    for r in ctx.conn.execute(sql, args).fetchall():
        d = dict(r)
        try:
            d['payload'] = json.loads(d.get('payload') or '{}')
        except Exception:
            d['payload'] = {}
        items.append(d)
    return {'items': items}


@route17('POST', r'/api/v17/practical/grade')
def v17_practical_grade(ctx):
    require(ctx.conn, ctx.user, 'score.*')
    rid = int(ctx.body.get('report_id') or 0)
    score = ctx.body.get('teacher_score')
    comment = (ctx.body.get('teacher_comment') or '').strip()
    try:
        score = float(score)
    except (TypeError, ValueError):
        raise BizError('评分必须是 0-100 的数字')
    score = max(0.0, min(100.0, score))
    rep = ctx.conn.execute('SELECT * FROM practical_reports WHERE id=?', (rid,)).fetchone()
    if not rep:
        raise BizError('报告不存在', 'NOT_FOUND', 404)
    a = ctx.conn.execute('SELECT * FROM task_assignments WHERE id=?', (rep['assignment_id'],)).fetchone()
    if not a:
        raise BizError('关联任务记录不存在')
    # 先复算过程分，再以“目标总分=教师报告评分”反推人工调整，复用统一调分与留痕
    engine.recompute_score(ctx.conn, a['id'])
    a2 = ctx.conn.execute('SELECT auto_score FROM task_assignments WHERE id=?', (a['id'],)).fetchone()
    auto = a2['auto_score'] or 0
    adjust = round(score - auto, 1)
    result = engine.adjust_score(ctx.conn, ctx.user, a['id'], adjust,
                                 ('【%s报告评分】%s' % (KIND_NAME.get(rep['kind'], ''), comment)).strip())
    ctx.conn.execute(
        "UPDATE practical_reports SET teacher_score=?,teacher_comment=?,status='SCORED',graded_at=? WHERE id=?",
        (score, comment, db.now(), rid))
    audit(ctx.conn, ctx.user, 'PRACTICAL_GRADE', 'report:%s' % rid,
          '%s 报告评分 %s，任务总分 %s' % (rep['kind'], score, result.get('score')))
    ctx.conn.commit()
    return {'ok': True, 'teacher_score': score, 'task_score': result.get('score'), 'status': 'SCORED'}


# ================================================================ 题库批量导入
@route17('GET', r'/api/v17/quiz/template.csv')
def v17_quiz_template(ctx):
    head = ['code', 'type', 'stem', 'options', 'answer', 'score', 'tags']
    rows = [
        ['', 'SINGLE', '示例：客户一次性金融服务金额达到人民币多少以上应识别身份？（教学口径）',
         '1千元|5千元|1万元|5万元', 'C', '5', '反洗钱'],
        ['', 'MULTI', '示例：下列属于假币收缴规范动作的有？',
         '两名持证人员当面收缴|加盖蓝色假币戳记|出具收缴凭证|退还客户', 'ABC', '8', '现金业务'],
        ['', 'JUDGE', '示例：柜员离柜时应做到人离章收、入箱上锁。', '', 'T', '5', '柜面基础'],
    ]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(head)
    for r in rows:
        w.writerow(r)
    return ('\ufeff' + buf.getvalue(), 'text/csv; charset=utf-8', 'BPSP题库批量导入模板.csv')


def _norm_qtype(t):
    t = (t or '').strip().upper()
    return {'单选': 'SINGLE', '单选题': 'SINGLE', 'SINGLE': 'SINGLE', 'S': 'SINGLE',
            '多选': 'MULTI', '多选题': 'MULTI', 'MULTI': 'MULTI', 'M': 'MULTI',
            '判断': 'JUDGE', '判断题': 'JUDGE', 'JUDGE': 'JUDGE', 'J': 'JUDGE',
            '排序': 'ORDER', '排序题': 'ORDER', 'ORDER': 'ORDER', 'O': 'ORDER'}.get(t, '')


def _norm_judge_answer(a):
    a = (a or '').strip().upper()
    if a in ('T', 'TRUE', '对', '正确', '√', 'A', '是', 'Y', 'YES'):
        return 'T'
    if a in ('F', 'FALSE', '错', '错误', '×', 'X', 'B', '否', 'N', 'NO'):
        return 'F'
    return ''


@route17('POST', r'/api/v17/quiz/questions/import')
def v17_quiz_import(ctx):
    require(ctx.conn, ctx.user, 'quiz.manage')
    rows = ctx.body.get('rows') or []
    if not isinstance(rows, list) or not rows:
        raise BizError('没有可导入的题目行')
    added, skipped, errors = 0, 0, []
    for idx, raw in enumerate(rows, 1):
        try:
            stem = (str(raw.get('stem') or '')).strip()
            if not stem:
                errors.append({'row': idx, 'msg': '题干为空'})
                continue
            qtype = _norm_qtype(raw.get('type'))
            if not qtype:
                errors.append({'row': idx, 'msg': '题型无法识别（应为 单选/多选/判断 或 SINGLE/MULTI/JUDGE）'})
                continue
            opts_raw = raw.get('options')
            if isinstance(opts_raw, list):
                opts = [str(x).strip() for x in opts_raw if str(x).strip()]
            else:
                opts = [x.strip() for x in re.split(r'[|\n；;]+', str(opts_raw or '')) if x.strip()]
            ans = str(raw.get('answer') or '').strip().upper()
            if qtype == 'JUDGE':
                opts = opts or ['正确', '错误']
                ans = _norm_judge_answer(ans)
                if not ans:
                    errors.append({'row': idx, 'msg': '判断题答案应为 正确/错误 或 T/F'})
                    continue
            elif qtype == 'ORDER':
                if len(opts) < 2:
                    errors.append({'row': idx, 'msg': '排序题至少需要 2 个选项（选项用 | 分隔）'})
                    continue
                order = re.sub(r'[^A-Z]', '', ans)
                expect = set(chr(65 + i) for i in range(len(opts)))
                if (not order or len(order) != len(set(order)) or set(order) != expect):
                    errors.append({'row': idx, 'msg': '排序题答案必须是全部选项字母各出现一次的先后顺序串，如 BACD'})
                    continue
                ans = order
            else:
                if len(opts) < 2:
                    errors.append({'row': idx, 'msg': '选择题至少需要 2 个选项（选项用 | 分隔）'})
                    continue
                letters = sorted(set(re.sub(r'[^A-Z]', '', ans)))
                if not letters:
                    errors.append({'row': idx, 'msg': '答案应为选项字母，如 A 或 ABC'})
                    continue
                max_letter = chr(ord('A') + len(opts) - 1)
                if any(ch > max_letter for ch in letters):
                    errors.append({'row': idx, 'msg': '答案字母超出选项范围（共 %d 项）' % len(opts)})
                    continue
                if qtype == 'SINGLE' and len(letters) != 1:
                    errors.append({'row': idx, 'msg': '单选题只能有一个答案'})
                    continue
                ans = ''.join(letters)
            score = float(raw.get('score') or 5)
            tags = str(raw.get('tags') or '批量导入').strip()[:50]
            code = str(raw.get('code') or '').strip().upper()
            if not code:
                code = 'QI' + hashlib.md5(stem.encode('utf-8')).hexdigest()[:10].upper()
            exists = ctx.conn.execute('SELECT 1 FROM questions WHERE code=?', (code,)).fetchone()
            if exists:
                skipped += 1
                continue
            ctx.conn.execute(
                'INSERT INTO questions(code,type,stem,options,answer,score,tags,enabled,created_by,created_at) '
                'VALUES(?,?,?,?,?,?,?,1,?,?)',
                (code, qtype, stem, json.dumps(opts, ensure_ascii=False), ans, score, tags,
                 ctx.user['id'], db.now()))
            added += 1
        except Exception as exc:
            errors.append({'row': idx, 'msg': str(exc)[:120]})
    ctx.conn.commit()
    audit(ctx.conn, ctx.user, 'QUESTION_IMPORT', 'quiz', '新增 %d，跳过 %d，错误 %d' % (added, skipped, len(errors)))
    return {'ok': True, 'added': added, 'skipped': skipped, 'errors': errors[:100],
            'error_count': len(errors)}


@route17('GET', r'/api/v17/quiz/map')
def v17_quiz_map_list(ctx):
    require(ctx.conn, ctx.user, 'quiz.manage')
    rows = ctx.conn.execute(
        'SELECT m.*, q.title AS quiz_title FROM quiz_task_map m '
        'LEFT JOIN quizzes q ON q.id=m.quiz_id ORDER BY m.quiz_id DESC').fetchall()
    return {'items': [dict(r) for r in rows]}


@route17('POST', r'/api/v17/quiz/map')
def v17_quiz_map_save(ctx):
    require(ctx.conn, ctx.user, 'quiz.manage')
    try:
        quiz_id = int(ctx.body.get('quiz_id') or 0)
    except (TypeError, ValueError):
        raise BizError('请选择测验')
    task_code = (ctx.body.get('task_code') or '').strip().upper()
    step_code = (ctx.body.get('step_code') or '').strip()
    try:
        need_pass = float(ctx.body.get('need_pass') or 60)
    except (TypeError, ValueError):
        need_pass = 60.0
    if not quiz_id or not task_code or not step_code:
        raise BizError('测验、任务与步骤均为必选')
    qz = ctx.conn.execute('SELECT id,title FROM quizzes WHERE id=?', (quiz_id,)).fetchone()
    if not qz:
        raise BizError('测验不存在')
    task = ctx.conn.execute('SELECT id,steps FROM tasks WHERE code=?', (task_code,)).fetchone()
    if not task:
        raise BizError('任务不存在：%s' % task_code)
    codes = [s.get('code') for s in json.loads(task['steps'] or '[]')]
    if step_code not in codes:
        raise BizError('步骤 %s 不属于任务 %s' % (step_code, task_code))
    ctx.conn.execute(
        'INSERT INTO quiz_task_map(quiz_id,task_code,step_code,need_pass,created_at) VALUES(?,?,?,?,?) '
        'ON CONFLICT(quiz_id) DO UPDATE SET task_code=excluded.task_code,step_code=excluded.step_code,'
        'need_pass=excluded.need_pass',
        (quiz_id, task_code, step_code, need_pass, db.now()))
    ctx.conn.commit()
    audit(ctx.conn, ctx.user, 'QUIZ_MAP', 'quiz:%s' % quiz_id,
          '关联 %s/%s，及格线 %s' % (task_code, step_code, need_pass))
    return {'ok': True, 'quiz_id': quiz_id, 'task_code': task_code, 'step_code': step_code}
