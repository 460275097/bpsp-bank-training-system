# -*- coding: utf-8 -*-
"""v1.3 教学组织：班级与学生批量导入、考勤、题库、在线测验、竞赛排行、补考与答案查询。"""
import datetime
import re

from . import db
from .core import BizError, audit, require, param, next_no

ATT = {'PRESENT': '出勤', 'LATE': '迟到', 'LEAVE': '请假', 'ABSENT': '缺勤'}
# v2.4 新增 FILL 填空（可自动判）、ESSAY 简答、ENTRY 分录/案例（后两者教师批阅）
QTYPE = {'SINGLE': '单选题', 'MULTI': '多选题', 'JUDGE': '判断题', 'ORDER': '排序题',
         'FILL': '填空题', 'ESSAY': '简答题', 'ENTRY': '分录/案例题'}


def _fill_norm(s):
    """填空题答案归一化：去空白/标点、英文小写、全角转半角（不对字符排序，避免中文被打乱）。"""
    s = str(s or '').strip().lower()
    chars = []
    for ch in s:
        code = ord(ch)
        if code == 0x3000:
            code = 32
        elif 0xFF01 <= code <= 0xFF5E:
            code -= 0xFEE0
        chars.append(chr(code))
    s = ''.join(chars)
    return re.sub(r'[\s,，。；;、\.．·/／]+', '', s)


def fill_match(std, raw):
    """标准答案可用 | 或换行分隔多个等价答案，命中其一即正确。"""
    if not std:
        return False
    alts = [_fill_norm(x) for x in re.split(r'[|\n；;]+', str(std)) if str(x).strip()]
    return _fill_norm(raw) in [a for a in alts if a]


def _norm(s):
    return ''.join(sorted((s or '').upper().replace(',', '').replace(' ', '').replace('，', '')))


def judge(answer, raw):
    return _norm(answer) == _norm(raw)


# ---------------------------------------------------------------- 班级
def list_classes(conn, q=''):
    where, args = '', []
    if q:
        where = 'WHERE (c.code LIKE ? OR c.name LIKE ?)'
        args = ['%%%s%%' % q] * 2
    rows = conn.execute('SELECT c.*, u.real_name AS teacher_name, '
                        '(SELECT COUNT(*) FROM enrollments e WHERE e.class_id=c.id) AS student_count '
                        'FROM classes c LEFT JOIN users u ON u.id=c.teacher_id ' + where +
                        ' ORDER BY c.id', args).fetchall()
    return {'items': [dict(r) for r in rows]}


def create_class(conn, user, data):
    require(conn, user, 'class.manage')
    name = (data.get('name') or '').strip()
    if not name:
        raise BizError('请填写班级名称')
    code = (data.get('code') or '').strip() or next_no(conn, 'classes', 'code', 'CL', 4)
    if conn.execute('SELECT 1 FROM classes WHERE code=?', (code,)).fetchone():
        raise BizError('班级编码已存在：%s' % code)
    cur = conn.execute('INSERT INTO classes(code,name,course_id,teacher_id,term,created_at) VALUES(?,?,?,?,?,?)',
                       (code, name, data.get('course_id'), data.get('teacher_id') or user['id'],
                        data.get('term') or '2026-2027-1', db.now()))
    audit(conn, user, 'CLASS_CREATE', code, name)
    return {'id': cur.lastrowid, 'code': code}


def class_students(conn, cid):
    c = conn.execute('SELECT * FROM classes WHERE id=?', (cid,)).fetchone()
    if not c:
        raise BizError('班级不存在', 'NO_CLASS', 404)
    rows = conn.execute('SELECT u.id, u.username, u.real_name, u.teller_no, u.status, u.branch_id, e.id AS enroll_id '
                        'FROM enrollments e JOIN users u ON u.id=e.student_id WHERE e.class_id=? ORDER BY u.id',
                        (cid,)).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['attend'] = dict(conn.execute('SELECT status, COUNT(*) c FROM attendance WHERE class_id=? AND student_id=? '
                                        'GROUP BY status', (cid, r['id'])).fetchall() and
                           [(x['status'], x['c']) for x in conn.execute(
                               'SELECT status, COUNT(*) c FROM attendance WHERE class_id=? AND student_id=? '
                               'GROUP BY status', (cid, r['id']))])
        items.append(d)
    return {'class': dict(c), 'items': items}


def import_students(conn, user, cid, rows):
    """批量导入：rows = [{username,real_name,password?,teller_no?}]，返回逐行结果。"""
    require(conn, user, 'class.manage')
    if not conn.execute('SELECT 1 FROM classes WHERE id=?', (cid,)).fetchone():
        raise BizError('班级不存在', 'NO_CLASS', 404)
    results = []
    added = 0
    for i, r in enumerate(rows, 1):
        username = (r.get('username') or '').strip()
        real = (r.get('real_name') or '').strip() or username
        if not username:
            results.append({'row': i, 'ok': False, 'message': '学号（登录名）为空'})
            continue
        exist = conn.execute('SELECT id FROM users WHERE username=?', (username,)).fetchone()
        if exist:
            sid = exist['id']
            if conn.execute('SELECT 1 FROM enrollments WHERE class_id=? AND student_id=?', (cid, sid)).fetchone():
                results.append({'row': i, 'ok': False, 'message': '已在班级中：%s' % username})
                continue
            conn.execute('INSERT INTO enrollments(class_id,student_id) VALUES(?,?)', (cid, sid))
            added += 1
            results.append({'row': i, 'ok': True, 'message': '已加入已有账号 %s' % username})
            continue
        h, salt = db.hash_password(r.get('password') or 'Bank@123')
        cur = conn.execute('INSERT INTO users(username,password_hash,salt,real_name,role,teller_no,branch_id,status,'
                           'must_change_pw,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                           (username, h, salt, real, 'TELLER', r.get('teller_no') or username,
                            r.get('branch_id') or user['branch_id'], 'ENABLED', 0, db.now()))
        conn.execute('INSERT INTO enrollments(class_id,student_id) VALUES(?,?)', (cid, cur.lastrowid))
        added += 1
        results.append({'row': i, 'ok': True, 'message': '新建学生账号 %s（初始密码 Bank@123）' % username})
    audit(conn, user, 'CLASS_IMPORT', 'class:%s' % cid, '导入 %d / 提交 %d' % (added, len(rows)))
    return {'added': added, 'total': len(rows), 'results': results}


def remove_student(conn, user, cid, sid):
    require(conn, user, 'class.manage')
    conn.execute('DELETE FROM enrollments WHERE class_id=? AND student_id=?', (cid, sid))
    audit(conn, user, 'CLASS_REMOVE', 'class:%s' % cid, 'student:%s' % sid)
    return {'ok': True}


# ---------------------------------------------------------------- 考勤
def attendance_of(conn, cid, date):
    c = conn.execute('SELECT * FROM classes WHERE id=?', (cid,)).fetchone()
    if not c:
        raise BizError('班级不存在', 'NO_CLASS', 404)
    rows = []
    for r in conn.execute('SELECT u.id, u.username, u.real_name, '
                          '(SELECT status FROM attendance a WHERE a.class_id=? AND a.student_id=u.id AND a.attend_date=?) st '
                          'FROM enrollments e JOIN users u ON u.id=e.student_id WHERE e.class_id=? ORDER BY u.id',
                          (cid, date, cid)):
        d = dict(r)
        d['status_label'] = ATT.get(r['st'] or '', '未记录')
        rows.append(d)
    stat = {k: 0 for k in ATT}
    for d in rows:
        if d['st'] in stat:
            stat[d['st']] += 1
    return {'class': dict(c), 'date': date, 'items': rows, 'stat': stat}


def save_attendance(conn, user, cid, date, entries):
    require(conn, user, 'attendance.manage')
    if not conn.execute('SELECT 1 FROM classes WHERE id=?', (cid,)).fetchone():
        raise BizError('班级不存在', 'NO_CLASS', 404)
    n = 0
    for e in entries:
        sid = e.get('student_id')
        st = (e.get('status') or 'PRESENT').upper()
        if st not in ATT:
            raise BizError('考勤状态只能为 PRESENT/LATE/LEAVE/ABSENT')
        if not conn.execute('SELECT 1 FROM enrollments WHERE class_id=? AND student_id=?', (cid, sid)).fetchone():
            raise BizError('学生 %s 不在该班级' % sid)
        old = conn.execute('SELECT id FROM attendance WHERE class_id=? AND student_id=? AND attend_date=?',
                           (cid, sid, date)).fetchone()
        if old:
            conn.execute('UPDATE attendance SET status=?,note=?,recorded_by=? WHERE id=?',
                         (st, e.get('note'), user['id'], old['id']))
        else:
            conn.execute('INSERT INTO attendance(class_id,student_id,attend_date,status,note,recorded_by,created_at) '
                         'VALUES(?,?,?,?,?,?,?)', (cid, sid, date, st, e.get('note'), user['id'], db.now()))
        n += 1
    audit(conn, user, 'ATTENDANCE', 'class:%s %s' % (cid, date), '%d 条' % n)
    return attendance_of(conn, cid, date)


def attendance_summary(conn, cid):
    c = conn.execute('SELECT * FROM classes WHERE id=?', (cid,)).fetchone()
    if not c:
        raise BizError('班级不存在', 'NO_CLASS', 404)
    items = []
    for r in conn.execute('SELECT u.id, u.real_name, '
                          'SUM(CASE WHEN a.status="PRESENT" THEN 1 ELSE 0 END) present, '
                          'SUM(CASE WHEN a.status="LATE" THEN 1 ELSE 0 END) late, '
                          'SUM(CASE WHEN a.status="LEAVE" THEN 1 ELSE 0 END) leave_n, '
                          'SUM(CASE WHEN a.status="ABSENT" THEN 1 ELSE 0 END) absent '
                          'FROM enrollments e JOIN users u ON u.id=e.student_id '
                          'LEFT JOIN attendance a ON a.class_id=e.class_id AND a.student_id=u.id '
                          'WHERE e.class_id=? GROUP BY u.id ORDER BY u.id', (cid,)):
        d = dict(r)
        total = (d['present'] or 0) + (d['late'] or 0) + (d['leave_n'] or 0) + (d['absent'] or 0)
        d['total'] = total
        d['rate'] = round(100.0 * ((d['present'] or 0) + (d['late'] or 0)) / total, 1) if total else None
        items.append(d)
    return {'class': dict(c), 'items': items}


# ---------------------------------------------------------------- 题库
def list_questions(conn, qtype='', q='', page=1, size=20):
    where, args = [], []
    if qtype:
        where.append('type=?')
        args.append(qtype)
    if q:
        where.append('(stem LIKE ? OR code LIKE ? OR tags LIKE ?)')
        args += ['%%%s%%' % q] * 3
    w = ('WHERE ' + ' AND '.join(where)) if where else ''
    total = conn.execute('SELECT COUNT(*) FROM questions ' + w, args).fetchone()[0]
    rows = conn.execute('SELECT * FROM questions ' + w + ' ORDER BY id LIMIT ? OFFSET ?',
                        args + [size, (page - 1) * size]).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['type_label'] = QTYPE.get(r['type'], r['type'])
        try:
            import json
            d['options_list'] = json.loads(r['options']) if r['options'] else []
        except Exception:
            d['options_list'] = []
        items.append(d)
    stat = {k: 0 for k in QTYPE}
    for r in conn.execute('SELECT type, COUNT(*) c FROM questions GROUP BY type'):
        stat[r['type']] = r['c']
    return {'total': total, 'page': page, 'size': size, 'items': items, 'stat': stat}


def create_question(conn, user, data):
    require(conn, user, 'quiz.manage')
    import json
    stem = (data.get('stem') or '').strip()
    if not stem:
        raise BizError('题干不能为空')
    qtype = (data.get('type') or 'SINGLE').upper()
    if qtype not in QTYPE:
        raise BizError('题型只能为 SINGLE/MULTI/JUDGE/ORDER/FILL/ESSAY/ENTRY')
    # 客观题答案做字母归一；填空保留原文（中文/短语）；简答与案例题参考答案可留空，由教师批阅给分
    raw_answer = (data.get('answer') or '').strip()
    if qtype in ('SINGLE', 'MULTI', 'JUDGE', 'ORDER'):
        answer = raw_answer.upper().replace(' ', '').replace(',', '').replace('，', '')
    else:
        answer = raw_answer
    if not answer and qtype not in ('ESSAY', 'ENTRY'):
        raise BizError('请填写标准答案（简答/分录案例题可填参考答案或留空，由教师批阅给分）')
    opts = data.get('options') or []
    if isinstance(opts, str):
        opts = [x.strip() for x in re.split(r'[|\n；;]+', opts) if x.strip()]
    if qtype in ('SINGLE', 'MULTI', 'ORDER') and len(opts) < 2:
        raise BizError('选择/排序题至少需要 2 个选项')
    if qtype == 'ORDER':
        keys = [chr(65 + i) for i in range(len(opts))]
        if (len(answer) != len(set(answer)) or any(ch not in keys for ch in answer)
                or set(answer) != set(keys)):
            raise BizError('排序题答案必须是全部选项字母各出现一次的先后顺序串，例如 BACD')
    difficulty = (data.get('difficulty') or 'NORMAL').upper()
    if difficulty not in ('EASY', 'NORMAL', 'HARD'):
        difficulty = 'NORMAL'
    analysis = (data.get('analysis') or '').strip() or None
    code = (data.get('code') or '').strip() or next_no(conn, 'questions', 'code', 'Q', 4)
    cur = conn.execute(
        'INSERT INTO questions(code,type,stem,options,answer,score,tags,enabled,created_by,created_at,'
        'difficulty,analysis) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
        (code, qtype, stem, json.dumps(opts, ensure_ascii=False), answer,
         float(data.get('score') or 5), data.get('tags'), 1, user['id'], db.now(),
         difficulty, analysis))
    audit(conn, user, 'QUESTION_CREATE', code, stem[:40])
    return {'id': cur.lastrowid, 'code': code}


# ---------------------------------------------------------------- 测验
def create_quiz(conn, user, data):
    require(conn, user, 'quiz.manage')
    title = (data.get('title') or '').strip()
    if not title:
        raise BizError('请填写测验名称')
    qids = data.get('question_ids') or []
    if len(qids) < 1:
        raise BizError('请至少选择 1 道题')
    code = next_no(conn, 'quizzes', 'code', 'QZ', 4)
    cur = conn.execute('INSERT INTO quizzes(code,title,class_id,duration_min,status,start_at,end_at,created_by,created_at) '
                       'VALUES(?,?,?,?,?,?,?,?,?)',
                       (code, title, data.get('class_id'), int(data.get('duration_min') or 30), 'PUBLISHED',
                        data.get('start_at'), data.get('end_at'), user['id'], db.now()))
    qid = cur.lastrowid
    for i, q in enumerate(qids, 1):
        qq = conn.execute('SELECT score FROM questions WHERE id=?', (q,)).fetchone()
        if not qq:
            raise BizError('题目不存在：%s' % q)
        conn.execute('INSERT INTO quiz_questions(quiz_id,question_id,seq,score) VALUES(?,?,?,?)',
                     (qid, q, i, qq['score']))
    # v1.7：测验可关联一个实训任务步骤，学生及格后自动回写任务成绩
    task_code = (data.get('task_code') or '').strip()
    step_code = (data.get('step_code') or '').strip()
    if task_code and step_code:
        conn.execute('''CREATE TABLE IF NOT EXISTS quiz_task_map(
            quiz_id INTEGER PRIMARY KEY, task_code TEXT NOT NULL, step_code TEXT NOT NULL,
            need_pass REAL DEFAULT 60, created_at TEXT)''')
        conn.execute('INSERT OR REPLACE INTO quiz_task_map(quiz_id,task_code,step_code,need_pass,created_at) '
                     'VALUES(?,?,?,?,?)',
                     (qid, task_code, step_code, float(data.get('need_pass') or 60), db.now()))
    audit(conn, user, 'QUIZ_CREATE', code, '%d 题' % len(qids))
    return {'id': qid, 'code': code, 'task_code': task_code, 'step_code': step_code}


def list_quizzes(conn, class_id=None):
    where, args = '', []
    if class_id:
        where, args = 'WHERE q.class_id=?', [class_id]
    rows = conn.execute('SELECT q.*, c.name AS class_name, '
                        '(SELECT COUNT(*) FROM quiz_questions x WHERE x.quiz_id=q.id) AS qcount, '
                        '(SELECT COUNT(*) FROM quiz_attempts a WHERE a.quiz_id=q.id) AS attempts, '
                        "(SELECT COUNT(*) FROM quiz_attempts a WHERE a.quiz_id=q.id AND a.status='SUBMITTED') AS submitted "
                        'FROM quizzes q LEFT JOIN classes c ON c.id=q.class_id ' + where + ' ORDER BY q.id DESC',
                        args).fetchall()
    return {'items': [dict(r) for r in rows]}


def start_attempt(conn, user, quiz_id):
    q = conn.execute('SELECT * FROM quizzes WHERE id=?', (quiz_id,)).fetchone()
    if not q:
        raise BizError('测验不存在', 'NO_QUIZ', 404)
    if q['status'] != 'PUBLISHED':
        raise BizError('该测验未发布或已关闭')
    att = conn.execute('SELECT * FROM quiz_attempts WHERE quiz_id=? AND student_id=?',
                       (quiz_id, user['id'])).fetchone()
    if att:
        if att['status'] == 'SUBMITTED':
            raise BizError('该测验已提交，如需重做请教师开放补考', 'SUBMITTED')
        aid = att['id']
        if att['status'] == 'MAKEUP':
            # 补考：清空上次作答，重新计时
            conn.execute('DELETE FROM quiz_answers WHERE attempt_id=?', (aid,))
            conn.execute('UPDATE quiz_attempts SET status="DOING", started_at=?, submitted_at=NULL, score=NULL, '
                         'total=NULL WHERE id=?', (db.now(), aid))
    else:
        cur = conn.execute('INSERT INTO quiz_attempts(quiz_id,student_id,started_at,status) VALUES(?,?,?,?)',
                           (quiz_id, user['id'], db.now(), 'DOING'))
        aid = cur.lastrowid
    rows = conn.execute('SELECT qq.seq, qq.score, q.id, q.code, q.type, q.stem, q.options, q.tags '
                        'FROM quiz_questions qq JOIN questions q ON q.id=qq.question_id '
                        'WHERE qq.quiz_id=? ORDER BY qq.seq', (quiz_id,)).fetchall()
    import json
    items = []
    for r in rows:
        d = dict(r)
        d.pop('answer', None)
        d['type_label'] = QTYPE.get(r['type'], r['type'])
        try:
            d['options_list'] = json.loads(r['options']) if r['options'] else []
        except Exception:
            d['options_list'] = []
        items.append(d)
    # v2.4 题目乱序（仅打乱题目先后，不动选项与标准答案映射，保证判分正确）
    try:
        if 'shuffle' in q.keys() and q['shuffle']:
            import random
            random.shuffle(items)
    except Exception:
        pass
    total = sum(x['score'] for x in items)
    return {'attempt_id': aid, 'quiz': dict(q), 'items': items, 'total_score': total}


def submit_attempt(conn, user, attempt_id, answers, assignment_id=None):
    """answers = {question_id: 'A'|'AB'|'T'}，自动判分；v1.7 起及格可回写关联任务步骤。"""
    att = conn.execute('SELECT * FROM quiz_attempts WHERE id=?', (attempt_id,)).fetchone()
    if not att:
        raise BizError('答题记录不存在', 'NO_ATTEMPT', 404)
    if att['student_id'] != user['id'] and 'quiz.manage' not in _perms(conn, user):
        raise BizError('只能提交自己的答卷', 'FORBIDDEN', 403)
    if att['status'] == 'SUBMITTED':
        raise BizError('该答卷已提交')
    rows = conn.execute('SELECT qq.question_id, qq.score, q.answer, q.type FROM quiz_questions qq '
                        'JOIN questions q ON q.id=qq.question_id WHERE qq.quiz_id=?', (att['quiz_id'],)).fetchall()
    score_sum = 0.0
    total = 0.0
    detail = []
    has_pending = False
    for r in rows:
        total += r['score']
        raw = answers.get(str(r['question_id']), answers.get(r['question_id'], ''))
        raw = '' if raw is None else str(raw)
        qtype = r['type']
        grade_status = 'AUTO'
        if qtype == 'ORDER':
            # 排序题顺序敏感：去空格/逗号后原样比较，不能走会对字母排序的 _norm
            _o = lambda s: ''.join((s or '').upper().replace(',', '').replace(' ', '').replace('，', ''))
            ok = 1 if _o(r['answer']) == _o(raw) else 0
            got = r['score'] if ok else 0
        elif qtype in ('ESSAY', 'ENTRY'):
            # 简答 / 分录案例题：不自动判分，先计 0 分并挂起，等教师批阅给分
            ok, got, grade_status = 0, 0, 'PENDING'
            has_pending = True
        elif qtype == 'FILL':
            # 填空题：归一化后精确匹配（标准答案可用 | 给多个等价答案）
            ok = 1 if fill_match(r['answer'], raw) else 0
            got = r['score'] if ok else 0
        else:
            ok = 1 if judge(r['answer'], raw) else 0
            got = r['score'] if ok else 0
        score_sum += got
        conn.execute(
            'INSERT INTO quiz_answers(attempt_id,question_id,answer,correct,score,grade_status) '
            'VALUES(?,?,?,?,?,?)',
            (attempt_id, r['question_id'], raw, ok, got, grade_status))
        detail.append({'question_id': r['question_id'], 'correct': ok, 'score': got,
                       'grade_status': grade_status})
    grade_status = 'PENDING' if has_pending else 'DONE'
    conn.execute(
        'UPDATE quiz_attempts SET submitted_at=?, score=?, total=?, status="SUBMITTED", grade_status=? WHERE id=?',
        (db.now(), score_sum, total, grade_status, attempt_id))
    # v2.4：本卷可单独设置及格线，缺省回退全局参数 quiz_pass_score
    pass_score = float(param(conn, 'quiz_pass_score', '60'))
    try:
        qrow = conn.execute('SELECT pass_score FROM quizzes WHERE id=?', (att['quiz_id'],)).fetchone()
        if qrow and qrow['pass_score']:
            pass_score = float(qrow['pass_score'])
    except Exception:
        pass
    percent = round(score_sum / total * 100, 1) if total else 0
    passed = total > 0 and percent >= pass_score
    # v1.7 成绩回写：及格且该测验关联了任务步骤时，自动完成对应实训步骤并复算任务分。
    # v2.4：含待批主观题时暂不回写，待教师批阅终评后由批阅流程处理。
    linked = None
    if passed and not has_pending:
        has_map = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='quiz_task_map'").fetchone()
        if has_map:
            mp = conn.execute('SELECT * FROM quiz_task_map WHERE quiz_id=?', (att['quiz_id'],)).fetchone()
            if mp and percent >= float(mp['need_pass'] or pass_score):
                from . import engine
                linked = engine.mark_quiz_step(conn, user, mp['task_code'], mp['step_code'],
                                               attempt_id, percent, assignment_id)
    audit(conn, user, 'QUIZ_SUBMIT', 'attempt:%s' % attempt_id,
          '%.0f/%.0f%s' % (score_sum, total, '（含待批主观题）' if has_pending else ''))
    return {'attempt_id': attempt_id, 'score': score_sum, 'total': total,
            'percent': percent, 'passed': passed, 'detail': detail, 'linked': linked,
            'grade_status': grade_status, 'pending': has_pending}


def _perms(conn, user):
    rows = conn.execute('SELECT p.code FROM role_permissions rp JOIN permissions p ON p.id=rp.permission_id '
                        'WHERE rp.role=?', (user['role'],)).fetchall()
    return [r['code'] for r in rows]


def quiz_results(conn, quiz_id):
    q = conn.execute('SELECT * FROM quizzes WHERE id=?', (quiz_id,)).fetchone()
    if not q:
        raise BizError('测验不存在', 'NO_QUIZ', 404)
    items = []
    for r in conn.execute('SELECT a.*, u.real_name, u.username FROM quiz_attempts a '
                          'JOIN users u ON u.id=a.student_id WHERE a.quiz_id=? ORDER BY a.score DESC, a.id',
                          (quiz_id,)):
        d = dict(r)
        d['percent'] = round(100.0 * (r['score'] or 0) / r['total'], 1) if r['total'] else 0
        items.append(d)
    return {'quiz': dict(q), 'items': items}


def quiz_answers_detail(conn, quiz_id):
    """答案查询：教师查看标准答案（学生看自己的对错由 submit 返回）。"""
    rows = conn.execute('SELECT qq.seq, q.code, q.stem, q.answer, q.type, qq.score FROM quiz_questions qq '
                        'JOIN questions q ON q.id=qq.question_id WHERE qq.quiz_id=? ORDER BY qq.seq',
                        (quiz_id,)).fetchall()
    return {'items': [dict(r) | {'type_label': QTYPE.get(r['type'], r['type'])} for r in rows]}


def my_quizzes(conn, user):
    rows = conn.execute('SELECT q.*, c.name AS class_name, '
                        '(SELECT COUNT(*) FROM quiz_questions x WHERE x.quiz_id=q.id) AS qcount, '
                        '(SELECT status FROM quiz_attempts a WHERE a.quiz_id=q.id AND a.student_id=? ORDER BY a.id DESC LIMIT 1) my_status, '
                        '(SELECT score FROM quiz_attempts a WHERE a.quiz_id=q.id AND a.student_id=? ORDER BY a.id DESC LIMIT 1) my_score, '
                        '(SELECT total FROM quiz_attempts a WHERE a.quiz_id=q.id AND a.student_id=? ORDER BY a.id DESC LIMIT 1) my_total '
                        'FROM quizzes q LEFT JOIN classes c ON c.id=q.class_id WHERE q.status="PUBLISHED" ORDER BY q.id DESC',
                        (user['id'], user['id'], user['id'])).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['percent'] = round(100.0 * (r['my_score'] or 0) / r['my_total'], 1) if r['my_total'] else None
        items.append(d)
    return {'items': items}


# ---------------------------------------------------------------- 竞赛 / 排行
def create_contest(conn, user, data):
    require(conn, user, 'contest.manage')
    title = (data.get('title') or '').strip()
    if not title:
        raise BizError('请填写竞赛名称')
    code = next_no(conn, 'contests', 'code', 'CT', 4)
    mode = (data.get('mode') or 'SPEED').upper()
    if mode not in ('SPEED', 'ACCURACY', 'MIXED'):
        raise BizError('竞赛模式只能为 SPEED/ACCURACY/MIXED')
    cur = conn.execute('INSERT INTO contests(code,title,class_id,mode,status,start_at,end_at,created_by,created_at) '
                       'VALUES(?,?,?,?,?,?,?,?,?)',
                       (code, title, data.get('class_id'), mode, 'RUNNING', data.get('start_at'),
                        data.get('end_at'), user['id'], db.now()))
    audit(conn, user, 'CONTEST_CREATE', code, title)
    return {'id': cur.lastrowid, 'code': code}


def contest_entry(conn, user, contest_id, score):
    c = conn.execute('SELECT * FROM contests WHERE id=?', (contest_id,)).fetchone()
    if not c:
        raise BizError('竞赛不存在', 'NO_CONTEST', 404)
    if c['status'] != 'RUNNING':
        raise BizError('竞赛未开始或已结束')
    cur = conn.execute('INSERT INTO contest_entries(contest_id,student_id,score,created_at) VALUES(?,?,?,?)',
                       (contest_id, user['id'], float(score or 0), db.now()))
    _rerank(conn, contest_id)
    my = conn.execute('SELECT rank FROM contest_entries WHERE id=?', (cur.lastrowid,)).fetchone()
    return {'id': cur.lastrowid, 'rank': my['rank']}


def _rerank(conn, contest_id):
    rows = conn.execute('SELECT id FROM contest_entries WHERE contest_id=? ORDER BY score DESC, created_at',
                        (contest_id,)).fetchall()
    for i, r in enumerate(rows, 1):
        conn.execute('UPDATE contest_entries SET rank=? WHERE id=?', (i, r['id']))


def contest_board(conn, contest_id):
    c = conn.execute('SELECT * FROM contests WHERE id=?', (contest_id,)).fetchone()
    if not c:
        raise BizError('竞赛不存在', 'NO_CONTEST', 404)
    items = []
    for r in conn.execute('SELECT e.*, u.real_name, u.username FROM contest_entries e JOIN users u ON u.id=e.student_id '
                          'WHERE e.contest_id=? ORDER BY e.rank', (contest_id,)):
        items.append(dict(r))
    return {'contest': dict(c), 'items': items}


def list_contests(conn):
    rows = conn.execute('SELECT c.*, (SELECT COUNT(*) FROM contest_entries e WHERE e.contest_id=c.id) entries '
                        'FROM contests c ORDER BY c.id DESC').fetchall()
    return {'items': [dict(r) for r in rows]}


def leaderboard(conn, limit=20):
    """综合排行：测验得分 + 任务评分 + 竞赛得分。"""
    rows = conn.execute(
        'SELECT u.id, u.username, u.real_name, u.branch_id, '
        'COALESCE((SELECT SUM(score) FROM quiz_attempts a WHERE a.student_id=u.id AND a.status="SUBMITTED"),0) qz, '
        'COALESCE((SELECT SUM(score) FROM task_assignments s WHERE s.student_id=u.id),0) sc, '
        'COALESCE((SELECT MAX(score) FROM contest_entries e WHERE e.student_id=u.id),0) ct '
        'FROM users u WHERE u.role IN ("STUDENT","TELLER") AND u.status="ENABLED"').fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['total'] = round((d['qz'] or 0) + (d['sc'] or 0) + (d['ct'] or 0), 1)
        items.append(d)
    items.sort(key=lambda x: x['total'], reverse=True)
    for i, d in enumerate(items, 1):
        d['rank'] = i
    return {'items': items[:limit], 'count': len(items)}


# ---------------------------------------------------------------- 补考
def makeup_list(conn, class_id=None):
    """不及格（< quiz_pass_score）的测验记录 → 可安排补考。"""
    pass_score = float(param(conn, 'quiz_pass_score', '60'))
    where, args = '', []
    if class_id:
        where, args = ' AND q.class_id=?', [class_id]
    rows = conn.execute('SELECT a.id attempt_id, a.score, a.total, a.submitted_at, u.real_name, u.username, '
                        'q.id quiz_id, q.code quiz_code, q.title '
                        'FROM quiz_attempts a JOIN quizzes q ON q.id=a.quiz_id JOIN users u ON u.id=a.student_id '
                        'WHERE a.status="SUBMITTED" AND a.total>0 AND a.score*100.0/a.total < ?' + where +
                        ' ORDER BY q.id, u.id', [pass_score] + args).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['percent'] = round(100.0 * (r['score'] or 0) / r['total'], 1) if r['total'] else 0
        items.append(d)
    return {'pass_score': pass_score, 'items': items}


def makeup_allow(conn, user, quiz_id, student_id):
    """允许补考：把旧答卷标记 MAKEUP，学生可重新 start_attempt。"""
    require(conn, user, 'quiz.manage')
    conn.execute('UPDATE quiz_attempts SET status="MAKEUP" WHERE quiz_id=? AND student_id=? AND status="SUBMITTED"',
                 (quiz_id, student_id))
    audit(conn, user, 'QUIZ_MAKEUP', 'quiz:%s' % quiz_id, 'student:%s' % student_id)
    return {'ok': True, 'message': '已开放补考，学生可重新作答'}
