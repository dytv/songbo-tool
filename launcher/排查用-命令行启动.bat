@echo off
setlocal
cd /d "%~dp0"
if not exist "python\pythonw.exe" (
  echo [错误] 未找到 python\pythonw.exe，绿色版文件不完整，请重新解压整个文件夹。
  pause
  exit /b 1
)
if not exist "ffmpeg\bin\ffmpeg.exe" (
  echo [错误] 未找到 ffmpeg\bin\ffmpeg.exe，绿色版文件不完整，请重新解压整个文件夹。
  pause
  exit /b 1
)
start "" "python\pythonw.exe" "送播工具.py"
exit /b 0