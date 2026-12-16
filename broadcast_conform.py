#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
broadcast_conform.py —— 电视播出送播格式统一转换工具（ffmpeg 后端）

四个子命令：
  probe    读取任意视频文件的容器 / 视频 / 音频码流参数，打印中文报表
  learn    以"已通过送播的样片"为金标准，反向生成规范文件 spec.json
  convert  把任意格式的源文件转换成规范文件定义的送播格式（支持批量）
  verify   转换后逐项比对，输出 PASS / FAIL 校验单

依赖：ffmpeg / ffprobe（默认 C:\\ffmpeg\\bin，可用 --ffmpeg 或环境变量 FFMPEG_HOME 指定）

常用示例：
  python broadcast_conform.py probe 片源.mp4
  python broadcast_conform.py learn 台里已通过的样片.mxf -o spec.json
  python broadcast_conform.py convert 片源.mp4 -o 成片.mxf                 # 用默认高清规范
  python broadcast_conform.py convert 片源.mp4 -o 成片.mxf --spec spec.json # 用金标准规范
  python broadcast_conform.py convert ./送播目录 --preset hd-xdcam-422 --outdir ./送播
  python broadcast_conform.py verify 成片.mxf --spec spec.json
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

# ----------------------------------------------------------------------------
# 0. 基础工具
# ----------------------------------------------------------------------------

VIDEO_EXT = {".mp4", ".mov", ".mxf", ".avi", ".mkv", ".ts", ".m2ts", ".mts",
             ".wmv", ".flv", ".mpg", ".mpeg", ".m4v", ".webm", ".dv", ".vob",
             ".r3d", ".braw", ".mxf", ".gxf", ".lxf", ".insv", ".264", ".h264",
             ".hevc", ".mkv", ".ogv", ".asf", ".3gp", ".f4v"}


def setup_stdio() -> None:
    """让 Windows 控制台能正常输出中文。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def find_bin(name: str) -> str:
    """定位 ffmpeg / ffprobe。优先用程序自己目录里的 ffmpeg（绿色版）。"""
    home = os.environ.get("FFMPEG_HOME")
    if home:
        cand = Path(home) / (name + (".exe" if os.name == "nt" else ""))
        if cand.exists():
            return str(cand)
    here = Path(__file__).resolve().parent
    for base in (here / "ffmpeg" / "bin", here / "ffmpeg", here / "bin",
                 Path(r"C:\ffmpeg\bin"), Path("/usr/local/bin"),
                 Path("/opt/homebrew/bin"), Path("/usr/bin")):
        cand = base / (name + (".exe" if os.name == "nt" else ""))
        if cand.exists():
            return str(cand)
    found = shutil.which(name)
    if found:
        return found
    die(f"找不到 {name}：请把 ffmpeg 放在本程序目录的 ffmpeg\\bin 下，"
        f"或放到 C:\\ffmpeg\\bin，或设置环境变量 FFMPEG_HOME。")


def die(msg: str, code: int = 2) -> None:
    print(f"[错误] {msg}", file=sys.stderr)
    raise SystemExit(code)


def human_size(n) -> str:
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "-"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024


def human_bitrate(bps) -> str:
    try:
        bps = float(bps)
    except (TypeError, ValueError):
        return "-"
    if bps >= 1_000_000:
        return f"{bps/1_000_000:.2f} Mbps"
    if bps >= 1000:
        return f"{bps/1000:.0f} kbps"
    return f"{int(bps)} bps"


def human_duration(sec) -> str:
    try:
        sec = float(sec)
    except (TypeError, ValueError):
        return "-"
    h = int(sec // 3600)
    m = int(sec % 3600 // 60)
    s = sec - h * 3600 - m * 60
    return f"{h:02d}:{m:02d}:{s:06.3f}"


def detect_gop(path: str, max_frames: int = 60) -> tuple[int | None, int | None]:
    """从码流前若干帧的图像类型推断 GOP 长度与 B 帧数。"""
    cmd = [find_bin("ffprobe"), "-v", "error", "-select_streams", "v:0",
           "-read_intervals", f"%+#{max_frames}",
           "-show_entries", "frame=pict_type", "-of", "csv=p=0", path]
    p = run(cmd)
    types = [ln.strip().strip(",") for ln in p.stdout.decode("utf-8", "replace").splitlines()
             if ln.strip()]
    idx = [i for i, t in enumerate(types) if t.startswith("I")]
    gop = (idx[1] - idx[0]) if len(idx) >= 2 else None
    bf = None
    if idx:
        bf = 0
        for t in types[idx[0] + 1:idx[1] if len(idx) >= 2 else len(types)]:
            if t.startswith("B"):
                bf += 1
            elif t.startswith("P"):
                break
    return gop, bf


# 在 pythonw 下调用 ffmpeg 时不要弹出黑色控制台窗口
NO_WINDOW_FLAG = 0x08000000 if os.name == "nt" else 0


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    kw.setdefault("creationflags", NO_WINDOW_FLAG)
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)


# ----------------------------------------------------------------------------
# 1. probe —— 读码流
# ----------------------------------------------------------------------------

def ffprobe_json(path: str, extra: list[str] | None = None) -> dict:
    cmd = [find_bin("ffprobe"), "-v", "error", "-print_format", "json",
           "-show_format", "-show_streams"]
    if extra:
        cmd += extra
    cmd += ["-i", path]
    p = run(cmd)
    if p.returncode != 0:
        die(f"ffprobe 读取失败：{path}\n{p.stderr.decode('utf-8', 'replace')[:800]}")
    return json.loads(p.stdout.decode("utf-8", "replace") or "{}")


def frac_to_float(s: str) -> float:
    try:
        if not s or "/" not in s:
            return float(s)
        a, b = s.split("/")
        b = float(b)
        return float(a) / b if b else 0.0
    except (ValueError, ZeroDivisionError):
        return 0.0


def scan_type(stream: dict) -> str:
    """由 field_order 与帧率判断扫描方式。"""
    fo = (stream.get("field_order") or "progressive").lower()
    if fo in ("tt", "bb", "tb", "bt"):
        return "interlaced"
    return "progressive"


def field_order_cn(fo: str) -> str:
    fo = (fo or "").lower()
    return {"tt": "上场优先 (TFF)", "bb": "下场优先 (BFF)",
            "tb": "上场优先 (TFF)", "bt": "下场优先 (BFF)",
            "progressive": "逐行", "unknown": "未知"}.get(fo, fo or "未知")


def chroma_cn(pix_fmt: str | None) -> str:
    pf = pix_fmt or ""
    for sub, label in (("420", "4:2:0"), ("422", "4:2:2"), ("444", "4:4:4"),
                       ("411", "4:1:1"), ("mono", "单色")):
        if sub in pf:
            depth = ""
            for d in ("10", "12", "16"):
                if pf.endswith(d + "le") or pf.endswith(d + "be"):
                    depth = f" {d}bit"
                    break
            return label + depth
    return "-"


def safe_int(v, default: int = 0) -> int:
    try:
        s = str(v).strip()
        if not s or s in ("-", "N/A", "None"):
            return default
        return int(float(s))
    except (TypeError, ValueError):
        return default


def bit_depth(stream: dict) -> str:
    for key in ("bits_per_raw_sample", "bits_per_sample"):
        v = stream.get(key)
        if v and str(v) not in ("0", "N/A"):
            return str(v)
    # 编码器未标注时按像素格式推断（MPEG-2/H.264 8bit 码流不写这个字段）
    pf = (stream.get("pix_fmt") or "").lower()
    for d in ("16", "12", "10"):
        if pf.endswith(d + "le") or pf.endswith(d + "be"):
            return d
    if pf:
        return "8"
    return "-"


def mpeg2_class(stream: dict) -> str:
    """把 MPEG-2 的 profile/level 归一成 422P@HL / 422P@ML 这类通用叫法。"""
    if (stream.get("codec_name") or "") != "mpeg2video":
        return ""
    pf = (stream.get("pix_fmt") or "").lower()
    h = safe_int(stream.get("height"))
    lvl = safe_int(stream.get("level"))
    if "422" in pf:
        if lvl >= 4 or h > 576:
            return "422P@HL"
        return "422P@ML"
    if h > 576:
        return "MP@HL"
    return "MP@ML"


def probe_report(path: str) -> dict:
    """打印中文码流报表，返回原始 probe 字典。"""
    info = ffprobe_json(path)
    fmt = info.get("format", {})
    streams = info.get("streams", [])
    vs = [s for s in streams if s.get("codec_type") == "video"
          and not s.get("disposition", {}).get("attached_pic")]
    aus = [s for s in streams if s.get("codec_type") == "audio"]

    print("=" * 68)
    print(f"文件：{Path(path).name}")
    print(f"路径：{path}")
    print("=" * 68)
    print(f"容器格式   : {fmt.get('format_long_name', '-')}  [{fmt.get('format_name', '-')}]")
    print(f"文件大小   : {human_size(fmt.get('size'))}")
    print(f"总时长     : {human_duration(fmt.get('duration'))}")
    print(f"整体码率   : {human_bitrate(fmt.get('bit_rate'))}")
    print(f"流数量     : 视频 {len(vs)} 路 / 音频 {len(aus)} 路")

    for s in vs:
        w, h = s.get("width"), s.get("height")
        r_fps = frac_to_float(s.get("r_frame_rate", "0/1"))
        avg = frac_to_float(s.get("avg_frame_rate", "0/1"))
        fps = avg if avg > 0 else r_fps
        scan = scan_type(s)
        print("\n--- 视频流 #%s ---" % s.get("index"))
        mc = mpeg2_class(s)
        print(f"  编码          : {s.get('codec_name')} ({s.get('profile') or '-'})"
              f"  level {s.get('level') or '-'}{('  → ' + mc) if mc else ''}")
        print(f"  分辨率        : {w} x {h}   SAR {s.get('sample_aspect_ratio')}  DAR {s.get('display_aspect_ratio')}")
        if scan == "interlaced":
            print(f"  帧率          : {fps:.3f} 帧/秒（{fps*2:.0f} 场/秒）")
        else:
            print(f"  帧率          : {fps:.3f} fps")
        print(f"  扫描 / 场序   : {scan} / {field_order_cn(s.get('field_order'))}")
        print(f"  像素格式      : {s.get('pix_fmt')}  位深 {bit_depth(s)} bit  色度 {chroma_cn(s.get('pix_fmt'))}")
        print(f"  色彩          : primaries={s.get('color_primaries') or '-'} transfer={s.get('color_transfer') or '-'} "
              f"matrix={s.get('color_space') or '-'} range={s.get('color_range') or '-'}")
        print(f"  视频码率      : {human_bitrate(s.get('bit_rate'))}")
        gop = s.get("nb_frames")
        print(f"  总帧数        : {gop if gop not in (None, 'N/A') else '-'}")
        print(f"  编码器        : {s.get('tags', {}).get('encoder', '-')}")

    for s in aus:
        ch = safe_int(s.get("channels"))
        layout = s.get("channel_layout") or ("mono" if ch == 1 else
                                            "stereo" if ch == 2 else f"{ch}ch")
        print("\n--- 音频流 #%s%s---" % (s.get("index"),
              (f" [{s.get('tags', {}).get('track_name')}] ") if s.get("tags", {}).get("track_name") else " "))
        print(f"  编码          : {s.get('codec_name')} ({s.get('profile') or '-'})")
        print(f"  采样率        : {s.get('sample_rate')} Hz")
        print(f"  声道          : {ch} 声道 ({layout})")
        print(f"  位深          : {s.get('bits_per_sample') or bit_depth(s)} bit")
        print(f"  音频码率      : {human_bitrate(s.get('bit_rate'))}")
        print(f"  时长          : {human_duration(s.get('duration'))}")

    others = [s for s in streams if s.get("codec_type") not in ("video", "audio")]
    if others:
        print("\n--- 其他流 ---")
        for s in others:
            print(f"  #{s.get('index')} {s.get('codec_type')} / {s.get('codec_name')}")

    print("\n" + "=" * 68)
    return info


# ----------------------------------------------------------------------------
# 2. 规范（spec）定义
# ----------------------------------------------------------------------------

# 内置预设：国内电视台常见送播规范
PRESETS: dict[str, dict] = {
    # 高清 · XDCAM HD422 50Mbps（按台内成片校准：双单声道 A1/A2、GOP13、TC 00:00:00:00）
    "hd-xdcam-422": {
        "name": "高清 XDCAM HD422 50Mbps 1080/50i MXF（台内标准）",
        "container": {"format": "mxf", "ext": ".mxf", "timecode": "00:00:00:00", "write_tmcd": True},
        "video": {
            "codec": "mpeg2video", "profile": "4:2:2", "profile_level": "422P@HL",
            "width": 1920, "height": 1080, "fps": 25, "scan": "interlaced",
            "field_order": "tt", "pix_fmt": "yuv422p", "bit_rate": 50000000,
            "vbr": False, "gop": 13, "bf": 2, "intra_dc_precision": 2,
            "colorspace": "bt709", "color_primaries": "bt709", "color_trc": "bt709",
            "range": "tv", "sar": "1:1", "dar": "16:9",
        },
        "audio": {"codec": "pcm_s16le", "sample_rate": 48000, "bits": 16,
                  "channels": 2, "channel_layout": "stereo",
                  "tracks": [{"channels": 1, "layout": "mono", "name": "A1"},
                             {"channels": 1, "layout": "mono", "name": "A2"}],
                  "loudness": None},
    },
    # 高清 · H.264 4:2:2 50Mbps 1080/50i MXF（部分台网 / 新媒体送播）
    "hd-avc422": {
        "name": "高清 H.264 High4:2:2 50Mbps 1080/50i MXF",
        "container": {"format": "mxf", "ext": ".mxf", "timecode": "00:00:00:00", "write_tmcd": True},
        "video": {
            "codec": "libx264", "profile": "High 4:2:2", "profile_level": "High422",
            "width": 1920, "height": 1080, "fps": 25, "scan": "interlaced",
            "field_order": "tt", "pix_fmt": "yuv422p", "bit_rate": 50000000,
            "vbr": False, "gop": 25, "bf": 2, "x264_preset": "medium",
            "colorspace": "bt709", "color_primaries": "bt709", "color_trc": "bt709",
            "range": "tv", "sar": "1:1", "dar": "16:9",
        },
        "audio": {"codec": "pcm_s24le", "sample_rate": 48000, "bits": 24,
                  "channels": 2, "channel_layout": "stereo", "loudness": None},
    },
    # 高清 · 播出 TS 流 188 字节包（送播到硬盘播控 / 备播库）
    "hd-h264-ts": {
        "name": "高清 H.264 20Mbps 1080/50i MPEG-TS",
        "container": {"format": "mpegts", "ext": ".ts", "timecode": None, "write_tmcd": False},
        "video": {
            "codec": "libx264", "profile": "High", "profile_level": "High",
            "width": 1920, "height": 1080, "fps": 25, "scan": "interlaced",
            "field_order": "tt", "pix_fmt": "yuv420p", "bit_rate": 20000000,
            "vbr": True, "max_rate": 20000000, "buf_size": 8000000, "gop": 25, "bf": 2,
            "x264_preset": "medium",
            "colorspace": "bt709", "color_primaries": "bt709", "color_trc": "bt709",
            "range": "tv", "sar": "1:1", "dar": "16:9",
        },
        "audio": {"codec": "aac", "sample_rate": 48000, "bits": None,
                  "channels": 2, "channel_layout": "stereo", "bit_rate": 256000,
                  "loudness": None},
    },
    # 标清 · 50Mbps MPEG-2 422P@ML 720x576/50i MXF（老系统送播）
    "sd-mpeg2-50": {
        "name": "标清 MPEG-2 422P@ML 50Mbps 720/576 50i MXF",
        "container": {"format": "mxf", "ext": ".mxf", "timecode": "00:00:00:00", "write_tmcd": True},
        "video": {
            "codec": "mpeg2video", "profile": "4:2:2", "profile_level": "422P@ML",
            "width": 720, "height": 576, "fps": 25, "scan": "interlaced",
            "field_order": "tt", "pix_fmt": "yuv422p", "bit_rate": 50000000,
            "vbr": False, "gop": 12, "bf": 2, "intra_dc_precision": 2,
            "colorspace": "bt470bg", "color_primaries": "bt470bg", "color_trc": "bt709",
            "range": "tv", "sar": "16:15", "dar": "16:9",
        },
        "audio": {"codec": "pcm_s24le", "sample_rate": 48000, "bits": 24,
                  "channels": 2, "channel_layout": "stereo", "loudness": None},
    },
}

DEFAULT_PRESET = "hd-xdcam-422"

# 送播校验表：字段 —— 允许误差
BITRATE_TOL = 0.10          # 视频码率容差 ±10%
DURATION_TOL = 0.5          # 时长容差 ±0.5 秒


def load_spec(spec_path: str | None, preset: str | None) -> dict:
    if spec_path:
        p = Path(spec_path)
        if not p.exists():
            die(f"规范文件不存在：{spec_path}")
        spec = json.loads(p.read_text(encoding="utf-8"))
        spec.setdefault("audio", {})
        spec.setdefault("container", {})
        return spec
    key = preset or DEFAULT_PRESET
    if key not in PRESETS:
        die(f"未知预设 {key}，可用：{', '.join(PRESETS)}")
    return json.loads(json.dumps(PRESETS[key]))


# ----------------------------------------------------------------------------
# 3. learn —— 从金标准样片反推规范
# ----------------------------------------------------------------------------

def learn_spec(path: str) -> dict:
    """把一份'已通过送播'的样片读成规范：以它的实际参数作为目标。"""
    info = probe_report(path)
    fmt = info.get("format", {})
    vs = [s for s in info.get("streams", []) if s.get("codec_type") == "video"
          and not s.get("disposition", {}).get("attached_pic")]
    aus = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    if not vs:
        die("该文件没有视频流，不能作为送播样片。")
    v = vs[0]
    a = aus[0] if aus else {}

    spec = {
        "name": f"由样片推导：{Path(path).name}",
        "source_sample": str(Path(path).resolve()),
        "container": {
            "format": (fmt.get("format_name") or "").split(",")[0],
            "ext": Path(path).suffix.lower(),
            "timecode": "00:00:00:00",
            "write_tmcd": True,
        },
        "video": {
            "codec": v.get("codec_name"),
            "profile": v.get("profile"),
            "profile_level": None,
            "width": v.get("width"),
            "height": v.get("height"),
            "fps": frac_to_float(v.get("avg_frame_rate") or v.get("r_frame_rate")),
            "scan": scan_type(v),
            "field_order": (v.get("field_order") or "progressive").lower(),
            "pix_fmt": v.get("pix_fmt"),
            "bit_rate": int(float(v.get("bit_rate") or 0)) or None,
            "vbr": False,
            "gop": None,
            "bf": v.get("has_b_frames"),
            "colorspace": v.get("color_space"),
            "color_primaries": v.get("color_primaries"),
            "color_trc": v.get("color_transfer"),
            "range": v.get("color_range"),
            "sar": v.get("sample_aspect_ratio") or "1:1",
            "dar": v.get("display_aspect_ratio"),
        },
        "audio": {
            "codec": a.get("codec_name"),
            "sample_rate": int(a.get("sample_rate") or 48000),
            "bits": int(a.get("bits_per_sample") or 0) or None,
            "channels": sum(int(x.get("channels") or 0) for x in aus) if aus else None,
            "channel_layout": a.get("channel_layout"),
            "bit_rate": int(float(a.get("bit_rate") or 0)) or None,
            "loudness": None,
        },
    }
    # 多路独立音轨（如 A1/A2 双单声道）单独记下来
    if len(aus) > 1:
        spec["audio"]["tracks"] = [
            {"channels": int(x.get("channels") or 1),
             "layout": x.get("channel_layout") or "mono",
             "name": (x.get("tags", {}) or {}).get("track_name") or f"A{i+1}"}
            for i, x in enumerate(aus)
        ]
    # 补齐无法从容器直接读出的编码参数
    pf = (spec["video"]["pix_fmt"] or "").lower()
    if spec["video"]["codec"] in ("h264", "hevc"):
        if "422" in pf:
            spec["video"]["profile_level"] = "High422"
        elif "10" in pf:
            spec["video"]["profile_level"] = "High10"
        elif (spec["video"]["profile"] or "").lower().startswith("main"):
            spec["video"]["profile_level"] = "Main"
        else:
            spec["video"]["profile_level"] = "High"
    elif spec["video"]["codec"] == "mpeg2video":
        spec["video"]["profile_level"] = "422P@HL" if (spec["video"]["height"] or 0) > 576 else "422P@ML"
    if not spec["video"]["bit_rate"]:
        # 部分容器（如 TS）不写视频码率，用"整体码率 - 音频码率"推算
        try:
            total = float(fmt.get("bit_rate") or 0)
            audio_sum = sum(float(x.get("bit_rate") or 0) for x in aus)
            if total and total > audio_sum:
                spec["video"]["bit_rate"] = int(total - audio_sum)
        except (TypeError, ValueError):
            pass
    if not spec["video"]["gop"]:
        gop, bf = detect_gop(path)
        if gop:
            spec["video"]["gop"] = gop
            if bf is not None:
                spec["video"]["bf"] = bf
        else:
            spec["video"]["gop"] = 1 if (v.get("has_b_frames") == 0 and (v.get("codec_name") == "mpeg2video")) else 12
    if spec["video"]["colorspace"] is None:
        spec["video"]["colorspace"] = "bt709" if (spec["video"]["height"] or 0) >= 720 else "bt470bg"
    for k in ("color_primaries", "color_trc"):
        if not spec["video"][k]:
            spec["video"][k] = spec["video"]["colorspace"]
    if not spec["video"]["range"]:
        spec["video"]["range"] = "tv"
    return spec


# ----------------------------------------------------------------------------
# 4. convert —— 转换
# ----------------------------------------------------------------------------

def pick_streams(info: dict) -> tuple[dict | None, dict | None]:
    vs = [s for s in info.get("streams", []) if s.get("codec_type") == "video"
          and not s.get("disposition", {}).get("attached_pic")]
    aus = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    return (vs[0] if vs else None), (aus[0] if aus else None)


def build_video_filter(src: dict, spec: dict, opts) -> str:
    """根据源与目标差异拼装滤镜链。"""
    tv = spec["video"]
    W, H = int(tv["width"]), int(tv["height"])
    chain: list[str] = []

    src_fps = frac_to_float(src.get("avg_frame_rate") or src.get("r_frame_rate"))
    if not src_fps:
        src_fps = frac_to_float(src.get("r_frame_rate"))
    tgt_fps = float(tv.get("fps") or 25)

    # --- 尺寸 + 色彩矩阵一次做完（默认等比缩放加黑边，送播不允许变形） ---
    cs = tv.get("colorspace") or ("bt709" if H >= 720 else "bt470bg")
    in_cs = src.get("color_space") or "auto"
    in_rng = "pc" if src.get("color_range") == "pc" else "tv"
    col = f":in_range={in_rng}:out_range=tv:in_color_matrix={in_cs}:out_color_matrix={cs}"
    fit = getattr(opts, "fit", "pad")
    if fit == "crop":
        chain.append(f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos{col}")
        chain.append(f"crop={W}:{H}")
    elif fit == "stretch":
        chain.append(f"scale={W}:{H}:flags=lanczos{col}")
    else:
        chain.append(f"scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos{col}")
        chain.append(f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black")
    chain.append("setsar=1")

    # --- 帧率 / 扫描方式 ---
    src_scan = scan_type(src)
    tgt_scan = tv.get("scan", "interlaced")
    src_fo = (src.get("field_order") or "progressive").lower()
    tgt_fo = tv.get("field_order", "tt")

    if tgt_scan == "interlaced":
        if src_scan == "progressive":
            if src_fps >= 2 * tgt_fps - 0.01:            # 50p/60p → 25 帧 50 场
                chain.append("tinterlace=mode=interleave_top")
                chain.append("fps=%g" % tgt_fps)
            else:                                        # 25p → PsF（帧内上下场同源）
                chain.append("fps=%g" % tgt_fps)
            chain.append("setfield=tff" if tgt_fo in ("tt", "tb") else "setfield=bff")
        else:
            if abs(src_fps - tgt_fps) > 0.01:
                chain.append("fps=%g" % tgt_fps)
            if src_fo != tgt_fo:
                chain.append("setfield=tff" if tgt_fo in ("tt", "tb") else "setfield=bff")
    else:
        if src_scan == "interlaced":
            chain.append("yadif=mode=send_frame:parity=auto:deint=interlaced")
        if abs(src_fps - tgt_fps) > 0.01:
            chain.append("fps=%g" % tgt_fps)
        chain.append("setfield=prog")

    chain.append("format=%s" % tv["pix_fmt"])
    return ",".join(chain)


def build_audio_filter(spec: dict, opts, has_audio: bool) -> str | None:
    ta = spec.get("audio") or {}
    if not ta.get("codec"):
        return None
    parts: list[str] = []
    loud = getattr(opts, "loudnorm", None) or ta.get("loudness")
    if loud:
        parts.append(f"loudnorm=I={loud}:TP=-1.0:LRA=11:print_format=none")
    parts.append(f"aresample={int(ta.get('sample_rate') or 48000)}")
    return ",".join(parts) if parts else None


def build_cmd(src_path: str, dst_path: str, spec: dict, opts) -> list[str]:
    info = ffprobe_json(src_path)
    v, a = pick_streams(info)
    if not v:
        die(f"{src_path} 没有视频流，无法送播。")
    tv, ta = spec["video"], spec.get("audio") or {}
    cont = spec.get("container") or {}
    venc = encoder_name(tv["codec"])

    cmd = [find_bin("ffmpeg"), "-hide_banner", "-nostdin", "-y"]
    if getattr(opts, "ss", None):
        cmd += ["-ss", str(opts.ss)]
    cmd += ["-i", src_path]
    need_silence = ta.get("codec") and not a
    if need_silence:                                  # 无音轨 → 补静音，避免送播判废
        cmd += ["-f", "lavfi", "-i",
                f"anullsrc=r={int(ta.get('sample_rate') or 48000)}:cl={'mono' if int(ta.get('channels') or 2)==1 else 'stereo'}"]
    if getattr(opts, "t", None):
        cmd += ["-t", str(opts.t)]

    # ---------- 视频 ----------
    cmd += ["-map", "0:v:0",
            "-vf", build_video_filter(v, spec, opts),
            "-c:v", venc,
            "-pix_fmt", tv["pix_fmt"],
            "-r", "%g" % float(tv.get("fps") or 25)]

    # 场序：编码器需要 interlace 标志位
    if tv.get("scan") == "interlaced":
        cmd += ["-flags", "+ildct+ilme"]

    br = int(tv.get("bit_rate") or 0)
    if venc == "mpeg2video":
        if br:
            cmd += ["-b:v", str(br)]
            if not tv.get("vbr"):
                cmd += ["-minrate", str(br), "-maxrate", str(br)]
            else:
                cmd += ["-maxrate", str(int(tv.get("max_rate") or br))]
        if tv.get("buf_size"):
            cmd += ["-bufsize", str(int(tv["buf_size"]))]
        elif br:
            cmd += ["-bufsize", str(br // 3)]        # 约 0.33s，符合 CBR 缓冲要求
        cmd += ["-g", str(int(tv.get("gop") or 12)),
                "-bf", str(int(tv.get("bf") or 0)),
                "-sc_threshold", "1000000000"]      # 关掉场景切换插 I 帧，保证 GOP 定长
        if tv.get("intra_dc_precision") is not None:
            cmd += ["-intra_dc_precision", str(int(tv["intra_dc_precision"]))]
        if (tv.get("dar") or "") == "16:9" and int(tv["height"]) <= 576:
            cmd += ["-aspect", "16:9"]
    elif venc in ("libx264", "libx265"):
        prof = (tv.get("profile_level") or "high").lower()
        if "422" in prof:
            cmd += ["-profile:v", "high422"]
        elif "10" in prof and "high" in prof:
            cmd += ["-profile:v", "high10"]
        elif prof.startswith("high"):
            cmd += ["-profile:v", "high"]
        elif prof.startswith("main"):
            cmd += ["-profile:v", "main"]
        if br:
            cmd += ["-b:v", str(br)]
        if tv.get("vbr"):
            cmd += ["-maxrate", str(int(tv.get("max_rate") or br or 0)),
                    "-bufsize", str(int(tv.get("buf_size") or (br or 0) * 2))]
        else:
            if br:
                cmd += ["-minrate", str(br), "-maxrate", str(br),
                        "-bufsize", str(br)]
        # x264 参数只能出现一次，合并书写
        xp: list[str] = []
        if not tv.get("vbr") and br:
            xp += ["nal-hrd=cbr", "force-cfr=1", "filler=1"]   # 恒定码率，空包补足
        if tv.get("gop"):
            xp.append("scenecut=0")                            # GOP 定长
        if tv.get("scan") == "interlaced":
            xp.append("tff=1" if tv.get("field_order", "tt") in ("tt", "tb") else "bff=1")
        if xp:
            cmd += ["-x264-params" if venc == "libx264" else "-x265-params", ":".join(xp)]
        cmd += ["-g", str(int(tv.get("gop") or 25)),
                "-bf", str(int(tv.get("bf") or 0)),
                "-preset", tv.get("x264_preset", "medium")]

    # 定长 GOP：用强制关键帧表达式锁死 I 帧位置（pod 编码器实际 GOP 会比 -g 少 1，不可依赖）
    gop_n = int(tv.get("gop") or 0)
    if gop_n > 0:
        cmd += ["-force_key_frames", f"expr:gte(n,n_forced*{gop_n})"]

    # 色彩标记（写进码流，播控/质检才能识别）
    if tv.get("colorspace"):
        cmd += ["-colorspace", tv["colorspace"]]
    if tv.get("color_primaries"):
        cmd += ["-color_primaries", tv["color_primaries"]]
    if tv.get("color_trc"):
        cmd += ["-color_trc", tv["color_trc"]]
    cmd += ["-color_range", tv.get("range") or "tv"]

    # ---------- 音频 ----------
    if ta.get("codec"):
        sr = int(ta.get("sample_rate") or 48000)
        tracks = ta.get("tracks") or []
        ai = int(getattr(opts, "audio_index", 0))
        src_ch = int(a.get("channels") or 0) if a else 0
        loud = getattr(opts, "loudnorm", None) or ta.get("loudness")
        loud_part = f"loudnorm=I={loud}:TP=-1.0:LRA=11:print_format=none," if loud else ""

        if len(tracks) > 1:
            # 多路独立单声道（行业惯例：A1/A2 分立，非交织立体声）
            n = len(tracks)
            aus_all = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
            fmt_a = 's16' if int(ta.get("bits") or 16) == 16 else 's32'
            if need_silence:
                src_label, src_ch = "1:a:0", 1
                fc = (f"[{src_label}]{loud_part}aresample={sr},"
                      f"aformat=sample_fmts={fmt_a}:channel_layouts=mono,asplit={n}"
                      + "".join(f"[s{i}]" for i in range(n)))
                for i in range(n):
                    fc += f";[s{i}]pan=mono|c0=c0[a{i}]"
                cmd += ["-filter_complex", fc]
            elif len(aus_all) - ai >= n:
                # 源本身就是多路音轨：逐路对应，保持 A1→A1、A2→A2
                parts = []
                for i in range(n):
                    parts.append(f"[0:a:{ai + i}]{loud_part}aresample={sr},"
                                 f"aformat=sample_fmts={fmt_a}:channel_layouts=mono[a{i}]")
                cmd += ["-filter_complex", ";".join(parts)]
            else:
                # 单路多声道源：按声道拆成 N 路单声道
                src_label = f"0:a:{ai}"
                src_ch = int(a.get("channels") or 0) if a else 0
                fc = (f"[{src_label}]{loud_part}aresample={sr},"
                      f"aformat=sample_fmts={fmt_a}:channel_layouts=mono,asplit={n}"
                      + "".join(f"[s{i}]" for i in range(n)))
                for i in range(n):
                    # 声道不足时回落到最后一轨，避免无声
                    ch = min(i, max(src_ch - 1, 0))
                    fc += f";[s{i}]pan=mono|c0=c{ch}[a{i}]"
                cmd += ["-filter_complex", fc]
            for i in range(n):
                cmd += ["-map", f"[a{i}]"]
            cmd += ["-c:a", ta["codec"], "-ar", str(sr), "-ac", "1"]
        else:
            if need_silence:
                cmd += ["-map", "1:a:0"]
            else:
                cmd += ["-map", f"0:a:{ai}"]
            af = build_audio_filter(spec, opts, bool(a))
            cmd += ["-c:a", ta["codec"],
                    "-ar", str(sr),
                    "-ac", str(int(ta.get("channels") or 2))]
            if af:
                cmd += ["-af", af]

        if ta["codec"].startswith("pcm"):
            pass          # pcm_s24le 等编码器自带位深，无需额外参数
        elif ta.get("bit_rate"):
            cmd += ["-b:a", str(int(ta["bit_rate"]))]
        cmd += ["-shortest"]

    # ---------- 封装 ----------
    fmt = (cont.get("format") or "mxf").lower()
    cmd += ["-f", fmt]
    if cont.get("timecode") and (fmt.startswith("mxf") or fmt in ("mov", "mp4")):
        cmd += ["-timecode", cont["timecode"]]
    if cont.get("write_tmcd") and fmt.startswith("mxf"):
        cmd += ["-write_tmcd", "1"]
    if fmt == "mpegts":
        cmd += ["-mpegts_service_id", "1", "-mpegts_pmt_start_pid", "0x1000"]
    cmd += [dst_path]
    return cmd


def convert_one(src_path: str, dst_path: str, spec: dict, opts) -> bool:
    cmd = build_cmd(src_path, dst_path, spec, opts)
    print("\n" + "-" * 68)
    print(f"源文件 : {src_path}")
    print(f"目标   : {dst_path}")
    print(f"规范   : {spec.get('name', '自定义规范')}")
    print("-" * 68)
    if getattr(opts, "dry_run", False):
        print("[dry-run] " + subprocess.list2cmdline(cmd))
        return True
    print("[转换中] 请稍候，实时文件较大时耗时较长……")
    p = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                       creationflags=NO_WINDOW_FLAG)
    if p.returncode != 0:
        err = p.stderr.decode("utf-8", "replace").strip().splitlines()
        print("[失败] ffmpeg 返回码 %d" % p.returncode)
        for line in err[-12:]:
            print("   " + line)
        return False
    size = Path(dst_path).stat().st_size
    print(f"[完成] 输出 {human_size(size)}")
    if not getattr(opts, "no_verify", False):
        ok = verify_one(dst_path, spec, quiet=False)
        return ok
    return True


# ----------------------------------------------------------------------------
# 5. verify —— 逐项校验
# ----------------------------------------------------------------------------

# 编码器写了码流标记后，校验阈值可以更精确
CODEC_ALIAS = {
    "libx264": "h264", "h264": "h264", "h.264": "h264", "avc": "h264",
    "libx265": "hevc", "hevc": "hevc", "h265": "hevc",
    "mpeg2video": "mpeg2", "mpeg2": "mpeg2",
    "pcm_s24le": "pcm_s24le", "pcm_s16le": "pcm_s16le",
}

# 码流里的编码名 → ffmpeg 编码器名
ENCODER_MAP = {
    "h264": "libx264", "avc": "libx264", "h.264": "libx264",
    "hevc": "libx265", "h265": "libx265", "h.265": "libx265",
    "mpeg2": "mpeg2video", "mpeg2video": "mpeg2video",
    "mpeg4": "mpeg4", "dnxhd": "dnxhd", "prores": "prores_ks",
    "aac": "aac", "mp2": "mp2", "mp3": "libmp3lame", "ac3": "ac3",
    "pcm_s16le": "pcm_s16le", "pcm_s24le": "pcm_s24le", "pcm_s32le": "pcm_s32le",
}


def encoder_name(codec: str | None) -> str:
    c = (codec or "").lower().strip()
    return ENCODER_MAP.get(c, c)


def codec_key(name: str | None) -> str:
    n = (name or "").lower().strip()
    return CODEC_ALIAS.get(n, n)


def collect_checks(path: str, spec: dict) -> tuple[list, dict]:
    """逐项比对，返回 (检查行列表, 汇总信息)。行格式：(项目, 要求, 实际, 是否通过)。"""
    info = ffprobe_json(path)
    fmt = info.get("format", {})
    vs = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
    aus = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    if not vs:
        return [], {"ok": False, "error": "无视频流", "duration": 0, "size": 0, "bitrate": 0}
    v = vs[0]
    a = aus[0] if aus else {}
    tv, ta = spec["video"], spec.get("audio") or {}
    cont = spec.get("container") or {}

    rows: list[tuple[str, str, str, bool]] = []

    def add(name, expect, actual, ok):
        exp = "-" if expect is None else str(expect)
        act = "-" if actual is None else str(actual)
        rows.append((name, exp, act if act != "None" else "-", bool(ok)))

    # 容器
    want_fmt = (cont.get("format") or "").lower()
    got_fmt = (fmt.get("format_name") or "").lower()
    if want_fmt:
        add("封装格式", want_fmt, got_fmt.split(",")[0],
            want_fmt in got_fmt or got_fmt.startswith(want_fmt))

    # 视频
    add("视频编码", tv["codec"], v.get("codec_name"),
        codec_key(tv["codec"]) == codec_key(v.get("codec_name")))
    # MPEG-2 的 profile 字符串各厂家写法不一（Main / 4:2:2），统一以 422P@HL 这类规范名判定
    if tv.get("profile") and not (mpeg2_class(v) and tv.get("profile_level")):
        got = (v.get("profile") or "").lower()
        want = tv["profile"].lower()
        add("编码 Profile", tv["profile"], v.get("profile"),
            want in got or got in want or (want == "4:2:2" and "422" in got.replace(":", "")))
    if tv.get("profile_level"):
        cls = mpeg2_class(v)
        want_cls = (tv["profile_level"] or "").upper()
        if cls:
            add("编码规范", want_cls, cls, cls.upper() == want_cls)
        else:
            want = want_cls.lower()
            got = (v.get("profile") or "").lower()
            add("编码规范", want_cls, v.get("profile") or "-",
                want in got or got in want)
    add("分辨率", f"{tv['width']}x{tv['height']}", f"{v.get('width')}x{v.get('height')}",
        int(v.get("width") or 0) == int(tv["width"]) and int(v.get("height") or 0) == int(tv["height"]))
    add("像素格式", tv["pix_fmt"], v.get("pix_fmt"), tv["pix_fmt"] == v.get("pix_fmt"))
    got_fps = frac_to_float(v.get("avg_frame_rate") or v.get("r_frame_rate"))
    add("帧率", f"{float(tv.get('fps') or 25):g} fps", f"{got_fps:g} fps",
        abs(got_fps - float(tv.get("fps") or 25)) < 0.02)
    got_scan = scan_type(v)
    add("扫描方式", tv.get("scan"), got_scan, got_scan == tv.get("scan"))
    got_fo = (v.get("field_order") or "progressive").lower()
    want_fo = (tv.get("field_order") or "progressive").lower()
    if tv.get("scan") == "interlaced":
        same = (got_fo == want_fo) or (want_fo in ("tt", "tb") and got_fo in ("tt", "tb")) \
               or (want_fo in ("bb", "bt") and got_fo in ("bb", "bt"))
        add("场序", field_order_cn(want_fo), field_order_cn(got_fo), same)
    if tv.get("bit_rate"):
        want_br = float(tv["bit_rate"])
        got_br = float(v.get("bit_rate") or 0)
        note = ""
        tol = BITRATE_TOL
        if got_br <= 0:      # TS 等容器不写视频码率，用整体码率推算
            try:
                est = float(fmt.get("bit_rate") or 0) - sum(
                    float(x.get("bit_rate") or 0) for x in aus)
                if est > 0:
                    got_br = est
                    note = " (推算)"
                    tol = 0.15      # 推算值含 TS 包头开销，放宽到 ±15%
            except (TypeError, ValueError):
                pass
        rng = tv.get("bit_rate_range")     # 例如 [25000000, 50000000]：区间内即符合
        if rng and len(rng) == 2:
            lo, hi = float(rng[0]), float(rng[1])
            ok = lo <= got_br <= hi
            add("视频码率", "%s～%s" % (human_bitrate(lo), human_bitrate(hi)),
                human_bitrate(got_br) + note, ok)
        else:
            ok = got_br > 0 and want_br * (1 - tol) <= got_br <= want_br * (1 + tol)
            add("视频码率", human_bitrate(want_br) + f" (±{int(BITRATE_TOL*100)}%)",
                human_bitrate(got_br) + note, ok)
    if tv.get("colorspace"):
        add("色彩矩阵", tv["colorspace"], v.get("color_space"),
            (v.get("color_space") or "") == tv["colorspace"])
    if tv.get("gop"):
        g_gop, g_bf = detect_gop(path)
        want = f"GOP{int(tv['gop'])}"
        if tv.get("bf") is not None:
            want += f" / B{int(tv['bf'])}"
        got = f"GOP{g_gop}" if g_gop else "无法判定"
        if g_bf is not None:
            got += f" / B{g_bf}"
        ok_gop = g_gop == int(tv["gop"]) and (tv.get("bf") is None
                                              or g_bf is None
                                              or g_bf == int(tv["bf"]))
        add("GOP 结构", want, got, ok_gop)

    # 音频
    if ta.get("codec"):
        tracks = ta.get("tracks") or []
        if not aus:
            add("音频编码", ta["codec"], "（无音轨）", False)
        elif len(tracks) > 1:
            # 多路分立单声道：逐轨核对接法
            names = "/".join(t.get("name", f"A{i+1}") for i, t in enumerate(tracks))
            add("音轨数量", f"{len(tracks)} 路 ({names})", f"{len(aus)} 路",
                len(aus) == len(tracks))
            for i, t in enumerate(tracks):
                nm = t.get("name", f"A{i+1}")
                if i >= len(aus):
                    add(f"{nm} 声道", 1, "（缺失）", False)
                    continue
                st = aus[i]
                layout = st.get("channel_layout") or ("mono" if safe_int(st.get("channels")) == 1 else "")
                add(f"{nm} 声道", "1 单声道", f"{st.get('channels')} {layout}".strip(),
                    int(st.get("channels") or 0) == 1)
            add("音频编码", ta["codec"], aus[0].get("codec_name"),
                ta["codec"] == aus[0].get("codec_name"))
            add("采样率", f"{ta.get('sample_rate')} Hz", f"{aus[0].get('sample_rate')} Hz",
                int(aus[0].get("sample_rate") or 0) == int(ta.get("sample_rate") or 48000))
            if ta.get("bits") and ta["codec"].startswith("pcm"):
                got_bits = safe_int(aus[0].get("bits_per_sample")) or safe_int(bit_depth(aus[0]))
                add("音频位深", f"{ta['bits']} bit", f"{got_bits or '-'} bit",
                    got_bits == int(ta["bits"]))
        else:
            add("音频编码", ta["codec"], a.get("codec_name"), ta["codec"] == a.get("codec_name"))
            add("采样率", f"{ta.get('sample_rate')} Hz", f"{a.get('sample_rate')} Hz",
                int(a.get("sample_rate") or 0) == int(ta.get("sample_rate") or 48000))
            add("声道数", ta.get("channels"), a.get("channels"),
                int(a.get("channels") or 0) == int(ta.get("channels") or 2))
            if ta.get("bits") and ta["codec"].startswith("pcm"):
                got_bits = safe_int(a.get("bits_per_sample")) or safe_int(bit_depth(a))
                add("音频位深", f"{ta['bits']} bit", f"{got_bits or '-'} bit",
                    got_bits == int(ta["bits"]))

    # 时长
    dur = float(fmt.get("duration") or 0)
    ok_all = all(r[3] for r in rows)
    meta = {
        "ok": ok_all,
        "duration": dur,
        "size": safe_int(fmt.get("size")),
        "bitrate": safe_int(fmt.get("bit_rate")),
        "filename": Path(path).name,
        "rows_total": len(rows),
        "rows_fail": sum(1 for r in rows if not r[3]),
    }
    return rows, meta


def verify_one(path: str, spec: dict, quiet: bool = False) -> bool:
    rows, meta = collect_checks(path, spec)
    if meta.get("error"):
        print(f"[校验失败] {meta['error']}")
        return False
    if quiet:
        return meta["ok"]

    print("\n" + "=" * 68)
    print(f"送播校验单：{meta['filename']}")
    print("=" * 68)
    w = max(len(r[0]) for r in rows) if rows else 8
    print(f"{'检查项'.ljust(w)}  {'规范要求':<22}{'实际值':<22}结果")
    print("-" * 68)
    for name, exp, act, ok in rows:
        print(f"{name.ljust(w)}  {exp:<22}{act:<22}{'PASS' if ok else 'FAIL'}")
    print("-" * 68)
    print(f"时长 {human_duration(meta['duration'])}   文件大小 {human_size(meta['size'])}   "
          f"整体码率 {human_bitrate(meta['bitrate'])}")
    print(("全部通过，可送播。" if meta["ok"] else "存在不符合项，请重新转码。"))
    print("=" * 68)
    return meta["ok"]


# ----------------------------------------------------------------------------
# 6. CLI
# ----------------------------------------------------------------------------

def cmd_probe(args) -> None:
    probe_report(args.input)
    if args.json:
        info = ffprobe_json(args.input)
        Path(args.json).write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n原始 JSON 已保存：{args.json}")


def cmd_learn(args) -> None:
    spec = learn_spec(args.sample)
    out = Path(args.output or (Path(args.sample).stem + "_spec.json"))
    out.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n" + "=" * 68)
    print("已从样片生成送播规范：")
    print(f"  {out.resolve()}")
    print("=" * 68)
    dv, da = spec["video"], spec["audio"]
    print(f"  封装  : {spec['container']['format']}  TC {spec['container']['timecode']}")
    print(f"  视频  : {dv['codec']} {dv['width']}x{dv['height']} "
          f"{dv['fps']:g}fps {dv['scan']}/{dv['field_order']} {dv['pix_fmt']} "
          f"{human_bitrate(dv['bit_rate'])}")
    if dv.get("gop"):
        print(f"  GOP   : {dv['gop']} 帧 / B{dv.get('bf') or 0}")
    if da.get("codec"):
        tr = da.get("tracks") or []
        if len(tr) > 1:
            print(f"  音频  : {da['codec']} {da['sample_rate']}Hz "
                  f"{len(tr)} 路单声道 {da['bits'] or ''}bit "
                  f"({', '.join(t.get('name', '') for t in tr)})")
        else:
            print(f"  音频  : {da['codec']} {da['sample_rate']}Hz {da['channels']}ch "
                  f"{da['bits'] or ''}bit")
    print("\n下一步：python broadcast_conform.py convert 片源.xxx -o 成片%s --spec %s"
          % (spec["container"]["ext"], out.name))


def cmd_convert(args) -> None:
    spec = load_spec(args.spec, args.preset)
    if args.tc:
        spec.setdefault("container", {})["timecode"] = args.tc
    src = Path(args.input)
    if src.is_dir():
        files = sorted(p for p in src.rglob("*") if p.suffix.lower() in VIDEO_EXT and p.is_file())
        if not files:
            die(f"目录里没有找到视频文件：{src}")
        outdir = Path(args.outdir or (str(src) + "_送播"))
        outdir.mkdir(parents=True, exist_ok=True)
        print(f"批量转换：{len(files)} 个文件 → {outdir}")
        ok = fail = 0
        fails = []
        for i, f in enumerate(files, 1):
            print(f"\n[{i}/{len(files)}] {f.name}")
            dst = outdir / (f.stem + spec["container"]["ext"])
            if convert_one(str(f), str(dst), spec, args):
                ok += 1
            else:
                fail += 1
                fails.append(f.name)
        print("\n" + "=" * 68)
        print(f"批量完成：成功 {ok} 个，失败 {fail} 个")
        if fails:
            print("失败清单：" + "、".join(fails))
        print("=" * 68)
        raise SystemExit(0 if fail == 0 else 1)

    if not src.exists():
        die(f"文件不存在：{src}")
    dst = Path(args.output) if args.output else src.with_suffix(spec["container"]["ext"])
    dst.parent.mkdir(parents=True, exist_ok=True)
    ok = convert_one(str(src), str(dst), spec, args)
    if not ok:
        raise SystemExit(1)


def cmd_verify(args) -> None:
    spec = load_spec(args.spec, args.preset)
    ok = verify_one(args.input, spec)
    raise SystemExit(0 if ok else 1)

def cmd_presets(args) -> None:
    print("内置送播预设：")
    for k, v in PRESETS.items():
        d = v["video"]
        flag = "  ← 默认" if k == DEFAULT_PRESET else ""
        print(f"  {k:<16}{v['name']}{flag}")
        print(f"      {d['width']}x{d['height']} {d['fps']:g}fps {d['scan']}/{d['field_order']} "
              f"{d['pix_fmt']} {human_bitrate(d['bit_rate'])} → {v['container']['format']}")


def main() -> None:
    setup_stdio()
    ap = argparse.ArgumentParser(
        prog="broadcast_conform.py",
        description="电视播出送播格式统一转换工具（读取码流 / 生成规范 / 批量转换 / 校验）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("probe", help="读取视频文件的码流参数")
    p.add_argument("input")
    p.add_argument("--json", help="把原始 probe 结果另存为 JSON")
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("learn", help="以已通过的样片为金标准生成规范 spec.json")
    p.add_argument("sample")
    p.add_argument("-o", "--output")
    p.set_defaults(func=cmd_learn)

    p = sub.add_parser("convert", help="转换成送播格式（文件或目录）")
    p.add_argument("input")
    p.add_argument("-o", "--output")
    p.add_argument("--outdir", help="批量模式输出目录，默认 <源目录>_送播")
    p.add_argument("--spec", help="规范 JSON（learn 生成）")
    p.add_argument("--preset", help=f"内置预设，默认 {DEFAULT_PRESET}")
    p.add_argument("--fit", choices=["pad", "crop", "stretch"], default="pad",
                   help="不同画幅比的适配方式：pad 加黑边(默认) / crop 裁切 / stretch 拉伸")
    p.add_argument("--loudnorm", type=float, metavar="LUFS",
                   help="响度归一化目标，例如 -23")
    p.add_argument("--tc", help="起始时间码，如 00:00:00:00（覆盖规范）")
    p.add_argument("--audio-index", type=int, default=0, help="取第几路音轨，默认 0")
    p.add_argument("--ss", help="从指定时间开始截取")
    p.add_argument("-t", help="只转前 N 秒（试转）")
    p.add_argument("--dry-run", action="store_true", help="只打印命令不执行")
    p.add_argument("--no-verify", action="store_true", help="转完不做校验")
    p.add_argument("--ffmpeg", help="ffmpeg 所在目录")
    p.set_defaults(func=cmd_convert)

    p = sub.add_parser("verify", help="校验文件是否符合送播规范")
    p.add_argument("input")
    p.add_argument("--spec")
    p.add_argument("--preset")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("presets", help="列出内置预设")
    p.set_defaults(func=cmd_presets)

    args = ap.parse_args()
    if getattr(args, "ffmpeg", None):
        os.environ["FFMPEG_HOME"] = args.ffmpeg
    args.func(args)


if __name__ == "__main__":
    main()
