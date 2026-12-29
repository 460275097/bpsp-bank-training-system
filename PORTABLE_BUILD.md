# BPSP v1.5 便携版打包与测试说明

## 打包（Windows + Python 3.12 + PyInstaller 6.22+）

```powershell
# 1. 生成干净预置模板库（在干净 BPSP_DATA_DIR 下执行 db.init_db()，已生成于 portable_seed/bpsp.db）
#    确认含 42 家银行面板数据、预开户账户 629000000000000001(PRE_OPEN)、定期存单介质映射。

# 2. PyInstaller 单文件无窗口打包
python -m PyInstaller --noconfirm --clean --onefile --noconsole `
  --name "商业银行综合业务仿真实训平台-v1.5-便携版" `
  --add-data "web;web" `
  --add-data "app/panel_seed.csv;app" `
  --add-data "portable_seed;portable_seed" `
  --collect-all app run_bpsp.py
```

## 运行与守护架构（`run_bpsp.py`）
- 双击（无参数）：若同目录实例（按目录哈希 `instance` 与版本 `1.5.0` 匹配）已在线，仅打开浏览器；否则生成随机 token 写入 `data/supervisor.token`，隐藏拉起 `--supervise` 守护，由守护拉起 `--serve` 子服务并等待就绪后打开浏览器。
- 端口：从 8776 起自动顺延选择空闲端口，避免与旧版 1.4.2 冲突；重复双击复用同一守护。
- 守护自愈：每秒检查子进程；退出即自动拉起（最小间隔 1.5 秒）。若仅外层 PyInstaller 包装进程被杀，守护通过 `data/serve_inner.pid` 清理遗留内层进程后再重启，避免端口占用。
- 停止：`--stop` 写 `data/supervisor.stop` 并调用带 token 的 `POST /api/local-shutdown`，子服务优雅退出且守护清理整棵进程树。
- 数据目录：默认 EXE 同级 `data`（不可写时退回 `%LOCALAPPDATA%\BPSP便携版\data`），支持 `BPSP_DATA_DIR` 覆盖。
- 首次启动：`db.init_db()` 自动复制 `_MEIPASS/portable_seed/bpsp.db` 并做幂等迁移；`app/panel_seed.csv` 保证无外部 Excel 时 42 家银行数据仍在。

## 关键坑位记录（维护必读）
1. **PyInstaller `_PYI_*` 环境变量**：单文件 EXE 内部再用 `subprocess.Popen` 启动同一个 EXE 时，必须从子进程环境剥离所有 `_PYI_*` 变量（如 `_PYI_APPLICATION_HOME_DIR`、`_PYI_ARCHIVE_FILE`）并设 `PYINSTALLER_RESET_ENVIRONMENT=1`。否则子进程复用父进程 `_MEI` 临时目录，导致父进程退出时清理目录被占用而永久挂起。`spawn_hidden()` 已处理。
2. **双进程树清理**：PyInstaller `--onefile` 为“外层引导 + 内层 Python”双进程。仅对 Popen 句柄 `terminate()` 会留下内层孤儿进程继续监听端口。`--stop` 与测试脚本均使用 `taskkill /F /T /PID` 清理整棵树，或先 HTTP `/api/local-shutdown` 优雅停机。
3. **Windows 端口复用**：`app/server.py` 中 `_Server.allow_reuse_address = False`。Windows 的 `SO_REUSEADDR` 会允许第二个进程绑定同一活跃端口，造成请求在两个实例间轮询分发。
4. **HTTP 健壮性**：`server.py` 数据库连接在 `try` 内打开，异常一定返回 JSON 错误；响应统一 `Connection: close`，避免 keep-alive 连接复用竞态。
5. **前端 JS 缓存**：修改前端后同步更新 `web/index.html` 中的 `?v=15.0` 版本号。

## 自测脚本
- `python tools/smoke_test.py`（原全量回归，277 项；运行时设干净 `BPSP_DATA_DIR` 隔离数据）
- `python tools/smoke_test_v15.py`（v1.5 凭证管理专项 HTTP 测试，本地 103 项；设 `BPSP_TEST_BASE=http://127.0.0.1:端口` 可对运行中的 EXE 跑外部黑盒）
- `python tools/test_exe.py`（启动 `dist` 下 EXE 前台模式，23 项检查）
- `python tools/test_portable_runtime.py`（真实 EXE 外部黑盒 + 含中文空格路径单文件便携启动、端口顺延、重复双击、杀内层/杀外层自愈、--stop 停机、整目录搬迁与教学环境相对路径恢复，共 15 项）
