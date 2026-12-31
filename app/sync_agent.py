# -*- coding: utf-8 -*-
"""BPSP v2.5 多机同步 —— 学生端代理（每台学生机独立 EXE，可离线做题）。

职责：
1) 首次在网页“多机同步”向导填写 中心地址 + 班级激活码 + 学号/姓名 + 密码，激活并把该学生
   账号同步创建到本机（默认初始密码 12345678），之后学生用学号登录本机软件。
2) 后台线程每 5 秒：心跳 → 拉取教师管控/布置/考试命令（command_id 幂等应用）→
   扫描本机成果表入 outbox → 批量上报中心 → 到期统一考试本地强制收卷。
3) 营业命令直接回写本机 business_days，复用现有 require_open_day() 硬门禁：
   教师关门/日终后，学生下一笔柜面交易立即被拦截（在线时近实时）。
4) 断网时全部操作照常，成果积压在 sync_outbox，恢复后自动补报；考试按已下发的中心截止时间
   校准到本机时钟，到点即使断网也强制交卷。

本地浏览器接口前缀 /api/sync/local/（走现有登录会话），由 register_local_routes 注册。
纯标准库。
"""
import datetime
import json
import re
import threading
import time
import uuid

from . import db, sync_common
from .core import BizError

FMT = '%Y-%m-%d %H:%M:%S'
AGENT_VERSION = '2.5.0'

_wake = threading.Event()
_started = False
_start_lock = threading.Lock()
_ready_lock = threading.Lock()
_ready_installed = False


# ============================================================ 基础状态
def get_state(conn, key, default=None):
    row = conn.execute("SELECT value FROM sync_state WHERE key=?", (key,)).fetchone()
    return row['value'] if row else default


def set_state(conn, key, value):
    conn.execute(
        "INSERT INTO sync_state(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)))
    conn.commit()


def _parse_dt(s):
    try:
        return datetime.datetime.strptime(s, FMT)
    except Exception:
        return None


def wake():
    _wake.set()


# ============================================================ 激活与本机账号
def activate(center_url, class_code, username, password, device_name=''):
    base = sync_common.norm_base(center_url)
    if not base.startswith('http://') and not base.startswith('https://'):
        base = 'http://' + base
    if not base:
        raise BizError('请填写教师中心地址，例如 http://192.168.1.10:8780')
    username = (username or '').strip()
    if not username:
        raise BizError('请填写学号/姓名账号')
    payload = {'class_code': (class_code or '').strip().upper(), 'username': username,
               'password': password or sync_common.DEFAULT_STUDENT_PASSWORD,
               'device_name': device_name or sync_common.lan_ip()}
    status, obj = sync_common.http_json('POST', base + '/api/sync/dv/activate', payload=payload, timeout=12)
    if status != 200 or not obj.get('device_token'):
        raise BizError(obj.get('error') or ('激活失败（HTTP %s）' % status),
                       obj.get('code', 'SYNC_ACTIVATE'), status or 400)
    stu = obj.get('student') or {}
    sync_common.save_config({
        'mode': sync_common.MODE_STUDENT, 'center_url': base,
        'class_code': payload['class_code'], 'device_token': obj['device_token'],
        'student_uuid': stu.get('uuid', ''), 'username': stu.get('username', username),
        'real_name': stu.get('real_name', username), 'student_no': stu.get('username', username),
        'device_name': payload['device_name'],
    })
    conn = db.connect(None)
    try:
        ensure_local_ready(conn)
        ensure_local_user(conn, stu.get('username', username), stu.get('real_name', username),
                          password or sync_common.DEFAULT_STUDENT_PASSWORD)
        set_state(conn, 'last_activate', db.now())
    finally:
        conn.close()
    wake()
    return {'ok': True, 'student': stu, 'center_url': base,
            'local_username': stu.get('username', username),
            'local_password': password or sync_common.DEFAULT_STUDENT_PASSWORD}


def ensure_local_user(conn, username, real_name, password):
    """把中心名册学生同步为本机可登录账号（学生岗位 TELLER，绑定一个可用网点）。"""
    bid = conn.execute("SELECT id FROM institutions WHERE id=5").fetchone()
    if not bid:
        bid = conn.execute("SELECT id FROM institutions ORDER BY id LIMIT 1").fetchone()
    branch_id = bid['id'] if bid else None
    h, salt = db.hash_password(password)
    u = conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
    if u:
        conn.execute("UPDATE users SET real_name=?,status='ENABLED',password_hash=?,salt=? WHERE id=?",
                     (real_name or username, h, salt, u['id']))
    else:
        conn.execute(
            "INSERT INTO users(username,password_hash,salt,real_name,role,teller_no,branch_id,status,"
            "must_change_pw,created_at) VALUES(?,?,?,?, 'TELLER',?,?, 'ENABLED',0,?)",
            (username, h, salt, real_name or username, username, branch_id, db.now()))
    conn.commit()


def ensure_local_ready(conn):
    """安装成果表增量触发器（仅学生机；进程内只装一次，IF NOT EXISTS 幂等，线程安全）。"""
    global _ready_installed
    with _ready_lock:
        if _ready_installed:
            return
        for table in sync_common.UPLOAD_TABLES:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
            if not exists:
                continue
            # 不用 DROP+CREATE：后台同步线程与 HTTP“立即同步”可能并发，DROP/CREATE 竞态会报
            # “trigger already exists”。IF NOT EXISTS + 进程标志保证只创建一次。
            conn.execute(
                "CREATE TRIGGER IF NOT EXISTS trg_sv_%s_ins AFTER INSERT ON %s BEGIN "
                "UPDATE %s SET sync_ver=sync_ver+1 WHERE id=NEW.id; END;" % (table, table, table))
            # 仅业务列更新（未推进 sync_sent_ver）时自增版本，避免“入队回写”造成循环
            conn.execute(
                "CREATE TRIGGER IF NOT EXISTS trg_sv_%s_upd AFTER UPDATE ON %s "
                "WHEN NEW.sync_sent_ver=OLD.sync_sent_ver BEGIN "
                "UPDATE %s SET sync_ver=sync_ver+1 WHERE id=NEW.id; END;" % (table, table, table))
        conn.commit()
        _ready_installed = True


# ============================================================ outbox 扫描与上报
def enqueue(conn, record_type, record_key, title='', score=None, status='', payload=None):
    event_id = uuid.uuid4().hex
    conn.execute(
        "INSERT OR IGNORE INTO sync_outbox(event_id,record_type,record_key,payload,status,created_at) "
        "VALUES(?,?,?,?, 'PENDING',?)",
        (event_id, record_type, record_key,
         json.dumps(payload or {}, ensure_ascii=False, default=str), db.now()))
    return event_id


def _table_columns(conn, table):
    return {r[1] for r in conn.execute("PRAGMA table_info(%s)" % table).fetchall()}


def scan_outbox(conn):
    n = 0
    for table, rtype in sync_common.UPLOAD_TABLES.items():
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            continue
        cols = _table_columns(conn, table)
        if 'sync_ver' not in cols or 'sync_sent_ver' not in cols:
            continue
        rows = conn.execute(
            "SELECT * FROM %s WHERE sync_ver>sync_sent_ver ORDER BY sync_ver,id LIMIT 200" % table).fetchall()
        for r in rows:
            d = dict(r)
            rid = d.get('id')
            payload = dict(d)
            # 组装子表明细
            if table == 'quiz_attempts':
                try:
                    payload['answers'] = [dict(x) for x in conn.execute(
                        "SELECT * FROM quiz_answers WHERE attempt_id=?", (rid,)).fetchall()]
                except Exception:
                    payload['answers'] = []
            elif table == 'p0_orders':
                try:
                    payload['events'] = [dict(x) for x in conn.execute(
                        "SELECT * FROM p0_events WHERE order_id=? ORDER BY id", (rid,)).fetchall()]
                except Exception:
                    payload['events'] = []
            title = _record_title(rtype, d)
            score = d.get('score')
            status = d.get('status') or ''
            enqueue(conn, rtype, '%s:%s' % (table, rid), title, score, status, payload)
            conn.execute("UPDATE %s SET sync_sent_ver=sync_ver WHERE id=?" % table, (rid,))
            n += 1
        conn.commit()
    return n


def _record_title(rtype, d):
    if rtype == 'task_assignment':
        return '实训任务 #%s' % d.get('task_id', d.get('id'))
    if rtype == 'quiz_attempt':
        return '测验答卷 #%s' % d.get('quiz_id', d.get('id'))
    if rtype == 'scenario_run':
        return '情景实训 %s' % d.get('scenario_code', d.get('id'))
    if rtype == 'practical_report':
        return '实操报告 #%s' % d.get('id')
    if rtype == 'p0_order':
        return d.get('title') or ('P0业务单 %s' % d.get('order_no', d.get('id')))
    if rtype == 'transaction':
        return '柜面流水 %s' % d.get('txn_no', d.get('id'))
    return rtype


def push_outbox(conn, cfg):
    rows = conn.execute(
        "SELECT * FROM sync_outbox WHERE status='PENDING' ORDER BY id LIMIT 50").fetchall()
    if not rows:
        return 0, None
    events = []
    for r in rows:
        try:
            payload = json.loads(r['payload'] or '{}')
        except Exception:
            payload = {}
        events.append({'event_id': r['event_id'], 'record_type': r['record_type'],
                       'record_key': r['record_key'], 'title': '', 'payload': payload,
                       'client_ts': r['created_at']})
    status, obj = sync_common.http_json(
        'POST', cfg['center_url'] + '/api/sync/dv/push', token=cfg['device_token'],
        payload={'events': events}, timeout=15)
    if status == 200 and obj.get('ok'):
        ids = [r['id'] for r in rows]
        conn.executemany("UPDATE sync_outbox SET status='SENT',sent_at=?,attempts=attempts+1 WHERE id=?",
                         [(db.now(), i) for i in ids])
        conn.commit()
        return len(ids), None
    err = obj.get('error') or ('HTTP %s' % status)
    for r in rows:
        conn.execute("UPDATE sync_outbox SET attempts=attempts+1,last_error=? WHERE id=?",
                     (str(err)[:300], r['id']))
    conn.commit()
    return 0, err


# ============================================================ 命令拉取与应用
def heartbeat(conn, cfg):
    day_status = bdate = None
    try:
        u = conn.execute("SELECT branch_id FROM users WHERE username=? ORDER BY id LIMIT 1",
                         (cfg.get('username'),)).fetchone()
        bid = u['branch_id'] if u else 5
        row = conn.execute(
            "SELECT business_date,status FROM business_days WHERE branch_id=? ORDER BY business_date DESC LIMIT 1",
            (bid,)).fetchone()
        if row:
            bdate, day_status = row['business_date'], row['status']
    except Exception:
        pass
    sync_common.http_json('POST', cfg['center_url'] + '/api/sync/dv/heartbeat',
                          token=cfg['device_token'],
                          payload={'app_version': AGENT_VERSION, 'day_status': day_status,
                                   'business_date': bdate}, timeout=8)


def pull_apply(conn, cfg):
    after = int(get_state(conn, 'last_pull_seq') or 0)
    status, obj = sync_common.http_json(
        'POST', cfg['center_url'] + '/api/sync/dv/pull', token=cfg['device_token'],
        payload={'after_seq': after}, timeout=12)
    if status != 200 or not isinstance(obj, dict):
        return 0, (obj.get('error') if isinstance(obj, dict) else ('拉取失败 HTTP %s' % status))
    # 中心时钟偏移（center - local）
    st = _parse_dt(obj.get('server_time') or '')
    if st:
        offset = (st - datetime.datetime.now()).total_seconds()
        set_state(conn, 'clock_offset', round(offset, 1))
    if obj.get('day_state'):
        set_state(conn, 'center_day', json.dumps(obj['day_state'], ensure_ascii=False))
    applied = 0
    acked = []
    for cmd in obj.get('commands') or []:
        cid = cmd.get('command_id')
        if not cid:
            continue
        if conn.execute("SELECT 1 FROM sync_applied WHERE command_id=?", (cid,)).fetchone():
            continue
        try:
            apply_command(conn, cmd)
            conn.execute(
                "INSERT OR REPLACE INTO sync_applied(command_id,seq,type,applied_at,result) VALUES(?,?,?,?,?)",
                (cid, cmd.get('seq'), cmd.get('type'), db.now(), 'OK'))
            applied += 1
            acked.append({'command_id': cid, 'result': 'OK'})
        except Exception as e:
            conn.execute(
                "INSERT OR REPLACE INTO sync_applied(command_id,seq,type,applied_at,result) VALUES(?,?,?,?,?)",
                (cid, cmd.get('seq'), cmd.get('type'), db.now(), 'ERROR:' + str(e)[:200]))
            acked.append({'command_id': cid, 'result': 'ERROR:' + str(e)[:180]})
            print('[sync-agent] 命令应用失败 %s: %s' % (cmd.get('type'), e))
        conn.commit()
    max_seq = obj.get('max_seq') or after
    if max_seq and int(max_seq) > after:
        set_state(conn, 'last_pull_seq', int(max_seq))
    # 向中心回执“已成功应用”；失败不影响本地（中心在 pull 时也会先记一条 DELIVERED）
    if acked:
        try:
            sync_common.http_json('POST', cfg['center_url'] + '/api/sync/dv/ack',
                                  token=cfg['device_token'], payload={'acks': acked}, timeout=8)
        except Exception:
            pass
    return applied, None


def apply_command(conn, cmd):
    ctype = cmd.get('type')
    p = cmd.get('payload') or {}
    seq = cmd.get('seq') or 0
    if ctype in ('DAY_OPEN', 'DAY_CLOSE', 'DAY_END'):
        status = p.get('status') or {'DAY_OPEN': 'OPEN', 'DAY_CLOSE': 'CLOSED',
                                     'DAY_END': 'CLOSED_DAYEND'}.get(ctype, 'CLOSED')
        bdate = p.get('business_date') or datetime.date.today().isoformat()
        apply_day(conn, status, bdate, seq)
    elif ctype == 'EXAM_START':
        apply_exam_start(conn, p)
    elif ctype == 'EXAM_FORCE_SUBMIT':
        sid = p.get('session_id')
        if sid:
            force_submit_exam(conn, sid, forced=1)
        else:
            for r in conn.execute("SELECT session_id FROM sync_exam_taking WHERE status='TAKING'").fetchall():
                force_submit_exam(conn, r['session_id'], forced=1)
    elif ctype in ('ASSIGN_PUBLISH', 'LEARN_PUBLISH', 'QUIZ_PUBLISH', 'SCENARIO_PUBLISH',
                   'PACK_PUBLISH', 'NOTICE'):
        kind = {'ASSIGN_PUBLISH': 'TASK', 'LEARN_PUBLISH': 'LEARN', 'QUIZ_PUBLISH': 'QUIZ',
                'SCENARIO_PUBLISH': 'SCENARIO', 'PACK_PUBLISH': 'PACK', 'NOTICE': 'NOTICE'}[ctype]
        upsert_assignment(conn, cmd, kind, p)
    elif ctype == 'GRADE_PUSH':
        conn.execute(
            "INSERT INTO sync_grades(student_uuid,record_key,title,score,comment,graded_by,created_at) "
            "VALUES(?,?,?,?,?,?,?) ON CONFLICT(student_uuid,record_key) DO UPDATE SET "
            "score=excluded.score,comment=excluded.comment,created_at=excluded.created_at",
            (sync_common.load_config().get('student_uuid', ''), p.get('record_key') or '',
             p.get('title') or '教师批阅', p.get('score'), p.get('comment') or '', 'teacher', db.now()))
        if p.get('record_key'):
            conn.execute("UPDATE sync_assignments SET local_score=?,teacher_comment=? WHERE command_id IN "
                         "(SELECT command_id FROM sync_assignments WHERE payload LIKE ?)",
                         (p.get('score'), p.get('comment'), '%%%s%%' % p['record_key']))
    else:
        # 未知类型也留存为布置，避免丢失
        upsert_assignment(conn, cmd, 'OTHER', p)


def apply_day(conn, status, bdate, seq):
    last = int(get_state(conn, 'last_day_seq') or 0)
    if seq and seq < last:
        return  # 旧营业命令不得回退最新状态
    set_state(conn, 'last_day_seq', seq)
    bids = [r[0] for r in conn.execute(
        "SELECT DISTINCT branch_id FROM users WHERE branch_id IS NOT NULL").fetchall()] or [5]
    for bid in bids:
        if status == 'OPEN':
            conn.execute(
                "INSERT INTO business_days(branch_id,business_date,status,opened_by,opened_at,closed_at) "
                "VALUES(?,?, 'OPEN', NULL, ?, NULL) "
                "ON CONFLICT(branch_id,business_date) DO UPDATE SET status='OPEN',opened_at=excluded.opened_at,"
                "closed_at=NULL", (bid, bdate, db.now()))
        else:
            conn.execute(
                "INSERT INTO business_days(branch_id,business_date,status,opened_by,opened_at,closed_at) "
                "VALUES(?,?,?,NULL,NULL,?) ON CONFLICT(branch_id,business_date) DO UPDATE SET "
                "status=excluded.status,closed_at=excluded.closed_at",
                (bid, bdate, status, db.now()))
    conn.commit()


def upsert_assignment(conn, cmd, kind, p):
    conn.execute(
        "INSERT INTO sync_assignments(command_id,kind,title,requirement,ref_code,class_name,due_at,payload,"
        "received_at,done) VALUES(?,?,?,?,?,?,?,?,?,0) "
        "ON CONFLICT(command_id) DO UPDATE SET title=excluded.title,requirement=excluded.requirement,"
        "ref_code=excluded.ref_code,due_at=excluded.due_at,payload=excluded.payload",
        (cmd['command_id'], kind, p.get('title') or cmd.get('title') or '教师布置',
         p.get('requirement') or p.get('content') or '', p.get('ref_code') or '',
         p.get('class_name') or cmd.get('class_name') or 'ALL', p.get('due_at') or '',
         json.dumps(p, ensure_ascii=False, default=str), db.now()))
    conn.commit()


def apply_exam_start(conn, p):
    sid = p.get('session_id') or uuid.uuid4().hex
    offset = float(get_state(conn, 'clock_offset') or 0)
    end_center = _parse_dt(p.get('end_at') or '')
    end_local = (end_center - datetime.timedelta(seconds=offset)).strftime(FMT) if end_center else \
        (datetime.datetime.now() + datetime.timedelta(minutes=int(p.get('duration_min') or 20))).strftime(FMT)
    conn.execute(
        "INSERT INTO sync_exam_taking(session_id,command_id,title,questions,start_at_center,end_at_center,"
        "end_at_local,time_offset_sec,duration_min,status) VALUES(?,?,?,?,?,?,?,?,?, 'TAKING') "
        "ON CONFLICT(session_id) DO UPDATE SET title=excluded.title,questions=excluded.questions,"
        "end_at_center=excluded.end_at_center,end_at_local=excluded.end_at_local,status='TAKING'",
        (sid, p.get('command_id') or '', p.get('title') or '统一考试',
         json.dumps(p.get('questions') or [], ensure_ascii=False), p.get('start_at') or db.now(),
         p.get('end_at') or '', end_local, offset, int(p.get('duration_min') or 20)))
    conn.commit()


# ============================================================ 考试判分与强收
def _norm_choice(s):
    s = str(s or '').strip().upper()
    table = {'对': 'T', '正确': 'T', '√': 'T', '是': 'T', '错': 'F', '错误': 'F', '×': 'F',
             'TRUE': 'T', 'YES': 'T', 'Y': 'T', 'FALSE': 'F', 'NO': 'F', 'N': 'F'}
    s = table.get(s, s)
    return ''.join(sorted(ch for ch in s if ch in 'ABCDEFGHTF'))


def _norm_text(s):
    return re.sub(r'\s+', '', str(s or '')).lower()


def grade_questions(questions, answers):
    answers = answers or {}
    got = 0.0
    total = 0.0
    pending = 0
    detail = []
    for q in questions or []:
        qid = str(q.get('qid') or q.get('id'))
        score = float(q.get('score') or 5)
        total += score
        qt = str(q.get('type') or 'SINGLE').upper()
        ua = answers.get(qid, answers.get(qid, ''))
        if isinstance(ua, list):
            ua = ''.join(ua)
        correct = False
        auto = True
        gained = 0.0
        if qt in ('SINGLE', 'MULTI', 'JUDGE'):
            correct = _norm_choice(ua) == _norm_choice(q.get('answer'))
            gained = score if correct else 0.0
        elif qt in ('FILL', 'BLANK', 'TEXT'):
            correct = _norm_text(ua) == _norm_text(q.get('answer'))
            gained = score if correct else 0.0
        else:
            # 简答 / 会计分录等主观题：待教师批阅，先不计客观分
            auto = False
            pending += 1
        got += gained
        detail.append({'qid': qid, 'type': qt, 'correct': correct, 'auto': auto,
                       'score': gained, 'full': score, 'answer': ua})
    percent = round(got / total * 100, 1) if total else 0.0
    return {'score': percent, 'objective_score': round(got, 1), 'total_score': total,
            'pending': pending, 'detail': detail}


def save_exam_answers(conn, sid, answers):
    conn.execute("UPDATE sync_exam_taking SET answers=? WHERE session_id=? AND status='TAKING'",
                 (json.dumps(answers or {}, ensure_ascii=False), sid))
    conn.commit()


def force_submit_exam(conn, sid, forced=0, answers=None):
    row = conn.execute("SELECT * FROM sync_exam_taking WHERE session_id=?", (sid,)).fetchone()
    if not row or row['status'] != 'TAKING':
        return None
    if answers is None:
        try:
            answers = json.loads(row['answers'] or '{}')
        except Exception:
            answers = {}
    try:
        questions = json.loads(row['questions'] or '[]')
    except Exception:
        questions = []
    result = grade_questions(questions, answers)
    conn.execute(
        "UPDATE sync_exam_taking SET status='SUBMITTED',answers=?,score=?,total=100,detail=?,"
        "submitted_at=?,forced=? WHERE session_id=?",
        (json.dumps(answers, ensure_ascii=False), result['score'],
         json.dumps(result, ensure_ascii=False), db.now(), forced, sid))
    enqueue(conn, 'exam_attempt', sid, row['title'] or '统一考试', result['score'], 'SUBMITTED',
            {'session_id': sid, 'title': row['title'], 'score': result['score'], 'total': 100,
             'forced': forced, 'pending': result['pending'], 'answers': answers, 'detail': result})
    conn.commit()
    return result


def force_due_exams(conn):
    nows = db.now()
    n = 0
    for r in conn.execute("SELECT session_id,end_at_local FROM sync_exam_taking WHERE status='TAKING'").fetchall():
        if r['end_at_local'] and r['end_at_local'] < nows:
            force_submit_exam(conn, r['session_id'], forced=1)
            n += 1
    return n


# ============================================================ 后台循环
def run_once():
    """供“立即同步”与后台线程复用：跑一轮完整同步。返回摘要 dict。"""
    cfg = sync_common.load_config()
    summary = {'configured': bool(cfg.get('device_token') and cfg.get('center_url')),
               'pulled': 0, 'scanned': 0, 'pushed': 0, 'forced': 0, 'error': None}
    if not summary['configured']:
        return summary
    conn = db.connect(None)
    try:
        try:
            ensure_local_ready(conn)
        except Exception as _te:
            # 触发器只是增量上报优化，安装失败不应阻断心跳/拉取/上报主流程
            print('[sync-agent] 本地触发器安装跳过：%s' % _te)
        try:
            heartbeat(conn, cfg)
        except Exception as e:
            summary['error'] = '心跳失败：%s' % e
        try:
            applied, err = pull_apply(conn, cfg)
            summary['pulled'] = applied
            if err:
                summary['error'] = err
        except Exception as e:
            summary['error'] = '拉取失败：%s' % e
        try:
            summary['scanned'] = scan_outbox(conn)
        except Exception as e:
            print('[sync-agent] 扫描失败：%s' % e)
        try:
            pushed, err = push_outbox(conn, cfg)
            summary['pushed'] = pushed
            if err and not summary['error']:
                summary['error'] = err
        except Exception as e:
            summary['error'] = '上报失败：%s' % e
        try:
            summary['forced'] = force_due_exams(conn)
        except Exception:
            pass
        set_state(conn, 'last_sync', db.now())
        set_state(conn, 'last_error', summary['error'] or '')
    finally:
        conn.close()
    return summary


def _loop():
    # 启动后稍等，避免与服务初始化抢库
    time.sleep(2)
    while True:
        try:
            run_once()
        except Exception as e:
            print('[sync-agent] 循环异常：%s' % e)
        _wake.wait(timeout=sync_common.PULL_INTERVAL)
        _wake.clear()


def start_agent():
    global _started
    with _start_lock:
        if _started:
            return
        _started = True
    t = threading.Thread(target=_loop, name='bpsp-sync-agent', daemon=True)
    t.start()


# ============================================================ 本地浏览器接口
def register_local_routes(route):
    @route('GET', r'/api/sync/local/state')
    def _state(ctx):
        cfg = sync_common.load_config()
        conn = ctx.conn
        pending = conn.execute("SELECT COUNT(*) c FROM sync_outbox WHERE status='PENDING'").fetchone()['c']
        last_sync = get_state(conn, 'last_sync')
        last_error = get_state(conn, 'last_error')
        center_day = get_state(conn, 'center_day')
        try:
            center_day = json.loads(center_day) if center_day else None
        except Exception:
            center_day = None
        exams = []
        for r in conn.execute("SELECT session_id,title,end_at_local,duration_min,status FROM sync_exam_taking "
                              "WHERE status='TAKING' ORDER BY rowid DESC LIMIT 3").fetchall():
            d = dict(r)
            end = _parse_dt(r['end_at_local'])
            d['remain_sec'] = max(0, int((end - datetime.datetime.now()).total_seconds())) if end else None
            exams.append(d)
        unread = conn.execute("SELECT COUNT(*) c FROM sync_assignments WHERE kind='NOTICE' AND done=0").fetchone()['c']
        assign_n = conn.execute("SELECT COUNT(*) c FROM sync_assignments").fetchone()['c']
        return {
            'mode': cfg['mode'], 'configured': bool(cfg.get('device_token') and cfg.get('center_url')),
            'center_url': cfg.get('center_url', ''), 'username': cfg.get('username', ''),
            'real_name': cfg.get('real_name', ''), 'class_code': cfg.get('class_code', ''),
            'token_tail': (cfg.get('device_token') or '')[-6:],
            'pending_outbox': pending, 'last_sync': last_sync, 'last_error': last_error,
            'center_day': center_day, 'active_exams': exams, 'unread_notices': unread,
            'assignment_count': assign_n, 'version': AGENT_VERSION,
        }

    @route('POST', r'/api/sync/local/activate')
    def _activate(ctx):
        b = ctx.body or {}
        return activate(b.get('center_url'), b.get('class_code'), b.get('username'),
                        b.get('password'), b.get('device_name'))

    @route('POST', r'/api/sync/local/sync-now')
    def _sync_now(ctx):
        wake()
        return run_once()

    @route('GET', r'/api/sync/local/assignments')
    def _assignments(ctx):
        kind = ctx.q('kind')
        sql = "SELECT * FROM sync_assignments"
        args = []
        if kind and kind != 'ALL':
            sql += " WHERE kind=?"
            args.append(kind)
        sql += " ORDER BY id DESC LIMIT 200"
        rows = ctx.conn.execute(sql, args).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            try:
                d['payload_obj'] = json.loads(r['payload'] or '{}')
            except Exception:
                d['payload_obj'] = {}
            d.pop('payload', None)
            items.append(d)
        return {'items': items}

    @route('POST', r'/api/sync/local/assignments/(\d+)/done')
    def _assignment_done(ctx, aid):
        conn = ctx.conn
        row = conn.execute("SELECT * FROM sync_assignments WHERE id=?", (aid,)).fetchone()
        if not row:
            raise BizError('布置不存在', 'NOT_FOUND', 404)
        conn.execute("UPDATE sync_assignments SET done=1,done_at=? WHERE id=?", (db.now(), aid))
        enqueue(conn, 'assignment_done', 'assignment:%s' % row['command_id'], row['title'],
                None, 'DONE', {'command_id': row['command_id'], 'title': row['title'], 'kind': row['kind']})
        conn.commit()
        wake()
        return {'ok': True}

    @route('GET', r'/api/sync/local/grades')
    def _grades(ctx):
        rows = ctx.conn.execute("SELECT * FROM sync_grades ORDER BY id DESC LIMIT 100").fetchall()
        return {'items': [dict(r) for r in rows]}

    @route('GET', r'/api/sync/local/exam/([A-Za-z0-9_]+)')
    def _exam_get(ctx, sid):
        row = ctx.conn.execute("SELECT * FROM sync_exam_taking WHERE session_id=?", (sid,)).fetchone()
        if not row:
            raise BizError('考试不存在或尚未下发', 'NOT_FOUND', 404)
        try:
            questions = json.loads(row['questions'] or '[]')
        except Exception:
            questions = []
        # 考试进行中不下发正确答案，防止查看源码作弊
        safe_qs = [{k: v for k, v in q.items() if k != 'answer'} for q in questions]
        try:
            answers = json.loads(row['answers'] or '{}')
        except Exception:
            answers = {}
        end = _parse_dt(row['end_at_local'])
        remain = max(0, int((end - datetime.datetime.now()).total_seconds())) if end else None
        return {'session_id': row['session_id'], 'title': row['title'], 'status': row['status'],
                'duration_min': row['duration_min'], 'remain_sec': remain, 'questions': safe_qs,
                'answers': answers, 'score': row['score'], 'forced': row['forced']}

    @route('POST', r'/api/sync/local/exam/([A-Za-z0-9_]+)/(save|submit)')
    def _exam_save_submit(ctx, sid, action):
        b = ctx.body or {}
        answers = b.get('answers') or {}
        if action == 'save':
            save_exam_answers(ctx.conn, sid, answers)
            return {'ok': True}
        result = force_submit_exam(ctx.conn, sid, forced=0, answers=answers)
        if result is None:
            raise BizError('考试已交卷或不存在', 'EXAM_CLOSED', 400)
        wake()
        return {'ok': True, 'result': result}

    @route('POST', r'/api/sync/local/notices/read')
    def _notices_read(ctx):
        ctx.conn.execute("UPDATE sync_assignments SET done=1,done_at=? WHERE kind='NOTICE' AND done=0",
                         (db.now(),))
        ctx.conn.commit()
        return {'ok': True}
