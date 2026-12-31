# -*- coding: utf-8 -*-
"""商业银行综合业务仿真实训平台 v1.5 便携版入口。

模式说明（兼容无 Python、无管理员权限的 Windows 10/11 便携使用）：
1. 直接双击 EXE（无参数）：
   - 若本便携目录的后台服务已在运行（版本 1.5.0 且 instance 匹配），直接打开浏览器；
   - 否则在 data 目录写令牌/状态文件，分离启动隐藏 --supervise 守护进程，再拉起 --serve 服务并打开浏览器。
   - 关闭浏览器不影响服务；--serve 被异常结束后守护进程 1~3 秒内自动拉起。
2. --serve --port N：前台运行 HTTP 服务子进程（供守护进程托管）。
3. --supervise --port N --token T：隐藏守护循环。
4. --stop：通过令牌调用本机停机接口并写停止文件，守护进程与子服务安全退出。
5. --direct 或设置环境变量 BPSP_PORT：前台直接运行 HTTP 服务（自动化测试/多实例隔离用），不开守护、不开浏览器。
"""
import ctypes
import datetime
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser

FROZEN = bool(getattr(sys, 'frozen', False))


class _NullStream(object):
    def write(self, *a, **k):
        return 0
    def flush(self):
        pass


if sys.stdout is None:
    sys.stdout = _NullStream()
if sys.stderr is None:
    sys.stderr = _NullStream()
EXE_PATH = os.path.abspath(sys.executable if FROZEN else __file__)
BASE = os.path.dirname(EXE_PATH)
if not FROZEN:
    sys.path.insert(0, BASE)
INSTANCE_ID = hashlib.sha256(os.path.normcase(os.path.abspath(BASE)).encode('utf-8')).hexdigest()[:12]
URL_TITLE = '商业银行综合业务仿真实训平台'
VERSION = '2.5.0'
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _writable_dir():
    d = os.path.join(BASE, 'data')
    try:
        os.makedirs(d, exist_ok=True)
        probe = os.path.join(d, '.wtest_%d' % os.getpid())
        with open(probe, 'w') as f:
            f.write('1')
        os.remove(probe)
        return d
    except Exception:
        d = os.path.join(os.environ.get('LOCALAPPDATA') or BASE, 'BPSP便携版', 'data')
        os.makedirs(d, exist_ok=True)
        return d


DATA_DIR = os.environ.get('BPSP_DATA_DIR') or _writable_dir()
os.environ.setdefault('BPSP_DATA_DIR', DATA_DIR)
STATE_PATH = os.path.join(DATA_DIR, 'portable_state.json')
TOKEN_PATH = os.path.join(DATA_DIR, 'supervisor.token')
STOP_PATH = os.path.join(DATA_DIR, 'supervisor.stop')
LOG_PATH = os.path.join(DATA_DIR, '启动日志.txt')
INNER_PID_PATH = os.path.join(DATA_DIR, 'serve_inner.pid')


def _pid_exists(pid):
    try:
        if os.name != 'nt':
            os.kill(int(pid), 0)
            return True
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
            return code.value == 259
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    except Exception:
        return False


def kill_tree(pid):
    """结束指定进程及其子进程树（兼容 PyInstaller onefile 外层引导+内层 Python 双进程）。"""
    if not pid or int(pid) == os.getpid():
        return
    try:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(int(pid))],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=8)
        else:
            import signal
            os.kill(int(pid), signal.SIGKILL)
    except Exception:
        pass


def log(msg):
    line = '[%s] %s' % (datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'), msg)
    try:
        with open(LOG_PATH, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass
    try:
        if sys.stdout is not None:
            print(msg, flush=True)
    except Exception:
        pass


def msgbox(text, title=URL_TITLE, icon=0x40):
    if os.environ.get('BPSP_NO_MSGBOX'):
        log('跳过弹窗提示：' + text.replace('\n', ' | '))
        return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, title, icon)
    except Exception:
        pass


def read_json(path, default=None):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default if default is not None else {}


def write_json(path, obj):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


def port_free(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.settimeout(0.15)
        s.bind(('127.0.0.1', port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def ping(port, timeout=0.8):
    try:
        with OPENER.open('http://127.0.0.1:%d/api/ping' % int(port), timeout=timeout) as r:
            return json.loads(r.read().decode('utf-8'))
    except Exception:
        return None


def open_url(url):
    try:
        if webbrowser.open(url):
            return True
    except Exception:
        pass
    try:
        os.startfile(url)  # type: ignore[attr-defined]
        return True
    except Exception:
        return False


def exe_cmd(extra):
    if FROZEN:
        return [EXE_PATH] + list(extra)
    return [sys.executable, os.path.abspath(__file__)] + list(extra)


def spawn_hidden(extra, env=None, cwd=None):
    # 关键：剥离 PyInstaller 父进程注入的 _PYI_* 解包目录变量，否则派生的子 EXE 会复用父进程
    # 的 _MEI 临时目录，导致父进程退出清理目录被占用而永久挂起。
    child_env = dict(env if env is not None else os.environ)
    for k in list(child_env.keys()):
        if k.startswith('_PYI_'):
            child_env.pop(k, None)
    if FROZEN:
        child_env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    kwargs = {
        'cwd': cwd or BASE,
        'stdin': subprocess.DEVNULL,
        'stdout': subprocess.DEVNULL,
        'stderr': subprocess.DEVNULL,
        'close_fds': True,
        'env': child_env,
    }
    if os.name == 'nt':
        kwargs['creationflags'] = 0x08000000  # CREATE_NO_WINDOW
        kwargs['startupinfo'] = subprocess.STARTUPINFO()
        kwargs['startupinfo'].dwFlags |= subprocess.STARTF_USESHOWWINDOW
    return subprocess.Popen(exe_cmd(extra), **kwargs)


def find_own_service(prefer_port=None):
    candidates = []
    if prefer_port:
        candidates.append(int(prefer_port))
    st = read_json(STATE_PATH)
    if st.get('port') and int(st['port']) not in candidates:
        candidates.append(int(st['port']))
    candidates.extend([p for p in range(8776, 8836) if p not in candidates])
    for p in candidates:
        if port_free(p):
            continue
        info = ping(p, timeout=0.6)
        if info and info.get('version') == VERSION and info.get('instance') == INSTANCE_ID:
            return p
    return None


def pick_free_port(start=8776):
    for p in range(start, start + 80):
        if port_free(p):
            return p
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


# ---------------------------------------------------------------- 子服务 / 守护

def run_serve(port):
    # 写入真实内层 Python 进程 PID，便于守护识别/清理孤儿内层进程
    try:
        with open(INNER_PID_PATH, 'w', encoding='utf-8') as f:
            f.write(str(os.getpid()))
    except Exception:
        pass
    from app.server import run
    run(port=port, open_browser=False)
    return 0


def run_supervise(port, token, open_browser_first=False):
    os.environ['BPSP_PORT'] = str(port)
    os.environ['BPSP_INSTANCE_ID'] = INSTANCE_ID
    # 子进程继承 shutdown 环境，用于 /api/local-shutdown 写停止文件
    env = dict(os.environ)
    env['BPSP_DATA_DIR'] = DATA_DIR
    env['BPSP_PORT'] = str(port)
    env['BPSP_INSTANCE_ID'] = INSTANCE_ID
    env['BPSP_SHUTDOWN_TOKEN'] = token
    env['BPSP_SHUTDOWN_FILE'] = STOP_PATH

    # 清理上次残留停止标记（本次守护显式启动）
    try:
        if os.path.exists(STOP_PATH):
            os.remove(STOP_PATH)
    except Exception:
        pass

    state = {'port': port, 'supervisor_pid': os.getpid(), 'instance': INSTANCE_ID, 'started_at': time.time()}
    write_json(STATE_PATH, state)

    child = None

    def start_child():
        nonlocal child
        log('拉起服务子进程（端口 %d）' % port)
        child = spawn_hidden(['--serve', '--port', str(port)], env=env, cwd=BASE)
        state.update({'serve_pid': child.pid, 'port': port, 'heartbeat': time.time()})
        write_json(STATE_PATH, state)

    def read_inner_pid():
        try:
            with open(INNER_PID_PATH, 'r', encoding='utf-8') as f:
                return int(f.read().strip())
        except Exception:
            return None

    def stop_child():
        nonlocal child
        if child is None:
            return
        try:
            req = urllib.request.Request('http://127.0.0.1:%d/api/local-shutdown' % port,
                                         data=json.dumps({'token': token}).encode('utf-8'),
                                         headers={'Content-Type': 'application/json'}, method='POST')
            OPENER.open(req, timeout=2).read()
        except Exception:
            pass
        deadline = time.time() + 5
        while time.time() < deadline and child.poll() is None:
            time.sleep(0.2)
        # 无论子服务是否退出，均确保整棵进程树和遗留内层进程被清理
        kill_tree(child.pid)
        ip = read_inner_pid()
        if ip and ip != os.getpid():
            kill_tree(ip)
        try:
            if os.path.exists(INNER_PID_PATH):
                os.remove(INNER_PID_PATH)
        except Exception:
            pass
        try:
            child.wait(timeout=3)
        except Exception:
            pass
        child = None

    start_child()
    if open_browser_first:
        url = 'http://127.0.0.1:%d/' % port
        for _ in range(30):
            if os.path.exists(STOP_PATH):
                break
            if ping(port):
                open_url(url)
                break
            time.sleep(0.3)

    restarts = 0
    last_restart = time.time()
    while True:
        if os.path.exists(STOP_PATH):
            log('收到停止标记，守护进程安全退出')
            stop_child()
            return 0
        rc = child.poll() if child is not None else -1
        if rc is not None:
            now = time.time()
            # 防止瞬时崩溃死循环：间隔至少 1.5 秒
            if now - last_restart < 1.5:
                time.sleep(1.5 - (now - last_restart))
            # 若旧内层进程仍活着且占着端口（例如只杀了外层引导进程），先清理再重启
            ip = read_inner_pid()
            if ip and _pid_exists(ip) and not port_free(port):
                kill_tree(ip)
                time.sleep(0.5)
            try:
                if os.path.exists(INNER_PID_PATH):
                    os.remove(INNER_PID_PATH)
            except Exception:
                pass
            restarts += 1
            last_restart = time.time()
            log('服务子进程退出（code=%s），第 %d 次自动拉起' % (rc, restarts))
            state.update({'restarts': restarts})
            write_json(STATE_PATH, state)
            start_child()
        else:
            state['heartbeat'] = time.time()
            state['serve_pid'] = child.pid
            ip = read_inner_pid()
            if ip:
                state['inner_serve_pid'] = ip
            write_json(STATE_PATH, state)
        time.sleep(1.0)


# ---------------------------------------------------------------- 命令行模式

def do_stop():
    st = read_json(STATE_PATH)
    port = int(st.get('port') or 0)
    token = ''
    try:
        with open(TOKEN_PATH, 'r', encoding='utf-8') as f:
            token = f.read().strip()
    except Exception:
        token = os.environ.get('BPSP_SHUTDOWN_TOKEN') or ''
    if not port:
        # 尝试从监听端口找一个属于本目录的服务
        p = find_own_service()
        if not p:
            log('未发现运行中的便携版服务，无需停止')
            return 0
        port = p
    # 写停止标记：即使 HTTP 子服务无响应，守护进程也能看到并退出
    try:
        with open(STOP_PATH, 'w', encoding='utf-8') as f:
            f.write('stop')
    except Exception:
        pass
    if token:
        try:
            req = urllib.request.Request('http://127.0.0.1:%d/api/local-shutdown' % port,
                                         data=json.dumps({'token': token}).encode('utf-8'),
                                         headers={'Content-Type': 'application/json'}, method='POST')
            OPENER.open(req, timeout=3).read()
        except Exception:
            pass
    deadline = time.time() + 8
    while time.time() < deadline:
        if not port_free(port):
            time.sleep(0.3)
        else:
            log('服务已停止（端口 %d 已释放）' % port)
            return 0
    log('警告：端口 %d 在 8 秒后仍未释放，请检查后台进程' % port)
    return 0


def _apply_sync_env(args):
    """v2.5：把多机模式/中心连接参数透传到环境变量；spawn 的 --serve 子进程经 env 继承。"""
    flag_mode = {'--center': 'center', '--student': 'student', '--standalone': 'standalone'}
    for flag, mode in flag_mode.items():
        if flag in args:
            os.environ['BPSP_MODE'] = mode
    value_map = (('--host', 'BPSP_HOST'), ('--center-url', 'BPSP_CENTER_URL'),
                 ('--class-code', 'BPSP_CLASS_CODE'), ('--student-no', 'BPSP_STUDENT_NO'),
                 ('--device-name', 'BPSP_DEVICE_NAME'))
    for flag, env_key in value_map:
        if flag in args:
            i = args.index(flag)
            if i + 1 < len(args) and not args[i + 1].startswith('--'):
                os.environ[env_key] = args[i + 1]


def launcher_main():
    args = list(sys.argv[1:])
    no_browser = '--no-browser' in args
    _apply_sync_env(args)

    if '--stop' in args:
        return do_stop()

    if '--serve' in args:
        port = None
        if '--port' in args:
            port = int(args[args.index('--port') + 1])
        port = port or int(os.environ.get('BPSP_PORT') or 8776)
        log('服务子进程启动（pid=%d, port=%d）' % (os.getpid(), port))
        return run_serve(port)

    if '--supervise' in args:
        port = int(args[args.index('--port') + 1])
        token = args[args.index('--token') + 1]
        return run_supervise(port, token)

    # 测试/多实例兼容：指定 BPSP_PORT 或 --direct 时前台直接运行 HTTP 服务
    if '--direct' in args or os.environ.get('BPSP_PORT'):
        from app.server import run
        port = int(os.environ.get('BPSP_PORT') or 8776)
        if '--port' in args:
            port = int(args[args.index('--port') + 1])
        log('前台直接模式启动（端口 %d）' % port)
        run(port=port, open_browser=False)
        return 0

    log('=' * 56)
    log('商业银行综合业务仿真实训平台 v2.5 便携版启动（instance=%s）' % INSTANCE_ID)
    log('程序目录：%s' % BASE)
    log('数据目录：%s' % DATA_DIR)

    # 已有本便携实例在线：直接打开浏览器
    st = read_json(STATE_PATH)
    existing = find_own_service(st.get('port'))
    if existing:
        url = 'http://127.0.0.1:%d/' % existing
        log('检测到本便携版服务已在运行：%s，直接打开界面' % url)
        if not no_browser:
            open_url(url)
        return 0

    # 启动新的守护进程：默认 8776 被占用自动顺延；显式 --port（如教师中心 8780）时优先使用
    if '--port' in args:
        try:
            port = int(args[args.index('--port') + 1])
            if not port_free(port):
                port = pick_free_port(port)
        except Exception:
            port = pick_free_port(8776)
    else:
        port = pick_free_port(8776)
    token = secrets.token_hex(24)
    with open(TOKEN_PATH, 'w', encoding='utf-8') as f:
        f.write(token)
    try:
        if os.path.exists(STOP_PATH):
            os.remove(STOP_PATH)
    except Exception:
        pass

    p = spawn_hidden(['--supervise', '--port', str(port), '--token', token], cwd=BASE)
    url = 'http://127.0.0.1:%d/' % port
    ok = False
    for _ in range(180):
        if ping(port, timeout=0.5):
            ok = True
            break
        if os.path.exists(STOP_PATH):
            break
        time.sleep(0.25)
    log('守护进程 pid=%d，子服务就绪=%s，地址=%s' % (p.pid, ok, url))
    if not ok:
        msgbox('服务启动超时，请查看日志文件：\n\n%s' % LOG_PATH, icon=0x10)
        return 1
    if not no_browser:
        if not open_url(url):
            msgbox('平台已启动，请在浏览器地址栏输入：\n\n%s' % url)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(launcher_main())
    except KeyboardInterrupt:
        pass
    except Exception:
        err = traceback.format_exc()
        log('未处理异常：\n' + err)
        try:
            msgbox('启动异常：\n\n' + err[-600:], icon=0x10)
        except Exception:
            pass
        sys.exit(1)
