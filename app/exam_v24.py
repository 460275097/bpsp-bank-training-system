# -*- coding: utf-8 -*-
"""BPSP v2.4 考试与题库增强业务模块（零第三方依赖，仅标准库）。

覆盖《BPSP迭代全案v2》§4.5：
1. 题库文件解析：.xlsx（zip+xml 标准库解析）/ .csv → 与现有 CSV 导入同构的 rows，
   前端拿到 rows 后复用 /api/v17/quiz/questions/import 完成校验入库；
2. 整卷上传存档：Word/PDF/图片/Excel 等以 base64+JSON 上传，落盘 data/uploads/exam_papers；
3. 上传卷/线下考试建档 + 线下成绩录入（复用 quiz_attempts，成绩册/排行自动贯通）；
4. 主观题（简答 ESSAY / 分录案例 ENTRY / 填空 FILL）教师批阅队列、给分与评语，自动重算总分；
5. 考试设置：及格线、题目乱序、考后解析、允许补考、时间窗、时长、发布/关闭。

权限：教师教学写操作统一 require(..., 'quiz.manage')；查看类用 quiz.view。
"""
import base64
import csv
import io
import os
import re
import uuid
import zipfile
import xml.etree.ElementTree as ET

from . import db
from .core import BizError, audit, require, next_no

# 整卷文件允许的扩展名与大小上限（base64+JSON 通道，控制在 25MB 内）
PAPER_ALLOW_EXT = {'doc', 'docx', 'pdf', 'xls', 'xlsx', 'ppt', 'pptx',
                   'jpg', 'jpeg', 'png', 'gif', 'bmp', 'zip', 'rar', 'txt', 'csv'}
PAPER_MAX_BYTES = 25 * 1024 * 1024
UPLOAD_SUBDIR = os.path.join('uploads', 'exam_papers')

# 表头中英文 → 标准字段（与 v17 CSV 模板 code,type,stem,options,answer,score,tags 对齐，扩展难度/解析）
_HEADER_MAP = {
    'code': 'code', '编码': 'code', '题目编号': 'code', '编号': 'code', '题号': 'code',
    'type': 'type', '题型': 'type', '题目类型': 'type',
    'stem': 'stem', '题干': 'stem', '题目': 'stem', '题目内容': 'stem', '试题内容': 'stem',
    'options': 'options', '选项': 'options', '答案选项': 'options', '备选项': 'options',
    'answer': 'answer', '答案': 'answer', '标准答案': 'answer', '参考答案': 'answer',
    'score': 'score', '分值': 'score', '分数': 'score', '每题分值': 'score',
    'tags': 'tags', '标签': 'tags', '知识点': 'tags', '章节': 'tags',
    'difficulty': 'difficulty', '难度': 'difficulty', '难易度': 'difficulty',
    'analysis': 'analysis', '解析': 'analysis', '答案解析': 'analysis', '试题解析': 'analysis',
}


# ============================================================ 1. 题库文件解析
def _local(tag):
    return (tag or '').rsplit('}', 1)[-1]


def _col_letters(ref):
    m = re.match(r'([A-Z]+)', ref or '')
    return m.group(1) if m else ''


def _col_index(letters):
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch.upper()) - 64)
    return max(n - 1, 0)


def _xml_concat_text(el):
    if el is None:
        return ''
    return ''.join((t.text or '') for t in el.iter() if _local(t.tag) == 't')


def parse_xlsx_grid(data):
    """用标准库读取 xlsx 第一个工作表，返回二维字符串数组（不依赖 openpyxl）。"""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise BizError('文件不是有效的 .xlsx（Excel 工作簿），如为旧版 .xls 请用 Excel 另存为 .xlsx 或 .csv')
    names = zf.namelist()
    shared = []
    if 'xl/sharedStrings.xml' in names:
        try:
            root = ET.fromstring(zf.read('xl/sharedStrings.xml'))
            for si in root:
                if _local(si.tag) == 'si':
                    shared.append(_xml_concat_text(si))
        except Exception:
            shared = []
    sheet_name = None
    candidates = sorted(n for n in names if re.match(r'xl/worksheets/sheet\d+\.xml$', n))
    if candidates:
        sheet_name = candidates[0]
    else:
        extra = [n for n in names if n.startswith('xl/worksheets/') and n.endswith('.xml')]
        if extra:
            sheet_name = sorted(extra)[0]
    if not sheet_name:
        raise BizError('Excel 中没有找到工作表')
    root = ET.fromstring(zf.read(sheet_name))
    grid = []
    for row in root.iter():
        if _local(row.tag) != 'row':
            continue
        cells = {}
        max_idx = -1
        for c in row:
            if _local(c.tag) != 'c':
                continue
            ref = c.get('r') or ''
            idx = _col_index(_col_letters(ref)) if ref else (max_idx + 1)
            ctype = c.get('t')
            value = ''
            if ctype == 'inlineStr':
                is_el = next((x for x in c if _local(x.tag) == 'is'), None)
                value = _xml_concat_text(is_el)
            else:
                v_el = next((x for x in c if _local(x.tag) == 'v'), None)
                raw = v_el.text if v_el is not None else ''
                if ctype == 's' and raw not in (None, ''):
                    try:
                        value = shared[int(raw)]
                    except Exception:
                        value = ''
                elif ctype == 'b':
                    value = 'TRUE' if raw == '1' else 'FALSE'
                else:
                    value = raw or ''
            cells[idx] = str(value)
            max_idx = max(max_idx, idx)
        if cells:
            grid.append([cells.get(i, '') for i in range(max_idx + 1)])
    return grid


def parse_csv_grid(data):
    text = None
    for enc in ('utf-8-sig', 'gbk', 'gb18030'):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = data.decode('utf-8', errors='ignore')
    return [row for row in csv.reader(io.StringIO(text))]


def _map_header(h):
    s = str(h or '').strip()
    if s in _HEADER_MAP:
        return _HEADER_MAP[s]
    return _HEADER_MAP.get(s.lower())


def grid_to_question_rows(grid):
    """在前 10 行内定位表头（允许标题行），映射为标准字段 dict 列表。"""
    header_idx = -1
    headers = None
    for i, row in enumerate(grid[:10]):
        mapped = [_map_header(x) for x in row]
        if 'stem' in mapped or 'type' in mapped:
            header_idx, headers = i, mapped
            break
    if header_idx < 0:
        raise BizError('未识别到题库表头：需包含“题型、题干、选项、答案、分值”等列，建议先下载标准模板对照')
    rows = []
    for row in grid[header_idx + 1:]:
        if not any(str(c).strip() for c in row):
            continue
        d = {}
        for j, key in enumerate(headers):
            if not key:
                continue
            d[key] = (row[j] if j < len(row) else '').strip()
        if str(d.get('stem') or '').strip():
            rows.append(d)
    if not rows:
        raise BizError('表头之后没有读到任何题目行')
    return rows


def _decode_b64(content_b64):
    s = (content_b64 or '').strip()
    if not s:
        return b''
    if s.startswith('data:') and ',' in s:
        s = s.split(',', 1)[1]
    try:
        return base64.b64decode(s, validate=False)
    except Exception:
        raise BizError('文件内容编码不正确，请重新选择文件上传')


def parse_question_file(conn, user, data):
    """解析教师选择的 .xlsx/.csv 题库文件，返回 rows（不直接入库，前端复用既有导入接口）。"""
    require(conn, user, 'quiz.manage')
    filename = os.path.basename((data.get('filename') or '').replace('\\', '/').split('/')[-1])
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    raw = _decode_b64(data.get('content_b64'))
    if not raw:
        raise BizError('文件内容为空')
    if ext == 'xlsx':
        grid = parse_xlsx_grid(raw)
        fmt = 'xlsx'
    elif ext in ('csv', 'txt'):
        grid = parse_csv_grid(raw)
        fmt = 'csv'
    elif ext == 'xls':
        raise BizError('暂不支持旧版 .xls，请用 Excel“另存为” .xlsx 或 CSV(逗号分隔) 后再导入')
    else:
        # 兜底按 CSV 文本尝试
        grid = parse_csv_grid(raw)
        fmt = 'csv'
    rows = grid_to_question_rows(grid)
    return {'ok': True, 'format': fmt, 'filename': filename, 'count': len(rows), 'rows': rows}


# ============================================================ 2. 整卷文件存档
def _upload_dir():
    d = os.path.join(db.DATA_DIR, UPLOAD_SUBDIR)
    os.makedirs(d, exist_ok=True)
    return d


def _safe_name(name):
    name = os.path.basename(name or 'paper')
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', '_', name)
    name = re.sub(r'\s+', ' ', name).strip() or 'paper'
    return name[-120:]


def save_paper(conn, user, data):
    require(conn, user, 'quiz.manage')
    original = _safe_name(data.get('filename') or '试卷')
    ext = original.rsplit('.', 1)[-1].lower() if '.' in original else ''
    if ext not in PAPER_ALLOW_EXT:
        raise BizError('不支持的整卷类型 .%s；支持 Word/PDF/Excel/PPT/图片/压缩包/TXT' % (ext or '?'))
    raw = _decode_b64(data.get('content_b64'))
    if not raw:
        raise BizError('文件内容为空')
    if len(raw) > PAPER_MAX_BYTES:
        raise BizError('文件大小 %.1fMB 超过 25MB 上限，请压缩或拆分后上传' % (len(raw) / 1048576.0))
    stored_rel = os.path.join(UPLOAD_SUBDIR, '%s_%s' % (uuid.uuid4().hex[:10], original))
    abs_path = os.path.join(db.DATA_DIR, stored_rel)
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    with open(abs_path, 'wb') as f:
        f.write(raw)
    cur = conn.execute(
        'INSERT INTO exam_paper_files(quiz_id,original_name,stored_path,ext,size_bytes,mime,uploaded_by,created_at) '
        'VALUES(?,?,?,?,?,?,?,?)',
        (data.get('quiz_id'), original, stored_rel, ext, len(raw),
         data.get('mime') or '', user['id'], db.now()))
    fid = cur.lastrowid
    qid = data.get('quiz_id')
    if qid:
        conn.execute('UPDATE quizzes SET paper_file_id=? WHERE id=?', (fid, qid))
    audit(conn, user, 'EXAM_PAPER_UPLOAD', 'paper:%s' % fid, original)
    return {'id': fid, 'name': original, 'size': len(raw), 'quiz_id': qid}


def _resolve_paper_path(row):
    rel = row['stored_path']
    candidates = [rel, os.path.join(db.DATA_DIR, rel)]
    for p in candidates:
        if p and os.path.isfile(p):
            return os.path.abspath(p)
    return None


def list_papers(conn, user, quiz_id=None):
    require(conn, user, 'quiz.manage')
    sql = ('SELECT p.*, u.real_name AS uploader_name FROM exam_paper_files p '
           'LEFT JOIN users u ON u.id=p.uploaded_by')
    args = []
    if quiz_id:
        sql += ' WHERE p.quiz_id=?'
        args.append(quiz_id)
    sql += ' ORDER BY p.id DESC'
    items = []
    for r in conn.execute(sql, args):
        d = dict(r)
        d['exists'] = bool(_resolve_paper_path(r))
        items.append(d)
    return {'items': items, 'upload_dir': UPLOAD_SUBDIR}


def get_paper(conn, user, file_id):
    require(conn, user, 'quiz.manage')
    row = conn.execute('SELECT * FROM exam_paper_files WHERE id=?', (file_id,)).fetchone()
    if not row:
        raise BizError('试卷文件不存在', 'NO_PAPER', 404)
    path = _resolve_paper_path(row)
    if not path:
        raise BizError('试卷文件在磁盘上已丢失（可能被移动或删除 data 目录）', 'PAPER_MISSING', 404)
    base = os.path.abspath(_upload_dir())
    if not path.startswith(base):
        raise BizError('非法文件路径', 'FORBIDDEN', 403)
    with open(path, 'rb') as f:
        data = f.read()
    mime = row['mime'] or 'application/octet-stream'
    return data, mime, row['original_name']


# ============================================================ 3. 上传卷 / 线下考试建档与录分
def create_paper_exam(conn, user, data):
    require(conn, user, 'quiz.manage')
    title = (data.get('title') or '').strip()
    if not title:
        raise BizError('请填写考试名称')
    mode = (data.get('exam_mode') or 'UPLOADED').upper()
    if mode not in ('UPLOADED', 'OFFLINE'):
        mode = 'UPLOADED'
    code = next_no(conn, 'quizzes', 'code', 'QZ', 4)
    pass_score = float(data.get('pass_score') or 60)
    duration = int(data.get('duration_min') or 45)
    shuffle = 1 if data.get('shuffle') else 0
    show_analysis = 0 if data.get('show_analysis') is False else 1
    allow_makeup = 0 if data.get('allow_makeup') is False else 1
    status = 'PUBLISHED' if data.get('publish', True) else 'DRAFT'
    cur = conn.execute(
        'INSERT INTO quizzes(code,title,class_id,duration_min,status,start_at,end_at,created_by,created_at,'
        'pass_score,shuffle,show_analysis,allow_makeup,exam_mode,paper_file_id) '
        'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (code, title, data.get('class_id'), duration, status, data.get('start_at'), data.get('end_at'),
         user['id'], db.now(), pass_score, shuffle, show_analysis, allow_makeup, mode,
         data.get('paper_file_id')))
    qid = cur.lastrowid
    fid = data.get('paper_file_id')
    if fid:
        conn.execute('UPDATE exam_paper_files SET quiz_id=? WHERE id=?', (qid, fid))
        conn.execute('UPDATE quizzes SET paper_file_id=? WHERE id=?', (fid, qid))
    audit(conn, user, 'EXAM_CREATE', code, '%s %s' % (mode, title))
    return {'id': qid, 'code': code, 'exam_mode': mode}


def save_offline_score(conn, user, data):
    """线下考试/上传卷成绩录入：按 (quiz_id,student_id) upsert 一条已提交答卷，成绩册与排行自动复用。"""
    require(conn, user, 'quiz.manage')
    try:
        qid = int(data.get('quiz_id'))
        sid = int(data.get('student_id'))
        score = float(data.get('score'))
    except (TypeError, ValueError):
        raise BizError('考试、学生与成绩均为必填数字')
    q = conn.execute('SELECT id FROM quizzes WHERE id=?', (qid,)).fetchone()
    if not q:
        raise BizError('考试不存在', 'NO_QUIZ', 404)
    stu = conn.execute("SELECT id,real_name FROM users WHERE id=? AND role IN ('STUDENT','TELLER')",
                       (sid,)).fetchone()
    if not stu:
        raise BizError('学生不存在或不是学生账号')
    total = float(data.get('total') or 100)
    if score < 0 or score > total:
        raise BizError('成绩应在 0 ~ %s 之间' % total)
    now = db.now()
    conn.execute(
        "INSERT INTO quiz_attempts(quiz_id,student_id,started_at,submitted_at,score,total,status,grade_status) "
        "VALUES(?,?,?,?,?,?,'SUBMITTED','DONE') "
        'ON CONFLICT(quiz_id,student_id) DO UPDATE SET '
        'submitted_at=excluded.submitted_at, score=excluded.score, total=excluded.total, '
        "status='SUBMITTED', grade_status='DONE'",
        (qid, sid, now, now, score, total))
    audit(conn, user, 'EXAM_OFFLINE_SCORE', 'quiz:%s student:%s' % (qid, sid), '%s/%s' % (score, total))
    return {'ok': True, 'quiz_id': qid, 'student_id': sid, 'score': score, 'total': total}


# ============================================================ 4. 主观题批阅
def pending_list(conn, user, class_id=None):
    require(conn, user, 'quiz.manage')
    where, args = '', []
    if class_id:
        where, args = ' AND q.class_id=?', [class_id]
    rows = conn.execute(
        "SELECT a.id AS attempt_id,a.quiz_id,a.student_id,a.score,a.total,a.submitted_at,a.grade_status,"
        "u.real_name,u.username,q.title,q.code,"
        "(SELECT COUNT(*) FROM quiz_answers qa JOIN questions qq ON qq.id=qa.question_id "
        " WHERE qa.attempt_id=a.id AND qq.type IN ('ESSAY','ENTRY')) AS subjective_total,"
        "(SELECT COUNT(*) FROM quiz_answers qa JOIN questions qq ON qq.id=qa.question_id "
        " WHERE qa.attempt_id=a.id AND qa.grade_status='PENDING') AS pending_left "
        "FROM quiz_attempts a JOIN users u ON u.id=a.student_id JOIN quizzes q ON q.id=a.quiz_id "
        "WHERE a.grade_status='PENDING'" + where +
        ' ORDER BY a.submitted_at, a.id', args).fetchall()
    return {'items': [dict(r) for r in rows]}


def attempt_grading(conn, user, attempt_id):
    require(conn, user, 'quiz.manage')
    att = conn.execute(
        'SELECT a.*, u.real_name, u.username, q.title, q.code, q.pass_score '
        'FROM quiz_attempts a JOIN users u ON u.id=a.student_id JOIN quizzes q ON q.id=a.quiz_id '
        'WHERE a.id=?', (attempt_id,)).fetchone()
    if not att:
        raise BizError('答卷不存在', 'NO_ATTEMPT', 404)
    items = []
    for r in conn.execute(
            'SELECT qa.id AS answer_id,qa.question_id,qa.answer AS student_answer,qa.score,qa.grade_status,'
            'qa.teacher_comment,qa.grader_id,qq.type,qq.stem,qq.answer AS standard_answer,qq.options,'
            'qq.score AS question_score,qq.difficulty,qq.analysis '
            'FROM quiz_answers qa JOIN questions qq ON qq.id=qa.question_id '
            'WHERE qa.attempt_id=? ORDER BY qa.id', (attempt_id,)):
        d = dict(r)
        try:
            import json
            d['options_list'] = json.loads(r['options']) if r['options'] else []
        except Exception:
            d['options_list'] = []
        items.append(d)
    return {'attempt': dict(att), 'items': items}


def grade_answer(conn, user, answer_id, data):
    require(conn, user, 'quiz.manage')
    row = conn.execute(
        'SELECT qa.*, qq.type, qq.score AS qscore, qa.attempt_id FROM quiz_answers qa '
        'JOIN questions qq ON qq.id=qa.question_id WHERE qa.id=?', (answer_id,)).fetchone()
    if not row:
        raise BizError('作答记录不存在', 'NO_ANSWER', 404)
    try:
        score = float(data.get('score'))
    except (TypeError, ValueError):
        raise BizError('请填写本题得分（数字）')
    max_score = float(row['qscore'] or 0)
    if score < 0 or (max_score and score > max_score + 0.001):
        raise BizError('本题得分应在 0 ~ %s 之间' % max_score)
    comment = (data.get('teacher_comment') or '').strip()
    conn.execute(
        "UPDATE quiz_answers SET score=?, grade_status='GRADED', grader_id=?, teacher_comment=? WHERE id=?",
        (score, user['id'], comment, answer_id))
    # 重算整卷总分与批阅状态
    att_id = row['attempt_id']
    total = conn.execute('SELECT COALESCE(SUM(score),0) FROM quiz_answers WHERE attempt_id=?',
                         (att_id,)).fetchone()[0]
    left = conn.execute("SELECT COUNT(*) FROM quiz_answers WHERE attempt_id=? AND grade_status='PENDING'",
                        (att_id,)).fetchone()[0]
    grade_status = 'PENDING' if left else 'DONE'
    conn.execute('UPDATE quiz_attempts SET score=?, grade_status=? WHERE id=?',
                 (total, grade_status, att_id))
    # 全部主观题批完（终评 DONE）且及格时，若本卷关联了实训任务步骤，以学生身份幂等回写
    linked = None
    if grade_status == 'DONE':
        try:
            att = conn.execute('SELECT quiz_id,student_id,total FROM quiz_attempts WHERE id=?',
                               (att_id,)).fetchone()
            has_map = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='quiz_task_map'").fetchone()
            mp = None
            if has_map:
                mp = conn.execute('SELECT * FROM quiz_task_map WHERE quiz_id=?',
                                  (att['quiz_id'],)).fetchone()
            if mp and att['total']:
                percent = round(100.0 * (total or 0) / att['total'], 1)
                if percent >= float(mp['need_pass'] or 60):
                    srow = conn.execute('SELECT id,role FROM users WHERE id=?',
                                        (att['student_id'],)).fetchone()
                    if srow:
                        from . import engine
                        linked = engine.mark_quiz_step(
                            conn, {'id': srow['id'], 'role': srow['role']},
                            mp['task_code'], mp['step_code'], att_id, percent, None)
        except Exception as _e:  # 回写失败不影响批阅成绩落库
            linked = {'error': str(_e)}
    audit(conn, user, 'EXAM_GRADE', 'answer:%s' % answer_id, '得分 %s，剩余待批 %s' % (score, left))
    return {'ok': True, 'attempt_id': att_id, 'total_score': round(total, 2),
            'pending_left': left, 'grade_status': grade_status, 'linked': linked}


# ============================================================ 5. 考试设置
_SETTING_FIELDS = {
    'title': 'title', 'duration_min': 'duration_min', 'start_at': 'start_at', 'end_at': 'end_at',
    'status': 'status', 'pass_score': 'pass_score', 'shuffle': 'shuffle',
    'show_analysis': 'show_analysis', 'allow_makeup': 'allow_makeup', 'class_id': 'class_id',
}
_BOOL_FIELDS = {'shuffle', 'show_analysis', 'allow_makeup'}
_NUM_FIELDS = {'duration_min', 'pass_score', 'class_id'}


def update_settings(conn, user, quiz_id, data):
    require(conn, user, 'quiz.manage')
    q = conn.execute('SELECT id FROM quizzes WHERE id=?', (quiz_id,)).fetchone()
    if not q:
        raise BizError('考试不存在', 'NO_QUIZ', 404)
    sets, args = [], []
    for key, col in _SETTING_FIELDS.items():
        if key not in data or data[key] is None:
            continue
        val = data[key]
        if key in _BOOL_FIELDS:
            val = 1 if val else 0
        elif key in _NUM_FIELDS:
            try:
                val = float(val) if key == 'pass_score' else int(val)
            except (TypeError, ValueError):
                raise BizError('设置项 %s 的数值不正确' % key)
        elif key == 'status':
            val = str(val).upper()
            if val not in ('DRAFT', 'PUBLISHED', 'CLOSED'):
                raise BizError('状态只能为 DRAFT/PUBLISHED/CLOSED')
        else:
            val = str(val)
        sets.append('%s=?' % col)
        args.append(val)
    if not sets:
        raise BizError('没有需要更新的设置项')
    args.append(quiz_id)
    conn.execute('UPDATE quizzes SET %s WHERE id=?' % ', '.join(sets), args)
    audit(conn, user, 'EXAM_SETTINGS', 'quiz:%s' % quiz_id, ','.join(s.split('=')[0] for s in sets))
    return {'ok': True, 'updated': [s.split('=')[0] for s in sets]}
