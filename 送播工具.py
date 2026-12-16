#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
送播工具（绿色版）· 格式转换 + 文件技审

一个窗口两件事：
  ① 格式转换：任意格式 → 台内送播格式（MXF / MPEG-2 422P@HL / 50i / 双单声道）
  ② 文件检查：按送播规范逐项核对，列出不一致项，判定是否符合播出标准

用法：双击「启动 送播工具.bat」，或 pythonw 送播工具.py
兼容 Python 3.8+（Win7 可用），依赖同目录 broadcast_conform.py 与 ffmpeg。
"""

from __future__ import annotations

import ctypes
import io
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from contextlib import redirect_stdout
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import broadcast_conform as bc   # noqa: E402

APP_TITLE = "送播工具 · 转换 + 技审"
FONT = ("Microsoft YaHei UI", 10)
FONT_S = ("Microsoft YaHei UI", 9)
FONT_B = ("Microsoft YaHei UI", 10, "bold")
FONT_BIG = ("Microsoft YaHei UI", 16, "bold")
MONO = ("Consolas", 9)

SPEC_DIR = HERE / "规范"
# 默认界面只列这两条播出规范；其它规范文件放在 规范\其他规范\ 里，用“选择规范文件…”加载
BROADCAST_SPECS = [
    ("播出50M码流", SPEC_DIR / "播出50M码流.json"),
    ("播出25M码流", SPEC_DIR / "播出25M码流.json"),
]
DEFAULT_SPEC = BROADCAST_SPECS[0][1]
VIDEO_EXT = {".mxf", ".mp4", ".mov", ".ts", ".m2ts", ".mkv", ".avi", ".mts",
             ".mpg", ".mpeg", ".m2v", ".flv", ".webm", ".wmv", ".gxf", ".lxf"}


ADVICE = [
    ("封装格式", "封装须为 MXF OP1a。用本工具重转，或让剪辑软件导出 MXF OP1a。"),
    ("视频编码", "视频编码须为 MPEG-2（mpeg2video）。H.264/HEVC/ProRes 等都需转码。"),
    ("编码规范", "须为 4:2:2 Profile@High Level（422P@HL）。"),
    ("编码 Profile", "须为 4:2:2（Main 不符合）。"),
    ("分辨率", "须 1920×1080。画幅不同请用等比缩放+加黑边，不要拉伸变形。"),
    ("像素格式", "须 yuv422p（4:2:2 8bit）。源是 4:2:0 时需上变换到 4:2:2。"),
    ("帧率", "须 25 fps。29.97/30/50p/60p 都要做帧率与场序适配。"),
    ("扫描方式", "须隔行（interlaced）。25p 素材走 PsF 并写 TFF 标记。"),
    ("场序", "须上场优先（TFF）。源 BFF 需转换场序。"),
    ("视频码率", "须 CBR，实测落在 25～50 Mbps 之间；低于 25 Mbps 需提高码率或重新编码。"),
    ("色彩矩阵", "须 bt709，并把 primaries/transfer/matrix 写入码流。"),
    ("GOP 结构", "须 GOP 13 帧、2 个 B 帧，I 帧间隔恒定（0/13/26…）。"),
    ("起始时间码", "起始时间码须为 00:00:00:00（按需与串联单对齐）。"),
    ("音轨数量", "须 A1、A2 两路分立的独立单声道。"),
    ("声道", "每轨须为单声道（1 声道）。"),
    ("音频编码", "须 PCM（pcm_s16le）线性音频。"),
    ("采样率", "须 48000 Hz。"),
    ("音频位深", "须 16 bit。"),
]


def advice_for(name: str) -> str:
    for key, text in ADVICE:
        if key in name:
            return text
    return ""


def enable_dpi() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def is_inside(child: Path, parent: Path) -> bool:
    """child 是否在 parent 内（不依赖 Path.is_relative_to，兼容 Python 3.8）。"""
    try:
        c = os.path.normcase(str(child.resolve()))
        p = os.path.normcase(str(parent.resolve()))
    except OSError:
        c, p = os.path.normcase(str(child)), os.path.normcase(str(parent))
    return c == p or c.startswith(p.rstrip("\\/") + os.sep)


def scan_dir(d: Path) -> list:
    out = []
    for p in sorted(d.rglob("*")):
        if p.is_file() and p.suffix.lower() in VIDEO_EXT:
            out.append(p)
    return out


# ============================================================ 深度检测

def _stderr_of(cmd: list, timeout: int = 3600) -> str:
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout,
                           creationflags=bc.NO_WINDOW_FLAG)
        return (p.stderr or b"").decode("utf-8", "replace")
    except Exception as e:      # noqa: BLE001
        return "__ERROR__ %s" % e


def deep_checks(path: str, spec: dict) -> list:
    ff = bc.find_bin("ffmpeg")
    out = []
    info = bc.ffprobe_json(path)
    aus = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]

    if aus:
        txt = _stderr_of([ff, "-hide_banner", "-nostats", "-i", path, "-map", "0:a:0",
                          "-af", "loudnorm=print_format=json", "-f", "null", "-"])
        m = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", txt, re.S)
        if m:
            try:
                d = json.loads(m[-1])
                i, tp, lra = float(d["input_i"]), float(d["input_tp"]), float(d["input_lra"])
                want = (spec.get("audio") or {}).get("loudness")
                if want:
                    ok = abs(i - float(want)) <= 2.0
                    req = "%.0f LUFS (±2 LU)" % float(want)
                    adv = "响度偏离目标，需用 loudnorm 归一并重转。"
                else:
                    ok, req = True, "参考 -23 LUFS（台内未硬性规定）"
                    adv = "台内若规定响度，可在规范 JSON 里补 audio.loudness，程序会按 ±2 LU 判定。"
                out.append(("响度（整体）", req,
                            "I=%g LUFS / TP=%g dBTP / LRA=%g LU" % (i, tp, lra), ok, adv))
            except Exception:   # noqa: BLE001
                pass

    pcms = [s for s in aus if (s.get("codec_name") or "").startswith("pcm")]
    if len(pcms) >= 2:
        sums = []
        for i in range(min(len(pcms), 4)):
            p = subprocess.run([ff, "-hide_banner", "-nostats", "-t", "60", "-i", path,
                                "-map", "0:a:%d" % i, "-ac", "1", "-f", "md5", "-"],
                               capture_output=True, creationflags=bc.NO_WINDOW_FLAG)
            s = (p.stdout or b"").decode("utf-8", "replace")
            mm = re.search(r"MD5=([0-9a-f]+)", s)
            sums.append(mm.group(1) if mm else "?")
        same = bool(sums) and len(set(sums)) == 1 and sums[0] != "?"
        out.append(("A1/A2 是否同源", "两轨应是不同信号",
                    "两轨完全相同（疑似同一路复制）" if same else "两轨信号不同（正常）",
                    not same,
                    "若原素材本身是单声道，两轨同内容是允许的填充；若是立体声素材，"
                    "说明左右声道被合并后复制，需按 L/R 分别接入 A1、A2。"))

    txt = _stderr_of([ff, "-hide_banner", "-nostats", "-i", path, "-an",
                      "-vf", "blackdetect=d=1.0:pix_th=0.10", "-f", "null", "-"])
    if "__ERROR__" not in txt:
        segs = [float(x) for x in re.findall(r"black_duration:\s*([\d.]+)", txt)]
        longest = max(segs) if segs else 0.0
        out.append(("黑场（≥1 秒）", "不应有 ≥2 秒黑场",
                    ("%d 段，最长 %.1f 秒" % (len(segs), longest)) if segs else "未发现",
                    longest < 2.0,
                    "出现较长黑场，确认是节目设计（转场）还是素材缺失/断流。"))

    if aus:
        txt = _stderr_of([ff, "-hide_banner", "-nostats", "-i", path, "-vn",
                          "-af", "silencedetect=n=-50dB:d=3", "-f", "null", "-"])
        if "__ERROR__" not in txt:
            ds = [float(x) for x in re.findall(r"silence_duration:\s*([\d.]+)", txt)]
            longest = max(ds) if ds else 0.0
            out.append(("静音（≥3 秒）", "不应有 ≥6 秒静音（片头尾除外）",
                        ("%d 段，最长 %.1f 秒" % (len(ds), longest)) if ds else "未发现",
                        longest < 6.0,
                        "长静音常为声道丢失或音轨断流，请核对 A1/A2 全程有信号。"))
    return out


def check_file(path: str, spec: dict, deep: bool = False) -> dict:
    """返回 {rows:[(项,要求,实测,ok,建议,类别)], meta, verdict, ...}"""
    rows = []
    try:
        std_rows, meta = bc.collect_checks(path, spec)
    except SystemExit as e:
        return {"error": "参数错误：%s" % e, "rows": [], "meta": {},
                "filename": Path(path).name}
    except Exception as e:      # noqa: BLE001
        return {"error": str(e), "rows": [], "meta": {}, "filename": Path(path).name}

    if meta.get("error"):
        return {"error": meta["error"], "rows": [], "meta": meta,
                "filename": Path(path).name}

    vcodec_wrong = "视频编码" in [r[0] for r in std_rows] and not any(
        r[0] == "视频编码" and r[3] for r in std_rows)
    acodec_wrong = "音频编码" in [r[0] for r in std_rows] and not any(
        r[0] == "音频编码" and r[3] for r in std_rows)

    for name, exp, act, ok in std_rows:
        adv = "" if ok else advice_for(name)
        if not ok and vcodec_wrong and name in ("编码规范", "编码 Profile"):
            adv = "当前视频编码不是 MPEG-2，谈不上 422P@HL；需整体转码为 MPEG-2 4:2:2@HL。"
        if not ok and acodec_wrong and name == "音频位深":
            act = "%s（压缩音频无位深）" % act
            adv = "AAC/MP2/AC-3 等压缩音频不符合，须解码为 PCM 16bit 线性音频。"
        rows.append((name, exp, act, ok, adv, "标准"))

    # 起始时间码
    try:
        info = bc.ffprobe_json(path)
        want_tc = (spec.get("container") or {}).get("timecode")
        if want_tc:
            got_tc = (info.get("format", {}).get("tags", {}) or {}).get("timecode")
            if not got_tc:
                for s in info.get("streams", []):
                    got_tc = (s.get("tags", {}) or {}).get("timecode")
                    if got_tc:
                        break
            rows.append(("起始时间码", str(want_tc), got_tc or "未写入", got_tc == want_tc,
                         "" if got_tc == want_tc else advice_for("起始时间码"), "标准"))
    except Exception:   # noqa: BLE001
        pass

    if deep:
        try:
            for name, exp, act, ok, adv in deep_checks(path, spec):
                rows.append((name, exp, act, ok, "" if ok else adv, "深度"))
        except Exception as e:      # noqa: BLE001
            rows.append(("深度检测", "-", "执行失败：%s" % e, True, "", "深度"))

    std_fail = sum(1 for r in rows if r[5] == "标准" and not r[3])
    deep_warn = sum(1 for r in rows if r[5] == "深度" and not r[3])
    return {"filename": Path(path).name, "path": path, "rows": rows, "meta": meta,
            "std_fail": std_fail, "deep_warn": deep_warn,
            "verdict": "符合" if std_fail == 0 else "不符合",
            "duration": meta.get("duration", 0), "size": meta.get("size", 0),
            "error": None}


def report_text(results: list, spec: dict) -> str:
    L = ["=" * 78, "送播文件技审报告",
         "检查时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"),
         "依据规范：%s" % (spec.get("name") or "台内送播规范"),
         "规范来源：%s" % (spec.get("source_sample") or "内置预设"),
         "=" * 78]
    ok_n = sum(1 for r in results if r.get("verdict") == "符合")
    L.append("共检查 %d 个文件：符合 %d 个，不符合 %d 个"
             % (len(results), ok_n, len(results) - ok_n))
    for r in results:
        L += ["", "-" * 78, "文件：%s" % r.get("filename")]
        if r.get("error"):
            L.append("结论：无法判定（%s）" % r["error"])
            continue
        L.append("路径：%s" % r.get("path"))
        L.append("时长：%s   大小：%s" % (bc.human_duration(r.get("duration") or 0),
                                       bc.human_size(r.get("size") or 0)))
        L.append("结论：%s" % ("符合播出标准" if r["verdict"] == "符合" else "不符合播出标准"))
        bad = [x for x in r["rows"] if not x[3] and x[5] == "标准"]
        warn = [x for x in r["rows"] if not x[3] and x[5] == "深度"]
        if bad:
            L += ["", "与标准不一致的地方（%d 项）：" % len(bad)]
            for name, exp, act, ok, adv, kind in bad:
                L.append("  ✗ %s：规范要求 %s，实测 %s" % (name, exp, act))
                if adv:
                    L.append("      整改：%s" % adv)
        if warn:
            L += ["", "供人工复核的提示（%d 项，不计入结论）：" % len(warn)]
            for name, exp, act, ok, adv, kind in warn:
                L.append("  ! %s：%s" % (name, act))
                if adv:
                    L.append("      说明：%s" % adv)
        L += ["", "逐项明细（%d 项）：" % len(r["rows"])]
        w = max([len(x[0]) for x in r["rows"]] or [6])
        for name, exp, act, ok, adv, kind in r["rows"]:
            L.append("  %s  %s  要求 %s  |  实测 %s"
                     % ("PASS" if ok else "FAIL", name.ljust(w), exp, act))
    L += ["", "=" * 78, "说明：结论只看『标准』项；『提示』项供人工复核。"]
    return "\n".join(L)


# ============================================================ 主窗口

class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1200x860")
        self.minsize(1060, 720)
        self.configure(bg="#f4f5f7")

        self.spec = bc.load_spec(str(DEFAULT_SPEC) if DEFAULT_SPEC.exists() else None, None)
        self.spec_path = str(DEFAULT_SPEC) if DEFAULT_SPEC.exists() else None

        self._build_style()
        self._build_top()
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        self.page_convert = ConvertPage(self.nb, self)
        self.page_check = CheckPage(self.nb, self)
        self.nb.add(self.page_convert, text="  ① 格式转换  ")
        self.nb.add(self.page_check, text="  ② 文件检查（技审）  ")
        self._show_spec()

    # ---- 样式
    def _build_style(self) -> None:
        st = ttk.Style(self)
        try:
            st.theme_use("vista")
        except tk.TclError:
            pass
        st.configure("TLabel", font=FONT, background="#f4f5f7")
        st.configure("TCheckbutton", font=FONT, background="#f4f5f7")
        st.configure("TRadiobutton", font=FONT, background="#f4f5f7")
        st.configure("TButton", font=FONT, padding=(10, 5))
        st.configure("Run.TButton", font=FONT_B, padding=(14, 7))
        st.configure("Card.TLabelframe", background="#f4f5f7")
        st.configure("Card.TLabelframe.Label", font=FONT_B)
        st.configure("TNotebook.Tab", font=FONT, padding=(14, 6))
        st.configure("Treeview", font=FONT_S, rowheight=24)
        st.configure("Treeview.Heading", font=("Microsoft YaHei UI", 9, "bold"))
        st.configure("Hint.TLabel", font=FONT_S, foreground="#666666", background="#f4f5f7")

    # ---- 顶部：共用规范
    def _build_top(self) -> None:
        bar = ttk.LabelFrame(self, text="  送播规范（转换与技审共用）  ", style="Card.TLabelframe")
        bar.pack(fill="x", padx=10, pady=(8, 2))
        bar.columnconfigure(1, weight=1)

        self.spec_label = tk.StringVar(value=BROADCAST_SPECS[0][0])
        self.spec_box = ttk.Combobox(bar, textvariable=self.spec_label, font=FONT,
                                     values=[c[0] for c in BROADCAST_SPECS], state="readonly")
        self.spec_box.grid(row=0, column=0, sticky="ew", padx=(10, 6), pady=(6, 2))
        self.spec_box.bind("<<ComboboxSelected>>", lambda e: self._on_spec_choice())
        ttk.Button(bar, text="选择规范文件…", command=self._pick_spec).grid(
            row=0, column=2, sticky="e", padx=(0, 10), pady=(6, 2))

        self.spec_text = tk.Text(bar, height=4, font=MONO, wrap="none", bg="#fbfbfc",
                                 relief="solid", bd=1, highlightthickness=0,
                                 padx=8, pady=5, fg="#333333")
        self.spec_text.grid(row=1, column=0, columnspan=3, sticky="ew", padx=10, pady=(2, 8))
        self.spec_text.configure(state="disabled")

    def _pick_spec(self) -> None:
        f = filedialog.askopenfilename(title="选择规范文件（*.json）",
                                       filetypes=[("规范文件", "*.json"), ("所有文件", "*.*")])
        if not f:
            return
        try:
            self.spec = bc.load_spec(f, None)
            self.spec_path = f
            self.spec_label.set("自定义：%s" % Path(f).name)
            self._show_spec()
        except SystemExit:
            messagebox.showerror(APP_TITLE, "规范文件读取失败。")
        except Exception as e:      # noqa: BLE001
            messagebox.showerror(APP_TITLE, "规范文件读取失败：%s" % e)

    def _on_spec_choice(self) -> None:
        label = self.spec_label.get()
        path = next((p for n, p in BROADCAST_SPECS if n == label), None)
        if not path:
            return
        try:
            self.spec = bc.load_spec(str(path), None)
            self.spec_path = str(path)
            self._show_spec()
        except SystemExit:
            messagebox.showerror(APP_TITLE, "规范文件读取失败：%s" % path.name)
        except Exception as e:      # noqa: BLE001
            messagebox.showerror(APP_TITLE, "规范文件读取失败：%s" % e)

    def _show_spec(self) -> None:
        s = self.spec or {}
        v, a, c = s.get("video", {}), s.get("audio", {}) or {}, s.get("container", {}) or {}
        scan = ("隔行 " + ("上场优先" if v.get("field_order", "tt") in ("tt", "tb") else "下场优先")
                if v.get("scan") == "interlaced" else "逐行")
        tr = a.get("tracks") or []
        if len(tr) > 1:
            aud = "%d 路单声道 %s %sbit" % (len(tr), a.get("codec") or "", a.get("bits") or "")
        else:
            aud = "%s %sch %sbit" % (a.get("codec") or "-", a.get("channels") or "-",
                                     a.get("bits") or "-")
        rng = v.get("bit_rate_range")
        br_txt = "%s%s" % (bc.human_bitrate(v.get("bit_rate") or 0),
                           " VBR" if v.get("vbr") else " CBR")
        if rng and len(rng) == 2:
            br_txt += "（技审接受 %s～%s）" % (bc.human_bitrate(rng[0]), bc.human_bitrate(rng[1]))
        lines = [
            "封装    %s  ·  起始时间码 %s" % (c.get("format"), c.get("timecode") or "-"),
            "视频    %s  %s  %sx%s  %gfps  %s  %s"
            % (v.get("codec"), v.get("profile_level") or v.get("profile") or "",
               v.get("width"), v.get("height"), float(v.get("fps") or 25), scan, v.get("pix_fmt")),
            "码率    %s  ·  GOP %s / B%s"
            % (br_txt, v.get("gop") or "-", int(v.get("bf") or 0)),
            "音频    %s  %sHz" % (aud, a.get("sample_rate") or ""),
        ]
        self.spec_text.configure(state="normal")
        self.spec_text.delete("1.0", "end")
        self.spec_text.insert("1.0", "\n".join(lines))
        self.spec_text.configure(state="disabled")

    # ---- 公共小工具
    def alert(self, kind: str, text: str) -> None:
        getattr(messagebox, kind)(APP_TITLE, text, parent=self)


class ConvertPage(ttk.Frame):
    """① 格式转换"""

    def __init__(self, master, app: App) -> None:
        super().__init__(master)
        self.app = app
        self.q: queue.Queue = queue.Queue()
        self.proc = None
        self.worker = None
        self.stop_flag = threading.Event()
        self._build()
        self.after(80, self._drain)

    # ---- 界面
    def _card(self, parent, title: str, row: int, pady=(6, 0)) -> ttk.LabelFrame:
        f = ttk.LabelFrame(parent, text="  " + title + "  ", style="Card.TLabelframe")
        f.grid(row=row, column=0, sticky="ew", padx=2, pady=pady)
        f.columnconfigure(0, weight=1)
        return f

    def _build(self) -> None:
        root = ttk.Frame(self)
        root.pack(fill="both", expand=True, pady=(6, 0))
        root.columnconfigure(0, weight=1)

        # 片源
        c1 = self._card(root, "① 选择片源", 0)
        inner = ttk.Frame(c1)
        inner.grid(row=0, column=0, sticky="ew", padx=10, pady=(4, 8))
        inner.columnconfigure(1, weight=1)

        self.mode = tk.StringVar(value="file")
        r = ttk.Frame(inner)
        r.grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        ttk.Radiobutton(r, text="单个文件", value="file", variable=self.mode,
                        command=self._on_mode).pack(side="left", padx=(0, 16))
        ttk.Radiobutton(r, text="整个目录（批量）", value="dir", variable=self.mode,
                        command=self._on_mode).pack(side="left")

        ttk.Label(inner, text="片源：").grid(row=1, column=0, sticky="w")
        self.src_var = tk.StringVar()
        ttk.Entry(inner, textvariable=self.src_var, font=FONT).grid(
            row=1, column=1, sticky="ew", padx=6)
        ttk.Button(inner, text="浏览…", command=self._pick_src).grid(row=1, column=2, sticky="e")

        ttk.Label(inner, text="输出：").grid(row=2, column=0, sticky="w", pady=(6, 0))
        self.dst_var = tk.StringVar()
        ttk.Entry(inner, textvariable=self.dst_var, font=FONT).grid(
            row=2, column=1, sticky="ew", padx=6, pady=(6, 0))
        ttk.Button(inner, text="浏览…", command=self._pick_dst).grid(
            row=2, column=2, sticky="e", pady=(6, 0))

        # 执行
        c3 = self._card(root, "② 执行", 1)
        b = ttk.Frame(c3)
        b.grid(row=0, column=0, sticky="ew", padx=10, pady=(4, 12))
        b.columnconfigure(4, weight=1)
        self.btn_probe = ttk.Button(b, text="读取码流信息", command=self._do_probe)
        self.btn_probe.grid(row=0, column=0)
        self.btn_run = ttk.Button(b, text="开始转换", style="Run.TButton", command=self._do_convert)
        self.btn_run.grid(row=0, column=1, padx=8)
        self.btn_verify = ttk.Button(b, text="仅校验输出文件", command=self._do_verify)
        self.btn_verify.grid(row=0, column=2)
        self.btn_stop = ttk.Button(b, text="停止", command=self._do_stop, state="disabled")
        self.btn_stop.grid(row=0, column=3, sticky="w", padx=8)

        self.pbar = ttk.Progressbar(b, mode="determinate", maximum=100)
        self.pbar.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(10, 4))
        self.status = tk.StringVar(value="就绪")
        ttk.Label(b, textvariable=self.status, style="Hint.TLabel").grid(
            row=2, column=0, columnspan=4, sticky="w")

        # 结果
        nb = ttk.Notebook(root)
        nb.grid(row=2, column=0, sticky="nsew", padx=2, pady=(8, 2))
        root.rowconfigure(2, weight=1)

        tab_v = ttk.Frame(nb)
        nb.add(tab_v, text="校验单")
        cols = ("file", "item", "want", "got", "res")
        self.tree = ttk.Treeview(tab_v, columns=cols, show="headings", height=8)
        for cid, txt, w, anchor in (("file", "文件", 170, "w"), ("item", "检查项", 130, "w"),
                                    ("want", "规范要求", 200, "w"), ("got", "实际值", 230, "w"),
                                    ("res", "结果", 70, "center")):
            self.tree.heading(cid, text=txt)
            self.tree.column(cid, width=w, anchor=anchor, stretch=(cid in ("got", "want")))
        vsb = ttk.Scrollbar(tab_v, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        vsb.pack(side="left", fill="y", padx=(0, 8), pady=8)
        self.tree.tag_configure("pass", foreground="#1a7f37")
        self.tree.tag_configure("fail", foreground="#c0392b")

        tab_l = ttk.Frame(nb)
        nb.add(tab_l, text="转换日志")
        self.log = tk.Text(tab_l, font=MONO, wrap="word", bg="#1e1f22", fg="#d8dbde",
                           insertbackground="#ffffff", relief="flat", padx=10, pady=8)
        lsb = ttk.Scrollbar(tab_l, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=lsb.set)
        self.log.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        lsb.pack(side="left", fill="y", padx=(0, 8), pady=8)

        tab_p = ttk.Frame(nb)
        nb.add(tab_p, text="码流信息")
        self.probe_text = tk.Text(tab_p, font=MONO, wrap="none", bg="#fbfbfc",
                                  relief="flat", padx=10, pady=8)
        psb = ttk.Scrollbar(tab_p, orient="vertical", command=self.probe_text.yview)
        self.probe_text.configure(yscrollcommand=psb.set)
        self.probe_text.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        psb.pack(side="left", fill="y", padx=(0, 8), pady=8)

        self.nb = nb
        self._log("步骤：选片源 → 确认上方规范 → 开始转换。\n")
        try:
            self._log("ffmpeg: %s\n" % bc.find_bin("ffmpeg"))
        except SystemExit:
            self._log("ffmpeg: 未找到！请确认同目录 ffmpeg\\bin\\ffmpeg.exe 存在。\n")

    # ---- 交互
    def _on_mode(self) -> None:
        self.src_var.set("")
        self.dst_var.set("")

    def _pick_src(self) -> None:
        if self.mode.get() == "file":
            f = filedialog.askopenfilename(title="选择片源文件", filetypes=[
                ("视频文件", " ".join("*" + e for e in sorted(VIDEO_EXT))),
                ("所有文件", "*.*")])
            if not f:
                return
            self.src_var.set(f)
            self.dst_var.set(str(Path(f).with_suffix(".mxf")))
            self._log("已选择片源：%s\n" % f)
            self._do_probe(silent=True)
        else:
            d = filedialog.askdirectory(title="选择待送播目录")
            if not d:
                return
            self.src_var.set(d)
            self.dst_var.set(d + "_送播")
            self._log("已选择目录：%s（找到 %d 个视频文件）\n" % (d, len(scan_dir(Path(d)))))

    def _pick_dst(self) -> None:
        if self.mode.get() == "file":
            ext = (self.app.spec or {}).get("container", {}).get("ext", ".mxf")
            f = filedialog.asksaveasfilename(title="输出文件", defaultextension=ext,
                                             filetypes=[("MXF", "*.mxf"), ("TS", "*.ts"),
                                                        ("所有文件", "*.*")])
            if f:
                self.dst_var.set(f)
        else:
            d = filedialog.askdirectory(title="选择输出目录")
            if d:
                self.dst_var.set(d)

    # ---- 日志/状态
    def _log(self, txt: str) -> None:
        self.log.insert("end", txt)
        self.log.see("end")

    def _drain(self) -> None:
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self._log(payload)
                elif kind == "status":
                    self.status.set(payload)
                elif kind == "progress":
                    self.pbar.configure(value=payload)
                elif kind == "rows":
                    self._fill_tree(*payload)
                elif kind == "done":
                    self._finish(payload)
                elif kind == "probe":
                    self.probe_text.delete("1.0", "end")
                    self.probe_text.insert("1.0", payload)
                    self.nb.select(2)
        except queue.Empty:
            pass
        self.after(100, self._drain)

    def _fill_tree(self, rows, meta, append: bool = False) -> None:
        if not append:
            for i in self.tree.get_children():
                self.tree.delete(i)
        fname = meta.get("filename", "")
        for item, want, got, ok in rows:
            self.tree.insert("", "end", values=(fname, item, want, got,
                                                "PASS" if ok else "FAIL"),
                             tags=("pass" if ok else "fail",))

    def _finish(self, result: dict) -> None:
        self.btn_run.configure(state="normal")
        self.btn_verify.configure(state="normal")
        self.btn_probe.configure(state="normal")
        self.btn_stop.configure(state="disabled")
        if result.get("ok"):
            self.pbar.configure(value=100)
        msg = result.get("msg", "")
        self.status.set(msg)
        if result.get("ok"):
            self.nb.select(0)
            if result.get("ask_open") and messagebox.askyesno(
                    APP_TITLE, msg + "\n\n要打开输出目录吗？", parent=self):
                self._open_dir(result.get("outdir"))
        elif result.get("error"):
            self.app.alert("showerror", result.get("error"))

    def _open_dir(self, d) -> None:
        try:
            if d and Path(d).exists():
                os.startfile(str(d))
        except Exception:   # noqa: BLE001
            pass

    # ---- 参数（画幅、响度、起始TC 一律按规范走，界面不再暴露）
    def _opts(self) -> SimpleNamespace:
        return SimpleNamespace(fit="pad", loudnorm=None, t=None, ss=None,
                               audio_index=0, dry_run=False, no_verify=True, tc=None)

    # ---- 读码流
    def _do_probe(self, silent: bool = False) -> None:
        src = self.src_var.get().strip()
        if not src or not Path(src).exists():
            if not silent:
                self.app.alert("showwarning", "请先选择片源文件。")
            return
        if Path(src).is_dir():
            files = scan_dir(Path(src))
            if not files:
                return
            src = str(files[0])
        self.status.set("正在读取码流信息…")
        threading.Thread(target=self._probe_worker, args=(src,), daemon=True).start()

    def _probe_worker(self, src: str) -> None:
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                bc.probe_report(src)
            self.q.put(("probe", buf.getvalue()))
            self.q.put(("status", "码流信息已读取"))
            self.q.put(("log", "\n===== 码流信息：%s =====\n%s\n" % (Path(src).name, buf.getvalue())))
        except SystemExit:
            self.q.put(("status", "读取失败"))
        except Exception as e:      # noqa: BLE001
            self.q.put(("status", "读取失败：%s" % e))

    # ---- 转换
    def _lock_buttons(self) -> None:
        for b in (self.btn_run, self.btn_verify, self.btn_probe):
            b.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.stop_flag.clear()

    def _do_convert(self) -> None:
        src = self.src_var.get().strip()
        if not src or not Path(src).exists():
            self.app.alert("showwarning", "请先选择片源。")
            return
        spec = self.app.spec
        if not spec:
            self.app.alert("showwarning", "请先选择送播规范。")
            return
        opts = self._opts()
        dst_raw = self.dst_var.get().strip()
        if opts.tc:
            spec.setdefault("container", {})["timecode"] = opts.tc
        self._fill_tree([], {}, append=False)
        self._lock_buttons()
        self.pbar.configure(value=0)
        if Path(src).is_dir():
            outdir = dst_raw or (src.rstrip("\\/") + "_送播")
            self.worker = threading.Thread(target=self._convert_batch,
                                           args=(src, outdir, opts, spec), daemon=True)
        else:
            dst = self._target_for(Path(src), dst_raw, spec)
            self.worker = threading.Thread(target=self._convert_single,
                                           args=(src, dst, opts, spec), daemon=True)
        self.worker.start()

    @staticmethod
    def _target_for(src_p: Path, out_raw: str, spec: dict) -> Path:
        ext = spec.get("container", {}).get("ext", ".mxf")
        if out_raw:
            o = Path(out_raw)
            if o.suffix == "":
                return o / (src_p.stem + ext)
            return o
        return src_p.with_suffix(ext)

    def _run_ffmpeg(self, cmd: list, total: float, tag: str) -> int:
        cmd = cmd[:-1] + ["-progress", "pipe:1", "-nostats", "-loglevel", "error", cmd[-1]]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     bufsize=1, universal_newlines=True,
                                     encoding="utf-8", errors="replace",
                                     creationflags=bc.NO_WINDOW_FLAG)
        last = 0.0
        for line in self.proc.stdout:
            if self.stop_flag.is_set():
                self.proc.terminate()
                break
            line = line.strip()
            if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                try:
                    us = int(line.split("=", 1)[1])
                except ValueError:
                    continue
                sec = us / 1000000.0 if "us=" in line else us / 1000.0
                if total > 0:
                    pct = min(99.0, sec / total * 100)
                    if pct - last > 0.4:
                        last = pct
                        self.q.put(("progress", pct))
                self.q.put(("status", "%s：%s / %s" % (tag, bc.human_duration(sec),
                                                       bc.human_duration(total))))
            elif line == "progress=end":
                self.q.put(("progress", 100))
        err = self.proc.stderr.read() if self.proc.stderr is not None else ""
        code = self.proc.wait()
        if err.strip():
            self.q.put(("log", "\n".join(err.strip().splitlines()[-8:]) + "\n"))
        return code

    def _convert_single(self, src: str, dst: Path, opts, spec: dict) -> None:
        src_p = Path(src)
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            info = bc.ffprobe_json(src)
            total = float(info.get("format", {}).get("duration") or 0)
            if opts.t:
                total = min(total, float(opts.t)) if total else float(opts.t)
            cmd = bc.build_cmd(str(src_p), str(dst), spec, opts)
            self.q.put(("log", "\n>>> 转换：%s  →  %s\n" % (src_p.name, dst.name)))
            self.q.put(("log", "    " + subprocess.list2cmdline(cmd) + "\n"))
            t0 = time.time()
            code = self._run_ffmpeg(cmd, total, "转换中")
            if self.stop_flag.is_set():
                self.q.put(("done", {"ok": False, "msg": "已停止"}))
                return
            if code != 0:
                self.q.put(("done", {"ok": False, "msg": "转换失败",
                                     "error": "ffmpeg 返回码 %d，详见「转换日志」。" % code}))
                return
            size = dst.stat().st_size
            self.q.put(("log", "<<< 完成，用时 %.1fs，输出 %s\n"
                        % (time.time() - t0, bc.human_size(size))))
            rows, meta = bc.collect_checks(str(dst), spec)
            self.q.put(("rows", (rows, meta, False)))
            ok = meta.get("ok", False)
            self.q.put(("log", "    校验：%s（%d/%d PASS）\n"
                        % ("全部通过" if ok else "有不符合项",
                           meta.get("rows_total", 0) - meta.get("rows_fail", 0),
                           meta.get("rows_total", 0))))
            self.q.put(("done", {"ok": ok,
                                 "msg": ("转换完成，校验全部通过，可送播。" if ok
                                         else "转换完成，但校验有不符合项，请看校验单。"),
                                 "ask_open": ok, "outdir": str(dst.parent)}))
        except SystemExit as e:
            self.q.put(("done", {"ok": False, "msg": "参数错误", "error": "参数错误：%s" % e}))
        except Exception as e:      # noqa: BLE001
            self.q.put(("done", {"ok": False, "msg": "出错", "error": str(e)}))

    def _convert_batch(self, src_dir: str, outdir, opts, spec: dict) -> None:
        outdir = Path(outdir)
        files = [f for f in scan_dir(Path(src_dir)) if not is_inside(f, outdir)]
        ext = spec.get("container", {}).get("ext", ".mxf")
        n = len(files)
        if n == 0:
            self.q.put(("done", {"ok": False, "msg": "没有可转换的素材",
                                 "error": "源目录里除输出目录外没有发现视频文件。"}))
            return
        self.q.put(("log", "\n>>> 批量转换 %d 个文件 → %s\n" % (n, outdir)))
        fails, ok_cnt = [], 0
        for i, f in enumerate(files, 1):
            if self.stop_flag.is_set():
                break
            dst = outdir / (f.stem + ext)
            self.q.put(("status", "(%d/%d) %s" % (i, n, f.name)))
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                info = bc.ffprobe_json(str(f))
                total = float(info.get("format", {}).get("duration") or 0)
                if opts.t:
                    total = min(total, float(opts.t)) if total else float(opts.t)
                cmd = bc.build_cmd(str(f), str(dst), spec, opts)
                self.q.put(("log", "\n[%d/%d] %s\n" % (i, n, f.name)))
                if self._run_ffmpeg(cmd, total, "(%d/%d) %s" % (i, n, f.name)) != 0:
                    fails.append(f.name)
                    self.q.put(("log", "    转换失败\n"))
                    continue
                rows, meta = bc.collect_checks(str(dst), spec)
                if meta.get("ok"):
                    ok_cnt += 1
                    self.q.put(("log", "    校验全部通过（%d 项）\n" % meta["rows_total"]))
                else:
                    fails.append(f.name)
                    self.q.put(("log", "    校验有 %s 项不符合\n" % meta.get("rows_fail")))
                self.q.put(("rows", (rows, {"filename": f.name}, True)))
            except SystemExit as e:
                fails.append("%s（参数错误 %s）" % (f.name, e))
            except Exception as e:      # noqa: BLE001
                fails.append("%s（%s）" % (f.name, e))
        msg = "批量完成：%d/%d 全部通过" % (ok_cnt, n)
        if fails:
            msg += "，%d 个需处理" % len(fails)
        self.q.put(("log", "\n=== %s ===\n" % msg))
        if fails:
            self.q.put(("log", "问题文件：" + "、".join(fails) + "\n"))
        self.q.put(("done", {"ok": not fails, "msg": msg, "ask_open": not fails,
                             "outdir": str(outdir)}))

    # ---- 仅校验
    def _do_verify(self) -> None:
        dst = self.dst_var.get().strip()
        if not dst or not Path(dst).exists():
            self.app.alert("showwarning", "请先选择要校验的输出文件。")
            return
        spec = self.app.spec
        if not spec:
            self.app.alert("showwarning", "请先选择送播规范。")
            return
        self._lock_buttons()
        threading.Thread(target=self._verify_worker, args=(dst, spec), daemon=True).start()

    def _verify_worker(self, dst: str, spec: dict) -> None:
        try:
            p = Path(dst)
            if p.is_dir():
                files = scan_dir(p)
                bad = 0
                for f in files:
                    rows, meta = bc.collect_checks(str(f), spec)
                    if not meta.get("ok"):
                        bad += 1
                    self.q.put(("rows", (rows, {"filename": f.name}, True)))
                msg = "已校验 %d 个文件" % len(files)
                if bad:
                    msg += "，其中 %d 个有不符合项" % bad
                self.q.put(("done", {"ok": bad == 0, "msg": msg}))
            else:
                rows, meta = bc.collect_checks(dst, spec)
                self.q.put(("rows", (rows, meta, False)))
                ok = meta.get("ok")
                self.q.put(("done", {"ok": ok,
                                     "msg": "校验全部通过，可送播。" if ok else "存在不符合项。"}))
        except SystemExit:
            self.q.put(("done", {"ok": False, "msg": "参数错误"}))
        except Exception as e:      # noqa: BLE001
            self.q.put(("done", {"ok": False, "msg": "出错", "error": str(e)}))

    def _do_stop(self) -> None:
        self.stop_flag.set()
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except Exception:   # noqa: BLE001
                pass
        self.status.set("正在停止…")


class CheckPage(ttk.Frame):
    """② 文件检查（技审）"""

    def __init__(self, master, app: App) -> None:
        super().__init__(master)
        self.app = app
        self.q: queue.Queue = queue.Queue()
        self.results = []
        self.busy = False
        self.stop_flag = threading.Event()
        self._build()
        self.after(120, self._pump)

    def _build(self) -> None:
        top = ttk.Frame(self)
        top.pack(fill="x", pady=(6, 0))
        top.columnconfigure(1, weight=1)

        ttk.Label(top, text="① 待检文件", font=FONT_B).grid(row=0, column=0, columnspan=3,
                                                        sticky="w", pady=(2, 4))
        self.mode = tk.StringVar(value="one")
        mf = ttk.Frame(top)
        mf.grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 6))
        ttk.Radiobutton(mf, text="单个文件", value="one", variable=self.mode,
                        command=lambda: self.src_var.set("")).pack(side="left", padx=(0, 16))
        ttk.Radiobutton(mf, text="整个目录（批量技审）", value="multi", variable=self.mode,
                        command=lambda: self.src_var.set("")).pack(side="left")

        ttk.Label(top, text="待检文件：").grid(row=2, column=0, sticky="w")
        self.src_var = tk.StringVar()
        ttk.Entry(top, textvariable=self.src_var, font=FONT).grid(
            row=2, column=1, sticky="ew", padx=6)
        ttk.Button(top, text="浏览…", command=self._pick_src).grid(row=2, column=2, sticky="e")

        ttk.Label(top, text="② 检查", font=FONT_B).grid(row=3, column=0, columnspan=3,
                                                    sticky="w", pady=(10, 4))
        optf = ttk.Frame(top)
        optf.grid(row=4, column=0, columnspan=3, sticky="w")
        self.deep_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(optf, text="深度检测（响度 / 双轨同源 / 黑场 / 静音，耗时较长）",
                        variable=self.deep_var).pack(side="left")

        bf = ttk.Frame(top)
        bf.grid(row=5, column=0, columnspan=3, sticky="w", pady=(10, 0))
        self.btn_run = ttk.Button(bf, text="开始检查", style="Run.TButton", command=self._do_check)
        self.btn_run.pack(side="left", padx=(0, 8))
        self.btn_stop = ttk.Button(bf, text="停止", command=self._do_stop, state="disabled")
        self.btn_stop.pack(side="left", padx=(0, 8))
        self.btn_rep = ttk.Button(bf, text="导出报告…", command=self._export, state="disabled")
        self.btn_rep.pack(side="left")

        self.bar = ttk.Progressbar(top, mode="determinate", maximum=100)
        self.bar.grid(row=6, column=0, columnspan=3, sticky="ew", pady=(10, 2))
        self.status = tk.StringVar(value="就绪：选择文件后点『开始检查』")
        ttk.Label(top, textvariable=self.status, style="Hint.TLabel").grid(
            row=7, column=0, columnspan=3, sticky="w")

        self.verdict = tk.Label(self, text="尚未检查", font=FONT_BIG,
                                bg="#eef1f5", fg="#4a5568", height=2)
        self.verdict.pack(fill="x", pady=(10, 6))

        pan = ttk.Panedwindow(self, orient="vertical")
        pan.pack(fill="both", expand=True)

        f1 = ttk.LabelFrame(pan, text=" 文件清单 ")
        cols1 = ("file", "dur", "verdict", "bad")
        self.tree1 = ttk.Treeview(f1, columns=cols1, show="headings", height=4)
        for c, t, w in zip(cols1, ("文件", "时长", "结论", "不符合项"), (600, 120, 140, 110)):
            self.tree1.heading(c, text=t)
            self.tree1.column(c, width=w, anchor="w" if c == "file" else "center")
        sb1 = ttk.Scrollbar(f1, orient="vertical", command=self.tree1.yview)
        self.tree1.configure(yscrollcommand=sb1.set)
        self.tree1.pack(side="left", fill="both", expand=True)
        sb1.pack(side="right", fill="y")
        self.tree1.tag_configure("ok", foreground="#1a7f37")
        self.tree1.tag_configure("bad", foreground="#c0392b")
        self.tree1.bind("<<TreeviewSelect>>", lambda e: self._show_detail())
        pan.add(f1, weight=1)

        f2 = ttk.LabelFrame(pan, text=" 逐项核对（点击上方文件查看明细） ")
        cols2 = ("item", "want", "got", "res", "adv")
        self.tree2 = ttk.Treeview(f2, columns=cols2, show="headings")
        for c, t, w, anch in zip(cols2, ("检查项", "规范要求", "实测值", "判定", "整改建议"),
                                 (140, 190, 240, 60, 480),
                                 ("w", "w", "w", "center", "w")):
            self.tree2.heading(c, text=t)
            self.tree2.column(c, width=w, anchor=anch)
        sb2 = ttk.Scrollbar(f2, orient="vertical", command=self.tree2.yview)
        self.tree2.configure(yscrollcommand=sb2.set)
        self.tree2.pack(side="left", fill="both", expand=True)
        sb2.pack(side="right", fill="y")
        self.tree2.tag_configure("fail", foreground="#c0392b")
        self.tree2.tag_configure("pass", foreground="#1a7f37")
        self.tree2.tag_configure("warn", foreground="#b7791f")
        pan.add(f2, weight=2)

    # ---- 交互
    def _pick_src(self) -> None:
        if self.mode.get() == "one":
            p = filedialog.askopenfilename(
                title="选择待检视频",
                filetypes=[("视频文件", " ".join("*" + e for e in sorted(VIDEO_EXT))),
                           ("所有文件", "*.*")])
        else:
            p = filedialog.askdirectory(title="选择待检目录")
        if p:
            self.src_var.set(p)

    def _targets(self, src: str, mode: str) -> list:
        p = Path(src)
        if mode == "one":
            return [src] if p.is_file() else []
        return [str(x) for x in sorted(p.iterdir())
                if x.is_file() and x.suffix.lower() in VIDEO_EXT] if p.is_dir() else []

    def _do_check(self) -> None:
        if self.busy:
            return
        src = self.src_var.get().strip()
        if not src or not Path(src).exists():
            self.app.alert("showwarning", "请先选择待检文件或目录。")
            return
        targets = self._targets(src, self.mode.get())
        if not targets:
            self.app.alert("showwarning", "该位置没有可检查的视频文件。")
            return
        spec = self.app.spec
        if not spec:
            self.app.alert("showwarning", "请先选择送播规范。")
            return
        self.results = []
        self.tree1.delete(*self.tree1.get_children())
        self.tree2.delete(*self.tree2.get_children())
        self.bar["value"] = 0
        self.busy = True
        self.stop_flag.clear()
        self.btn_run.config(state="disabled")
        self.btn_stop.config(state="normal")
        self.btn_rep.config(state="disabled")
        threading.Thread(target=self._worker, daemon=True,
                         args=(targets, json.loads(json.dumps(spec)), bool(self.deep_var.get()))
                         ).start()

    def _worker(self, targets: list, spec: dict, deep: bool) -> None:
        n = len(targets)
        for i, t in enumerate(targets, 1):
            if self.stop_flag.is_set():
                self.q.put(("status", "已停止"))
                break
            self.q.put(("status", "(%d/%d) 正在检查 %s …" % (i, n, Path(t).name)))
            self.q.put(("progress", (i - 1) * 100.0 / n))
            r = check_file(t, spec, deep)
            self.results.append(r)
            self.q.put(("row", r))
            self.q.put(("progress", i * 100.0 / n))
        self.q.put(("done", None))

    def _do_stop(self) -> None:
        self.stop_flag.set()
        self.status.set("正在停止…")

    def _pump(self) -> None:
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "status":
                    self.status.set(payload)
                elif kind == "progress":
                    self.bar["value"] = payload
                elif kind == "row":
                    self._add_row(payload)
                elif kind == "done":
                    self._finish()
        except queue.Empty:
            pass
        self.after(120, self._pump)

    def _add_row(self, r: dict) -> None:
        if r.get("error"):
            self.tree1.insert("", "end", iid=str(len(self.tree1.get_children())),
                              values=(r["filename"], "-", "无法判定", r["error"]), tags=("bad",))
            return
        extra = " +%d 提示" % r["deep_warn"] if r["deep_warn"] else ""
        self.tree1.insert("", "end", iid=str(len(self.tree1.get_children())),
                          values=(r["filename"], bc.human_duration(r["duration"]),
                                  r["verdict"], "%d 项%s" % (r["std_fail"], extra)),
                          tags=("ok",) if r["std_fail"] == 0 else ("bad",))
        self._refresh()

    def _refresh(self) -> None:
        if not self.results:
            self.verdict.config(text="尚未检查", bg="#eef1f5", fg="#4a5568")
            return
        ok_n = sum(1 for r in self.results if r.get("verdict") == "符合" and not r.get("error"))
        bad_n = len(self.results) - ok_n
        if bad_n == 0:
            self.verdict.config(text="✓ 符合播出标准（%d 个文件全部通过）" % ok_n,
                                bg="#e6f4ea", fg="#1a7f37")
        else:
            self.verdict.config(text="✗ 不符合播出标准（%d 个文件有问题，%d 个通过）"
                                     % (bad_n, ok_n), bg="#fde8e8", fg="#c0392b")

    def _finish(self) -> None:
        self.busy = False
        self.btn_run.config(state="normal")
        self.btn_stop.config(state="disabled")
        self.btn_rep.config(state="normal" if self.results else "disabled")
        self._refresh()
        n = len(self.results)
        ok = sum(1 for r in self.results if r.get("verdict") == "符合" and not r.get("error"))
        self.status.set("检查完成：%d 个文件，符合 %d 个，不符合 %d 个" % (n, ok, n - ok))
        bad = [i for i, r in enumerate(self.results) if r.get("verdict") != "符合"]
        pick = bad[0] if bad else (0 if len(self.results) == 1 else None)
        if pick is not None and self.tree1.exists(str(pick)):
            self.tree1.selection_set(str(pick))
            self.tree1.focus(str(pick))
            self.tree1.see(str(pick))
            self._show_detail()

    def _show_detail(self) -> None:
        sel = self.tree1.selection()
        if not sel:
            return
        idx = int(sel[0])
        if idx >= len(self.results):
            return
        self.tree2.delete(*self.tree2.get_children())
        for name, exp, act, ok, adv, kind in self.results[idx].get("rows", []):
            tag = "pass" if ok else ("warn" if kind == "深度" else "fail")
            mark = "PASS" if ok else ("注意" if kind == "深度" else "FAIL")
            self.tree2.insert("", "end", values=(name, exp, act, mark, adv), tags=(tag,))

    def _export(self) -> None:
        if not self.results:
            return
        src = self.src_var.get()
        base = Path(src).parent if Path(src).is_file() else (Path(src) if src else HERE)
        p = filedialog.asksaveasfilename(
            title="保存技审报告", defaultextension=".txt",
            initialfile="技审报告_%s.txt" % time.strftime("%Y%m%d_%H%M"),
            initialdir=str(base if str(base) else HERE),
            filetypes=[("文本报告", "*.txt")])
        if not p:
            return
        Path(p).write_text(report_text(self.results, self.app.spec), encoding="utf-8")
        self.status.set("报告已保存：%s" % p)
        if messagebox.askyesno(APP_TITLE, "报告已保存，现在打开查看？", parent=self):
            try:
                os.startfile(p)
            except Exception:   # noqa: BLE001
                pass


# ============================================================ 命令行 / 入口

def cli_check(argv: list) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="送播文件检查（技审）")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--spec", default=str(DEFAULT_SPEC))
    ap.add_argument("--deep", action="store_true")
    ap.add_argument("--report")
    a = ap.parse_args(argv)
    spec = bc.load_spec(a.spec if Path(a.spec).exists() else None, None)
    targets = []
    for f in a.files:
        p = Path(f)
        if p.is_dir():
            targets += [str(x) for x in sorted(p.iterdir())
                        if x.suffix.lower() in VIDEO_EXT and x.is_file()]
        elif p.exists():
            targets.append(str(p))
    if not targets:
        print("没有找到可检查的视频文件。")
        return 2
    results = []
    for i, t in enumerate(targets, 1):
        print("[%d/%d] %s …" % (i, len(targets), Path(t).name), flush=True)
        results.append(check_file(t, spec, a.deep))
    txt = report_text(results, spec)
    print("\n" + txt)
    if a.report:
        Path(a.report).write_text(txt, encoding="utf-8")
        print("\n报告已保存：%s" % a.report)
    return 0 if all(r.get("verdict") == "符合" for r in results) else 1


def main() -> None:
    if "--cli" in sys.argv:
        i = sys.argv.index("--cli")
        sys.exit(cli_check(sys.argv[i + 1:]))
    enable_dpi()
    app = App()
    if "--selftest" in sys.argv:
        app.update_idletasks()
        app.update()
        print("selftest ok %dx%d spec: %s" % (app.winfo_width(), app.winfo_height(),
                                              app.spec.get("name")))
        app.destroy()
        return
    app.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        tb = traceback.format_exc()
        log = HERE / "启动错误.txt"
        try:
            log.write_text(time.strftime("%Y-%m-%d %H:%M:%S\n") + tb, encoding="utf-8")
        except Exception:   # noqa: BLE001
            pass
        try:
            r = tk.Tk()
            r.withdraw()
            messagebox.showerror(APP_TITLE, "启动失败：" + tb.strip().splitlines()[-1] +
                                 "\n\n详见：" + str(log))
            r.destroy()
        except Exception:   # noqa: BLE001
            pass
