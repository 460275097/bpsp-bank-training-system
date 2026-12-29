# -*- coding: utf-8 -*-
"""EXE 便携版真实运行时验收（不依赖 Python 环境变量、模拟双击、自愈、搬迁与停止）。"""
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE_SRC = os.path.join(ROOT, 'dist', '商业银行综合业务仿真实训平台-v1.6-便携版.exe')
EXE_NAME = '商业银行综合业务仿真实训平台-v1.6-便携版.exe'

results = []


def check(name, cond, extra=''):
    ok = bool(cond)
    results.append((name, ok))
    print(('  [OK] ' if ok else '  [!!] ') + name + ('' if ok else '  -> %s' % (extra,)), flush=True)
    if not ok:
        raise AssertionError('%s failed: %s' % (name, extra))


def pid_alive(pid):
    if not pid:
        return False
    h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
    if not h:
        return False
    try:
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        return code.value == 259  # STILL_ACTIVE
    finally:
        ctypes.windll.kernel32.CloseHandle(h)


def clean_env(**extra):
    env = dict(os.environ)
    for k in ('BPSP_PORT', 'BPSP_DATA_DIR', 'BPSP_INSTANCE_ID', 'BPSP_SHUTDOWN_TOKEN', 'BPSP_SHUTDOWN_FILE'):
        env.pop(k, None)
    env.update(extra)
    if extra.get('BPSP_NO_MSGBOX') is not False:
        env['BPSP_NO_MSGBOX'] = '1'
    return env


def http(path, data=None, base='', cookie=''):
    url = base + path
    body = json.dumps(data).encode('utf-8') if data is not None else None
    r = urllib.request.Request(url, data=body, method='POST' if body is not None else 'GET')
    r.add_header('Content-Type', 'application/json')
    if cookie:
        r.add_header('Cookie', cookie)
    with OPENER.open(r, timeout=60) as resp:
        raw = resp.read()
        return resp.status, json.loads(raw) if raw[:1] in b'{[' else raw, resp.headers.get('Set-Cookie', '')


def login(base, username, password, tenant=''):
    st, r, ck = http('/api/login', {'username': username, 'password': password, 'tenant': tenant}, base)
    cks = [x.split(';')[0] for x in ck.split(',') if 'bpsp_sid' in x]
    return st, r, (cks[0] if cks else '')


def ping(port):
    try:
        st, r, _ = http('/api/ping', base='http://127.0.0.1:%d' % port)
        return r if st == 200 else None
    except Exception:
        return None


def port_busy(port):
    return ping(port) is not None or not _socket_free(port)


def _socket_free(port):
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.settimeout(0.2)
        s.bind(('127.0.0.1', port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def wait_port_free(port, secs=15):
    end = time.time() + secs
    while time.time() < end:
        if _socket_free(port):
            return True
        time.sleep(0.3)
    return _socket_free(port)


def read_state(data_dir):
    with open(os.path.join(data_dir, 'portable_state.json'), encoding='utf-8') as f:
        return json.load(f)


def main():
    assert os.path.isfile(EXE_SRC), 'EXE 不存在: %s' % EXE_SRC
    p8776_before = ping(8776)

    # 1. EXE --direct + 外部 HTTP 黑盒跑 v1.5 专项测试
    print('=== 1. EXE 前台直接模式跑 v1.5 专项 HTTP 黑盒测试 ===', flush=True)
    tmp_ext = tempfile.mkdtemp(prefix='bpsp_ext_')
    ext_port = 8943
    ext_data = os.path.join(tmp_ext, 'ext_data')
    ext_log = open(os.path.join(tmp_ext, 'ext_server.log'), 'w', encoding='utf-8', errors='replace')
    p_ext = subprocess.Popen([EXE_SRC], cwd=tmp_ext,
                             env=clean_env(BPSP_PORT=str(ext_port), BPSP_DATA_DIR=ext_data),
                             stdout=ext_log, stderr=ext_log)
    try:
        ready = False
        for _ in range(120):
            if ping(ext_port):
                ready = True
                break
            time.sleep(0.5)
        check('1.1 EXE 前台模式在隔离数据目录启动就绪', ready)
        env_test = clean_env(BPSP_TEST_BASE='http://127.0.0.1:%d' % ext_port)
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'smoke_test_v15.py')],
                           env=env_test, cwd=ROOT, capture_output=True, text=True, timeout=240)
        last_lines = '\n'.join((r.stdout or '').splitlines()[-5:])
        print(last_lines, flush=True)
        if r.returncode != 0:
            print(r.stderr[-1500:], flush=True)
            ext_log.flush()
            with open(os.path.join(tmp_ext, 'ext_server.log'), encoding='utf-8', errors='replace') as lf:
                print('--- 服务端日志尾部 ---\n' + lf.read()[-2000:], flush=True)
        check('1.2 EXE 外部 HTTP 模式 v1.5 专项测试退出码为 0', r.returncode == 0, last_lines)
    finally:
        subprocess.run(['taskkill', '/F', '/T', '/PID', str(p_ext.pid)], capture_output=True)
        try:
            p_ext.wait(timeout=10)
        except Exception:
            pass
    ext_log.close()
    shutil.rmtree(tmp_ext, ignore_errors=True)

    # 2. 纯便携双击模式（含中文与空格陌生路径，目录内只有 1 个 EXE）
    print('=== 2. 纯便携双击 / 自愈 / 停止 / 搬迁测试 ===', flush=True)
    tmp_root = tempfile.mkdtemp(prefix='bpsp_portable_test_')
    folder1 = os.path.join(tmp_root, 'BPSP 便携测试 目录', '便携 软件')
    os.makedirs(folder1)
    exe = os.path.join(folder1, EXE_NAME)
    shutil.copyfile(EXE_SRC, exe)
    print('测试目录（仅单个 EXE）：%s' % folder1, flush=True)
    data_dir = os.path.join(folder1, 'data')

    try:
        try:
            subprocess.run([exe, '--no-browser'], cwd=folder1, env=clean_env(), timeout=90, check=True)
        except Exception as e:
            lp = os.path.join(data_dir, '启动日志.txt')
            if os.path.exists(lp):
                with open(lp, encoding='utf-8', errors='replace') as lf:
                    print('--- 启动日志 ---\n' + lf.read(), flush=True)
            raise e
        st = read_state(data_dir)
        port, sup_pid, serve_pid = st['port'], st['supervisor_pid'], st['serve_pid']
        print('  运行状态: port=%s supervisor=%s serve=%s' % (port, sup_pid, serve_pid), flush=True)

        info = ping(port)
        check('2.1 双击后本目录服务 1.6.0 在线', bool(info) and info.get('version') == '1.6.0', info)
        if p8776_before:
            check('2.2 8776 被旧版占用时自动顺延端口', port != 8776, 'port=%s' % port)
        check('2.3 数据库生成在 EXE 同级 data 目录', os.path.isfile(os.path.join(data_dir, 'bpsp.db')))
        check('2.4 守护与子服务进程均在运行', pid_alive(sup_pid) and pid_alive(serve_pid))

        # 创建教学环境租户 MOVE1，稍后验证搬迁后仍可访问
        base = 'http://127.0.0.1:%d' % port
        st_a, ra, cookie_a = login(base, 'admin', 'Admin@123')
        st_t, rt, _ckt = http('/api/tenants', {'code': 'MOVE1', 'name': '便携搬迁测试班'}, base, cookie_a)
        check('2.5 新建独立教学环境 MOVE1 成功', st_t == 200, (st_t, rt))

        # 2.6 断言里 serve_pid 是内层进程（重启后变了），改用最新状态核对守护与端口不变即可
        subprocess.run([exe, '--no-browser'], cwd=folder1, env=clean_env(), timeout=90, check=True)
        time.sleep(2)
        st2 = read_state(data_dir)
        check('2.6 再次双击复用原服务（守护与端口不变）',
              st2['supervisor_pid'] == sup_pid and st2['port'] == port and pid_alive(st2['inner_serve_pid']), st2)

        # 模拟子服务崩溃：同时测试 2a 强杀内层真实服务进程、2b 只杀外层包装进程
        old_inner = st.get('inner_serve_pid')
        subprocess.run(['taskkill', '/F', '/PID', str(old_inner or serve_pid)], capture_output=True, timeout=10)
        new_serve, restarted_ok = None, False
        for _ in range(50):
            time.sleep(0.5)
            try:
                s3 = read_state(data_dir)
                cur_inner = s3.get('inner_serve_pid')
                if cur_inner and int(cur_inner) != int(old_inner or 0) and s3.get('serve_pid') != serve_pid:
                    new_serve = int(cur_inner)
                    if ping(port):
                        restarted_ok = True
                        break
            except Exception:
                pass
        check('2.7 强杀服务内层进程后守护自动拉起新服务', restarted_ok and new_serve and pid_alive(new_serve),
              {'old_inner': old_inner, 'new_inner': new_serve})
        check('2.8 守护进程本身保持存活未退出', pid_alive(sup_pid))

        # 再测只杀外层包装进程（portable_state.serve_pid），孤儿内层也应被守护清理后拉起
        s_outer = read_state(data_dir)
        outer_pid, cur_inner2 = s_outer['serve_pid'], s_outer.get('inner_serve_pid')
        subprocess.run(['taskkill', '/F', '/PID', str(outer_pid)], capture_output=True, timeout=10)
        ok_outer_heal = False
        for _ in range(50):
            time.sleep(0.5)
            try:
                s4 = read_state(data_dir)
                if s4.get('serve_pid') != outer_pid and s4.get('inner_serve_pid') and int(s4['inner_serve_pid']) != int(cur_inner2 or 0):
                    if ping(port) and not pid_alive(cur_inner2):
                        ok_outer_heal = True
                        break
            except Exception:
                pass
        check('2.8b 仅强杀外层包装进程时守护清理孤儿并恢复服务', ok_outer_heal)

        # --stop 正常停机（此时 st2 为较早状态，重新读取最新 PID）
        s_now = read_state(data_dir)
        latest_sup = s_now['supervisor_pid']
        subprocess.run([exe, '--stop'], cwd=folder1, env=clean_env(), timeout=30, check=True)
        freed = wait_port_free(port, 15)
        sup_gone = False
        for _ in range(30):
            if not pid_alive(latest_sup):
                sup_gone = True
                break
            time.sleep(0.5)
        check('2.9 --stop 释放服务端口且守护退出', freed and sup_gone,
              {'freed': freed, 'sup_gone': sup_gone})

        # 整个便携目录改名/搬迁（含中文与空格）
        parent2 = os.path.join(tmp_root, '搬迁后的 另一个位置 含空格')
        os.makedirs(parent2)
        folder2 = os.path.join(parent2, 'BPSP 移动后 软件目录')
        # Windows 下刚退出的 EXE 可能被系统/杀软句柄短暂占用，采用先复制再重试删源目录的方式安全搬迁
        moved = False
        for _ in range(30):
            try:
                shutil.copytree(folder1, folder2, dirs_exist_ok=True)
                shutil.rmtree(folder1)
                moved = True
                break
            except (PermissionError, OSError):
                time.sleep(1)
        check('2.10-pre 停止后便携目录完整搬迁成功', moved, folder1)
        exe2 = os.path.join(folder2, EXE_NAME)
        subprocess.run([exe2, '--no-browser'], cwd=folder2, env=clean_env(), timeout=90, check=True)
        st_m = read_state(os.path.join(folder2, 'data'))
        port_m = st_m['port']
        base_m = 'http://127.0.0.1:%d' % port_m
        info_m = ping(port_m)
        check('2.10 整个文件夹搬迁后重新双击启动成功', bool(info_m) and info_m.get('version') == '1.6.0', info_m)
        st_ml, rl, ckl = login(base_m, 'admin', 'Admin@123', tenant='MOVE1')
        check('2.11 搬迁后教学环境 MOVE1 通过相对回退正常登录使用', st_ml == 200 and rl.get('user'), (st_ml, str(rl)[:120]))

        subprocess.run([exe2, '--stop'], cwd=folder2, env=clean_env(), timeout=30, check=True)
        check('2.12 搬迁后再次 --stop 成功释放端口', wait_port_free(port_m, 15))
    finally:
        # 兜底清理本次测试目录下的全部进程（无论测试移动目录到哪一步）
        subprocess.run(['powershell', '-NoProfile', '-Command',
                        "Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like '%s\\*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
                        % tmp_root.replace("'", "''")], capture_output=True, timeout=20)
        time.sleep(1)
        shutil.rmtree(tmp_root, ignore_errors=True)

    ok = sum(1 for _, v in results if v)
    print('\n===== EXE 便携运行时验收：通过 %d / 失败 %d =====' % (ok, len(results) - ok))
    sys.exit(0 if ok == len(results) else 1)


if __name__ == '__main__':
    main()
