# -*- coding: utf-8 -*-
"""BPSP v1.9 P2 迭代：学习中心 + 服务/账户情景 + 一键开课包 + 可配权重成绩册 + 薄弱点。

1. migrate_v19：
   - learning_reads 学习中心阅读记录、grade_settings 成绩权重、course_pack_applies 开课留痕；
   - 补种 SVC/ACCT 两个分支情景、Q249-Q320 共 72 题（含 ORDER 排序题）、E27-E29 任务；
   - 合并学习手册第 13/14 章；注册情景及格回写 E27/E28。
2. /api/v19/learn/*     学习中心章节目录、正文、阅读记录与进度；
3. /api/v19/packs*      五个全员普惠一键开课包；
4. /api/v19/gradebook*  四部分成绩聚合、教师可配权重、CSV 导出；
5. /api/v19/weakness    高频错题、任务步骤低完成率、情景通过率等班级薄弱点。
"""
import io
import csv
import json

from . import db
from .core import BizError
from . import v17

ROUTES_V19 = []


def route19(method, pattern):
    def deco(fn):
        import re
        ROUTES_V19.append((method, re.compile('^' + pattern + '$'), fn))
        return fn
    return deco


def _is_teacher(user):
    if not user:
        return False
    try:
        role = user['role']  # sqlite3.Row / dict 均支持
    except (KeyError, IndexError, TypeError):
        role = user.get('role') if hasattr(user, 'get') else None
    return role in ('TEACHER', 'ADMIN')


# 成绩构成默认权重：操作任务 / 测验 / 情景与报告 / 考勤
DEFAULT_WEIGHTS = {'task': 0.50, 'quiz': 0.20, 'scenario': 0.20, 'attendance': 0.10}
WEIGHT_LABELS = {'task': '操作任务', 'quiz': '在线测验', 'scenario': '情景与报告', 'attendance': '考勤课堂'}

# 学习中心专题章节 -> E29 步骤回写
CHAPTER_STEP = {
    'hb-svc': ('E29', 'LEARN_READ_SVC', '阅读《第13章 柜面服务礼仪、沟通与投诉处理》并标记已学'),
    'hb-acct': ('E29', 'LEARN_READ_ACCT', '阅读《第14章 单位结算账户、支付结算与协助执行》并标记已学'),
}


# ================================================================ 迁移
def migrate_v19(conn):
    ts = db.now()
    conn.executescript('''
CREATE TABLE IF NOT EXISTS learning_reads(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  student_id INTEGER NOT NULL,
  chapter_id TEXT NOT NULL,
  chapter_title TEXT,
  read_at TEXT NOT NULL,
  UNIQUE(student_id, chapter_id));
CREATE INDEX IF NOT EXISTS idx_lr_student ON learning_reads(student_id);
CREATE TABLE IF NOT EXISTS grade_settings(
  id INTEGER PRIMARY KEY CHECK(id=1),
  weights TEXT NOT NULL,
  updated_by INTEGER,
  updated_at TEXT);
CREATE TABLE IF NOT EXISTS course_pack_applies(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pack_id TEXT, pack_name TEXT, class_id INTEGER,
  task_count INTEGER, student_count INTEGER, detail TEXT,
  applied_by INTEGER, applied_at TEXT);
''')

    # 1) 手册两章合并进运行时注册表
    try:
        from .handbook_v19 import install_handbook_v19
        install_handbook_v19()
    except Exception:
        pass

    # 2) 两个新情景 upsert（内置内容随版本更新，enabled 保持 1）
    try:
        from .scenarios_v19 import SCENARIOS_V19
        for code, sc in SCENARIOS_V19.items():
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
        print('v1.9 情景补种失败：%s' % exc)

    # 3) 题库 72 题
    try:
        from .quiz_seed_v19 import seed_quiz_v19
        nq = seed_quiz_v19(conn, ts)
        if nq:
            print('v1.9 题库新增 %s 题' % nq)
    except Exception as exc:
        print('v1.9 题库补种失败：%s' % exc)

    # 4) E27-E29 任务（幂等，不覆盖教师修改）
    tasks = [
        ('E27', '服务礼仪与投诉处理情景实训', '情景实训', 'TELLER',
         '完成柜面服务五步法、沟通六件宝与排队/收费/差错/升级投诉处置角色扮演，达到及格分。',
         [{'code': 'SC_SVC_DONE', 'title': '完成《柜面服务礼仪、沟通与投诉处理》情景（≥60分）', 'weight': 100}]),
        ('E28', '单位结算账户与支付结算情景实训', '情景实训', 'TELLER',
         '完成单位账户分类、生效限制、协助执行、银企对账与票据汇兑审核综合实训，达到及格分。',
         [{'code': 'SC_ACCT_DONE', 'title': '完成《单位结算账户与支付结算综合实训》情景（≥60分）', 'weight': 100}]),
        ('E29', '学习中心：服务与账户专题阅读', '学习中心', 'TELLER',
         '在学习中心阅读服务礼仪投诉、单位结算账户两章并标记已学，系统自动完成对应步骤。',
         [{'code': 'LEARN_READ_SVC', 'title': '阅读第13章 柜面服务礼仪、沟通与投诉处理', 'weight': 50},
          {'code': 'LEARN_READ_ACCT', 'title': '阅读第14章 单位结算账户、支付结算与协助执行', 'weight': 50}]),
    ]
    for code, name, course, role, obj, steps in tasks:
        exists = conn.execute('SELECT id FROM tasks WHERE code=?', (code,)).fetchone()
        if not exists:
            conn.execute(
                'INSERT INTO tasks(code,name,course,role,objective,steps,total_points,deadline,'
                'allow_retry,published,created_by,created_at) VALUES(?,?,?,?,?,?,100,NULL,1,1,NULL,?)',
                (code, name, course, role, obj, json.dumps(steps, ensure_ascii=False), ts))

    # 5) 情景及格回写映射（迁移期也注册，保证只 init_db 的种子脚本生效）
    v17.SCENARIO_TASK_MAP.update({
        'SVC': ('E27', 'SC_SVC_DONE'),
        'ACCT': ('E28', 'SC_ACCT_DONE'),
    })


# ================================================================ 通用辅助
def _handbook():
    from .handbook_v17 import HANDBOOK
    return HANDBOOK


def _read_map(conn, student_id):
    rows = conn.execute('SELECT chapter_id, chapter_title, read_at FROM learning_reads WHERE student_id=?',
                        (student_id,)).fetchall()
    return {r['chapter_id']: dict(r) for r in rows}


def _student_rows(conn, class_id=None):
    """成绩册/进度覆盖的学生：指定班级走 enrollments；否则取所有在教学业务表出现过的学生。"""
    if class_id:
        ids = [r['student_id'] for r in conn.execute(
            'SELECT student_id FROM enrollments WHERE class_id=? ORDER BY student_id', (class_id,))]
    else:
        ids = [r['id'] for r in conn.execute(
            """SELECT DISTINCT u.id FROM users u WHERE u.role NOT IN ('TEACHER','ADMIN') AND u.id IN (
                 SELECT student_id FROM enrollments
                 UNION SELECT student_id FROM task_assignments
                 UNION SELECT student_id FROM quiz_attempts
                 UNION SELECT student_id FROM scenario_runs
                 UNION SELECT student_id FROM attendance
                 UNION SELECT student_id FROM learning_reads) ORDER BY u.id""")]
    out = []
    for sid in ids:
        u = conn.execute('SELECT id,username,real_name,role FROM users WHERE id=?', (sid,)).fetchone()
        if not u or u['role'] in ('TEACHER', 'ADMIN'):
            continue
        cn = conn.execute(
            'SELECT GROUP_CONCAT(c.name, "、") names FROM enrollments e JOIN classes c ON c.id=e.class_id '
            'WHERE e.student_id=?', (sid,)).fetchone()['names']
        d = dict(u)
        d['class_names'] = cn or ''
        out.append(d)
    return out


def _get_weights(conn):
    row = conn.execute('SELECT weights FROM grade_settings WHERE id=1').fetchone()
    w = dict(DEFAULT_WEIGHTS)
    if row and row['weights']:
        try:
            saved = json.loads(row['weights'])
            for k in DEFAULT_WEIGHTS:
                if k in saved:
                    w[k] = max(0.0, float(saved[k]))
        except Exception:
            pass
    if sum(w.values()) <= 0:
        w = dict(DEFAULT_WEIGHTS)
    return w


def _student_grade(conn, sid, w):
    # 1) 操作任务分：已有任务记录的自动/教师复算分均值（0-100）
    r = conn.execute(
        "SELECT AVG(score) v, COUNT(*) n FROM task_assignments "
        "WHERE student_id=? AND score IS NOT NULL AND status IN ('IN_PROGRESS','SUBMITTED','SCORED')",
        (sid,)).fetchone()
    task = round(r['v'], 1) if r['n'] else None

    # 2) 在线测验分：已提交测验的百分制均值
    r = conn.execute(
        "SELECT AVG(score*100.0/NULLIF(total,0)) v, COUNT(*) n FROM quiz_attempts "
        "WHERE student_id=? AND status='SUBMITTED' AND total>0", (sid,)).fetchone()
    quiz = round(r['v'], 1) if r['n'] else None

    # 3) 情景最佳成绩均值 与 教师评分报告均值，再合并
    parts = []
    sr = conn.execute(
        "SELECT AVG(mx) v FROM (SELECT scenario_code, MAX(score) mx FROM scenario_runs "
        "WHERE student_id=? AND status='DONE' GROUP BY scenario_code)", (sid,)).fetchone()
    if sr['v'] is not None:
        parts.append(float(sr['v']))
    pr = conn.execute(
        "SELECT AVG(teacher_score) v FROM practical_reports "
        "WHERE student_id=? AND teacher_score IS NOT NULL", (sid,)).fetchone()
    if pr['v'] is not None:
        parts.append(float(pr['v']))
    scenario = round(sum(parts) / len(parts), 1) if parts else None

    # 4) 考勤课堂分
    r = conn.execute(
        "SELECT AVG(CASE status WHEN 'PRESENT' THEN 100 WHEN 'LATE' THEN 80 "
        "WHEN 'LEAVE' THEN 60 WHEN 'ABSENT' THEN 0 END) v, COUNT(*) n "
        "FROM attendance WHERE student_id=?", (sid,)).fetchone()
    attendance = round(r['v'], 1) if r['n'] else None

    comps = {'task': task, 'quiz': quiz, 'scenario': scenario, 'attendance': attendance}
    avail_w = sum(w[k] for k, v in comps.items() if v is not None)
    if avail_w > 0:
        total = round(sum(comps[k] * w[k] for k in comps if comps[k] is not None) / avail_w, 1)
    else:
        total = None
    if total is None:
        grade = '—'
    elif total >= 90:
        grade = '优秀'
    elif total >= 80:
        grade = '良好'
    elif total >= 70:
        grade = '中等'
    elif total >= 60:
        grade = '及格'
    else:
        grade = '不及格'
    return {'components': comps, 'total': total, 'grade': grade, 'used_weight': round(avail_w, 3)}


def _gradebook(conn, class_id=None):
    w = _get_weights(conn)
    students = _student_rows(conn, class_id)
    rows = []
    totals = []
    pass_n = 0
    comp_acc = {k: [] for k in DEFAULT_WEIGHTS}
    for s in students:
        g = _student_grade(conn, s['id'], w)
        row = {'student_id': s['id'], 'username': s['username'], 'real_name': s['real_name'],
               'class_names': s['class_names']}
        row.update(g)
        rows.append(row)
        if g['total'] is not None:
            totals.append(g['total'])
            if g['total'] >= 60:
                pass_n += 1
        for k, v in g['components'].items():
            if v is not None:
                comp_acc[k].append(v)
    summary = {
        'student_count': len(rows),
        'graded_count': len(totals),
        'avg_total': round(sum(totals) / len(totals), 1) if totals else None,
        'pass_rate': round(pass_n * 100.0 / len(totals), 1) if totals else None,
        'component_avg': {k: (round(sum(v) / len(v), 1) if v else None) for k, v in comp_acc.items()},
        'weights': w, 'weight_labels': WEIGHT_LABELS,
    }
    return {'weights': w, 'weight_labels': WEIGHT_LABELS, 'students': rows, 'summary': summary}


# ================================================================ 学习中心
@route19('GET', r'/api/v19/classes')
def v19_classes(ctx):
    rows = ctx.conn.execute(
        'SELECT c.id,c.code,c.name,(SELECT COUNT(*) FROM enrollments e WHERE e.class_id=c.id) n '
        'FROM classes c ORDER BY c.id').fetchall()
    return {'items': [dict(r) for r in rows]}


@route19('GET', r'/api/v19/learn/chapters')
def v19_learn_chapters(ctx):
    _handbook()
    rm = _read_map(ctx.conn, ctx.user['id'])
    items = []
    for h in _handbook():
        d = {'id': h['id'], 'group': h.get('group', ''), 'title': h['title'],
             'read': h['id'] in rm, 'read_at': (rm.get(h['id']) or {}).get('read_at')}
        items.append(d)
    return {'items': items, 'read_count': len(rm), 'total': len(items),
            'is_teacher': _is_teacher(ctx.user)}


@route19('GET', r'/api/v19/learn/chapter/([\w-]+)')
def v19_learn_chapter(ctx, hid):
    _handbook()
    h = next((x for x in _handbook() if x['id'] == hid), None)
    if not h:
        raise BizError('章节不存在', 'NOT_FOUND', 404)
    rm = _read_map(ctx.conn, ctx.user['id'])
    return {'id': h['id'], 'group': h.get('group', ''), 'title': h['title'], 'html': h.get('html', ''),
            'read': hid in rm, 'read_at': (rm.get(hid) or {}).get('read_at')}


@route19('POST', r'/api/v19/learn/read')
def v19_learn_read(ctx):
    cid = (ctx.body.get('chapter_id') or '').strip()
    h = next((x for x in _handbook() if x['id'] == cid), None)
    if not h:
        raise BizError('章节不存在', 'NOT_FOUND', 404)
    ts = db.now()
    ctx.conn.execute(
        'INSERT OR IGNORE INTO learning_reads(student_id,chapter_id,chapter_title,read_at) VALUES(?,?,?,?)',
        (ctx.user['id'], cid, h['title'], ts))
    linked = None
    if cid in CHAPTER_STEP:
        task_code, step_code, detail = CHAPTER_STEP[cid]
        linked = v17._mark_task_step(ctx.conn, ctx.user, task_code, step_code, detail,
                                     {'learn_chapter': cid})
    ctx.conn.commit()
    total = len(_handbook())
    rc = ctx.conn.execute('SELECT COUNT(*) c FROM learning_reads WHERE student_id=?',
                          (ctx.user['id'],)).fetchone()['c']
    return {'ok': True, 'chapter_id': cid, 'read_count': rc, 'total': total, 'linked_assignment': linked}


@route19('GET', r'/api/v19/learn/progress')
def v19_learn_progress(ctx):
    class_id = ctx.q('class_id') or None
    if not _is_teacher(ctx.user):
        rm = _read_map(ctx.conn, ctx.user['id'])
        return {'is_teacher': False, 'read_count': len(rm), 'total': len(_handbook()),
                'chapters': list(rm.values())}
    students = _student_rows(ctx.conn, int(class_id) if class_id else None)
    rows = []
    for s in students:
        rm = _read_map(ctx.conn, s['id'])
        rows.append({'student_id': s['id'], 'username': s['username'], 'real_name': s['real_name'],
                     'class_names': s['class_names'], 'read_count': len(rm),
                     'svc': 'hb-svc' in rm, 'acct': 'hb-acct' in rm,
                     'last_read': max((v['read_at'] for v in rm.values()), default=None)})
    return {'is_teacher': True, 'total': len(_handbook()), 'students': rows}


# ================================================================ 一键开课包
@route19('GET', r'/api/v19/packs')
def v19_packs(ctx):
    from .course_packs_v19 import PACKS
    applies = ctx.conn.execute(
        'SELECT pack_id, COUNT(*) times, MAX(applied_at) last_at FROM course_pack_applies GROUP BY pack_id'
    ).fetchall()
    amap = {r['pack_id']: dict(r) for r in applies}
    items = []
    for p in PACKS:
        d = dict(p)
        d['apply_stat'] = amap.get(p['id'])
        items.append(d)
    return {'items': items, 'is_teacher': _is_teacher(ctx.user)}


@route19('POST', r'/api/v19/packs/apply')
def v19_packs_apply(ctx):
    if not _is_teacher(ctx.user):
        raise BizError('仅教师/管理员可一键开课', 'FORBIDDEN', 403)
    from .course_packs_v19 import PACK_MAP
    pid = (ctx.body.get('pack_id') or '').strip()
    p = PACK_MAP.get(pid)
    if not p:
        raise BizError('开课包不存在', 'NOT_FOUND', 404)
    class_id = ctx.body.get('class_id') or None
    class_id = int(class_id) if class_id else None

    codes = p['tasks']
    placeholders = ','.join('?' for _ in codes)
    existing = {r['code'] for r in ctx.conn.execute(
        'SELECT code FROM tasks WHERE code IN (%s)' % placeholders, codes).fetchall()}
    missing = [c for c in codes if c not in existing]
    published = 0
    if existing:
        cur = ctx.conn.execute(
            'UPDATE tasks SET published=1 WHERE code IN (%s)' % placeholders, list(existing))
        published = cur.rowcount

    if class_id:
        sc = ctx.conn.execute('SELECT COUNT(*) c FROM enrollments WHERE class_id=?', (class_id,)).fetchone()['c']
    else:
        sc = len(_student_rows(ctx.conn, None))

    # v2.1：选择班级且勾选“直接布置到班”时，复用批量布置为该班学生生成待办（幂等、不覆盖进度）。
    assign_info = None
    do_assign = bool(ctx.body.get('assign', True))
    if class_id and do_assign and sc > 0 and existing:
        try:
            from .ux_v16 import assign_tasks
            task_ids = [r['id'] for r in ctx.conn.execute(
                'SELECT id FROM tasks WHERE code IN (%s)' % placeholders, list(existing)).fetchall()]
            assign_info = assign_tasks(ctx.conn, ctx.user, {
                'task_ids': task_ids, 'class_id': class_id,
                'note': '开课包一键开课：%s' % p['name']})
        except Exception as exc:
            assign_info = {'error': str(exc)}

    ctx.conn.execute(
        'INSERT INTO course_pack_applies(pack_id,pack_name,class_id,task_count,student_count,detail,'
        'applied_by,applied_at) VALUES(?,?,?,?,?,?,?,?)',
        (pid, p['name'], class_id, len(existing), sc,
         json.dumps({'published': published, 'missing': missing, 'assign': assign_info}, ensure_ascii=False),
         ctx.user['id'], db.now()))
    ctx.conn.commit()
    msg = '已一键发布《%s》的 %d 个内置任务，学生可在实训任务中心开始；不覆盖已有进度。' % (p['name'], len(existing))
    if assign_info and not assign_info.get('error'):
        msg += ' 已直接布置到所选班级：共 %d 人·次（新建 %d / 更新 %d / 已有进度保留 %d）。' % (
            assign_info.get('assigned', 0), assign_info.get('created', 0),
            assign_info.get('updated', 0), assign_info.get('kept', 0))
    elif assign_info and assign_info.get('error'):
        msg += ' 班级待办布置未完成：%s（任务已上架，学生仍可自行开始）。' % assign_info['error']
    elif class_id and sc == 0:
        msg += ' 所选班级暂无学生名单，仅完成任务上架；请先在「班级考勤·测验」导入学生。'
    return {'ok': True, 'pack_id': pid, 'pack_name': p['name'], 'published_tasks': published,
            'task_total': len(codes), 'missing': missing, 'student_count': sc, 'class_id': class_id,
            'assignment': assign_info, 'message': msg}


# ================================================================ 成绩册
@route19('GET', r'/api/v19/gradebook/weights')
def v19_weights_get(ctx):
    return {'weights': _get_weights(ctx.conn), 'labels': WEIGHT_LABELS, 'is_teacher': _is_teacher(ctx.user)}


@route19('POST', r'/api/v19/gradebook/weights')
def v19_weights_save(ctx):
    if not _is_teacher(ctx.user):
        raise BizError('仅教师/管理员可配置成绩权重', 'FORBIDDEN', 403)
    w = {}
    for k in DEFAULT_WEIGHTS:
        try:
            w[k] = max(0.0, float(ctx.body.get(k, DEFAULT_WEIGHTS[k])))
        except (TypeError, ValueError):
            raise BizError('权重必须是数字：%s' % WEIGHT_LABELS[k])
    if sum(w.values()) <= 0:
        raise BizError('至少一项权重大于 0')
    ctx.conn.execute(
        'INSERT INTO grade_settings(id,weights,updated_by,updated_at) VALUES(1,?,?,?) '
        'ON CONFLICT(id) DO UPDATE SET weights=excluded.weights,updated_by=excluded.updated_by,'
        'updated_at=excluded.updated_at',
        (json.dumps(w, ensure_ascii=False), ctx.user['id'], db.now()))
    ctx.conn.commit()
    return {'ok': True, 'weights': w}


@route19('GET', r'/api/v19/gradebook')
def v19_gradebook(ctx):
    if not _is_teacher(ctx.user):
        raise BizError('仅教师/管理员可查看全班成绩册', 'FORBIDDEN', 403)
    class_id = ctx.q('class_id') or None
    return _gradebook(ctx.conn, int(class_id) if class_id else None)


@route19('GET', r'/api/v19/gradebook/export.csv')
def v19_gradebook_export(ctx):
    if not _is_teacher(ctx.user):
        raise BizError('仅教师/管理员可导出成绩册', 'FORBIDDEN', 403)
    class_id = ctx.q('class_id') or None
    data = _gradebook(ctx.conn, int(class_id) if class_id else None)
    w = data['weights']
    buf = io.StringIO()
    wr = csv.writer(buf)
    wr.writerow(['学号', '姓名', '班级', '操作任务分(%.0f%%)' % (w['task'] * 100),
                 '在线测验分(%.0f%%)' % (w['quiz'] * 100),
                 '情景与报告分(%.0f%%)' % (w['scenario'] * 100),
                 '考勤课堂分(%.0f%%)' % (w['attendance'] * 100),
                 '总评(按可用项归一)', '等级'])
    for s in data['students']:
        c = s['components']
        wr.writerow([s['username'], s['real_name'] or '', s['class_names'],
                     '' if c['task'] is None else c['task'],
                     '' if c['quiz'] is None else c['quiz'],
                     '' if c['scenario'] is None else c['scenario'],
                     '' if c['attendance'] is None else c['attendance'],
                     '' if s['total'] is None else s['total'], s['grade']])
    sm = data['summary']
    wr.writerow([])
    wr.writerow(['全班统计', '人数 %d' % sm['student_count'], '已评 %d' % sm['graded_count'],
                 '平均总评 %s' % sm['avg_total'], '及格率 %s%%' % sm['pass_rate']])
    fname = 'BPSP成绩册_%s.csv' % db.now()[:10]
    return ('\ufeff' + buf.getvalue(), 'text/csv; charset=utf-8', fname)


# ================================================================ 薄弱点
@route19('GET', r'/api/v19/weakness')
def v19_weakness(ctx):
    if not _is_teacher(ctx.user):
        raise BizError('仅教师/管理员可查看班级薄弱点', 'FORBIDDEN', 403)
    conn = ctx.conn

    # 1) 高频错题（仅统计已提交答卷）
    quiz = [dict(r) for r in conn.execute(
        """SELECT q.id,q.code,q.stem,q.type,q.tags,COUNT(*) attempts,
                  SUM(CASE WHEN ca.correct=0 THEN 1 ELSE 0 END) wrong
           FROM quiz_answers ca
           JOIN quiz_attempts qa ON qa.id=ca.attempt_id AND qa.status='SUBMITTED'
           JOIN questions q ON q.id=ca.question_id
           GROUP BY q.id HAVING wrong>0
           ORDER BY (wrong*1.0/attempts) DESC, wrong DESC LIMIT 15""")]
    for r in quiz:
        r['wrong_rate'] = round(r['wrong'] * 100.0 / r['attempts'], 1)

    # 2) 任务步骤完成率：step -> 所属任务
    step_task = {}
    task_code = {}
    for t in conn.execute('SELECT id,code,name,steps FROM tasks'):
        task_code[t['id']] = (t['code'], t['name'])
        try:
            for st in json.loads(t['steps'] or '[]'):
                step_task[st.get('code')] = (t['id'], t['code'], t['name'], st.get('title', ''))
        except Exception:
            pass
    denom = {r['task_id']: r['n'] for r in conn.execute(
        'SELECT task_id, COUNT(*) n FROM task_assignments GROUP BY task_id')}
    done_rows = conn.execute(
        "SELECT l.step_code, COUNT(DISTINCT a.student_id) done FROM task_step_logs l "
        "JOIN task_assignments a ON a.id=l.assignment_id WHERE l.ok=1 GROUP BY l.step_code").fetchall()
    done_map = {r['step_code']: r['done'] for r in done_rows}
    steps = []
    for code, (tid, tcode, tname, title) in step_task.items():
        d = denom.get(tid, 0)
        if d <= 0:
            continue
        dn = done_map.get(code, 0)
        rate = round(dn * 100.0 / d, 1)
        steps.append({'step_code': code, 'title': title, 'task_code': tcode, 'task_name': tname,
                      'done': dn, 'assigned': d, 'rate': rate})
    steps.sort(key=lambda x: x['rate'])
    steps = steps[:12]

    # 3) 情景通过情况
    scenarios = [dict(r) for r in conn.execute(
        "SELECT scenario_code, COUNT(*) runs, "
        "SUM(CASE WHEN status='DONE' THEN 1 ELSE 0 END) done, "
        "SUM(CASE WHEN passed=1 THEN 1 ELSE 0 END) passed, "
        "ROUND(AVG(CASE WHEN status='DONE' THEN score END),1) avg_score "
        "FROM scenario_runs GROUP BY scenario_code ORDER BY scenario_code")]
    for r in scenarios:
        r['pass_rate'] = round(r['passed'] * 100.0 / r['done'], 1) if r['done'] else None

    return {'quiz_wrong': quiz, 'steps_low': steps, 'scenarios': scenarios}


# ================================================================ 注册
def register(routes):
    try:
        from .handbook_v19 import install_handbook_v19
        install_handbook_v19()
    except Exception:
        pass
    v17.SCENARIO_TASK_MAP.update({
        'SVC': ('E27', 'SC_SVC_DONE'),
        'ACCT': ('E28', 'SC_ACCT_DONE'),
    })
    for m, rx, fn in ROUTES_V19:
        routes.append((m, rx, fn))
