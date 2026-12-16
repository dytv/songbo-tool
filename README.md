# 送播工具（songbo-tool）

**中文 | [English](README.en.md)**

面向电视台播出岗位的**送播格式转换 + 技审**工具：把任何格式的视频文件转成台内送播标准（MXF / MPEG-2 422P@HL / 1080i50 / A1、A2 双单声道 PCM），并按同一套标准对已有文件做技术审查，列出不符合项、给出是否符合播出标准的结论。

图形界面基于 tkinter，转换与检测引擎调用 ffmpeg。提供 Windows 免安装（绿色）发行包，支持 Windows 7 / 10 / 11 64 位。

![界面](screenshots/界面-绿色版.png)

## 功能

- **① 格式转换**：任意格式 → 送播格式。支持单文件与整目录批量，转完自动出逐项校验单。
- **② 文件检查（技审）**：按送播规范逐项核对，输出「符合 / 不符合」结论与整改建议，可导出报告。
- **两套规范**：`播出50M码流`、`播出25M码流`，除视频码率外参数完全一致。
- **启动默认**：单文件模式、不开启深度检测。
- 全中文界面，运行时不弹命令行黑框。

### 台内送播标准

| 项目 | 规格 |
|---|---|
| 封装 | MXF OP1a，起始时间码 00:00:00:00 |
| 视频编码 | MPEG-2，4:2:2 Profile@High Level（422P@HL） |
| 分辨率 / 帧率 | 1920×1080 / 25 fps |
| 扫描 | 隔行（interlaced），上场优先 TFF |
| 像素格式 | yuv422p，色彩矩阵 bt709 |
| 码率 | 播出50M码流：CBR 50 Mbps；播出25M码流：CBR 25 Mbps |
| GOP | 13 帧，2 个 B 帧，I 帧间隔恒定 |
| 音频 | **A1、A2 两路各自独立的单声道**，PCM 16 bit / 48 kHz（不是一路立体声） |

> 技审判定码率时看区间：实测视频码率落在 **25～50 Mbps** 之间即判符合，不要求等于 50 或 25；转换仍按所选规范分别编成 50M / 25M。

![技审](screenshots/界面-技审.png)

## 快速使用

**绿色版（推荐）**：从 [Releases](https://github.com/dytv/songbo-tool/releases/latest) 下载 `songbo-tool-v1.0.4-win64-green.zip`，解压到任意目录，双击 `启动送播工具.exe`。不需要安装 Python、ffmpeg 或任何运行库，不需要管理员权限。

**Windows 7 / Server 2008 R2 请注意**：这类老系统的资源管理器对 ZIP 里的中文文件名（UTF-8 标志）支持不好，可能报“压缩文件夹无效”。上面 v1.0.3 的包已经改成 GBK 文件名编码，双击即可正常解压；如果你的系统连“压缩文件夹”功能都没有（Server 2008 默认未安装），装个 [7-Zip](https://www.7-zip.org/) 解压即可，或者直接把解压好的整个 `送播工具_绿色版` 文件夹拷到机器上运行。英文系统或非中文区域设置的机器请改用 `songbo-tool-v1.0.4-win64-green-utf8.zip`（文件名按 UTF-8 存，内容完全相同）。

### 打不开 / 双击没反应怎么查

启动器是原生小程序，只依赖系统 DLL，它会把启动过程写进同目录的 `启动日志.txt`；启动失败会弹窗给出退出码和日志末尾。按这三步排查：

1. **弹“本机缺少通用 C 运行库 (UCRT)”**：Win7 / Server 2008 R2 缺少系统补丁 KB2999226。绿色包里已经带了这个补丁：`系统补丁\KB2999226-Windows6.1-x64.msu`（微软官方签名），双击装上、重启，之后程序照旧绿色运行。也可以推 KB2999226 或 `vc_redist.x64.exe`。Windows 10/11 自带，不会遇到。
2. **弹“缺少 python 运行文件 / 主程序文件”**：压缩包没解压完整，重新完整解压整个文件夹。
3. **仍然没反应**：双击 `排查用-命令行启动.bat`，它会开一个命令窗口，依次打印 Python 版本、ffmpeg 版本和完整报错，按任意键关闭。把它截图发出来即可定位。

另外确认两点：系统必须是 **64 位**（本包为 64 位构建，32 位系统无法运行）；不要只把 exe 单独拷出来，必须带着同目录的 `python\` 和 `ffmpeg\` 一起。

**从源码运行**：

```bash
# Python 3.8+（Win7 上最高用 3.8），系统里需有 ffmpeg / ffprobe
python 送播工具.py
```

程序会优先使用同目录下的 `ffmpeg\bin\ffmpeg.exe`，其次 `C:\ffmpeg\bin`、`/usr/local/bin` 等常见位置，最后查 PATH。

## 命令行（批处理用）

```bash
# 读码流信息
python broadcast_conform.py probe 片子.mxf

# 转 50M
python broadcast_conform.py convert 片子.mp4 -o 输出.mxf --spec 规范/播出50M码流.json

# 转 25M，整目录批量
python broadcast_conform.py convert D:\待转 --outdir D:\已转 --spec 规范/播出25M码流.json

# 技审
python 送播工具.py --cli 片子.mxf --spec 规范/播出50M码流.json

# 以已有成片为金标准反推规范
python broadcast_conform.py learn 参考成片.mxf -o 规范/自定义.json
```

## 目录结构

```
送播工具.py            主程序：① 格式转换 ② 文件检查（技审）
broadcast_conform.py   引擎：probe / learn / convert / verify，可独立命令行使用
规范/                  播出规范 JSON（播出50M码流、播出25M码流）
规范/其他规范/         备用规范（H.264、标清、TS），界面下拉默认不显示
launcher/              无窗口启动器源码（C，TinyCC 编译）+ 备用 VBS / BAT
docs/使用说明.txt      随包使用说明
legacy/                早期拆分版（转换器、技审器），保留备查
```

## 规范文件

规范就是一份 JSON，改数值即可，无需改程序：

```json
{
  "container": { "format": "mxf", "ext": ".mxf", "timecode": "00:00:00:00" },
  "video": {
    "codec": "mpeg2video", "profile_level": "422P@HL",
    "width": 1920, "height": 1080, "fps": 25,
    "scan": "interlaced", "field_order": "tt", "pix_fmt": "yuv422p",
    "bit_rate": 50000000, "bit_rate_range": [25000000, 50000000],
    "gop": 13, "bf": 2, "colorspace": "bt709"
  },
  "audio": {
    "codec": "pcm_s16le", "sample_rate": 48000, "bits": 16,
    "tracks": [{ "channels": 1, "layout": "mono", "name": "A1" },
               { "channels": 1, "layout": "mono", "name": "A2" }]
  }
}
```

- `bit_rate`：转码目标码率
- `bit_rate_range`：技审可接受区间；不写则按 `bit_rate` ±10% 判定
- `audio.tracks`：几路音轨；源文件音轨数不足时程序会按声道拆分成 A1/A2

## 实现要点（踩过的坑）

- 隔行编码必须 `-flags +ildct+ilme` 配合滤镜 `setfield=tff`，否则输出被识别为逐行或场序错。
- 恒定 GOP13 需要组合 `-g 13 -sc_threshold 1000000000 -force_key_frames "expr:gte(n,n_forced*13)"`，只给 `-g` 会少一帧。
- `mxf_d10` 封装不接受通用 mpeg2video（frame size 不匹配），必须用通用 `mxf`。
- 双单声道不能都用 `0:a:0`，否则 A1/A2 同信号；需逐路映射，或 `asplit` 后按声道拆分。
- Windows 下无控制台程序（pythonw）spawn ffmpeg 会闪黑框，所有子进程都要带 `CREATE_NO_WINDOW`。

## 构建绿色包

见 [docs/BUILD.md](docs/BUILD.md)。

## 许可

MIT，见 [LICENSE](LICENSE)。发行包内附 ffmpeg（GPL/LGPL）与 Python（PSF 许可），转发时请保留各自的许可文件。

## 说明

规范参数取自一台实际送播成片的反推结果，不同电视台的播出系统标准可能不同，使用前请用自己的成片核对，或直接改 `规范/*.json`。
