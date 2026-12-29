# -*- coding: utf-8 -*-
"""打包 v1.4.2 交付包与源码包（白名单）。"""
import os
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # ...\bpsp
OUT = os.path.dirname(ROOT)  # ...\new-chat

APP = ['__init__.py', 'api.py', 'compliance.py', 'core.py', 'db.py', 'engine.py', 'loan.py',
       'market.py', 'trade.py', 'ops.py', 'teach.py', 'settle.py', 'retail.py', 'classroom.py',
       'reports.py', 'server.py', 'panel_seed.csv',
       'gl.py', 'risk.py', 'tenant.py']
TOOLS = ['smoke_test.py', 'test_exe.py', 'import_panel.py', 'check_data.py', 'pack_v14.py']
WEB = ['app.js', 'index.html', 'style.css']
DOCS = ['使用手册-教师与管理端.md', '使用手册-学生端.md', '验收清单.md', '已知问题.md',
        'v1.3-新增功能说明.md', 'v1.4-新增功能说明.md', 'v1.4-迭代方案与界面布局.md',
        'v1.4.2-稳定运行与自愈说明.md']
ROOTF = ['README.md', 'run_bpsp.py', '启动平台.bat', 'build_exe.bat']
DEPLOY = ['安装守护.bat', '安装守护与自启.ps1', '看护服务.vbs', '说明.txt']


def build(full=True):
    tag = 'BPSP-v1.4.2' if full else 'BPSP-v1.4.2-src'
    name = 'BPSP-交付包-v1.4.2-20261229.zip' if full else 'BPSP-源码包-v1.4.2-20261229.zip'
    dst = os.path.join(OUT, name)
    with zipfile.ZipFile(dst, 'w', zipfile.ZIP_DEFLATED) as z:
        for f in ROOTF:
            z.write(os.path.join(ROOT, f), tag + '/' + f)
        for f in APP:
            z.write(os.path.join(ROOT, 'app', f), tag + '/app/' + f)
        for f in TOOLS:
            z.write(os.path.join(ROOT, 'tools', f), tag + '/tools/' + f)
        for f in WEB:
            z.write(os.path.join(ROOT, 'web', f), tag + '/web/' + f)
        for f in DOCS:
            p = os.path.join(ROOT, '文档', f)
            if os.path.exists(p):
                z.write(p, tag + '/文档/' + f)
        z.write(os.path.join(ROOT, 'app', 'panel_seed.csv'), tag + '/data/panel_seed.csv')
        for f in DEPLOY:
            p = os.path.join(ROOT, '部署工具', f)
            if os.path.exists(p):
                z.write(p, tag + '/部署工具/' + f)
        if full:
            z.write(os.path.join(ROOT, 'data', 'bpsp.db'), tag + '/data/bpsp.db')
            z.write(os.path.join(ROOT, 'dist', '商业银行综合业务仿真实训平台.exe'),
                    tag + '/dist/商业银行综合业务仿真实训平台.exe')
            d = os.path.join(ROOT, 'dist', 'data', 'bpsp.db')
            if os.path.exists(d):
                z.write(d, tag + '/dist/data/bpsp.db')
    print('%s  %.1f MB  (%d 项)' % (name, os.path.getsize(dst) / 1048576,
                                    len(zipfile.ZipFile(dst).namelist())))
    return dst


if __name__ == '__main__':
    build(True)
    build(False)
