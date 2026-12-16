# 构建 Windows 绿色版（Win7 可用）

目标：一个解压即用、不写注册表、不依赖本机 Python/ffmpeg 的目录。

## 组成

| 目录 | 内容 | 来源 |
|---|---|---|
| `python\` | Python 3.8.10（64 位，含 tkinter） | python.org 官方安装包，安装到临时目录后整目录拷出 |
| `ffmpeg\bin\` | ffmpeg.exe / ffprobe.exe 7.1.1 essentials | gyan.dev / GyanD/codexffmpeg |
| 根目录 | 送播工具.py、broadcast_conform.py、规范\ | 本仓库 |
| 启动送播工具.exe | 无窗口启动器 | `launcher\launcher.c` 编译产物 |

## 为什么是这两个版本

- **Python 3.8.10**：Windows 7 支持的最后一个 Python 版本。3.9+ 起官方不再支持 Win7。
- **ffmpeg 7.1.1 essentials**：gyan 的 full 构建链接了仅 Win10 才有的系统 DLL，在 Win7 上无法启动；essentials 静态构建可用，且已包含本项目需要的 `mpeg2video`、`pcm_s16le`、`mxf` 封装、`ebur128`/`blackdetect`/`silencedetect` 滤镜。

## 步骤

1. 装 Python 3.8.10 到临时目录（不装 pip、不加 PATH）：

```powershell
.\python-3.8.10-amd64.exe /quiet InstallAllUsers=0 TargetDir="$env:TEMP\py38" `
  Include_tcltk=1 Include_pip=0 Include_test=0 Include_doc=0 Include_launcher=0 `
  AssociateFiles=0 Shortcuts=0 PrependPath=0 CompileAll=0
```

2. 把 `%TEMP%\py38` 整个拷成包里的 `python\`，删掉 `Tools\`、`include\`、`Lib\test\`、`Lib\idlelib\`、`Lib\lib2to3\`、`Lib\ensurepip\` 以减小体积。
3. 解压 ffmpeg essentials，把 `bin\ffmpeg.exe`、`bin\ffprobe.exe` 放到包里的 `ffmpeg\bin\`，`LICENSE` 放 `ffmpeg\LICENSE.txt`。
4. 拷入本仓库的 `送播工具.py`、`broadcast_conform.py`、`规范\`。
5. 编译启动器（TinyCC，5 KB、GUI 子系统、无额外依赖）：

```powershell
tcc -I"tcc\include\winapi" -I"tcc\include" -o "启动送播工具.exe" `
  launcher\launcher.c tcc\lib\kernel32.def tcc\lib\user32.def -Wl,-subsystem=windows
```

6. 放入 `启动送播工具（备用）.vbs`、`排查用-命令行启动.bat`、`使用说明.txt`。
7. 打包：`Compress-Archive -LiteralPath 送播工具_绿色版 -DestinationPath 送播工具_绿色版.zip`。

## 验证清单

```powershell
# 用包内 Python 跑回归
.\python\python.exe 送播工具.py --selftest
.\python\python.exe 送播工具.py --cli 样片.mxf --spec 规范\播出50M码流.json
.\python\python.exe broadcast_conform.py convert 样片.mp4 -o out.mxf --spec 规范\播出50M码流.json -t 3
```

界面自检应输出 `selftest ok 1200x860 spec: 播出50M码流`；3 秒试转应 17 项全 PASS。

## 32 位 Win7

本包为 64 位构建。若需 32 位，替换为 Python 3.8.10 win32 版与 ffmpeg win32 essentials，并用 32 位 TCC（`i386-win32-tcc.exe`）重新编译启动器，其余不变。
