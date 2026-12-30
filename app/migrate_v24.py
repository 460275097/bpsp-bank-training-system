# -*- coding: utf-8 -*-
"""BPSP v2.4 教学考评增强迁移（幂等）。

新增能力（对应《BPSP迭代全案v2》§4.5 题库与考试系统增强）：
- questions：难度 difficulty、答案解析 analysis；
- quizzes：及格线 pass_score、题目乱序 shuffle、考后解析 show_analysis、
  允许补考 allow_makeup、考试方式 exam_mode(ONLINE/UPLOADED/OFFLINE)、整卷文件 paper_file_id；
- quiz_attempts：整卷批阅状态 grade_status(DONE/PENDING)；
- quiz_answers：单题批阅状态 grade_status(AUTO/PENDING/GRADED)、批阅人 grader_id、教师评语 teacher_comment；
- 新表 exam_paper_files：教师上传的整卷文件（Word/PDF/图片/Excel 等）存档。

原则：只新增列/表，不删除、不覆盖任何已有师生数据；所有新增列均带默认值，旧库可平滑升级。
"""
from . import db  # noqa: F401  保持与其他迁移模块一致的导入风格


def _columns(conn, table):
    try:
        return {r[1] for r in conn.execute('PRAGMA table_info(%s)' % table).fetchall()}
    except Exception:
        return set()


def _add_column(conn, table, col, ddl):
    if col not in _columns(conn, table):
        conn.execute('ALTER TABLE %s ADD COLUMN %s %s' % (table, col, ddl))


def _write_version(conn):
    try:
        conn.execute(
            "INSERT INTO params(key,value) VALUES('schema_version','2.4.0') "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value")
    except Exception:
        try:
            conn.execute("INSERT OR REPLACE INTO params(key,value) VALUES('schema_version','2.4.0')")
        except Exception:
            pass


def migrate_v24(conn):
    # 1) 题库：难度 + 解析
    _add_column(conn, 'questions', 'difficulty', "TEXT NOT NULL DEFAULT 'NORMAL'")
    _add_column(conn, 'questions', 'analysis', 'TEXT')

    # 2) 测验/考试：考试设置与整卷关联
    quiz_cols = [
        ('pass_score', "REAL NOT NULL DEFAULT 60"),
        ('shuffle', "INTEGER NOT NULL DEFAULT 0"),
        ('show_analysis', "INTEGER NOT NULL DEFAULT 1"),
        ('allow_makeup', "INTEGER NOT NULL DEFAULT 1"),
        ('exam_mode', "TEXT NOT NULL DEFAULT 'ONLINE'"),
        ('paper_file_id', "INTEGER"),
    ]
    for col, ddl in quiz_cols:
        _add_column(conn, 'quizzes', col, ddl)

    # 3) 答卷：整卷批阅状态
    _add_column(conn, 'quiz_attempts', 'grade_status', "TEXT NOT NULL DEFAULT 'DONE'")

    # 4) 作答明细：主观题批阅留痕
    ans_cols = [
        ('grade_status', "TEXT NOT NULL DEFAULT 'AUTO'"),
        ('grader_id', 'INTEGER'),
        ('teacher_comment', 'TEXT'),
    ]
    for col, ddl in ans_cols:
        _add_column(conn, 'quiz_answers', col, ddl)

    # 5) 整卷文件存档表（文件本体放 data/uploads/exam_papers，库存相对路径，便携迁移不丢）
    conn.execute('''CREATE TABLE IF NOT EXISTS exam_paper_files(
        id INTEGER PRIMARY KEY,
        quiz_id INTEGER,
        original_name TEXT NOT NULL,
        stored_path TEXT NOT NULL,
        ext TEXT,
        size_bytes INTEGER DEFAULT 0,
        mime TEXT,
        uploaded_by INTEGER,
        created_at TEXT NOT NULL
    )''')

    # 6) v2.4 P0 柜面新业务中心：统一业务单 + 流转事件 + 缴费类目目录
    conn.execute('''CREATE TABLE IF NOT EXISTS p0_orders(
        id INTEGER PRIMARY KEY,
        order_no TEXT UNIQUE NOT NULL,
        biz_type TEXT NOT NULL,
        sub_type TEXT,
        customer_id INTEGER,
        account_id INTEGER,
        amount_fen INTEGER NOT NULL DEFAULT 0,
        fee_fen INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'PENDING',
        title TEXT,
        payload TEXT,
        result TEXT,
        operator_id INTEGER,
        operator_name TEXT,
        branch_id INTEGER,
        business_date TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT,
        closed_at TEXT
    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS p0_events(
        id INTEGER PRIMARY KEY,
        order_id INTEGER NOT NULL,
        action TEXT,
        from_status TEXT,
        to_status TEXT,
        note TEXT,
        operator_id INTEGER,
        operator_name TEXT,
        created_at TEXT NOT NULL
    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS biller_catalog(
        id INTEGER PRIMARY KEY,
        code TEXT UNIQUE NOT NULL,
        category TEXT,
        name TEXT NOT NULL,
        payee_account TEXT,
        fee_fen INTEGER NOT NULL DEFAULT 0,
        enabled INTEGER NOT NULL DEFAULT 1,
        sort INTEGER NOT NULL DEFAULT 0,
        created_at TEXT
    )''')

    # 6.1) 缴费类目目录随迁移播种 10 条（幂等）
    try:
        from .p0_v24 import _ensure_catalog
        _ensure_catalog(conn)
    except Exception as exc:
        print('[v2.4] 缴费类目播种失败：%s' % exc)

    # 7) v2.4 教学内容：E31-E36 任务 / 12 情景 / 第17-26章 / 新题 / 开课包（幂等补种）
    try:
        from . import content_v24
        content_v24.install(conn)
    except Exception as exc:  # 内容补种失败不应阻断表结构迁移
        print('[v2.4] 教学内容补种失败：%s' % exc)

    _write_version(conn)
    try:
        conn.commit()
    except Exception:
        pass
    print('[v2.4] 迁移完成（考试增强 + P0柜面新业务7项 + 教学内容）')
    return {'ok': True, 'version': '2.4.0'}


def register(routes):  # 与 v17-v21 挂载范式保持一致；v2.4 路由在 api.py 显式注册
    return routes
