# -*- coding: utf-8 -*-
"""BPSP v2.5 多机同步 —— 中心端（教师机 EXE / 学校服务器网页管控共用）。

两类入口：
1) 设备 API（学生机 sync_agent 用 device_token 鉴权，前缀 /api/sync/dv/，在 api.dispatch 最前面拦截）：
   activate / heartbeat / pull / push / ack。
2) 教师/管理员管控 API（走现有登录会话，前缀 /api/sync/admin/，由 register_admin_routes 注册）：
   名册批量建号（统一初始密码 12345678）、设备在线、营业开关/日终、统一开考/强制收卷、
   布置下发、广播、汇聚记录、多机成绩册与 CSV 导出、批阅回写、命令到达情况。

设计要点：学生成果以“通用 JSON 事件”幂等汇聚到 sync_records，不强行合并几十张业务表，
避开自增主键/外键重映射风险；管控与布置以单调 id 的 sync_commands 下行，command_id 幂等。
纯标准库。
"""
import csv
import datetime
import io
import json
import uuid

from . import db, sync_common
from .core import BizError

VERSION = '2.5.0'
ACTIVATE_CODE_KEY = 'sync_activate_code'
DAY_STATE_KEY = 'sync_day_state'

DAY_STATUS_CN = {'OPEN': '营业中', 'CLOSED': '未开门', 'CLOSED_DAYEND': '已日终结账'}
DEFAULT_WEIGHTS = {'task': 0.30, 'quiz': 0.30, 'scenario': 0.25, 'attendance': 0.15}


# ============================================================ 辅助
def _now():
    return db.now()


def _parse_json(text, default=None):
    if not text:
        return default
    try:
        return json.loads(text)
    except Exception:
        return default


def _require_staff(user):
    if not user or str(user['role'] or '').upper() not in ('TEACHER', 'ADMIN'):
        raise BizError('仅教师/管理员可使用多机管控中心', 'FORBIDDEN', 403)


def ensure_center(conn):
    """中心首次启动：生成班级激活码（幂等）。返回激活码。"""
    row = conn.execute("SELECT value FROM params WHERE key=?", (ACTIVATE_CODE_KEY,)).fetchone()
    if row and row['value']:
        return row['value']
    code = sync_common.gen_activate_code(8)
    conn.execute(
        "INSERT INTO params(key,value,description,updated_at) VALUES(?,?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (ACTIVATE_CODE_KEY, code, '学生机接入多机同步中心的班级激活码', _now()))
    conn.commit()
    return code


def get_activate_code(conn):
    row = conn.execute("SELECT value FROM params WHERE key=?", (ACTIVATE_CODE_KEY,)).fetchone()
    return row['value'] if row else ensure_center(conn)


def _day_state(conn):
    row = conn.execute("SELECT value FROM params WHERE key=?", (DAY_STATE_KEY,)).fetchone()
    state = _parse_json(row['value'] if row else None, None)
    if not state:
        state = {'status': 'CLOSED', 'business_date': datetime.date.today().isoformat(),
                 'updated_by': '', 'updated_at': ''}
    return state


def _set_day_state(conn, status, business_date, username):
    state = {'status': status, 'business_date': business_date,
             'updated_by': username, 'updated_at': _now()}
    conn.execute(
        "INSERT INTO params(key,value,updated_at) VALUES(?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (DAY_STATE_KEY, json.dumps(state, ensure_ascii=False), _now()))
    return state


def _add_command(conn, ctype, title, payload, class_name='ALL', target_uuid=None,
                 issued_by='teacher', expire_at=None):
    command_id = uuid.uuid4().hex
    cur = conn.execute(
        "INSERT INTO sync_commands(command_id,class_name,target_uuid,type,title,payload,"
        "issued_by,created_at,expire_at,status) VALUES(?,?,?,?,?,?,?,?,?,'ACTIVE')",
        (command_id, class_name or 'ALL', target_uuid, ctype, title,
         json.dumps(payload or {}, ensure_ascii=False), issued_by, _now(), expire_at))
    return {'id': cur.lastrowid, 'command_id': command_id}


def _device(conn, token):
    if not token:
        raise BizError('缺少设备凭证', 'DEVICE_UNAUTHORIZED', 401)
    d = conn.execute("SELECT * FROM sync_devices WHERE device_token=? AND revoked=0", (token,)).fetchone()
    if not d:
        raise BizError('设备未激活或已被吊销，请在学生机重新填写激活信息', 'DEVICE_UNAUTHORIZED', 401)
    return d


def _online(last_heartbeat):
    if not last_heartbeat:
        return False
    try:
        t = datetime.datetime.strptime(last_heartbeat, '%Y-%m-%d %H:%M:%S')
        return (datetime.datetime.now() - t).total_seconds() <= sync_common.ONLINE_WINDOW_SEC
    except Exception:
        return False


# ============================================================ 设备 API（/api/sync/dv/）
def device_dispatch(conn, method, path, query, body, ip, token):
    body = body or {}
    if path == '/api/sync/dv/activate' and method == 'POST':
        return dv_activate(conn, body, ip)
    # 以下都需要设备凭证
    dev = _device(conn, token)
    if path == '/api/sync/dv/heartbeat' and method == 'POST':
        return dv_heartbeat(conn, dev, body, ip)
    if path == '/api/sync/dv/pull' and method == 'POST':
        return dv_pull(conn, dev, body)
    if path == '/api/sync/dv/push' and method == 'POST':
        return dv_push(conn, dev, body)
    if path == '/api/sync/dv/ack' and method == 'POST':
        return dv_ack(conn, dev, body)
    raise BizError('同步接口不存在：%s' % path, 'NOT_FOUND', 404)


def dv_activate(conn, body, ip):
    code = (body.get('class_code') or '').strip().upper()
    expect = get_activate_code(conn)
    if not code or code != expect:
        raise BizError('班级激活码不正确，请向教师核对（中心首页“班级激活码”）', 'BAD_CLASS_CODE', 403)
    username = (body.get('username') or '').strip()
    password = body.get('password') or ''
    device_name = (body.get('device_name') or '学生机').strip()[:60]
    if not username:
        raise BizError('请输入学号/姓名账号')

    stu = conn.execute("SELECT * FROM sync_students WHERE username=?", (username,)).fetchone()
    if stu:
        h, _ = db.hash_password(password, stu['salt'])
        if h != stu['password_hash']:
            raise BizError('账号或初始密码不正确（默认初始密码 12345678）', 'AUTH_FAILED', 401)
        stu_uuid = stu['uuid']
        real_name = stu['real_name'] or username
        class_name = stu['class_name'] or '默认班级'
    else:
        # 教师尚未批量导入时，允许凭激活码自助建档（默认初始密码 12345678）
        stu_uuid = uuid.uuid4().hex
        real_name = username
        class_name = (body.get('class_name') or '默认班级').strip() or '默认班级'
        init_pw = password or sync_common.DEFAULT_STUDENT_PASSWORD
        h, salt = db.hash_password(init_pw)
        conn.execute(
            "INSERT INTO sync_students(uuid,username,real_name,class_name,password_hash,salt,status,created_at)"
            " VALUES(?,?,?,?,?,?,'ENABLED',?)",
            (stu_uuid, username, real_name, class_name, h, salt, _now()))

    # 同一学生 + 同一设备名：复用并轮换 token；否则登记新设备
    dev = conn.execute(
        "SELECT * FROM sync_devices WHERE student_uuid=? AND device_name=? AND revoked=0",
        (stu_uuid, device_name)).fetchone()
    token = sync_common.gen_token(24)
    if dev:
        conn.execute("UPDATE sync_devices SET device_token=?,last_ip=?,last_heartbeat=?,app_version=? WHERE id=?",
                     (token, ip, _now(), VERSION, dev['id']))
    else:
        conn.execute(
            "INSERT INTO sync_devices(device_token,student_uuid,username,real_name,class_name,device_name,"
            "last_ip,app_version,last_heartbeat,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (token, stu_uuid, username, real_name, class_name, device_name, ip, VERSION, _now(), _now()))
    conn.commit()
    return {
        'device_token': token,
        'student': {'uuid': stu_uuid, 'username': username, 'real_name': real_name,
                     'class_name': class_name},
        'server_time': _now(),
        'version': VERSION,
        'default_password': sync_common.DEFAULT_STUDENT_PASSWORD,
    }


def dv_heartbeat(conn, dev, body, ip):
    conn.execute(
        "UPDATE sync_devices SET last_heartbeat=?,last_ip=?,app_version=?,local_day_status=?,"
        "local_business_date=? WHERE id=?",
        (_now(), ip, str(body.get('app_version') or VERSION),
         body.get('day_status') or dev['local_day_status'],
         body.get('business_date') or dev['local_business_date'], dev['id']))
    conn.commit()
    return {'ok': True, 'server_time': _now(), 'day_state': _day_state(conn)}


def dv_pull(conn, dev, body):
    after_seq = int(body.get('after_seq') or 0)
    class_name = dev['class_name'] or 'ALL'
    rows = conn.execute(
        "SELECT * FROM sync_commands WHERE id>? AND status='ACTIVE' "
        "AND (class_name='ALL' OR class_name=? OR target_uuid=?) "
        "AND (expire_at IS NULL OR expire_at='' OR expire_at>?) "
        "ORDER BY id ASC LIMIT 300",
        (after_seq, class_name, dev['student_uuid'], _now())).fetchall()
    commands = []
    max_seq = after_seq
    for r in rows:
        max_seq = max(max_seq, r['id'])
        commands.append({
            'seq': r['id'], 'command_id': r['command_id'], 'type': r['type'],
            'title': r['title'], 'class_name': r['class_name'], 'target_uuid': r['target_uuid'],
            'issued_at': r['created_at'], 'expire_at': r['expire_at'],
            'payload': _parse_json(r['payload'], {}),
        })
    # 学生机成功拉取即记一条“已送达(DELIVERED)”回执；学生应用后会再用 /dv/ack 覆盖为 OK/ERROR
    for r in rows:
        try:
            conn.execute(
                "INSERT INTO sync_command_acks(command_id,student_uuid,username,result,acked_at) "
                "VALUES(?,?,?,?,?) ON CONFLICT(command_id,student_uuid) DO UPDATE SET "
                "acked_at=excluded.acked_at",
                (r['command_id'], dev['student_uuid'], dev['username'], 'DELIVERED', _now()))
        except Exception:
            pass
    if rows:
        conn.commit()
    sessions = conn.execute(
        "SELECT session_id,title,class_name,duration_min,start_at,end_at,status FROM sync_exam_sessions "
        "WHERE status='RUNNING' AND (class_name='ALL' OR class_name=?) AND end_at>? ORDER BY id DESC LIMIT 5",
        (class_name, _now())).fetchall()
    return {
        'server_time': _now(),
        'max_seq': max_seq,
        'day_state': _day_state(conn),
        'exam_sessions': [dict(s) for s in sessions],
        'commands': commands,
    }


def dv_push(conn, dev, body):
    events = body.get('events') or []
    acks = body.get('acks') or []
    saved = 0
    for ev in events:
        event_id = (ev.get('event_id') or '').strip()
        if not event_id:
            continue
        payload = ev.get('payload')
        if not isinstance(payload, str):
            payload = json.dumps(payload or {}, ensure_ascii=False, default=str)
        rkey = (ev.get('record_key') or '').strip()
        stu_uuid = dev['student_uuid']
        common = (event_id, dev['device_token'], stu_uuid,
                  ev.get('username') or dev['username'], ev.get('real_name') or dev['real_name'],
                  ev.get('class_name') or dev['class_name'],
                  ev.get('record_type') or 'unknown', rkey,
                  ev.get('title') or '', ev.get('score'), ev.get('status') or '',
                  payload, ev.get('client_ts') or '', _now())
        try:
            if conn.execute("SELECT 1 FROM sync_records WHERE event_id=?", (event_id,)).fetchone():
                continue  # 同一事件重推，幂等忽略
            if rkey and stu_uuid:
                # 同一学生同一条成果（如同一任务/答卷被多次更新）只保留最新态，避免成绩重复
                conn.execute(
                    "INSERT INTO sync_records(event_id,device_token,student_uuid,username,real_name,class_name,"
                    "record_type,record_key,title,score,status,payload,client_ts,received_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(student_uuid,record_key) DO UPDATE SET "
                    "event_id=excluded.event_id,device_token=excluded.device_token,username=excluded.username,"
                    "real_name=excluded.real_name,class_name=excluded.class_name,record_type=excluded.record_type,"
                    "title=excluded.title,score=excluded.score,status=excluded.status,payload=excluded.payload,"
                    "client_ts=excluded.client_ts,received_at=excluded.received_at", common)
            else:
                conn.execute(
                    "INSERT INTO sync_records(event_id,device_token,student_uuid,username,real_name,class_name,"
                    "record_type,record_key,title,score,status,payload,client_ts,received_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", common)
            saved += 1
        except Exception as e:
            print('[sync-center] 记录入库失败 %s: %s' % (event_id, e))
    for ack in acks:
        cid = ack.get('command_id') if isinstance(ack, dict) else ack
        result = ack.get('result') if isinstance(ack, dict) else 'OK'
        if not cid:
            continue
        conn.execute(
            "INSERT INTO sync_command_acks(command_id,student_uuid,username,result,acked_at) "
            "VALUES(?,?,?,?,?) ON CONFLICT(command_id,student_uuid) DO UPDATE SET result=excluded.result,"
            "acked_at=excluded.acked_at",
            (cid, dev['student_uuid'], dev['username'], str(result)[:200], _now()))
    conn.commit()
    return {'ok': True, 'received': len(events), 'saved': saved, 'server_time': _now()}


def dv_ack(conn, dev, body):
    items = body.get('acks') or body.get('command_ids') or []
    for ack in items:
        if isinstance(ack, str):
            cid, result = ack, 'OK'
        else:
            cid, result = ack.get('command_id'), ack.get('result', 'OK')
        if not cid:
            continue
        conn.execute(
            "INSERT INTO sync_command_acks(command_id,student_uuid,username,result,acked_at) "
            "VALUES(?,?,?,?,?) ON CONFLICT(command_id,student_uuid) DO UPDATE SET result=excluded.result,"
            "acked_at=excluded.acked_at",
            (cid, dev['student_uuid'], dev['username'], str(result)[:200], _now()))
    conn.commit()
    return {'ok': True}


# ============================================================ 教师管控 API
def register_admin_routes(route):
    # ---------------- 总览
    @route('GET', r'/api/sync/admin/overview')
    def _overview(ctx):
        _require_staff(ctx.user)
        conn = ctx.conn
        code = ensure_center(conn)
        cfg = sync_common.load_config()
        students = conn.execute("SELECT COUNT(*) c FROM sync_students").fetchone()['c']
        devices = conn.execute("SELECT * FROM sync_devices WHERE revoked=0 ORDER BY id DESC LIMIT 200").fetchall()
        online = sum(1 for d in devices if _online(d['last_heartbeat']))
        records = conn.execute("SELECT COUNT(*) c FROM sync_records").fetchone()['c']
        commands = conn.execute("SELECT COUNT(*) c FROM sync_commands").fetchone()['c']
        running = conn.execute("SELECT COUNT(*) c FROM sync_exam_sessions WHERE status='RUNNING'").fetchone()['c']
        import os as _os
        actual_port = (_os.environ.get('BPSP_ACTUAL_PORT') or _os.environ.get('BPSP_PORT')
                       or str(cfg.get('port') or '') or '8780')
        public_url = (_os.environ.get('BPSP_PUBLIC_URL') or '').strip().rstrip('/')
        lan = sync_common.lan_ip()
        # 学生机接入地址：显式公网地址（域名/HTTPS/反代）优先，其次本次实际局域网地址，最后回退默认端口
        hint = public_url or _os.environ.get('BPSP_ACTUAL_LAN_URL') or ('http://%s:%s' % (lan, actual_port))
        return {
            'version': VERSION, 'mode': cfg['mode'], 'activate_code': code,
            'lan_ip': lan, 'port': actual_port, 'public_url': public_url,
            'center_url_hint': hint,
            'students': students, 'devices_total': len(devices), 'devices_online': online,
            'records': records, 'commands': commands, 'running_exams': running,
            'day_state': _day_state(conn),
        }

    @route('POST', r'/api/sync/admin/activate-code/reset')
    def _reset_code(ctx):
        _require_staff(ctx.user)
        code = sync_common.gen_activate_code(8)
        ctx.conn.execute(
            "INSERT INTO params(key,value,updated_at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET "
            "value=excluded.value, updated_at=excluded.updated_at",
            (ACTIVATE_CODE_KEY, code, _now()))
        ctx.conn.commit()
        return {'ok': True, 'activate_code': code}

    # ---------------- 学生名册 / 批量建号
    @route('GET', r'/api/sync/admin/students')
    def _students(ctx):
        _require_staff(ctx.user)
        cls = ctx.q('class_name')
        sql = ("SELECT s.*, (SELECT COUNT(*) FROM sync_devices d WHERE d.student_uuid=s.uuid AND d.revoked=0) dev_n, "
               "(SELECT MAX(last_heartbeat) FROM sync_devices d WHERE d.student_uuid=s.uuid) last_beat, "
               "(SELECT COUNT(*) FROM sync_records r WHERE r.student_uuid=s.uuid) rec_n "
               "FROM sync_students s")
        args = []
        if cls and cls != 'ALL':
            sql += " WHERE s.class_name=?"
            args.append(cls)
        sql += " ORDER BY s.class_name, s.id"
        rows = ctx.conn.execute(sql, args).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            d.pop('password_hash', None)
            d.pop('salt', None)
            d['online'] = _online(d.get('last_beat'))
            items.append(d)
        classes = [x[0] for x in ctx.conn.execute(
            "SELECT DISTINCT class_name FROM sync_students ORDER BY class_name").fetchall()]
        return {'items': items, 'classes': classes}

    @route('POST', r'/api/sync/admin/students/batch')
    def _students_batch(ctx):
        _require_staff(ctx.user)
        body = ctx.body or {}
        class_name = (body.get('class_name') or '默认班级').strip() or '默认班级'
        default_pw = body.get('default_password') or sync_common.DEFAULT_STUDENT_PASSWORD
        text = body.get('text') or ''
        rows = _parse_student_lines(text)
        if not rows:
            raise BizError('没有识别到有效学生行；每行一个学生，格式：学号,姓名（或仅姓名）')
        conn = ctx.conn
        created = updated = 0
        results = []
        for i, item in enumerate(rows, 1):
            username, real_name, pw = item['username'], item['real_name'], item.get('password') or default_pw
            if not username:
                results.append({'row': i, 'ok': False, 'message': '账号为空'})
                continue
            exist = conn.execute("SELECT * FROM sync_students WHERE username=?", (username,)).fetchone()
            if exist:
                conn.execute("UPDATE sync_students SET real_name=?,class_name=?,updated_at=? WHERE id=?",
                             (real_name, class_name, _now(), exist['id']))
                if item.get('password'):
                    h, salt = db.hash_password(pw)
                    conn.execute("UPDATE sync_students SET password_hash=?,salt=? WHERE id=?",
                                 (h, salt, exist['id']))
                updated += 1
                results.append({'row': i, 'ok': True, 'username': username, 'message': '已更新：%s' % username})
            else:
                h, salt = db.hash_password(pw)
                conn.execute(
                    "INSERT INTO sync_students(uuid,username,real_name,class_name,password_hash,salt,status,"
                    "created_at) VALUES(?,?,?,?,?,?,'ENABLED',?)",
                    (uuid.uuid4().hex, username, real_name, class_name, h, salt, _now()))
                created += 1
                results.append({'row': i, 'ok': True, 'username': username,
                                'message': '新建：%s（初始密码 %s）' % (username, pw)})
        conn.commit()
        try:
            from .core import audit
            audit(conn, ctx.user, 'SYNC_STUDENT_BATCH', 'sync_students',
                  '班级=%s 新建%d 更新%d' % (class_name, created, updated))
        except Exception:
            pass
        return {'ok': True, 'created': created, 'updated': updated, 'total': len(rows),
                'default_password': default_pw, 'results': results}

    @route('POST', r'/api/sync/admin/students')
    def _student_one(ctx):
        _require_staff(ctx.user)
        b = ctx.body or {}
        username = (b.get('username') or '').strip()
        if not username:
            raise BizError('账号不能为空')
        real_name = (b.get('real_name') or username).strip()
        class_name = (b.get('class_name') or '默认班级').strip()
        pw = b.get('password') or sync_common.DEFAULT_STUDENT_PASSWORD
        conn = ctx.conn
        if conn.execute("SELECT 1 FROM sync_students WHERE username=?", (username,)).fetchone():
            raise BizError('账号已存在：%s' % username)
        h, salt = db.hash_password(pw)
        conn.execute(
            "INSERT INTO sync_students(uuid,username,real_name,class_name,password_hash,salt,status,created_at)"
            " VALUES(?,?,?,?,?,?,'ENABLED',?)",
            (uuid.uuid4().hex, username, real_name, class_name, h, salt, _now()))
        conn.commit()
        return {'ok': True, 'username': username, 'password': pw}

    @route('POST', r'/api/sync/admin/students/reset-pw')
    def _student_reset(ctx):
        _require_staff(ctx.user)
        b = ctx.body or {}
        username = (b.get('username') or '').strip()
        pw = b.get('password') or sync_common.DEFAULT_STUDENT_PASSWORD
        conn = ctx.conn
        stu = conn.execute("SELECT * FROM sync_students WHERE username=?", (username,)).fetchone()
        if not stu:
            raise BizError('学生不存在：%s' % username)
        h, salt = db.hash_password(pw)
        conn.execute("UPDATE sync_students SET password_hash=?,salt=?,updated_at=? WHERE id=?",
                     (h, salt, _now(), stu['id']))
        conn.commit()
        return {'ok': True, 'username': username, 'password': pw}

    @route('POST', r'/api/sync/admin/students/remove')
    def _student_remove(ctx):
        _require_staff(ctx.user)
        username = (ctx.body or {}).get('username') or ''
        ctx.conn.execute("DELETE FROM sync_students WHERE username=?", (username,))
        ctx.conn.commit()
        return {'ok': True}

    # ---------------- 设备
    @route('GET', r'/api/sync/admin/devices')
    def _devices(ctx):
        _require_staff(ctx.user)
        rows = ctx.conn.execute(
            "SELECT id,student_uuid,username,real_name,class_name,device_name,last_ip,app_version,"
            "local_day_status,local_business_date,last_heartbeat,revoked FROM sync_devices "
            "ORDER BY last_heartbeat DESC LIMIT 300").fetchall()
        items = []
        for r in rows:
            d = dict(r)
            d['online'] = _online(d['last_heartbeat'])
            items.append(d)
        return {'items': items}

    @route('POST', r'/api/sync/admin/devices/revoke')
    def _device_revoke(ctx):
        _require_staff(ctx.user)
        token = (ctx.body or {}).get('device_token') or ''
        ctx.conn.execute("UPDATE sync_devices SET revoked=1 WHERE device_token=?", (token,))
        ctx.conn.commit()
        return {'ok': True}

    # ---------------- 营业强控
    @route('POST', r'/api/sync/admin/day')
    def _day(ctx):
        _require_staff(ctx.user)
        b = ctx.body or {}
        action = (b.get('action') or '').upper()
        mapping = {'OPEN': ('OPEN', 'DAY_OPEN', '教师开门：学生机将在数秒内恢复柜面交易'),
                   'CLOSE': ('CLOSED', 'DAY_CLOSE', '教师关门：学生机将立即不能办理柜面交易'),
                   'DAYEND': ('CLOSED_DAYEND', 'DAY_END', '教师日终结账：学生机柜面交易锁定')}
        if action not in mapping:
            raise BizError('action 必须是 OPEN / CLOSE / DAYEND')
        status, ctype, title = mapping[action]
        business_date = b.get('business_date') or datetime.date.today().isoformat()
        class_name = b.get('class_name') or 'ALL'
        conn = ctx.conn
        state = _set_day_state(conn, status, business_date, ctx.user['username'])
        # 中心库（教师机/服务器网页集中模式）同步营业日，现有 require_open_day 门禁立即生效
        branch_id = ctx.user['branch_id'] or 5
        try:
            if status == 'OPEN':
                conn.execute(
                    "INSERT INTO business_days(branch_id,business_date,status,opened_by,opened_at) "
                    "VALUES(?,?,?,?,?) ON CONFLICT(branch_id,business_date) DO UPDATE SET status='OPEN',"
                    "opened_by=excluded.opened_by, opened_at=excluded.opened_at, closed_at=NULL",
                    (branch_id, business_date, status, ctx.user['id'], _now()))
            else:
                conn.execute(
                    "INSERT INTO business_days(branch_id,business_date,status,opened_by,opened_at,closed_at) "
                    "VALUES(?,?,?,?,?,?) ON CONFLICT(branch_id,business_date) DO UPDATE SET status=excluded.status,"
                    "closed_at=excluded.closed_at",
                    (branch_id, business_date, status, ctx.user['id'], _now(), _now()))
        except Exception as e:
            print('[sync-center] 中心营业日写入跳过：%s' % e)
        cmd = _add_command(conn, ctype, title,
                           {'status': status, 'business_date': business_date,
                            'day_state': state}, class_name=class_name, issued_by=ctx.user['username'])
        conn.commit()
        return {'ok': True, 'day_state': state, 'command': cmd}

    # ---------------- 统一考试
    @route('GET', r'/api/sync/admin/exam/papers')
    def _papers(ctx):
        _require_staff(ctx.user)
        rows = ctx.conn.execute(
            "SELECT q.id,q.code,q.title,q.duration_min,q.status,q.pass_score,"
            "(SELECT COUNT(*) FROM quiz_questions qq WHERE qq.quiz_id=q.id) qn "
            "FROM quizzes q ORDER BY q.id DESC LIMIT 200").fetchall()
        return {'items': [dict(r) for r in rows]}

    @route('POST', r'/api/sync/admin/exam/start')
    def _exam_start(ctx):
        _require_staff(ctx.user)
        b = ctx.body or {}
        quiz_id = b.get('quiz_id')
        duration = int(b.get('duration_min') or 20)
        class_name = b.get('class_name') or 'ALL'
        title = (b.get('title') or '').strip()
        paper = _load_paper(ctx.conn, quiz_id) if quiz_id else None
        if not paper and not (b.get('questions')):
            raise BizError('请选择一份已含题目的试卷，或直接提供题目')
        questions = paper['questions'] if paper else b.get('questions')
        if not questions:
            raise BizError('试卷没有可下发的题目')
        title = title or (paper['title'] if paper else '统一考试')
        nowdt = datetime.datetime.now()
        enddt = nowdt + datetime.timedelta(minutes=duration)
        start_at, end_at = nowdt.strftime('%Y-%m-%d %H:%M:%S'), enddt.strftime('%Y-%m-%d %H:%M:%S')
        session_id = uuid.uuid4().hex
        conn = ctx.conn
        conn.execute(
            "INSERT INTO sync_exam_sessions(session_id,command_id,title,quiz_id,class_name,duration_min,"
            "start_at,end_at,status,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,'RUNNING',?,?)",
            (session_id, '', title, quiz_id, class_name, duration, start_at, end_at,
             ctx.user['username'], _now()))
        payload = {'session_id': session_id, 'title': title, 'quiz_id': quiz_id,
                   'questions': questions, 'duration_min': duration,
                   'start_at': start_at, 'end_at': end_at, 'force_submit': True}
        cmd = _add_command(conn, 'EXAM_START', '统一考试：%s（%d 分钟，到点自动收卷）' % (title, duration),
                           payload, class_name=class_name, issued_by=ctx.user['username'], expire_at=end_at)
        conn.execute("UPDATE sync_exam_sessions SET command_id=? WHERE session_id=?",
                     (cmd['command_id'], session_id))
        conn.commit()
        return {'ok': True, 'session_id': session_id, 'command_id': cmd['command_id'],
                'start_at': start_at, 'end_at': end_at, 'question_count': len(questions)}

    @route('POST', r'/api/sync/admin/exam/force-submit')
    def _exam_force(ctx):
        _require_staff(ctx.user)
        b = ctx.body or {}
        conn = ctx.conn
        session_id = b.get('session_id') or ''
        class_name = b.get('class_name') or 'ALL'
        title = '教师立即收卷'
        if session_id:
            s = conn.execute("SELECT * FROM sync_exam_sessions WHERE session_id=?", (session_id,)).fetchone()
            if s:
                title = '立即收卷：%s' % s['title']
                class_name = s['class_name']
                conn.execute("UPDATE sync_exam_sessions SET status='FORCED' WHERE session_id=?", (session_id,))
        payload = {'session_id': session_id, 'class_name': class_name, 'force': True}
        cmd = _add_command(conn, 'EXAM_FORCE_SUBMIT', title, payload,
                           class_name=class_name, issued_by=ctx.user['username'])
        conn.commit()
        return {'ok': True, 'command': cmd}

    @route('GET', r'/api/sync/admin/exam/sessions')
    def _exam_sessions(ctx):
        _require_staff(ctx.user)
        rows = ctx.conn.execute(
            "SELECT * FROM sync_exam_sessions ORDER BY id DESC LIMIT 100").fetchall()
        return {'items': [dict(r) for r in rows]}

    # ---------------- 布置 / 通知
    @route('POST', r'/api/sync/admin/publish')
    def _publish(ctx):
        _require_staff(ctx.user)
        b = ctx.body or {}
        kind = (b.get('kind') or 'TASK').upper()
        type_map = {'TASK': 'ASSIGN_PUBLISH', 'LEARN': 'LEARN_PUBLISH', 'QUIZ': 'QUIZ_PUBLISH',
                    'SCENARIO': 'SCENARIO_PUBLISH', 'PACK': 'PACK_PUBLISH', 'NOTICE': 'NOTICE'}
        ctype = type_map.get(kind, 'ASSIGN_PUBLISH')
        title = (b.get('title') or '').strip()
        if not title:
            raise BizError('请填写布置标题')
        payload = {'kind': kind, 'title': title, 'requirement': b.get('requirement') or '',
                   'ref_code': b.get('ref_code') or '', 'due_at': b.get('due_at') or '',
                   'class_name': b.get('class_name') or 'ALL'}
        if kind == 'QUIZ' and b.get('quiz_id'):
            paper = _load_paper(ctx.conn, b['quiz_id'])
            if paper:
                payload['quiz_id'] = b['quiz_id']
                payload['questions'] = paper['questions']
                payload['duration_min'] = paper['duration_min']
                if not b.get('title'):
                    title = paper['title']
        cmd = _add_command(ctx.conn, ctype, title, payload,
                           class_name=b.get('class_name') or 'ALL', issued_by=ctx.user['username'],
                           expire_at=b.get('due_at') or None)
        ctx.conn.commit()
        return {'ok': True, 'command': cmd}

    @route('POST', r'/api/sync/admin/notice')
    def _notice(ctx):
        _require_staff(ctx.user)
        b = ctx.body or {}
        title = (b.get('title') or '课堂通知').strip()
        content = b.get('content') or ''
        cmd = _add_command(ctx.conn, 'NOTICE', title,
                           {'title': title, 'content': content},
                           class_name=b.get('class_name') or 'ALL', issued_by=ctx.user['username'])
        ctx.conn.commit()
        return {'ok': True, 'command': cmd}

    # ---------------- 汇聚记录 / 成绩册
    @route('GET', r'/api/sync/admin/records')
    def _records(ctx):
        _require_staff(ctx.user)
        rtype = ctx.q('type')
        cls = ctx.q('class_name')
        kw = ctx.q('q')
        limit = min(int(ctx.q('limit') or 300), 1000)
        sql = "SELECT * FROM sync_records WHERE 1=1"
        args = []
        if rtype:
            sql += " AND record_type=?"; args.append(rtype)
        if cls and cls != 'ALL':
            sql += " AND class_name=?"; args.append(cls)
        if kw:
            sql += " AND (username LIKE ? OR real_name LIKE ? OR title LIKE ?)"
            args += ['%' + kw + '%'] * 3
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        rows = ctx.conn.execute(sql, args).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            d['payload_obj'] = _parse_json(r['payload'], {})
            d.pop('payload', None)
            items.append(d)
        types = [x[0] for x in ctx.conn.execute(
            "SELECT DISTINCT record_type FROM sync_records ORDER BY record_type").fetchall()]
        return {'items': items, 'types': types}

    @route('GET', r'/api/sync/admin/gradebook')
    def _gradebook(ctx):
        _require_staff(ctx.user)
        return compute_gradebook(ctx.conn, ctx.q('class_name') or None)

    @route('GET', r'/api/sync/admin/export.csv')
    def _export(ctx):
        _require_staff(ctx.user)
        data = compute_gradebook(ctx.conn, ctx.q('class_name') or None)
        buf = io.StringIO()
        wr = csv.writer(buf)
        wr.writerow(['学号/账号', '姓名', '班级', '操作任务分(30%)', '在线/统一测验分(30%)',
                     '情景与报告分(25%)', '考勤分(15%)', '总评(按可用项归一)', '等级',
                     '上报记录数', '最后同步时间'])
        for s in data['students']:
            c = s['components']
            wr.writerow([s['username'], s['real_name'] or '', s['class_name'] or '',
                         '' if c['task'] is None else c['task'],
                         '' if c['quiz'] is None else c['quiz'],
                         '' if c['scenario'] is None else c['scenario'],
                         '' if c['attendance'] is None else c['attendance'],
                         '' if s['total'] is None else s['total'], s['grade'],
                         s.get('record_count', 0), s.get('last_sync', '')])
        sm = data['summary']
        wr.writerow([])
        wr.writerow(['全班统计', '人数 %d' % sm['student_count'], '已评 %d' % sm['graded_count'],
                     '平均总评 %s' % sm['avg_total'], '及格率 %s%%' % sm['pass_rate']])
        fname = 'BPSP多机汇聚成绩册_%s.csv' % datetime.date.today().isoformat()
        return ('\ufeff' + buf.getvalue(), 'text/csv; charset=utf-8', fname)

    # ---------------- 命令到达
    @route('GET', r'/api/sync/admin/commands')
    def _commands(ctx):
        _require_staff(ctx.user)
        rows = ctx.conn.execute(
            "SELECT c.id,c.command_id,c.type,c.title,c.class_name,c.created_at,c.expire_at,c.status,"
            "(SELECT COUNT(*) FROM sync_command_acks a WHERE a.command_id=c.command_id) ack_n "
            "FROM sync_commands c ORDER BY c.id DESC LIMIT 200").fetchall()
        return {'items': [dict(r) for r in rows]}

    # ---------------- 批阅 / 调分下行
    @route('POST', r'/api/sync/admin/grade/push')
    def _grade_push(ctx):
        _require_staff(ctx.user)
        b = ctx.body or {}
        username = (b.get('username') or '').strip()
        record_key = b.get('record_key') or ''
        score = b.get('score')
        comment = b.get('comment') or ''
        if not username:
            raise BizError('缺少学生账号')
        stu = ctx.conn.execute("SELECT * FROM sync_students WHERE username=?", (username,)).fetchone()
        target_uuid = stu['uuid'] if stu else None
        payload = {'record_key': record_key, 'score': score, 'comment': comment,
                   'title': b.get('title') or '教师批阅'}
        cmd = _add_command(ctx.conn, 'GRADE_PUSH', '批阅回写：%s' % username, payload,
                           class_name='ALL', target_uuid=target_uuid, issued_by=ctx.user['username'])
        if target_uuid:
            ctx.conn.execute(
                "INSERT INTO sync_grades(student_uuid,record_key,title,score,comment,graded_by,created_at) "
                "VALUES(?,?,?,?,?,?,?) ON CONFLICT(student_uuid,record_key) DO UPDATE SET "
                "score=excluded.score,comment=excluded.comment,graded_by=excluded.graded_by,created_at=excluded.created_at",
                (target_uuid, record_key or ('manual:%s' % _now()), payload['title'], score, comment,
                 ctx.user['username'], _now()))
        ctx.conn.commit()
        return {'ok': True, 'command': cmd}


# ============================================================ 组卷与成绩聚合
def _load_paper(conn, quiz_id):
    quiz = conn.execute("SELECT * FROM quizzes WHERE id=?", (quiz_id,)).fetchone()
    if not quiz:
        return None
    rows = conn.execute(
        "SELECT q.*, qq.seq, qq.score AS q_score FROM quiz_questions qq "
        "JOIN questions q ON q.id=qq.question_id WHERE qq.quiz_id=? ORDER BY qq.seq, q.id",
        (quiz_id,)).fetchall()
    questions = []
    total = 0.0
    for r in rows:
        try:
            options = json.loads(r['options']) if r['options'] else []
        except Exception:
            options = []
        score = r['q_score'] or r['score'] or 5
        total += float(score)
        questions.append({'qid': r['id'], 'type': r['type'], 'stem': r['stem'],
                          'options': options, 'answer': r['answer'], 'score': score,
                          'analysis': r['analysis'] or ''})
    return {'quiz_id': quiz['id'], 'title': quiz['title'], 'duration_min': quiz['duration_min'],
            'pass_score': quiz['pass_score'], 'total': total, 'questions': questions}


def _get_weights(conn):
    w = dict(DEFAULT_WEIGHTS)
    try:
        row = conn.execute("SELECT weights FROM grade_settings WHERE id=1").fetchone()
        if row and row['weights']:
            saved = json.loads(row['weights'])
            for k in w:
                if k in saved:
                    w[k] = max(0.0, float(saved[k]))
    except Exception:
        pass
    if sum(w.values()) <= 0:
        w = dict(DEFAULT_WEIGHTS)
    return w


def compute_gradebook(conn, class_name=None):
    sql = "SELECT * FROM sync_records"
    args = []
    if class_name and class_name != 'ALL':
        sql += " WHERE class_name=?"
        args.append(class_name)
    rows = conn.execute(sql, args).fetchall()
    stu_map = {}
    # 以教师批量名册为基准：尚未上报的学生也出现在成绩册（总评为空，便于催交）
    try:
        if class_name and class_name != 'ALL':
            roster = conn.execute("SELECT * FROM sync_students WHERE class_name=? ORDER BY id",
                                  (class_name,)).fetchall()
        else:
            roster = conn.execute("SELECT * FROM sync_students ORDER BY class_name,id").fetchall()
        for sr in roster:
            stu_map[sr['uuid']] = {
                'uuid': sr['uuid'], 'username': sr['username'], 'real_name': sr['real_name'],
                'class_name': sr['class_name'], 'task': [], 'quiz': [], 'scn': {}, 'prt': [],
                'att': [], 'count': 0, 'last': ''}
    except Exception:
        pass
    for r in rows:
        key = r['student_uuid'] or ('u:' + str(r['username']))
        if r['student_uuid'] and r['student_uuid'] in stu_map:
            s = stu_map[r['student_uuid']]
            s['count'] += 1
        else:
            s = stu_map.setdefault(key, {
                'uuid': r['student_uuid'], 'username': r['username'], 'real_name': r['real_name'],
                'class_name': r['class_name'], 'task': [], 'quiz': [], 'scn': {}, 'prt': [],
                'att': [], 'count': 0, 'last': ''})
            s['count'] += 1
        if r['real_name'] and not s.get('real_name'):
            s['real_name'] = r['real_name']
        if r['class_name'] and (not s.get('class_name') or s['class_name'] == '默认班级'):
            s['class_name'] = r['class_name']
        if r['received_at'] and r['received_at'] > s['last']:
            s['last'] = r['received_at']
        payload = _parse_json(r['payload'], {}) or {}
        rtype = r['record_type']
        if rtype == 'task_assignment':
            if r['score'] is not None and (r['status'] or payload.get('status')) in (
                    'IN_PROGRESS', 'SUBMITTED', 'SCORED'):
                s['task'].append(float(r['score']))
        elif rtype == 'quiz_attempt':
            score = _percent(r['score'], payload.get('score'), payload.get('total'))
            if score is not None:
                s['quiz'].append(score)
        elif rtype == 'exam_attempt':
            val = r['score'] if r['score'] is not None else payload.get('score')
            if val is not None:
                s['quiz'].append(float(val))
        elif rtype == 'scenario_run':
            code = payload.get('scenario_code') or r['record_key'] or 'scn'
            val = r['score'] if r['score'] is not None else payload.get('score')
            if val is not None:
                s['scn'][code] = max(s['scn'].get(code, 0), float(val))
        elif rtype == 'practical_report':
            val = payload.get('teacher_score')
            if val is None:
                val = r['score']
            if val is not None:
                s['prt'].append(float(val))
        elif rtype == 'attendance':
            st = payload.get('status') or r['status']
            s['att'].append({'PRESENT': 100, 'LATE': 80, 'LEAVE': 60, 'ABSENT': 0}.get(st))

    weights = _get_weights(conn)
    students = []
    totals = []
    pass_n = 0
    for key, s in stu_map.items():
        task = round(sum(s['task']) / len(s['task']), 1) if s['task'] else None
        quiz = round(sum(s['quiz']) / len(s['quiz']), 1) if s['quiz'] else None
        scn_vals = list(s['scn'].values()) + s['prt']
        scenario = round(sum(scn_vals) / len(scn_vals), 1) if scn_vals else None
        att_vals = [x for x in s['att'] if x is not None]
        attendance = round(sum(att_vals) / len(att_vals), 1) if att_vals else None
        comps = {'task': task, 'quiz': quiz, 'scenario': scenario, 'attendance': attendance}
        avail_w = sum(weights[k] for k, v in comps.items() if v is not None)
        if avail_w > 0:
            total = round(sum(comps[k] * weights[k] for k in comps if comps[k] is not None) / avail_w, 1)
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
        if total is not None:
            totals.append(total)
            if total >= 60:
                pass_n += 1
        students.append({'student_uuid': s['uuid'], 'username': s['username'],
                         'real_name': s['real_name'], 'class_name': s['class_name'],
                         'components': comps, 'total': total, 'grade': grade,
                         'record_count': s['count'], 'last_sync': s['last']})
    students.sort(key=lambda x: (x['class_name'] or '', x['username'] or ''))
    graded = len(totals)
    submitted = sum(1 for s in students if s.get('record_count', 0) > 0)
    summary = {'student_count': len(students), 'submitted_count': submitted, 'graded_count': graded,
               'avg_total': round(sum(totals) / graded, 1) if graded else None,
               'pass_rate': round(pass_n * 100.0 / graded, 1) if graded else 0.0}
    return {'weights': weights, 'students': students, 'summary': summary}


def _percent(score_col, payload_score, total):
    try:
        if score_col is not None and total:
            return float(score_col) * 100.0 / float(total)
        if payload_score is not None and total:
            return float(payload_score) * 100.0 / float(total)
        if score_col is not None:
            return float(score_col)
    except Exception:
        return None
    return None


def _parse_student_lines(text):
    """解析批量文本为 [{username,real_name,password?}]。

    支持换行/分号分隔；每行可用 Tab、逗号（中英文）、空格分隔：
      学号,姓名            -> username=学号, real_name=姓名
      姓名（仅一列中文）    -> username=姓名（账号即姓名）, real_name=姓名
      学号,姓名,初始密码    -> 三列
    """
    out = []
    if not text:
        return out
    for raw in str(text).replace('；', '\n').replace(';', '\n').splitlines():
        line = raw.strip()
        if not line:
            continue
        # 先按 Tab/逗号切，再考虑多空格
        parts = [p.strip() for p in line.replace('，', ',').replace('\t', ',').split(',')]
        if len(parts) == 1:
            parts = [p for p in line.split() if p]
        parts = [p for p in parts if p != '']
        if not parts:
            continue
        if len(parts) == 1:
            name = parts[0]
            out.append({'username': name, 'real_name': name})
        elif len(parts) == 2:
            a, b = parts[0], parts[1]
            a_ascii = _is_ascii_id(a)
            b_ascii = _is_ascii_id(b)
            if a_ascii and not b_ascii:
                out.append({'username': a, 'real_name': b})
            elif b_ascii and not a_ascii:
                out.append({'username': b, 'real_name': a})
            else:
                out.append({'username': a, 'real_name': b})
        else:
            out.append({'username': parts[0], 'real_name': parts[1], 'password': parts[2]})
    return out


def _is_ascii_id(s):
    try:
        s.encode('ascii')
        return any(ch.isalnum() for ch in s)
    except Exception:
        return False
