# 安装守护与自启（PowerShell）
# 作用：
#   1) 桌面建立“商业银行综合业务仿真实训平台”快捷方式（双击即用，不再出现黑窗口）
#   2) 开机（登录）后自动在后台启动服务
#   3) 每分钟巡检一次：服务被关闭/崩溃会自动重新拉起，浏览器页面会自动恢复
# 使用：右键本文件 → 使用 PowerShell 运行；或双击“安装守护.bat”

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

# --- 定位 EXE（同目录 exe_path.txt 优先，否则向上一层找 dist）---
$exe = $null
$cfg = Join-Path $here 'exe_path.txt'
if (Test-Path $cfg) { $exe = (Get-Content $cfg -Encoding UTF8 | Select-Object -First 1).Trim() }
if (-not $exe -or -not (Test-Path $exe)) {
    $cand = Join-Path (Split-Path -Parent $here) 'dist\商业银行综合业务仿真实训平台.exe'
    if (Test-Path $cand) { $exe = $cand } else { $exe = $null }
}
if (-not $exe) {
    Write-Host '未找到 EXE，请把本工具放到程序目录下（与 dist 同级），或在 exe_path.txt 中写明程序完整路径。' -ForegroundColor Red
    exit 1
}
$exe = (Resolve-Path $exe).Path
$exeDir = Split-Path -Parent $exe
Set-Content -Path $cfg -Value $exe -Encoding UTF8
Write-Host "程序路径：$exe"

# --- 1. 桌面快捷方式 ---
$ws = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath('Desktop')
$lnk = Join-Path $desktop '商业银行综合业务仿真实训平台.lnk'
$s = $ws.CreateShortcut($lnk)
$s.TargetPath = $exe
$s.WorkingDirectory = $exeDir
$s.Description = '商业银行综合业务仿真实训平台（教学模拟）'
$s.Save()
Write-Host "已创建桌面快捷方式：$lnk"

# --- 2. 登录后自动启动（启动文件夹快捷方式，静默）---
$startup = [Environment]::GetFolderPath('Startup')
$lnk2 = Join-Path $startup '商业银行综合业务仿真实训平台.lnk'
$s2 = $ws.CreateShortcut($lnk2)
$s2.TargetPath = $exe
$s2.WorkingDirectory = $exeDir
$s2.WindowStyle = 7
$s2.Description = '登录 Windows 后自动启动实训平台服务'
$s2.Save()
Write-Host "已加入开机自启：$lnk2"

# --- 3. 计划任务：每分钟巡检并自动拉起 ---
$vbs = Join-Path $here '看护服务.vbs'
$taskName = 'BPSP服务守护'
$old = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
& schtasks /Delete /TN $taskName /F 2>&1 | Out-Null
$tr = 'wscript.exe "' + $vbs + '"'
& schtasks /Create /TN $taskName /SC MINUTE /MO 1 /TR $tr /F 2>&1 | Out-Null
$ErrorActionPreference = $old
Write-Host "已创建计划任务：$taskName（每分钟巡检，服务停止后 1 分钟内自动恢复）"

# --- 4. 立即启动一次（如果还没在跑）---
try {
    $r = Invoke-WebRequest 'http://127.0.0.1:8776/api/ping' -UseBasicParsing -TimeoutSec 3
    Write-Host "服务已在运行（HTTP $($r.StatusCode)）"
} catch {
    Write-Host '服务未运行，立即在后台启动…'
    Start-Process -FilePath $exe -WorkingDirectory $exeDir
    Start-Sleep -Seconds 4
}

Write-Host ''
Write-Host '安装完成：' -ForegroundColor Green
Write-Host '  · 访问地址 http://127.0.0.1:8776/'
Write-Host '  · 关闭浏览器不影响服务；服务被结束也不用管，1 分钟内自动恢复，页面会自动刷新'
Write-Host '  · 如要彻底停用：任务计划程序里禁用“BPSP服务守护”，并删除启动文件夹中的快捷方式'
if ($env:BPSP_NO_PAUSE -ne '1') { pause }
