#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
送播文件检查程序（技审 / 查片）

按台内送播规范逐个字段核对视频文件，列出所有与标准不一致的地方，
给出逐项整改提示，最后判定：符合 / 不符合播出标准。

用法：
  图形界面：双击「送播文件检查.bat」
  命令行：  python 送播文件检查.py --cli 片源.mxf [--spec 规范.json] [--deep]

依赖：ffmpeg / ffprobe（默认 C:\\ffmpeg\\bin），基于同目录 broadcast_conform.py。
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import broadcast_conform as bc   # noqa: E402

APP_TITLE = "送播文件检查（技审）"
FONT = ("Microsoft YaHei UI", 10)
FONT_B = ("Microsoft YaHei UI", 12, "bold")
FONT_BIG = ("Microsoft YaHei UI", 16, "bold")
MONO = ("Consolas", 9)

DEFAULT_SPEC = HERE / "送播规范_天气预报.json"
VIDEO_EXT = {".mxf", ".mp4", ".mov", ".ts", ".m2ts", ".mkv", ".avi", ".mts",
             ".mpg", ".mpeg", ".m2v", ".flv", ".webm", ".wmv", ".gxf", ".lxf"}

# 逐项整改建议：命中关键词即给出
ADVICE = [
    ("封装格式", "封装须为 MXF OP1a。用送播转换工具重封/重转，或让剪辑软件导出 MXF OP1a。"),
    ("视频编码", "视频编码须为 MPEG-2（mpeg2video）。H.264/HEVC/ProRes 等都需转码。"),
    ("编码规范", "须为 4:2:2 Profile@High Level（422P@HL）。转码时指定 -profile:v 0 -level:v 2 并保持 4:2:2。"),
    ("编码 Profile", "须为 4:2:2（Main 不符合）。"),
    ("分辨率", "须 1920×1080。画幅不同请用等比缩放+加黑边，不要拉伸变形。"),
    ("像素格式", "须 yuv422p（4:2:2 8bit）。源是 4:2:0 时需上变换到 4:2:2。"),
    ("帧率", "须 25 fps。29.97/30/50p/60p 都要做帧率与场序适配。"),
    ("扫描方式", "须隔行（interlaced）。25p 素材走 PsF 并写 TFF 标记。"),
    ("场序", "须上场优先（TFF）。源 BFF 需转换场序。"),
    ("视频码率", "须 CBR 50 Mbps（±10%）。画面过简单吃不满时可用码率填充，超标则降码率重转。"),
    ("色彩矩阵", "须 bt709，并把 primaries/transfer/matrix 写入码流。"),
    ("GOP 结构", "须 GOP 13 帧、2 个 B 帧，I 帧间隔恒定（0/13/26…）。需强制关键帧且关闭场景切换插帧。"),
    ("起始时间码", "MXF 起始时间码须为 00:00:00:00（按需可与播出串联单对齐）。"),
    ("音轨数量", "须 A1、A2 两路分立的独立单声道。一路立体声会被判不符合。"),
    ("声道", "每轨须为单声道（1 声道）。"),
    ("音频编码", "须 PCM（pcm_s16le）线性音频。AAC/MP2/AC-3 均不符合。"),
    ("采样率", "须 48000 Hz。"),
    ("音频位深", "须 16 bit。"),
]


def advice_for(name: str) -> str:
    for key, text in ADVICE:
        if key in name:
            return text
    return ""


# ---------------------------------------------------------------- 深度检测

def _ffmpeg() -> str:
    return bc.find_bin("ffmpeg")


def _stderr_of(cmd: list[str], timeout: int = 1800) -> str:
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout,
                           creationflags=bc.NO_WINDOW_FLAG)
        return (p.stderr or b"").decode("utf-8", "replace")
    except Exception as e:      # noqa: BLE001
        return f"__ERROR__ {e}"


def deep_checks(path: str, spec: dict) -> list[tuple[str, str, str, bool, str]]:
    """响度、双轨是否同源、黑场、静音 —— 只作技审提示，不替代规范项。"""
    ff = _ffmpeg()
    out: list[tuple[str, str, str, bool, str]] = []
    info = bc.ffprobe_json(path)
    aus = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    dur = float(info.get("format", {}).get("duration") or 0)

    # 1) 整体响度（EBU R128）
    if aus:
        txt = _stderr_of([ff, "-hide_banner", "-nostats", "-i", path, "-map", "0:a:0",
                          "-af", "loudnorm=print_format=json", "-f", "null", "-"])
        m = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", txt, re.S)
        if m:
            try:
                d = json.loads(m[-1])
                i = float(d.get("input_i"))
                tp = float(d.get("input_tp"))
                lra = float(d.get("input_lra"))
                want = (spec.get("audio") or {}).get("loudness")
                if want:
                    ok = abs(i - float(want)) <= 2.0
                    req = f"{float(want):g} LUFS (±2 LU)"
                    adv = "响度偏离目标，需用 loudnorm 归一并重转。"
                else:
                    ok = True
                    req = "参考 -23 LUFS（台内未硬性规定）"
                    adv = "台内若规定响度，请在规范里补 audio.loudness 字段，程序会按 ±2 LU 判定。"
                out.append(("响度（整体）", req, f"I={i:g} LUFS / TP={tp:g} dBTP / LRA={lra:g} LU",
                            ok, adv))
            except Exception:   # noqa: BLE001
                pass
        elif "__ERROR__" not in txt:
            out.append(("响度（整体）", "测量", "无法测量", True, "音频流异常，未能测出响度。"))

    # 2) 多轨是否为同一信号（台内大忌：A1/A2 复制成双份）
    pcms = [s for s in aus if (s.get("codec_name") or "").startswith("pcm")]
    if len(pcms) >= 2:
        sums = []
        for i in range(min(len(pcms), 4)):
            p = subprocess.run([ff, "-hide_banner", "-nostats", "-t", "60", "-i", path,
                                "-map", f"0:a:{i}", "-ac", "1", "-f", "md5", "-"],
                               capture_output=True, creationflags=bc.NO_WINDOW_FLAG)
            s = (p.stdout or b"").decode("utf-8", "replace")
            mm = re.search(r"MD5=([0-9a-f]+)", s)
            sums.append(mm.group(1) if mm else "?")
        same = len(set(sums)) == 1 and sums and sums[0] != "?"
        out.append(("A1/A2 是否同源", "两轨应是不同信号",
                    ("两轨完全相同（疑似同一路复制）" if same else "两轨信号不同（正常）"),
                    not same,
                    "A1、A2 是完全相同的信号：若原素材本身是单声道，两轨同内容是允许的填充；"
                    "若是立体声素材，说明左右声道被合并后复制，需按 L/R 分别接入 A1、A2。"))

    # 3) 黑场
    txt = _stderr_of([ff, "-hide_banner", "-nostats", "-i", path, "-an",
                      "-vf", "blackdetect=d=1.0:pix_th=0.10", "-f", "null", "-"])
    segs = [float(x) for x in re.findall(r"black_duration:\s*([\d.]+)", txt)]
    if "__ERROR__" not in txt:
        longest = max(segs) if segs else 0.0
        ok = longest < 2.0
        out.append(("黑场（≥1 秒）", "不应有 ≥2 秒黑场",
                    (f"{len(segs)} 段，最长 {longest:.1f} 秒" if segs else "未发现"),
                    ok,
                    "出现较长黑场，确认是节目设计（如转场）还是素材缺失/断流。"))

    # 4) 静音
    if aus:
        txt = _stderr_of([ff, "-hide_banner", "-nostats", "-i", path, "-vn",
                          "-af", "silencedetect=n=-50dB:d=3", "-f", "null", "-"])
        ds = [float(x) for x in re.findall(r"silence_duration:\s*([\d.]+)", txt)]
        if "__ERROR__" not in txt:
            longest = max(ds) if ds else 0.0
            ok = longest < 6.0
            out.append(("静音（≥3 秒）", "不应有 ≥6 秒静音（片头尾除外）",
                        (f"{len(ds)} 段，最长 {longest:.1f} 秒" if ds else "未发现"),
                        ok,
                        "长静音常为声道丢失或音轨断流，请核对 A1/A2 全程有信号。"))

    return out


# ---------------------------------------------------------------- 检查一个文件

def check_file(path: str, spec: dict, deep: bool = False) -> dict:
    """返回 {rows:[(项目,要求,实际,ok,说明,类别)], meta, verdict}"""
    rows: list[tuple[str, str, str, bool, str, str]] = []
    meta: dict = {}
    try:
        std_rows, meta = bc.collect_checks(path, spec)
    except SystemExit as e:
        return {"error": f"参数错误：{e}", "rows": [], "meta": {},
                "filename": Path(path).name}
    except Exception as e:      # noqa: BLE001
        return {"error": str(e), "rows": [], "meta": {}, "filename": Path(path).name}

    if meta.get("error"):
        return {"error": meta["error"], "rows": [], "meta": meta,
                "filename": Path(path).name}

    got = {r[0]: r[2] for r in std_rows}
    vcodec_wrong = "视频编码" in got and not any(
        r[0] == "视频编码" and r[3] for r in std_rows)
    acodec_wrong = "音频编码" in got and not any(
        r[0] == "音频编码" and r[3] for r in std_rows)

    for name, exp, act, ok in std_rows:
        adv = "" if ok else advice_for(name)
        if not ok and vcodec_wrong and name in ("编码规范", "编码 Profile"):
            adv = ("当前视频编码不是 MPEG-2，谈不上 422P@HL；需整体转码为 "
                   "MPEG-2 4:2:2 Profile@High Level。")
        if not ok and acodec_wrong and name == "音频位深":
            act = f"{act}（压缩音频无位深）"
            adv = "AAC/MP2/AC-3 等压缩音频不符合，须解码为 PCM 16bit 线性音频。"
        rows.append((name, exp, act, ok, adv, "标准"))

    # 起始时间码（collect_checks 未覆盖）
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
            rows.append(("深度检测", "-", f"执行失败：{e}", True, "", "深度"))

    std_fail = sum(1 for r in rows if r[5] == "标准" and not r[3])
    deep_warn = sum(1 for r in rows if r[5] == "深度" and not r[3])
    verdict = "符合" if std_fail == 0 else "不符合"
    return {"filename": Path(path).name, "path": path, "rows": rows, "meta": meta,
            "std_fail": std_fail, "deep_warn": deep_warn, "verdict": verdict,
            "duration": meta.get("duration", 0), "size": meta.get("size", 0),
            "error": None}


def report_text(results: list[dict], spec: dict) -> str:
    L = []
    L.append("=" * 78)
    L.append("送播文件技审报告")
    L.append(f"检查时间：{time.strftime('%Y-%m-%d %H:%M:%S')}")
    L.append(f"依据规范：{spec.get('name') or '台内送播规范'}")
    L.append(f"规范来源：{spec.get('source_sample') or '内置预设'}")
    L.append("=" * 78)
    ok_n = sum(1 for r in results if r.get("verdict") == "符合")
    L.append(f"共检查 {len(results)} 个文件：符合 {ok_n} 个，不符合 {len(results) - ok_n} 个")
    for r in results:
        L.append("")
        L.append("-" * 78)
        L.append(f"文件：{r.get('filename')}")
        if r.get("error"):
            L.append(f"结论：无法判定（{r['error']}）")
            continue
        L.append(f"路径：{r.get('path')}")
        L.append(f"时长：{bc.human_duration(r.get('duration') or 0)}   "
                 f"大小：{bc.human_size(r.get('size') or 0)}")
        L.append(f"结论：{'符合播出标准' if r['verdict'] == '符合' else '不符合播出标准'}")

        bad = [x for x in r["rows"] if not x[3] and x[5] == "标准"]
        warn = [x for x in r["rows"] if not x[3] and x[5] == "深度"]
        if bad:
            L.append("")
            L.append(f"与标准不一致的地方（{len(bad)} 项）：")
            for name, exp, act, ok, adv, kind in bad:
                L.append(f"  ✗ {name}：规范要求 {exp}，实测 {act}")
                if adv:
                    L.append(f"      整改：{adv}")
        if warn:
            L.append("")
            L.append(f"供人工复核的提示（{len(warn)} 项，不计入结论）：")
            for name, exp, act, ok, adv, kind in warn:
                L.append(f"  ! {name}：{act}")
                if adv:
                    L.append(f"      说明：{adv}")
        L.append("")
        L.append(f"逐项明细（{len(r['rows'])} 项）：")
        w = max((len(x[0]) for x in r["rows"]), default=6)
        for name, exp, act, ok, adv, kind in r["rows"]:
            L.append(f"  {'PASS' if ok else 'FAIL'}  {name.ljust(w)}  "
                     f"要求 {exp}  |  实测 {act}")
    L.append("")
    L.append("=" * 78)
    L.append("说明：结论只看『标准』项；『提示』项（响度/黑场/静音/双轨同源）供人工复核。")
    return "\n".join(L)


# ---------------------------------------------------------------- 命令行

def cli_main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="送播文件检查（技审）")
    ap.add_argument("files", nargs="+", help="待检查文件或目录")
    ap.add_argument("--spec", default=str(DEFAULT_SPEC), help="规范 JSON")
    ap.add_argument("--deep", action="store_true", help="附加响度/黑场/静音/双轨检测")
    ap.add_argument("--report", help="把报告写到指定 txt")
    a = ap.parse_args(argv)

    spec = bc.load_spec(a.spec if Path(a.spec).exists() else None, None)
    targets: list[str] = []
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
        print(f"[{i}/{len(targets)}] {Path(t).name} …", flush=True)
        results.append(check_file(t, spec, a.deep))

    txt = report_text(results, spec)
    print("\n" + txt)
    if a.report:
        Path(a.report).write_text(txt, encoding="utf-8")
        print(f"\n报告已保存：{a.report}")
    return 0 if all(r.get("verdict") == "符合" for r in results) else 1


# ---------------------------------------------------------------- 图形界面

class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1240x840")
        self.minsize(1080, 720)
        self.q: queue.Queue = queue.Queue()
        self.results: list[dict] = []
        self.spec = bc.load_spec(str(DEFAULT_SPEC) if DEFAULT_SPEC.exists() else None, None)
        self.busy = False
        self.stop_flag = threading.Event()
        self._build()
        self.after(120, self._pump)

    # -------- 布局
    def _build(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass
        style.configure("Treeview", font=("Microsoft YaHei UI", 9), rowheight=26)
        style.configure("Treeview.Heading", font=("Microsoft YaHei UI", 9, "bold"))
        style.configure("TButton", font=FONT)
        style.configure("TLabel", font=FONT)
        style.configure("TRadiobutton", font=FONT)
        style.configure("TCheckbutton", font=FONT)

        pad = {"padx": 12}
        top = ttk.Frame(self)
        top.pack(fill="x", **pad, pady=(10, 4))

        ttk.Label(top, text="① 选择待检文件", font=("Microsoft YaHei UI", 10, "bold")).grid(
            row=0, column=0, sticky="w", pady=(0, 6))

        self.mode = tk.StringVar(value="one")
        mf = ttk.Frame(top)
        mf.grid(row=1, column=0, columnspan=3, sticky="w")
        ttk.Radiobutton(mf, text="单个文件", value="one", variable=self.mode,
                        command=self._on_mode).pack(side="left", padx=(0, 14))
        ttk.Radiobutton(mf, text="整个目录（批量技审）", value="multi", variable=self.mode,
                        command=self._on_mode).pack(side="left")

        self.lbl_src = ttk.Label(top, text="待检文件：")
        self.lbl_src.grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.src_var = tk.StringVar()
        ttk.Entry(top, textvariable=self.src_var, font=MONO).grid(
            row=2, column=1, sticky="ew", padx=(0, 8), pady=(8, 0))
        ttk.Button(top, text="浏览…", command=self._pick_src).grid(
            row=2, column=2, sticky="ew", pady=(8, 0))
        top.columnconfigure(1, weight=1)

        ttk.Label(top, text="② 依据规范").grid(row=3, column=0, sticky="w", pady=(8, 0))
        self.spec_lbl = tk.StringVar(value=self._spec_label())
        ttk.Entry(top, textvariable=self.spec_lbl, font=FONT, state="readonly").grid(
            row=3, column=1, sticky="ew", padx=(0, 8), pady=(8, 0))
        ttk.Button(top, text="选择规范文件…", command=self._pick_spec).grid(
            row=3, column=2, sticky="ew", pady=(8, 0))

        optf = ttk.Frame(top)
        optf.grid(row=4, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.deep_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(optf, text="深度检测（响度 / 双轨同源 / 黑场 / 静音，耗时较长）",
                        variable=self.deep_var).pack(side="left")

        ttk.Label(top, text="③ 检查", font=("Microsoft YaHei UI", 10, "bold")).grid(
            row=5, column=0, sticky="w", pady=(12, 4))
        bf = ttk.Frame(top)
        bf.grid(row=6, column=0, columnspan=3, sticky="w")
        self.btn_run = ttk.Button(bf, text="开始检查", command=self._do_check, width=14)
        self.btn_run.pack(side="left", padx=(0, 8))
        self.btn_stop = ttk.Button(bf, text="停止", command=self._do_stop, width=8,
                                   state="disabled")
        self.btn_stop.pack(side="left", padx=(0, 8))
        self.btn_rep = ttk.Button(bf, text="导出报告…", command=self._export, width=14,
                                  state="disabled")
        self.btn_rep.pack(side="left")

        self.bar = ttk.Progressbar(top, mode="determinate", maximum=100)
        self.bar.grid(row=7, column=0, columnspan=3, sticky="ew", pady=(10, 2))
        self.status = tk.StringVar(value="就绪：选择文件后点『开始检查』")
        ttk.Label(top, textvariable=self.status, font=FONT_S).grid(
            row=8, column=0, columnspan=3, sticky="w")

        # 结论横幅
        self.verdict = tk.Label(self, text="尚未检查", font=FONT_BIG,
                                bg="#eef1f5", fg="#4a5568", height=2)
        self.verdict.pack(fill="x", **pad, pady=(10, 6))

        # 上下分栏
        pan = ttk.Panedwindow(self, orient="vertical")
        pan.pack(fill="both", expand=True, **pad, pady=(0, 10))

        f1 = ttk.LabelFrame(pan, text=" 文件清单 ")
        cols1 = ("file", "dur", "verdict", "bad")
        self.tree1 = ttk.Treeview(f1, columns=cols1, show="headings", height=5)
        for c, t, w in zip(cols1, ("文件", "时长", "结论", "不符合项"),
                           (620, 120, 140, 110)):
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
                                 (150, 200, 250, 70, 520),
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

    def _spec_label(self) -> str:
        name = self.spec.get("name") or "台内送播规范"
        src = self.spec.get("source_sample")
        return f"{name}（{src}）" if src else name

    def _on_mode(self) -> None:
        self.src_var.set("")

    # -------- 交互
    def _pick_src(self) -> None:
        if self.mode.get() == "one":
            p = filedialog.askopenfilename(
                title="选择待检视频",
                filetypes=[("视频文件", " ".join("*" + e for e in sorted(VIDEO_EXT))),
                           ("所有文件", "*.*")])
            if p:
                self.src_var.set(p)
        else:
            p = filedialog.askdirectory(title="选择待检目录")
            if p:
                self.src_var.set(p)

    def _pick_spec(self) -> None:
        p = filedialog.askopenfilename(title="选择规范 JSON",
                                       filetypes=[("规范 JSON", "*.json")])
        if not p:
            return
        try:
            self.spec = bc.load_spec(p, None)
            self.spec_lbl.set(self._spec_label())
        except Exception as e:      # noqa: BLE001
            messagebox.showerror(APP_TITLE, f"规范文件读取失败：{e}")

    def _targets(self, src: str, mode: str) -> list[str]:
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
            messagebox.showwarning(APP_TITLE, "请先选择待检文件或目录。")
            return
        targets = self._targets(src, self.mode.get())
        if not targets:
            messagebox.showwarning(APP_TITLE, "该位置没有可检查的视频文件。")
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
        spec = json.loads(json.dumps(self.spec))     # 主线程取快照
        deep = bool(self.deep_var.get())
        threading.Thread(target=self._worker, args=(targets, spec, deep), daemon=True).start()

    def _worker(self, targets: list[str], spec: dict, deep: bool) -> None:
        n = len(targets)
        for i, t in enumerate(targets, 1):
            if self.stop_flag.is_set():
                self.q.put(("log", "已停止"))
                break
            self.q.put(("status", f"({i}/{n}) 正在检查 {Path(t).name} …"))
            self.q.put(("progress", (i - 1) / n * 100))
            r = check_file(t, spec, deep)
            self.results.append(r)
            self.q.put(("row", r))
            self.q.put(("progress", i / n * 100))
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
                elif kind == "log":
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
                              values=(r["filename"], "-", "无法判定", r["error"]),
                              tags=("bad",))
            return
        badn = r["std_fail"]
        extra = f" +{r['deep_warn']} 提示" if r["deep_warn"] else ""
        self.tree1.insert("", "end", iid=str(len(self.tree1.get_children())),
                          values=(r["filename"], bc.human_duration(r["duration"]),
                                  r["verdict"], f"{badn} 项{extra}"),
                          tags=("ok",) if badn == 0 else ("bad",))
        self._refresh_verdict()

    def _refresh_verdict(self) -> None:
        if not self.results:
            self.verdict.config(text="尚未检查", bg="#eef1f5", fg="#4a5568")
            return
        ok_n = sum(1 for r in self.results if r.get("verdict") == "符合" and not r.get("error"))
        bad_n = len(self.results) - ok_n
        if bad_n == 0:
            self.verdict.config(text=f"✓ 符合播出标准（{ok_n} 个文件全部通过）",
                                bg="#e6f4ea", fg="#1a7f37")
        else:
            self.verdict.config(
                text=f"✗ 不符合播出标准（{bad_n} 个文件有问题，{ok_n} 个通过）",
                bg="#fde8e8", fg="#c0392b")

    def _finish(self) -> None:
        self.busy = False
        self.btn_run.config(state="normal")
        self.btn_stop.config(state="disabled")
        self.btn_rep.config(state="normal" if self.results else "disabled")
        self._refresh_verdict()
        n = len(self.results)
        ok = sum(1 for r in self.results if r.get("verdict") == "符合" and not r.get("error"))
        self.status.set(f"检查完成：{n} 个文件，符合 {ok} 个，不符合 {n - ok} 个")
        # 自动定位：优先第一个不符合的文件，否则选第一个
        bad = [i for i, r in enumerate(self.results) if r.get("verdict") != "符合"]
        pick = bad[0] if bad else (0 if len(self.results) == 1 else None)
        if pick is not None:
            iid = str(pick)
            if self.tree1.exists(iid):
                self.tree1.selection_set(iid)
                self.tree1.focus(iid)
                self.tree1.see(iid)
                self._show_detail()

    def _show_detail(self) -> None:
        sel = self.tree1.selection()
        if not sel:
            return
        idx = int(sel[0])
        if idx >= len(self.results):
            return
        r = self.results[idx]
        self.tree2.delete(*self.tree2.get_children())
        for name, exp, act, ok, adv, kind in r.get("rows", []):
            tag = "pass" if ok else ("warn" if kind == "深度" else "fail")
            mark = "PASS" if ok else ("注意" if kind == "深度" else "FAIL")
            self.tree2.insert("", "end", values=(name, exp, act, mark, adv), tags=(tag,))

    def _export(self) -> None:
        if not self.results:
            return
        name = f"技审报告_{time.strftime('%Y%m%d_%H%M')}.txt"
        p = filedialog.asksaveasfilename(title="保存技审报告", defaultextension=".txt",
                                         initialfile=name,
                                         initialdir=str(Path(self.src_var.get()).parent
                                                        if Path(self.src_var.get()).is_file()
                                                        else self.src_var.get() or HERE),
                                         filetypes=[("文本报告", "*.txt")])
        if not p:
            return
        Path(p).write_text(report_text(self.results, self.spec), encoding="utf-8")
        self.status.set(f"报告已保存：{p}")
        if messagebox.askyesno(APP_TITLE, "报告已保存，现在打开查看？"):
            os.startfile(p)     # noqa: S606


def enable_dpi() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:   # noqa: BLE001
        pass


FONT_S = ("Microsoft YaHei UI", 9)


def main() -> None:
    if "--cli" in sys.argv:
        i = sys.argv.index("--cli")
        sys.exit(cli_main(sys.argv[i + 1:]))
    enable_dpi()
    App().mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        tb = traceback.format_exc()
        log = HERE / "检查程序启动错误.txt"
        try:
            log.write_text(time.strftime("%Y-%m-%d %H:%M:%S\n") + tb, encoding="utf-8")
        except Exception:
            pass
        try:
            r = tk.Tk()
            r.withdraw()
            messagebox.showerror(APP_TITLE, "启动失败：" + tb.strip().splitlines()[-1] +
                                 "\n\n详见：" + str(log))
            r.destroy()
        except Exception:
            pass
