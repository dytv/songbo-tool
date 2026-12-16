' 送播工具 无窗口启动器（wscript 运行，不会出现任何命令行黑框）
Option Explicit
Dim fso, sh, dir, py, app
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh  = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
py  = dir & "\python\pythonw.exe"
app = dir & "\送播工具.py"

If Not fso.FileExists(py) Then
  MsgBox "未找到 python\pythonw.exe，绿色版文件不完整，请重新解压整个文件夹。", 16, "送播工具"
  WScript.Quit 1
End If
If Not fso.FileExists(app) Then
  MsgBox "未找到 送播工具.py，绿色版文件不完整，请重新解压整个文件夹。", 16, "送播工具"
  WScript.Quit 1
End If

sh.CurrentDirectory = dir
sh.Run """" & py & """ """ & app & """", 0, False