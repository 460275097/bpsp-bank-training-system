# -*- coding: utf-8 -*-
"""v1.4 教学环境（租户）：每个教学班一个独立数据库文件，数据完全隔离。"""
import os
import re

from . import db
from .core import BizError, audit, require


def _safe_code(code):
    code = (code or '').strip().upper()
    if not re.match(r'^[A-Z0-9_\-]{2,20}$', code):
        raise BizError('环境编码只能使用字母、数字、下划线或短横线（2–20 位）', 'BAD_CODE')
    return code


def tenant_dir():
    return os.path.join(db.DATA_DIR, 'tenants')


def db_file(code):
    return os.path.join(tenant_dir(), '%s.db' % code)


def list_tenants(conn):
    rows = conn.execute('SELECT * FROM tenants ORDER BY id').fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['exists'] = os.path.exists(r['db_path'])
        try:
            c2 = db.connect(r['db_path'])
            try:
                d['students'] = c2.execute('SELECT COUNT(*) FROM enrollments').fetchone()[0]
                d['classes'] = c2.execute('SELECT COUNT(*) FROM classes').fetchone()[0]
                d['accounts'] = c2.execute('SELECT COUNT(*) FROM accounts').fetchone()[0]
                d['txns'] = c2.execute('SELECT COUNT(*) FROM transactions').fetchone()[0]
            finally:
                c2.close()
        except Exception:
            d['students'] = d['classes'] = d['accounts'] = d['txns'] = 0
        items.append(d)
    return {'items': items, 'total': len(items), 'data_dir': tenant_dir()}


def create_tenant(conn, user, data):
    require(conn, user, 'tenant.manage')
    code = _safe_code(data.get('code'))
    name = (data.get('name') or '').strip()
    if not name:
        raise BizError('请填写教学环境名称')
    exists = conn.execute('SELECT id FROM tenants WHERE code=?', (code,)).fetchone()
    if exists:
        raise BizError('环境编码已存在：%s' % code, 'TENANT_EXISTS')
    path = db_file(code)
    if os.path.exists(path):
        raise BizError('目标数据库文件已存在，请换一个环境编码', 'TENANT_FILE_EXISTS')
    # 建一个全新的种子库（与公共演示库结构、演示数据一致）
    db.init_db(force=True, path=path)
    cur = conn.execute('INSERT INTO tenants(code,name,db_path,class_code,status,created_at) VALUES(?,?,?,?,?,?)',
                       (code, name, path, data.get('class_code'), 'ENABLED', db.now()))
    audit(conn, user, 'TENANT_CREATE', 'tenant:%s' % code, name)
    return {'id': cur.lastrowid, 'code': code, 'name': name, 'db_path': path}


def resolve(conn, code):
    """按环境编码返回数据库路径；空=公共演示库（返回 None）。支持便携目录整体搬迁后的相对回退。"""
    code = (code or '').strip().upper()
    if not code or code in ('PUBLIC', 'DEFAULT', 'MAIN'):
        return None, None
    r = conn.execute('SELECT * FROM tenants WHERE code=?', (code,)).fetchone()
    if not r:
        raise BizError('教学环境不存在：%s' % code, 'NO_TENANT', 404)
    if r['status'] != 'ENABLED':
        raise BizError('教学环境已停用', 'TENANT_DISABLED', 403)
    p = r['db_path']
    if not os.path.exists(p):
        p = os.path.join(tenant_dir(), '%s.db' % code)
    if not os.path.exists(p):
        raise BizError('教学环境数据库文件缺失，请联系管理员', 'TENANT_MISSING', 500)
    return p, dict(r)


def toggle(conn, user, tid):
    require(conn, user, 'tenant.manage')
    r = conn.execute('SELECT * FROM tenants WHERE id=?', (tid,)).fetchone()
    if not r:
        raise BizError('教学环境不存在', 'NO_TENANT', 404)
    st = 'DISABLED' if r['status'] == 'ENABLED' else 'ENABLED'
    conn.execute('UPDATE tenants SET status=? WHERE id=?', (st, tid))
    return {'id': tid, 'status': st}
