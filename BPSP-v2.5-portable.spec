# -*- mode: python ; coding: utf-8 -*-
# BPSP v2.5.0 便携版打包规格（外层资产名统一 ASCII；窗口/产品名仍为中文）。
# 与 v2.4 spec 相同：整目录 web 静态资源（含 sync_v25.js）+ app 包 collect_all
# （自动收录 sync_common/sync_center/sync_agent/migrate_v25 等新模块）
# + 种子 CSV + portable_seed。手册与 docs 不打进 EXE，由便携 zip 外层与源码包交付。
from PyInstaller.utils.hooks import collect_all

datas = [('web', 'web'),
         ('app/panel_seed.csv', 'app'),
         ('app/control_seed.csv', 'app'),
         ('portable_seed', 'portable_seed')]
binaries = []
hiddenimports = []
tmp_ret = collect_all('app')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['run_bpsp.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='BPSP-v2.5-portable',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
