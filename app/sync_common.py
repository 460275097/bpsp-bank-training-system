# -*- coding: utf-8 -*-
"""BPSP v2.5 多机同步：公共常量、运行模式配置、标准库 HTTP/网络小工具。

不依赖任何第三方库，教师机 EXE、学校服务器 Python、学生机 EXE 共用。
配置优先级：启动参数/环境变量 > data/bpsp_config.json > 内置默认值。
"""
import json
import os
import secrets
import socket
import urllib.error
import urllib.request

DEFAULT_STUDENT_PASSWORD = '12345678'

MODE_STANDALONE = 'standalone'   # 现状：双击即用，单机库，不连中心
MODE_CENTER = 'center'           # 中心：教师机 EXE 或学校服务器，教师网页管控 + 汇聚 + 设备 API
MODE_STUDENT = 'student'         # 学生机：完整本地服务可离线做题，后台代理连中心双向同步

CONFIG_FILENAME = 'bpsp_config.json'

# 学生机增量上行的成果表（表名 -> 汇聚记录类型）；表不存在时自动跳过
UPLOAD_TABLES = {
    'task_assignments': 'task_assignment',
    'quiz_attempts': 'quiz_attempt',
    'scenario_runs': 'scenario_run',
    'practical_reports': 'practical_report',
    'p0_orders': 'p0_order',
    'transactions': 'transaction',
}

# 随主记录组装的子表（子表外键列 -> 父记录类型）
CHILD_TABLES = {
    'quiz_answers': ('attempt_id', 'quiz_attempts'),
    'p0_events': ('order_id', 'p0_orders'),
}

# 轮询节奏（秒）
PULL_INTERVAL = 5          # 在线时拉取管控/布置
PUSH_INTERVAL = 5          # 上行成果
HEARTBEAT_INTERVAL = 15    # 设备心跳
ONLINE_WINDOW_SEC = 90     # 中心判定设备在线的心跳窗口


def data_dir():
    from . import db
    return db.DATA_DIR


def config_path():
    return os.path.join(data_dir(), CONFIG_FILENAME)


def default_config():
    return {
        'mode': MODE_STANDALONE,
        'host': '127.0.0.1',
        'port': None,
        'center_url': '',
        'class_code': '',
        'student_no': '',
        'device_name': '',
        'device_token': '',
        'student_uuid': '',
        'username': '',
        'real_name': '',
        'auto_start_agent': True,
    }


def load_config():
    cfg = default_config()
    try:
        p = config_path()
        if os.path.isfile(p):
            with open(p, 'r', encoding='utf-8') as f:
                saved = json.load(f) or {}
            if isinstance(saved, dict):
                cfg.update(saved)
    except Exception:
        pass
    # 启动参数经 run_bpsp.py 写入环境变量，优先级最高（便于 bat / 服务器 systemd 覆盖）
    env_map = {
        'BPSP_MODE': 'mode',
        'BPSP_HOST': 'host',
        'BPSP_PORT': 'port',
        'BPSP_CENTER_URL': 'center_url',
        'BPSP_CLASS_CODE': 'class_code',
        'BPSP_STUDENT_NO': 'student_no',
        'BPSP_DEVICE_NAME': 'device_name',
        'BPSP_DEVICE_TOKEN': 'device_token',
        'BPSP_STUDENT_UUID': 'student_uuid',
    }
    for ek, ck in env_map.items():
        v = os.environ.get(ek)
        if v not in (None, ''):
            if ck == 'port' and str(v).isdigit():
                cfg[ck] = int(v)
            else:
                cfg[ck] = v
    cfg['mode'] = str(cfg.get('mode') or MODE_STANDALONE).lower()
    if cfg['mode'] not in (MODE_STANDALONE, MODE_CENTER, MODE_STUDENT):
        cfg['mode'] = MODE_STANDALONE
    if not cfg.get('host'):
        cfg['host'] = '0.0.0.0' if cfg['mode'] == MODE_CENTER else '127.0.0.1'
    return cfg


def save_config(patch):
    """合并写入 data/bpsp_config.json，返回最新配置。"""
    p = config_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    cur = {}
    try:
        if os.path.isfile(p):
            with open(p, 'r', encoding='utf-8') as f:
                cur = json.load(f) or {}
    except Exception:
        cur = {}
    cur.update(patch or {})
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(cur, f, ensure_ascii=False, indent=2)
    return cur


def gen_activate_code(n=8):
    """生成易读激活码（去除 0/O/1/I 等易混字符）。"""
    alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
    return ''.join(secrets.choice(alphabet) for _ in range(n))


def gen_token(n=32):
    return secrets.token_urlsafe(n)


def lan_ip():
    """尽量取得本机局域网 IPv4（不实际对外发包，UDP connect 仅用于选路）。"""
    ip = '127.0.0.1'
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('8.8.8.8', 80))
        ip = s.getsockname()[0]
    except Exception:
        try:
            ip = socket.gethostbyname(socket.gethostname())
        except Exception:
            pass
    finally:
        try:
            s.close()
        except Exception:
            pass
    return ip


def norm_base(url):
    return (url or '').strip().rstrip('/')


def http_json(method, url, token=None, payload=None, timeout=12, headers=None):
    """标准库 JSON HTTP 客户端。返回 (http_status, obj)；网络不可达时 status=0。"""
    data = None
    h = {'Accept': 'application/json'}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        h['Content-Type'] = 'application/json; charset=utf-8'
    if token:
        h['Authorization'] = 'Bearer ' + token
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=data, headers=h, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8')
            return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = ''
        try:
            raw = e.read().decode('utf-8')
        except Exception:
            pass
        try:
            obj = json.loads(raw) if raw else {}
        except Exception:
            obj = {'error': raw or ('HTTP %s' % e.code), 'code': 'HTTP_ERROR'}
        if isinstance(obj, dict):
            obj.setdefault('http_status', e.code)
        return e.code, obj
    except Exception as e:
        return 0, {'error': '无法连接中心服务器：%s' % e, 'code': 'CONNECT_FAILED'}


def row_dict(row):
    return dict(row) if row is not None else None
