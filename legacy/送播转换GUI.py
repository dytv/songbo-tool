#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
送播格式转换工具 · 图形界面版

给 broadcast_conform.py 套一层 Windows 桌面界面：
  选片源 → 选规范 → 开始转换 → 看进度 → 看校验单

直接双击「送播转换_界面版.bat」或运行：
  pythonw 送播转换GUI.py
"""

from __future__ import annotations

import ctypes
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import broadcast_conform as bc   # noqa: E402

APP_TITLE = "送播格式转换工具"
FONT = ("Microsoft YaHei UI", 10)
FONT_S = ("Microsoft YaHei UI", 9)
MONO = ("Consolas", 9)

SPEC_CHOICES = [
    ("preset:hd-xdcam-422", "台内标准 · 高清 XDCAM HD422 50Mbps 1080/50i MXF"),
    ("preset:hd-avc422", "高清 H.264 4:2:2 50Mbps 1080/50i MXF"),
    ("preset:hd-h264-ts", "高清 H.264 20Mbps 1080/50i MPEG-TS"),
    ("preset:sd-mpeg2-50", "标清 MPEG-2 50Mbps 720/576 50i MXF"),
    ("file", "自定义规范文件（从已通过的成片 learn 得到）…"),
]


def enable_dpi() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def _is_inside(child: Path, parent: Path) -> bool:
    """child 是否在 parent 目录内（不依赖 Path.is_relative_to，兼容 Python 3.8）。"""
    try:
        c = os.path.normcase(str(child.resolve()))
        p = os.path.normcase(str(parent.resolve()))
    except OSError:
        c, p = os.path.normcase(str(child)), os.path.normcase(str(parent))
    return c == p or c.startswith(p.rstrip("\\/") + os.sep)


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1060x800")
        self.minsize(940, 700)
        self.configure(bg="#f4f5f7")

        self.q: queue.Queue = queue.Queue()
        self.proc: subprocess.Popen | None = None
        self.worker: threading.Thread | None = None
        self.stop_flag = threading.Event()
        self.spec: dict = {}
        self.current_spec_path: str | None = None

        self._build_style()
        self._build_ui()
        self._on_spec_choice()
        self.after(80, self._drain)

    # ---------------- 样式 ----------------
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
        st.configure("Run.TButton", font=("Microsoft YaHei UI", 10, "bold"), padding=(14, 7))
        st.configure("Card.TLabelframe", background="#f4f5f7")
        st.configure("Card.TLabelframe.Label", font=("Microsoft YaHei UI", 10, "bold"))
        st.configure("TNotebook.Tab", font=FONT, padding=(14, 6))
        st.configure("Treeview", font=FONT_S, rowheight=24)
        st.configure("Treeview.Heading", font=("Microsoft YaHei UI", 9, "bold"))
        st.configure("Hint.TLabel", font=FONT_S, foreground="#666666", background="#f4f5f7")

    def _card(self, parent, title: str, row: int, pady=(8, 0)) -> ttk.LabelFrame:
        f = ttk.LabelFrame(parent, text="  " + title + "  ", style="Card.TLabelframe")
        f.grid(row=row, column=0, sticky="ew", padx=12, pady=pady)
        f.columnconfigure(0, weight=1)
        return f

    # ---------------- 界面 ----------------
    def _build_ui(self) -> None:
        root = ttk.Frame(self)
        root.pack(fill="both", expand=True)
        root.columnconfigure(0, weight=1)

        # ===== 1 片源 =====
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
        ttk.Entry(inner, textvariable=self.src_var, font=FONT).grid(row=1, column=1, sticky="ew", padx=6)
        ttk.Button(inner, text="浏览…", command=self._pick_src).grid(row=1, column=2, sticky="e")

        ttk.Label(inner, text="输出：").grid(row=2, column=0, sticky="w", pady=(6, 0))
        self.dst_var = tk.StringVar()
        ttk.Entry(inner, textvariable=self.dst_var, font=FONT).grid(row=2, column=1, sticky="ew", padx=6, pady=(6, 0))
        ttk.Button(inner, text="浏览…", command=self._pick_dst).grid(row=2, column=2, sticky="e", pady=(6, 0))

        # ===== 2 规范 =====
        c2 = self._card(root, "② 送播规范", 1)
        g = ttk.Frame(c2)
        g.grid(row=0, column=0, sticky="ew", padx=10, pady=(4, 2))
        g.columnconfigure(1, weight=1)

        ttk.Label(g, text="规范来源：").grid(row=0, column=0, sticky="w")
        self.spec_label = tk.StringVar(value=SPEC_CHOICES[0][1])
        self.spec_box = ttk.Combobox(g, textvariable=self.spec_label, font=FONT,
                                     values=[c[1] for c in SPEC_CHOICES], state="readonly")
        self.spec_box.grid(row=0, column=1, sticky="ew", padx=6)
        self.spec_box.bind("<<ComboboxSelected>>", lambda e: self._on_spec_choice())
        self.btn_spec = ttk.Button(g, text="选择文件…", command=self._pick_spec)
        self.btn_spec.grid(row=0, column=2, sticky="e")

        # 规范摘要
        self.spec_text = tk.Text(c2, height=6, font=MONO, wrap="none",
                                 bg="#fbfbfc", relief="solid", bd=1,
                                 highlightthickness=0, padx=8, pady=6, fg="#333333")
        self.spec_text.grid(row=1, column=0, sticky="ew", padx=10, pady=(6, 4))
        self.spec_text.configure(state="disabled")

        # 参数行
        p = ttk.Frame(c2)
        p.grid(row=2, column=0, sticky="ew", padx=10, pady=(0, 10))
        ttk.Label(p, text="画幅适配：").pack(side="left")
        self.fit_var = tk.StringVar(value="加黑边（推荐）")
        ttk.Combobox(p, textvariable=self.fit_var, font=FONT_S, width=14, state="readonly",
                     values=["加黑边（推荐）", "裁切填满", "拉伸变形"]).pack(side="left", padx=(0, 14))

        ttk.Label(p, text="响度：").pack(side="left")
        self.loud_var = tk.StringVar(value="保持原样")
        ttk.Combobox(p, textvariable=self.loud_var, font=FONT_S, width=12, state="readonly",
                     values=["保持原样", "-23 LUFS", "-24 LUFS"]).pack(side="left", padx=(0, 14))

        ttk.Label(p, text="起始时间码：").pack(side="left")
        self.tc_var = tk.StringVar(value="00:00:00:00")
        ttk.Entry(p, textvariable=self.tc_var, font=FONT_S, width=12).pack(side="left", padx=(0, 14))

        ttk.Label(p, text="试转：").pack(side="left")
        self.t_var = tk.StringVar()
        ttk.Entry(p, textvariable=self.t_var, font=FONT_S, width=6).pack(side="left")
        ttk.Label(p, text="秒（留空转全片）", style="Hint.TLabel").pack(side="left", padx=(4, 0))

        # ===== 3 操作 =====
        c3 = self._card(root, "③ 执行", 2)
        b = ttk.Frame(c3)
        b.grid(row=0, column=0, sticky="ew", padx=10, pady=(4, 12))
        b.columnconfigure(3, weight=1)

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
        ttk.Label(b, textvariable=self.status, style="Hint.TLabel").grid(row=2, column=0, columnspan=4, sticky="w")

        # ===== 4 结果区 =====
        nb = ttk.Notebook(root)
        nb.grid(row=3, column=0, sticky="nsew", padx=12, pady=(10, 12))
        root.rowconfigure(3, weight=1)

        # 校验单
        tab_v = ttk.Frame(nb)
        nb.add(tab_v, text="校验单")
        cols = ("file", "item", "want", "got", "res")
        self.tree = ttk.Treeview(tab_v, columns=cols, show="headings", height=10)
        for cid, txt, w, anchor in (
                ("file", "文件", 170, "w"), ("item", "检查项", 130, "w"),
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

        # 日志
        tab_l = ttk.Frame(nb)
        nb.add(tab_l, text="转换日志")
        self.log = tk.Text(tab_l, font=MONO, wrap="word", bg="#1e1f22", fg="#d8dbde",
                           insertbackground="#ffffff", relief="flat", padx=10, pady=8)
        lsb = ttk.Scrollbar(tab_l, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=lsb.set)
        self.log.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        lsb.pack(side="left", fill="y", padx=(0, 8), pady=8)

        # 码流信息
        tab_p = ttk.Frame(nb)
        nb.add(tab_p, text="码流信息")
        self.probe_text = tk.Text(tab_p, font=MONO, wrap="none", bg="#fbfbfc",
                                  relief="flat", padx=10, pady=8)
        psb = ttk.Scrollbar(tab_p, orient="vertical", command=self.probe_text.yview)
        self.probe_text.configure(yscrollcommand=psb.set)
        self.probe_text.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        psb.pack(side="left", fill="y", padx=(0, 8), pady=8)

        self.nb = nb
        self._log_line("欢迎使用送播格式转换工具。步骤：选片源 → 确认规范 → 开始转换。\n")
        self._log_line(f"ffmpeg: {bc.find_bin('ffmpeg') if self._has_ffmpeg() else '未找到！'}\n")

    def _has_ffmpeg(self) -> bool:
        try:
            return bool(bc.find_bin("ffmpeg"))
        except SystemExit:
            return False

    # ---------------- 交互 ----------------
    def _on_mode(self) -> None:
        self.src_var.set("")
        self.dst_var.set("")

    def _pick_src(self) -> None:
        if self.mode.get() == "file":
            f = filedialog.askopenfilename(title="选择片源文件", filetypes=[
                ("视频文件", "*.mp4 *.mov *.mxf *.avi *.mkv *.ts *.m2ts *.mts *.wmv *.flv *.mpg *.mpeg *.m4v *.webm"),
                ("所有文件", "*.*")])
            if not f:
                return
            self.src_var.set(f)
            self.dst_var.set(str(Path(f).with_suffix(".mxf")))
            self._log_line(f"已选择片源：{f}\n")
            self._do_probe(silent=True)
        else:
            d = filedialog.askdirectory(title="选择待送播目录")
            if not d:
                return
            self.src_var.set(d)
            self.dst_var.set(d + "_送播")
            n = len(self._scan_dir(Path(d)))
            self._log_line(f"已选择目录：{d}（找到 {n} 个视频文件）\n")

    def _pick_dst(self) -> None:
        if self.mode.get() == "file":
            ext = self.spec.get("container", {}).get("ext", ".mxf")
            f = filedialog.asksaveasfilename(title="输出文件", defaultextension=ext,
                                             filetypes=[("MXF", "*.mxf"), ("TS", "*.ts"), ("所有文件", "*.*")])
            if f:
                self.dst_var.set(f)
        else:
            d = filedialog.askdirectory(title="选择输出目录")
            if d:
                self.dst_var.set(d)

    def _pick_spec(self) -> None:
        f = filedialog.askopenfilename(title="选择规范文件（*.json）",
                                       filetypes=[("规范文件", "*.json"), ("所有文件", "*.*")])
        if not f:
            return
        try:
            self.spec = bc.load_spec(f, None)
            self.current_spec_path = f
            self.spec_label.set(f"自定义：{Path(f).name}")
            self._show_spec()
            self._log_line(f"已载入规范文件：{f}\n")
        except SystemExit:
            messagebox.showerror(APP_TITLE, "规范文件读取失败。")

    def _on_spec_choice(self) -> None:
        label = self.spec_label.get()
        key = next((k for k, v in SPEC_CHOICES if v == label), None)
        if key and key.startswith("preset:"):
            self.spec = bc.load_spec(None, key.split(":", 1)[1])
            self.current_spec_path = None
            self._show_spec()
        elif key == "file":
            self._pick_spec()

    def _show_spec(self) -> None:
        s = self.spec
        if not s:
            return
        v, a, c = s.get("video", {}), s.get("audio", {}) or {}, s.get("container", {}) or {}
        scan = "隔行 " + ("上场优先" if v.get("field_order", "tt") in ("tt", "tb") else "下场优先") \
            if v.get("scan") == "interlaced" else "逐行"
        aud = ""
        tr = a.get("tracks") or []
        if len(tr) > 1:
            aud = f"{len(tr)} 路单声道 {a.get('codec')} {a.get('bits') or ''}bit"
        elif a.get("codec"):
            aud = f"{a.get('codec')} {a.get('channels')}ch {a.get('bits') or ''}bit"
        lines = [
            f"封装    {c.get('format')}  ·  起始时间码 {c.get('timecode') or '-'}",
            f"视频    {v.get('codec')}  {v.get('profile_level') or v.get('profile') or ''}"
            f"  {v.get('width')}×{v.get('height')}"
            f"  {float(v.get('fps') or 25):g}fps  {scan}  {v.get('pix_fmt')}",
            f"码率    {bc.human_bitrate(v.get('bit_rate') or 0)}"
            f"{' CBR' if not v.get('vbr') else ' VBR'}"
            f"  ·  GOP {v.get('gop') or '-'} / B{int(v.get('bf') or 0)}",
            f"音频    {aud}  {a.get('sample_rate') or ''}Hz",
        ]
        self.spec_text.configure(state="normal")
        self.spec_text.delete("1.0", "end")
        self.spec_text.insert("1.0", "\n".join(lines))
        self.spec_text.configure(state="disabled")

    # ---------------- 日志 ----------------
    def _log_line(self, txt: str) -> None:
        self.log.insert("end", txt)
        self.log.see("end")

    def _set_status(self, txt: str) -> None:
        self.status.set(txt)

    def _drain(self) -> None:
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self._log_line(payload)
                elif kind == "status":
                    self._set_status(payload)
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
        self.pbar.configure(value=100 if result.get("ok") else self.pbar["value"])
        msg = result.get("msg", "")
        self._set_status(msg)
        if result.get("ok"):
            self.nb.select(0)
            if result.get("ask_open") and messagebox.askyesno(
                    APP_TITLE, msg + "\n\n要打开输出目录吗？"):
                self._open_dir(result.get("outdir"))
        elif result.get("error"):
            messagebox.showerror(APP_TITLE, result.get("error"))

    def _open_dir(self, d) -> None:
        try:
            if d and Path(d).exists():
                os.startfile(str(d))
        except Exception:
            pass

    # ---------------- 参数收集 ----------------
    def _opts(self) -> SimpleNamespace:
        fit = {"加黑边（推荐）": "pad", "裁切填满": "crop", "拉伸变形": "stretch"}[self.fit_var.get()]
        loud = {"保持原样": None, "-23 LUFS": -23.0, "-24 LUFS": -24.0}[self.loud_var.get()]
        t = self.t_var.get().strip()
        try:
            t_val = float(t) if t else None
        except ValueError:
            t_val = None
        return SimpleNamespace(fit=fit, loudnorm=loud, t=t_val, ss=None,
                               audio_index=0, dry_run=False, no_verify=True,
                               tc=self.tc_var.get().strip() or None)

    def _scan_dir(self, d: Path) -> list[Path]:
        out = []
        for p in sorted(d.rglob("*")):
            if p.is_file() and p.suffix.lower() in bc.VIDEO_EXT:
                out.append(p)
        return out

    # ---------------- 读取码流 ----------------
    def _do_probe(self, silent: bool = False) -> None:
        src = self.src_var.get().strip()
        if not src or not Path(src).exists():
            if not silent:
                messagebox.showwarning(APP_TITLE, "请先选择片源文件。")
            return
        if Path(src).is_dir():
            files = self._scan_dir(Path(src))
            if not files:
                return
            src = str(files[0])
        self._set_status("正在读取码流信息…")
        threading.Thread(target=self._probe_worker, args=(src,), daemon=True).start()

    def _probe_worker(self, src: str) -> None:
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                bc.probe_report(src)
            self.q.put(("probe", buf.getvalue()))
            self.q.put(("status", "码流信息已读取"))
            self.q.put(("log", f"\n===== 码流信息：{Path(src).name} =====\n" + buf.getvalue() + "\n"))
        except SystemExit:
            self.q.put(("status", "读取失败"))
        except Exception as e:
            self.q.put(("status", f"读取失败：{e}"))

    # ---------------- 转换 ----------------
    def _lock_buttons(self) -> None:
        for b in (self.btn_run, self.btn_verify, self.btn_probe):
            b.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.stop_flag.clear()

    def _do_convert(self) -> None:
        src = self.src_var.get().strip()
        if not src or not Path(src).exists():
            messagebox.showwarning(APP_TITLE, "请先选择片源。")
            return
        if not self.spec:
            messagebox.showwarning(APP_TITLE, "请先选择送播规范。")
            return
        # 所有界面状态都在主线程取好，再交给后台线程，避免跨线程读 Tk 变量
        opts = self._opts()
        spec = self.spec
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
            # 目标给了目录（无扩展名）→ 目录内按源文件名命名
            if o.suffix == "":
                return o / (src_p.stem + ext)
            return o
        return src_p.with_suffix(ext)

    def _run_ffmpeg(self, cmd: list[str], total: float, tag: str) -> int:
        """执行 ffmpeg 并回报进度；返回退出码。"""
        cmd = cmd[:-1] + ["-progress", "pipe:1", "-nostats", "-loglevel", "error", cmd[-1]]
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = 0x08000000   # 不弹黑窗
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     bufsize=1, universal_newlines=True,
                                     encoding="utf-8", errors="replace", **kwargs)
        last = 0.0
        assert self.proc.stdout is not None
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
                sec = us / 1_000_000 if "us=" in line else us / 1000
                if total > 0:
                    pct = min(99.0, sec / total * 100)
                    if pct - last > 0.4:
                        last = pct
                        self.q.put(("progress", pct))
                self.q.put(("status", f"{tag}：{bc.human_duration(sec)} / {bc.human_duration(total)}"))
            elif line == "progress=end":
                self.q.put(("progress", 100))
        err = ""
        if self.proc.stderr is not None:
            err = self.proc.stderr.read()
        code = self.proc.wait()
        if err.strip():
            tail = "\n".join(err.strip().splitlines()[-8:])
            self.q.put(("log", tail + "\n"))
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
            self.q.put(("log", f"\n>>> 转换：{src_p.name}  →  {dst.name}\n"))
            self.q.put(("log", "    " + subprocess.list2cmdline(cmd) + "\n"))
            t0 = time.time()
            code = self._run_ffmpeg(cmd, total, "转换中")
            if self.stop_flag.is_set():
                self.q.put(("done", {"ok": False, "msg": "已停止"}))
                return
            if code != 0:
                self.q.put(("done", {"ok": False, "msg": "转换失败",
                                     "error": f"ffmpeg 返回码 {code}，详见「转换日志」。"}))
                return
            cost = time.time() - t0
            size = dst.stat().st_size
            self.q.put(("log", f"<<< 完成，用时 {cost:.1f}s，输出 {bc.human_size(size)}\n"))
            rows, meta = bc.collect_checks(str(dst), spec)
            self.q.put(("rows", (rows, meta, False)))
            ok = meta.get("ok", False)
            self.q.put(("log", f"    校验：{'全部通过' if ok else '有不符合项'}"
                              f"（{meta.get('rows_total', 0) - meta.get('rows_fail', 0)}"
                              f"/{meta.get('rows_total', 0)} PASS）\n"))
            self.q.put(("done", {"ok": ok,
                                 "msg": ("转换完成，校验全部通过，可送播。" if ok
                                         else "转换完成，但校验有不符合项，请看校验单。"),
                                 "ask_open": ok, "outdir": str(dst.parent)}))
        except SystemExit as e:
            self.q.put(("done", {"ok": False, "msg": "参数错误", "error": f"参数错误：{e}"}))
        except Exception as e:
            self.q.put(("done", {"ok": False, "msg": "出错", "error": str(e)}))

    def _convert_batch(self, src_dir: str, outdir: Path, opts, spec: dict) -> None:
        outdir = Path(outdir)
        files = []
        for f in self._scan_dir(Path(src_dir)):
            # 跳过输出目录自身的成片，避免把已有送播文件再转一遍
            if _is_inside(f, outdir):
                continue
            files.append(f)
        ext = spec.get("container", {}).get("ext", ".mxf")
        n = len(files)
        if n == 0:
            self.q.put(("done", {"ok": False, "msg": "没有可转换的素材",
                                 "error": "源目录里除输出目录外没有发现视频文件。"}))
            return
        self.q.put(("log", f"\n>>> 批量转换 {n} 个文件 → {outdir}\n"))
        fails = []
        ok_cnt = 0
        for i, f in enumerate(files, 1):
            if self.stop_flag.is_set():
                break
            dst = outdir / (f.stem + ext)
            self.q.put(("status", f"({i}/{n}) {f.name}"))
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                info = bc.ffprobe_json(str(f))
                total = float(info.get("format", {}).get("duration") or 0)
                if opts.t:
                    total = min(total, float(opts.t)) if total else float(opts.t)
                cmd = bc.build_cmd(str(f), str(dst), spec, opts)
                self.q.put(("log", f"\n[{i}/{n}] {f.name}\n"))
                code = self._run_ffmpeg(cmd, total, f"({i}/{n}) {f.name}")
                if code != 0:
                    fails.append(f.name)
                    self.q.put(("log", "    转换失败\n"))
                    continue
                rows, meta = bc.collect_checks(str(dst), spec)
                if meta.get("ok"):
                    ok_cnt += 1
                    self.q.put(("log", f"    校验全部通过（{meta['rows_total']} 项）\n"))
                else:
                    fails.append(f.name)
                    self.q.put(("log", f"    校验有 {meta.get('rows_fail')} 项不符合\n"))
                # 逐文件追加，文件名带在行里，避免重复堆积
                self.q.put(("rows", (rows, {"filename": f.name}, True)))
            except SystemExit as e:
                fails.append(f"{f.name}（参数错误 {e}）")
            except Exception as e:
                fails.append(f"{f.name}（{e}）")
        msg = f"批量完成：{ok_cnt}/{n} 全部通过"
        if fails:
            msg += f"，{len(fails)} 个需处理"
        self.q.put(("log", f"\n=== {msg} ===\n"))
        if fails:
            self.q.put(("log", "问题文件：" + "、".join(fails) + "\n"))
        self.q.put(("done", {"ok": not fails, "msg": msg, "ask_open": not fails,
                             "outdir": str(outdir)}))

    # ---------------- 仅校验 ----------------
    def _do_verify(self) -> None:
        dst = self.dst_var.get().strip()
        if not dst or not Path(dst).exists():
            messagebox.showwarning(APP_TITLE, "请先选择要校验的输出文件。")
            return
        if not self.spec:
            messagebox.showwarning(APP_TITLE, "请先选择送播规范。")
            return
        self._lock_buttons()
        threading.Thread(target=self._verify_worker, args=(dst,), daemon=True).start()

    def _verify_worker(self, dst: str) -> None:
        try:
            p = Path(dst)
            if p.is_dir():
                files = self._scan_dir(p)
                bad = 0
                for f in files:
                    rows, meta = bc.collect_checks(str(f), self.spec)
                    if not meta.get("ok"):
                        bad += 1
                    self.q.put(("rows", (rows, {"filename": f.name}, True)))
                msg = f"已校验 {len(files)} 个文件"
                if bad:
                    msg += f"，其中 {bad} 个有不符合项"
                self.q.put(("done", {"ok": bad == 0, "msg": msg}))
            else:
                rows, meta = bc.collect_checks(dst, self.spec)
                self.q.put(("rows", (rows, meta, False)))
                ok = meta.get("ok")
                self.q.put(("done", {"ok": ok,
                                     "msg": ("校验全部通过，可送播。" if ok else "存在不符合项。")}))
        except SystemExit:
            self.q.put(("done", {"ok": False, "msg": "参数错误"}))
        except Exception as e:
            self.q.put(("done", {"ok": False, "msg": "出错", "error": str(e)}))

    def _do_stop(self) -> None:
        self.stop_flag.set()
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except Exception:
                pass
        self._set_status("正在停止…")


def main() -> None:
    enable_dpi()
    app = App()
    if "--selftest" in sys.argv:
        app.update_idletasks()
        app.update()
        print("selftest ok", app.winfo_width(), "x", app.winfo_height(),
              "spec:", app.spec.get("name"))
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
        except Exception:
            pass
        try:
            r = tk.Tk()
            r.withdraw()
            messagebox.showerror(APP_TITLE,
                                 "程序启动失败：" + tb.strip().splitlines()[-1] +
                                 "\n\n详细信息已写入：\n" + str(log))
            r.destroy()
        except Exception:
            pass
