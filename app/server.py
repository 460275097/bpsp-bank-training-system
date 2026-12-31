# -*- coding: utf-8 -*-
"""HTTP 服务：静态页面 + JSON API。仅使用标准库。"""
import json
import mimetypes
import os
import socket
import sys
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import core, db
from .api import dispatch
from .core import BizError

if getattr(sys, 'frozen', False):
    ROOT = os.path.dirname(os.path.abspath(sys.executable))
    WEB = os.path.join(getattr(sys, '_MEIPASS', ROOT), 'web')
else:
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    WEB = os.path.join(ROOT, 'web')


class Handler(BaseHTTPRequestHandler):
    server_version = 'BPSP/1.0'
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):
        if os.environ.get('BPSP_VERBOSE'):
            sys.stderr.write('%s - %s\n' % (self.address_string(), fmt % args))

    def _token(self):
        for part in (self.headers.get('Cookie') or '').split(';'):
            k, _, v = part.strip().partition('=')
            if k == 'bpsp_sid':
                return v
        auth = self.headers.get('Authorization') or ''
        if auth.startswith('Bearer '):
            return auth[7:]
        return ''

    def _send(self, status, body, ctype='application/json; charset=utf-8', extra=None, download=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False, default=str)
        data = body.encode('utf-8') if isinstance(body, str) else body
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Connection', 'close')
        self.close_connection = True
        if download:
            self.send_header('Content-Disposition', 'attachment; filename="%s"' % urllib.parse.quote(download))
        for k, v in (extra or []):
            self.send_header(k, v)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(data)

    def _json(self, status, obj):
        self._send(status, obj)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        self._handle('GET')

    def do_POST(self):
        self._handle('POST')

    def _handle(self, method):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if not path.startswith('/api/'):
            return self._static(path)
        query = urllib.parse.parse_qs(parsed.query)
        length = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(length) if length else b''
        body = {}
        if path == '/api/local-shutdown' and method == 'POST':
            expected = os.environ.get('BPSP_SHUTDOWN_TOKEN') or ''
            ok_host = self.client_address[0] in ('127.0.0.1', '::1')
            data0 = {}
            try:
                data0 = json.loads(raw.decode('utf-8')) if raw else {}
            except Exception:
                data0 = {}
            if ok_host and expected and data0.get('token') == expected:
                self._json(200, {'ok': True, 'message': '后台服务正在安全停止'})
                stop_file = os.environ.get('BPSP_SHUTDOWN_FILE')
                if stop_file:
                    try:
                        with open(stop_file, 'w') as f:
                            f.write('stop')
                    except Exception:
                        pass
                threading.Timer(0.25, self.server.shutdown).start()
            else:
                self._json(403, {'error': 'forbidden'})
            return
        if raw:
            ctype = self.headers.get('Content-Type') or ''
            if 'json' in ctype or raw[:1] in (b'{', b'['):
                try:
                    body = json.loads(raw.decode('utf-8'))
                except json.JSONDecodeError:
                    return self._json(400, {'error': '请求体不是合法 JSON', 'code': 'BAD_JSON'})
            else:
                q2 = urllib.parse.parse_qs(raw.decode('utf-8'))
                body = {k: v[0] for k, v in q2.items()}
        token = self._token()
        # 登录与“可选教学环境”列表属于主库（公共演示库），不受当前会话库影响
        main_only = path in ('/api/login', '/api/tenants/public')
        conn = None
        try:
            conn = db.connect(None if main_only else core.db_path_of(token))
            result = dispatch(conn, method, path, query, body or {}, self.client_address[0], token)
            if isinstance(result, tuple):
                text, ctype, filename = result
                self._send(200, text, ctype, download=filename)
            else:
                extra = []
                if isinstance(result, dict) and result.get('token'):
                    extra.append(('Set-Cookie', 'bpsp_sid=%s; Path=/; HttpOnly; SameSite=Lax' % result['token']))
                    result = {k: v for k, v in result.items() if k != 'token'}
                    result['token'] = True
                self._send(200, result, extra=extra)
        except BizError as e:
            try:
                self._json(e.status, {'error': e.message, 'code': e.code})
            except OSError:
                pass
        except Exception as e:  # 服务端异常必须可见，不得静默成功
            import traceback
            traceback.print_exc()
            try:
                self._json(500, {'error': '服务器内部错误：%s' % e, 'code': 'INTERNAL'})
            except OSError:
                pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
            self.close_connection = True

    def _static(self, path):
        if path in ('/', ''):
            path = '/index.html'
        if path == '/favicon.ico':
            return self._send(204, b'', 'image/x-icon')
        safe = os.path.normpath(path.lstrip('/')).replace('\\', '/')
        if safe.startswith('..'):
            return self._json(403, {'error': 'forbidden'})
        full = os.path.join(WEB, safe)
        if not os.path.isfile(full):
            return self._send(404, '404 Not Found', 'text/plain; charset=utf-8')
        ctype = mimetypes.guess_type(full)[0] or 'application/octet-stream'
        if ctype.startswith('text/') or ctype == 'application/javascript':
            ctype += '; charset=utf-8'
        with open(full, 'rb') as f:
            data = f.read()
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(data)


def free_port(start=8776):
    for p in range(start, start + 40):
        with socket.socket() as s:
            if s.connect_ex(('127.0.0.1', p)) != 0:
                return p
    return start


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # Windows 下 SO_REUSEADDR 允许两个进程同时绑定同一活跃端口（会导致请求随机落到旧进程），
    # 因此必须关闭；监听套接字关闭后 Windows 允许立即重新 bind。
    allow_reuse_address = False


def run(port=None, open_browser=True):
    from . import sync_common
    cfg = sync_common.load_config()
    db.init_db()
    try:
        from .voucher_mgmt import migrate_all_tenants
        migrate_all_tenants()
    except Exception:
        pass
    port = port or cfg.get('port') or int(os.environ.get('BPSP_PORT') or free_port())
    host = os.environ.get('BPSP_HOST') or cfg.get('host') or (
        '0.0.0.0' if cfg.get('mode') == sync_common.MODE_CENTER else '127.0.0.1')
    srv = _Server((host, port), Handler)
    local_url = 'http://127.0.0.1:%d/' % port
    lan_ip = sync_common.lan_ip()
    lan_url = 'http://%s:%d/' % (lan_ip, port)
    # 记录本次真实监听端口/局域网地址，供教师端“学生机接入地址”提示使用（避免误显示默认端口）
    os.environ['BPSP_ACTUAL_PORT'] = str(port)
    os.environ['BPSP_ACTUAL_LAN_URL'] = lan_url
    public_url = (os.environ.get('BPSP_PUBLIC_URL') or '').strip().rstrip('/')
    mode_cn = {'standalone': '单机版', 'center': '多机中心（教师机/学校服务器）',
               'student': '学生机（可离线做题·自动同步）'}.get(cfg.get('mode'), '单机版')
    print('=' * 64)
    print(' 商业银行综合业务仿真实训平台 BPSP v2.5 已启动  [%s]' % mode_cn)
    print(' 本机访问: %s' % local_url)
    if cfg.get('mode') == sync_common.MODE_CENTER:
        code = ''
        try:
            c = db.connect(None)
            try:
                from . import sync_center
                code = sync_center.ensure_center(c)
            finally:
                c.close()
        except Exception:
            code = '（登录教师端“多机管控中心”查看）'
        print(' 局域网访问（学生机填写的中心地址）: %s' % lan_url)
        if public_url:
            print(' 对外访问地址（BPSP_PUBLIC_URL，学生机校外填写）: %s' % public_url)
        print(' 班级激活码: %s' % code)
        print(' 提示: 首次监听所有网卡，如弹出 Windows 防火墙提示请点“允许访问”。')
    elif cfg.get('mode') == sync_common.MODE_STUDENT:
        print(' 学生机模式: 未连接中心时可离线做题；在网页“多机同步”里填教师中心地址与激活码。')
    print(' 数据库  : %s' % db.DB_PATH)
    print('=' * 64)
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(local_url)).start()
    # v2.5 学生机/单机启动后台同步代理（未配置中心时自动空转）；中心端不启动学生代理
    if cfg.get('mode') != sync_common.MODE_CENTER:
        try:
            from . import sync_agent
            sync_agent.start_agent()
        except Exception as _e:
            print('同步代理启动跳过：%s' % _e)
    try:
        srv.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print('\n服务已停止')
    finally:
        srv.server_close()


if __name__ == '__main__':
    run()
