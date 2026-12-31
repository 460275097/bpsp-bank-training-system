# -*- coding: utf-8 -*-
"""BPSP v2.5 多机同步 + 教学强管控 迁移（幂等，只增不删）。

一套代码三种运行模式（standalone / center / student）共用本迁移：
- 中心端（教师机 EXE 或学校服务器网页管控）：
  sync_students 学生名册（批量建号、统一初始密码）、sync_devices 学生设备、
  sync_commands 下行命令/布置 feed（单调 id 即版本游标）、sync_command_acks 到达回执、
  sync_records 学生成果记录汇聚（通用 JSON 事件，幂等）、sync_exam_sessions 统一考试会话。
- 学生端（每台学生机独立 EXE，可离线做题）：
  sync_config 配置、sync_outbox 待发事件队列、sync_applied 已应用命令（command_id 幂等）、
  sync_assignments 收到的教师布置信封、sync_exam_taking 统一考试作答与倒计时、
  sync_grades 教师批阅回写、sync_state 运行态（游标/时钟偏移/缓存）。
- 给需要增量上行的业务成果表补 sync_ver / sync_sent_ver 两列；
  自增触发器由 sync_agent 在 student 模式启动时按需安装（center/standalone 不装，避免无谓开销）。

原则：只新增表/列，不删除、不覆盖任何已有师生数据；旧库可平滑升级到 v2.5。
"""
from . import db  # noqa: F401  保持与其他迁移模块一致的导入风格


# 需要增量上行的业务成果表（表名 -> 记录类型）；表不存在则自动跳过
UPLOAD_TABLES = {
    'task_assignments': 'task_assignment',
    'quiz_attempts': 'quiz_attempt',
    'scenario_runs': 'scenario_run',
    'practical_reports': 'practical_report',
    'p0_orders': 'p0_order',
    'transactions': 'transaction',
}


def _columns(conn, table):
    try:
        return {r[1] for r in conn.execute('PRAGMA table_info(%s)' % table).fetchall()}
    except Exception:
        return set()


def _table_exists(conn, table):
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def _add_column(conn, table, col, ddl):
    if not _table_exists(conn, table):
        return
    if col not in _columns(conn, table):
        conn.execute('ALTER TABLE %s ADD COLUMN %s %s' % (table, col, ddl))


def _write_version(conn):
    try:
        conn.execute(
            "INSERT INTO params(key,value) VALUES('schema_version','2.5.0') "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value")
    except Exception:
        try:
            conn.execute("INSERT OR REPLACE INTO params(key,value) VALUES('schema_version','2.5.0')")
        except Exception:
            pass


DDL = [
    # ------------------------------------------------------------ 中心：学生名册
    """CREATE TABLE IF NOT EXISTS sync_students(
        id INTEGER PRIMARY KEY,
        uuid TEXT UNIQUE NOT NULL,
        username TEXT UNIQUE NOT NULL,
        real_name TEXT,
        class_name TEXT NOT NULL DEFAULT '默认班级',
        password_hash TEXT NOT NULL,
        salt TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'ENABLED',
        note TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT
    )""",
    # ------------------------------------------------------------ 中心：学生设备
    """CREATE TABLE IF NOT EXISTS sync_devices(
        id INTEGER PRIMARY KEY,
        device_token TEXT UNIQUE NOT NULL,
        student_uuid TEXT,
        username TEXT,
        real_name TEXT,
        class_name TEXT,
        device_name TEXT,
        last_ip TEXT,
        app_version TEXT,
        local_day_status TEXT,
        local_business_date TEXT,
        last_heartbeat TEXT,
        created_at TEXT NOT NULL,
        revoked INTEGER NOT NULL DEFAULT 0
    )""",
    # ------------------------------------------------------------ 中心：下行命令/布置 feed
    """CREATE TABLE IF NOT EXISTS sync_commands(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        command_id TEXT UNIQUE NOT NULL,
        class_name TEXT NOT NULL DEFAULT 'ALL',
        target_uuid TEXT,
        type TEXT NOT NULL,
        title TEXT,
        payload TEXT,
        issued_by TEXT,
        created_at TEXT NOT NULL,
        expire_at TEXT,
        status TEXT NOT NULL DEFAULT 'ACTIVE'
    )""",
    """CREATE INDEX IF NOT EXISTS idx_sync_commands_class ON sync_commands(class_name, id)""",
    # ------------------------------------------------------------ 中心：命令到达回执
    """CREATE TABLE IF NOT EXISTS sync_command_acks(
        id INTEGER PRIMARY KEY,
        command_id TEXT NOT NULL,
        student_uuid TEXT,
        username TEXT,
        result TEXT,
        acked_at TEXT NOT NULL,
        UNIQUE(command_id, student_uuid)
    )""",
    # ------------------------------------------------------------ 中心：成果记录汇聚（幂等）
    """CREATE TABLE IF NOT EXISTS sync_records(
        id INTEGER PRIMARY KEY,
        event_id TEXT UNIQUE NOT NULL,
        device_token TEXT,
        student_uuid TEXT,
        username TEXT,
        real_name TEXT,
        class_name TEXT,
        record_type TEXT NOT NULL,
        record_key TEXT,
        title TEXT,
        score REAL,
        status TEXT,
        payload TEXT,
        client_ts TEXT,
        received_at TEXT NOT NULL,
        UNIQUE(student_uuid, record_key)
    )""",
    """CREATE INDEX IF NOT EXISTS idx_sync_records_stu ON sync_records(student_uuid, record_type)""",
    """CREATE INDEX IF NOT EXISTS idx_sync_records_cls ON sync_records(class_name, record_type)""",
    # ------------------------------------------------------------ 中心：统一考试会话
    """CREATE TABLE IF NOT EXISTS sync_exam_sessions(
        id INTEGER PRIMARY KEY,
        session_id TEXT UNIQUE NOT NULL,
        command_id TEXT,
        title TEXT NOT NULL,
        quiz_id INTEGER,
        class_name TEXT NOT NULL DEFAULT 'ALL',
        duration_min INTEGER NOT NULL DEFAULT 20,
        start_at TEXT NOT NULL,
        end_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'RUNNING',
        submitted_count INTEGER NOT NULL DEFAULT 0,
        created_by TEXT,
        created_at TEXT NOT NULL
    )""",
    # ============================================================ 学生端
    """CREATE TABLE IF NOT EXISTS sync_config(
        key TEXT PRIMARY KEY,
        value TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS sync_outbox(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id TEXT UNIQUE NOT NULL,
        record_type TEXT NOT NULL,
        record_key TEXT,
        payload TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'PENDING',
        attempts INTEGER NOT NULL DEFAULT 0,
        last_error TEXT,
        created_at TEXT NOT NULL,
        sent_at TEXT
    )""",
    """CREATE INDEX IF NOT EXISTS idx_sync_outbox_status ON sync_outbox(status, id)""",
    """CREATE TABLE IF NOT EXISTS sync_applied(
        command_id TEXT PRIMARY KEY,
        seq INTEGER,
        type TEXT,
        applied_at TEXT NOT NULL,
        result TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS sync_assignments(
        id INTEGER PRIMARY KEY,
        command_id TEXT UNIQUE NOT NULL,
        kind TEXT NOT NULL,
        title TEXT,
        requirement TEXT,
        ref_code TEXT,
        class_name TEXT,
        due_at TEXT,
        payload TEXT,
        received_at TEXT NOT NULL,
        done INTEGER NOT NULL DEFAULT 0,
        done_at TEXT,
        local_score REAL,
        teacher_comment TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS sync_exam_taking(
        session_id TEXT PRIMARY KEY,
        command_id TEXT,
        title TEXT,
        questions TEXT,
        start_at_center TEXT,
        end_at_center TEXT,
        end_at_local TEXT,
        time_offset_sec REAL NOT NULL DEFAULT 0,
        duration_min INTEGER NOT NULL DEFAULT 20,
        status TEXT NOT NULL DEFAULT 'TAKING',
        answers TEXT,
        score REAL,
        total REAL,
        detail TEXT,
        submitted_at TEXT,
        forced INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS sync_grades(
        id INTEGER PRIMARY KEY,
        student_uuid TEXT,
        record_key TEXT,
        title TEXT,
        score REAL,
        comment TEXT,
        graded_by TEXT,
        created_at TEXT NOT NULL,
        UNIQUE(student_uuid, record_key)
    )""",
    """CREATE TABLE IF NOT EXISTS sync_state(
        key TEXT PRIMARY KEY,
        value TEXT
    )""",
]


def migrate_v25(conn):
    # 1) 全部同步表（幂等）
    for ddl in DDL:
        conn.execute(ddl)

    # 2) 业务成果表补增量版本列（只增；旧数据 sync_ver=0 不会被当成变更重复上报）
    for table in UPLOAD_TABLES:
        _add_column(conn, table, 'sync_ver', 'INTEGER NOT NULL DEFAULT 0')
        _add_column(conn, table, 'sync_sent_ver', 'INTEGER NOT NULL DEFAULT 0')

    _write_version(conn)
    try:
        conn.commit()
    except Exception:
        pass
    print('[v2.5] 多机同步与教学强管控迁移完成（sync_* 表 + 成果表增量列）')
    return {'ok': True, 'version': '2.5.0'}


def register(routes):  # 与历史迁移模块保持一致的占位范式；v2.5 路由在 api.py 显式注册
    return routes
