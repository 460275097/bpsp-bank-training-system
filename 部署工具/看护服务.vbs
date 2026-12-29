' 看护服务.vbs —— 由“计划任务”每分钟调用一次：
' 检测 http://127.0.0.1:8776/ 是否在运行；不在运行就静默启动平台（不弹黑窗口）。
Option Explicit
Dim fso, sh, here, exePath, cfg, f, http, ok

Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
here = fso.GetParentFolderName(WScript.ScriptFullName)

' 优先读取同目录 exe_path.txt 中登记的程序路径
exePath = ""
cfg = here & "\exe_path.txt"
If fso.FileExists(cfg) Then
  Set f = fso.OpenTextFile(cfg, 1)
  exePath = Trim(f.ReadLine)
  f.Close
End If
If exePath = "" Or Not fso.FileExists(exePath) Then
  exePath = fso.GetParentFolderName(here) & "\dist\商业银行综合业务仿真实训平台.exe"
End If
If Not fso.FileExists(exePath) Then WScript.Quit 0

ok = False
On Error Resume Next
Set http = CreateObject("MSXML2.ServerXMLHTTP.6.0")
http.setTimeouts 800, 800, 1500, 1500
http.open "GET", "http://127.0.0.1:8776/api/ping", False
http.send
If Err.Number = 0 Then
  If http.status = 200 Then ok = True
End If
Err.Clear
On Error GoTo 0

If Not ok Then
  ' 0 = 隐藏窗口， False = 不等待
  sh.CurrentDirectory = fso.GetParentFolderName(exePath)
  sh.Run """" & exePath & """", 0, False
End If
