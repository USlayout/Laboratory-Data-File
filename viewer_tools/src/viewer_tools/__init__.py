#!/usr/bin/env python3
"""システムモニタ ビューア (tkinter版)

計測CSV(summary / cpus / power / temperatures / processes)と metadata.json を読み込み、
CPU・電力・温度・周波数・ロード・メモリの推移、CPUコア別ヒートマップ、プロセス表を
1つのウィンドウで表示します。Python 3.8 以上の標準ライブラリ(tkinter)だけで動きます。

使い方:
    python monitor_viewer_tk.py                 # 起動後に「フォルダを開く」で選択
    python monitor_viewer_tk.py <CSVのフォルダ>   # 起動と同時に読み込む
    python monitor_viewer_tk.py summary.csv cpus.csv power.csv ...

操作:
    ・グラフにカーソルを乗せると、その時刻の値を表示
    ・凡例のチェックで系列の表示/非表示を切り替え
    ・プロセス表は列見出しで並べ替え、上の入力欄で検索
    ・右上の「ダークモード」で配色を切り替え
"""
import csv
import json
import math
import re
import sys
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, font as tkfont

KEYS = ["summary", "cpus", "power", "temperatures", "processes"]
CLASSIFY = [("summary", "summary"), ("temperature", "temperatures"),
            ("process", "processes"), ("power", "power"), ("cpu", "cpus")]
DASHES = [None, (6, 3), (2, 3), (8, 3, 2, 3), (4, 2), (1, 3), (10, 2)]

LIGHT = dict(bg="#f3f5f8", surface="#ffffff", fg="#151a22", muted="#5a6472", line="#dde2ea",
             grid="#ebeef3", band="#e4ecfa", accent="#2b6cd9", sel="#cfe0fb",
             c=["#2b6cd9", "#d9730d", "#0f9d8a", "#b5338a", "#6b7280", "#8a5a2b", "#3f7d4a"])
DARK = dict(bg="#101215", surface="#191b1f", fg="#e8ebf0", muted="#9aa4b2", line="#2a2e35",
            grid="#23262c", band="#1f2c45", accent="#4a86e8", sel="#27395c",
            c=["#4a86e8", "#d68a3a", "#2bb39e", "#c46fd0", "#9aa4b2", "#c49a6c", "#6fbf7e"])


# ---------------------------------------------------------------- helpers
def num(v):
    if v is None or v == "":
        return None
    try:
        x = float(v)
    except ValueError:
        return None
    return x if math.isfinite(x) else None


def mean(a):
    v = [x for x in a if x is not None]
    return sum(v) / len(v) if v else None


def vmax(a):
    v = [x for x in a if x is not None]
    return max(v) if v else None


def vmin(a):
    v = [x for x in a if x is not None]
    return min(v) if v else None


def fx(v, d=1):
    return "–" if v is None else f"{v:,.{d}f}"


def unq(s):
    return s[1:] if s and s[0] == "'" and len(s) > 1 and s[1] in "=+-@\t\r" else s


def blend(c1, c2, t):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def nice_ticks(lo, hi, cnt=4):
    if hi <= lo:
        hi = lo + 1
    raw = (hi - lo) / cnt
    p = 10 ** math.floor(math.log10(raw))
    f = raw / p
    step = (1 if f <= 1 else 2 if f <= 2 else 2.5 if f <= 2.5 else 5 if f <= 5 else 10) * p
    a = math.floor(lo / step + 1e-9) * step
    b = math.ceil(hi / step - 1e-9) * step
    ticks, v = [], a
    while v <= b + step * 1e-6:
        ticks.append(round(v, 10))
        v += step
    return ticks, a, b, step


def classify(path):
    name = path.name.lower()
    if name.endswith(".json"):
        return "meta" if "metadata" in name else None
    if not name.endswith(".csv"):
        return None
    for key, kind in CLASSIFY:
        if key in name:
            return kind
    return None


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------- data model
class Data:
    """読み込んだCSVを、時刻(サンプル)ごとに揃えた配列へ整理する。"""

    def __init__(self, raw):
        self.n = 0
        self.meta = raw.get("meta") or {}
        self.raw = raw
        self.T, self.clock, self.dt = [], [], 1.0
        self.cpu = self.iow = self.l1 = self.l5 = self.l15 = self.mem = None
        self.mem_total = None
        self.cpu_ids, self.cpu_info, self.use, self.freq = [], {}, {}, {}
        self.fP = self.fE = None
        self.power, self.pkg, self.power_dup = [], None, False
        self.temps, self.t_pkg, self.t_p, self.t_e, self.t_other, self.t_core = {}, None, None, None, [], {}
        self.procs, self.ncpu, self.phase = [], None, None
        if not any(raw.get(k) for k in KEYS):
            return
        keyset = {}
        for k in KEYS:
            rows = raw.get(k)
            if not rows:
                continue
            for r in rows:
                e = r.get("elapsed_s")
                if e is not None and e not in keyset:
                    keyset[e] = r.get("timestamp_jst", "")
            if k == "summary":
                break
        keys = sorted(keyset, key=float)
        n = self.n = len(keys)
        idx = {k: i for i, k in enumerate(keys)}
        self.T = [float(k) for k in keys]
        self.clock = [keyset[k][11:19] for k in keys]
        self.dt = (self.T[-1] - self.T[0]) / (n - 1) if n > 1 else 1.0
        blank = lambda: [None] * n  # noqa: E731

        self.cpu = self.iow = self.l1 = self.l5 = self.l15 = self.mem = None
        self.mem_total = None
        S = raw.get("summary")
        if S:
            def col(c):
                a = blank()
                for r in S:
                    i = idx.get(r.get("elapsed_s"))
                    if i is not None:
                        a[i] = num(r.get(c))
                return a
            self.cpu, self.iow = col("cpu_percent"), col("iowait_percent")
            self.l1, self.l5, self.l15 = col("load_1m"), col("load_5m"), col("load_15m")
            self.mem = col("memory_used_bytes")
            self.mem_total = vmax(col("memory_total_bytes"))

        self.cpu_ids = []
        self.cpu_info, self.use, self.freq = {}, {}, {}
        self.fP = self.fE = None
        C = raw.get("cpus")
        if C:
            for r in C:
                i = idx.get(r.get("elapsed_s"))
                if i is None:
                    continue
                cid = int(r["cpu_id"])
                if cid not in self.cpu_info:
                    self.cpu_info[cid] = (r.get("group", ""), r.get("physical_core_id", ""))
                    self.use[cid], self.freq[cid] = blank(), blank()
                self.use[cid][i] = num(r.get("usage_percent"))
                self.freq[cid][i] = num(r.get("frequency_mhz"))
            self.cpu_ids = sorted(self.cpu_info)

            def grp(g):
                ids = [c for c in self.cpu_ids if self.cpu_info[c][0] == g]
                return [mean([self.freq[c][i] for c in ids]) for i in range(n)] if ids else None
            self.fP, self.fE = grp("P"), grp("E")
            if self.cpu is None:
                self.cpu = [mean([self.use[c][i] for c in self.cpu_ids]) for i in range(n)]

        self.power, self.pkg, self.power_dup = [], None, False
        P = raw.get("power")
        if P:
            acc, seen = {}, {}
            for r in P:
                i = idx.get(r.get("elapsed_s"))
                w = num(r.get("watts"))
                if i is None or w is None:
                    continue
                dom = r.get("domain", "")
                s, c = acc.setdefault(dom, (blank(), [0] * n))
                s[i] = (s[i] or 0) + w
                c[i] += 1
                if c[i] > 1:
                    self.power_dup = True
            self.power = [(d, [s[i] / c[i] if c[i] else None for i in range(n)]) for d, (s, c) in acc.items()]
            pk = [y for d, y in self.power if "package" in d.lower()]
            self.pkg = pk[0] if pk else (self.power[0][1] if self.power else None)

        self.temps, self.t_pkg, self.t_p, self.t_e, self.t_other, self.t_core = {}, None, None, None, [], {}
        Tm = raw.get("temperatures")
        if Tm:
            for r in Tm:
                i = idx.get(r.get("elapsed_s"))
                if i is None:
                    continue
                self.temps.setdefault(r["sensor"], blank())[i] = num(r.get("celsius"))
            names = list(self.temps)

            def agg(pred):
                ns = [s for s in names if pred(s)]
                return [mean([self.temps[s][i] for s in ns]) for i in range(n)] if ns else None
            self.t_pkg = agg(lambda s: "Package id" in s)
            self.t_p = agg(lambda s: s.startswith("P · "))
            self.t_e = agg(lambda s: s.startswith("E · "))
            self.t_other = [s for s in names if "Package id" not in s and not re.match(r"^[PE] · ", s)]
            for s in names:
                m = re.match(r"^[PE] · CPU (\d+)", s)
                if m:
                    self.t_core[int(m.group(1))] = self.temps[s]

        self.procs = []
        R = raw.get("processes")
        if R:
            pm = {}
            for r in R:
                i = idx.get(r.get("elapsed_s"))
                if i is None:
                    continue
                k = r.get("pid", "") + ":" + r.get("start_ticks", "")
                p = pm.setdefault(k, dict(pid=r.get("pid", ""), name=unq(r.get("name", "")),
                                          cpu=blank(), rss=blank(), thr=None))
                p["cpu"][i] = num(r.get("cpu_percent_one_cpu_100"))
                p["rss"][i] = num(r.get("rss_bytes"))
                p["thr"] = num(r.get("threads"))
            for p in pm.values():
                p["avg"] = mean(p["cpu"]) or 0.0
                p["max"] = vmax(p["cpu"]) or 0.0
                p["rss_avg"] = mean(p["rss"]) or 0.0
            self.procs = list(pm.values())

        self.ncpu = self.meta.get("logical_cpu_count") or (len(self.cpu_ids) or None)
        self.phase = None
        if self.cpu:
            mx = vmax(self.cpu)
            if mx and mx > 5:
                thr = max(5, mx * 0.3)
                best = cur = None
                for i, x in enumerate(self.cpu):
                    if x is not None and x >= thr:
                        cur = [i, i] if cur is None else [cur[0], i]
                        if best is None or cur[1] - cur[0] > best[1] - best[0]:
                            best = list(cur)
                    else:
                        cur = None
                if best and not (best[0] == 0 and best[1] == n - 1):
                    a, b = best
                    self.phase = dict(a=a, b=b, x0=self.T[a - 1] if a > 0 else self.T[0], x1=self.T[b])

    def in_phase(self, i):
        return bool(self.phase) and self.phase["a"] <= i <= self.phase["b"]

    def sel_mean(self, arr, inside):
        if not arr:
            return None
        return mean([x for i, x in enumerate(arr) if self.in_phase(i) == inside])

    def insights(self):
        L = []
        if self.phase:
            ph = self.phase
            L.append(f"CPU負荷が高かったのは約 {fx(ph['x0'], 0)}〜{fx(ph['x1'], 0)} 秒の区間"
                     f"(平均 {fx(self.sel_mean(self.cpu, True))}%)。それ以外は平均 {fx(self.sel_mean(self.cpu, False))}%。"
                     "チャートの水色の帯がこの区間です。")
            if self.pkg:
                L.append(f"パッケージ電力は負荷区間で平均 {fx(self.sel_mean(self.pkg, True))} W、"
                         f"それ以外で平均 {fx(self.sel_mean(self.pkg, False))} W。")
            if self.t_pkg:
                L.append(f"パッケージ温度は負荷区間で平均 {fx(self.sel_mean(self.t_pkg, True))} ℃、"
                         f"それ以外で平均 {fx(self.sel_mean(self.t_pkg, False))} ℃。")
            if self.fP and self.fE:
                L.append(f"周波数の平均は、負荷区間でP {fx(self.sel_mean(self.fP, True), 0)} MHz / "
                         f"E {fx(self.sel_mean(self.fE, True), 0)} MHz、それ以外でP {fx(self.sel_mean(self.fP, False), 0)} MHz / "
                         f"E {fx(self.sel_mean(self.fE, False), 0)} MHz。")
        elif self.cpu:
            L.append(f"CPU使用率は平均 {fx(mean(self.cpu))}%、最大 {fx(vmax(self.cpu))}% で、はっきりした負荷区間は見られませんでした。")
        if self.procs:
            t = max(self.procs, key=lambda p: p["avg"])
            if t["avg"] > 0:
                share = f"、全{self.ncpu}論理CPUに対して約 {fx(t['avg'] / self.ncpu)}%" if self.ncpu else ""
                L.append(f"最もCPUを使ったプロセスは {t['name']}(PID {t['pid']})で、平均 {fx(t['avg'], 0)}%(1コア=100%){share}。")
        if self.power_dup:
            L.append("電力CSVに同じ時刻・同じドメインの行が複数あったため、チャートでは平均して1本にまとめています。")
        return L


# ---------------------------------------------------------------- line chart
class LineChart(ttk.Frame):
    def __init__(self, master, app, title, sub=""):
        super().__init__(master, style="Card.TFrame", padding=(10, 8))
        self.app, self.cfg, self.hidden = app, None, set()
        head = ttk.Frame(self, style="Plain.TFrame")
        head.pack(fill="x")
        ttk.Label(head, text=title, style="CardB.TLabel").pack(side="left")
        self.sub = ttk.Label(head, text=sub, style="Muted.TLabel")
        self.sub.pack(side="left", padx=8)
        self.leg = ttk.Frame(self, style="Plain.TFrame")
        self.leg.pack(fill="x", pady=(2, 0))
        self.cv = tk.Canvas(self, highlightthickness=0, height=170)
        self.cv.pack(fill="both", expand=True)
        self.cv.bind("<Configure>", lambda e: self.draw())
        self.cv.bind("<Motion>", self.on_move)
        self.cv.bind("<Leave>", lambda e: self.cv.delete("hv"))
        self._g = None

    def set_config(self, cfg, sub=None):
        self.cfg = cfg
        self.hidden = {s["id"] for s in cfg["series"] if s.get("off")} if cfg else set()
        if sub is not None:
            self.sub.configure(text=sub)
        self.build_legend()
        self.draw()

    def build_legend(self):
        for w in self.leg.winfo_children():
            w.destroy()
        if not self.cfg or len(self.cfg["series"]) < 2:
            return
        t = self.app.t
        for k, s in enumerate(self.cfg["series"]):
            f = ttk.Frame(self.leg, style="Plain.TFrame")
            f.grid(row=k // 4, column=k % 4, sticky="w", padx=(0, 10))
            sw = tk.Canvas(f, width=24, height=10, highlightthickness=0, bg=t["surface"])
            sw.create_line(1, 5, 23, 5, fill=t["c"][s["c"]], width=2, dash=s.get("dash"))
            sw.pack(side="left")
            var = tk.BooleanVar(value=s["id"] not in self.hidden)
            ttk.Checkbutton(f, text=s["name"], variable=var, style="Card.TCheckbutton",
                            command=lambda sid=s["id"], v=var: self.toggle(sid, v)).pack(side="left")

    def toggle(self, sid, var):
        (self.hidden.discard if var.get() else self.hidden.add)(sid)
        self.draw()

    def draw(self):
        cv, t, d, cfg = self.cv, self.app.t, self.app.data, self.cfg
        cv.delete("all")
        cv.configure(bg=t["surface"])
        W, H = cv.winfo_width(), cv.winfo_height()
        self._g = None
        if W < 60 or H < 60:
            return
        if not cfg or not d.n:
            cv.create_text(W / 2, H / 2, text="この指標のCSVが読み込まれていません", fill=t["muted"], font=self.app.f_small)
            return
        vis = [s for s in cfg["series"] if s["id"] not in self.hidden]
        ml, mr, mt, mb = 46, 12, 8, 22
        iw, ih = W - ml - mr, H - mt - mb
        T, n = d.T, d.n
        t0, t1 = T[0], (T[-1] if T[-1] > T[0] else T[0] + 1)
        X = lambda i: ml + (T[i] - t0) / (t1 - t0) * iw  # noqa: E731
        allv = [v for s in vis for v in s["y"] if v is not None]
        lo = cfg["ymin"] if cfg.get("ymin") is not None else (min(allv) if allv else 0)
        hi = cfg["ymax"] if cfg.get("ymax") is not None else (max(allv) if allv else 1)
        if cfg.get("ymin") is None and allv:
            lo -= ((hi - lo) or abs(hi) or 1) * 0.12
        if cfg.get("ymax") is None:
            hi += ((hi - lo) or 1) * 0.06
        ticks, a, b, step = nice_ticks(lo, hi)
        lo = cfg["ymin"] if cfg.get("ymin") is not None else a
        hi = cfg["ymax"] if cfg.get("ymax") is not None else b
        Y = lambda v: mt + (1 - (v - lo) / ((hi - lo) or 1)) * ih  # noqa: E731
        dec = 1 if step < 1 else 0
        fs = self.app.f_tick
        if d.phase and cfg.get("band", True):
            bx0 = ml + (d.phase["x0"] - t0) / (t1 - t0) * iw
            bx1 = ml + (d.phase["x1"] - t0) / (t1 - t0) * iw
            cv.create_rectangle(bx0, mt, bx1, mt + ih, fill=t["band"], width=0)
            cv.create_text(bx0 + 4, mt + 3, text="負荷区間", anchor="nw", fill=t["muted"], font=fs)
        for v in ticks:
            if lo - 1e-9 <= v <= hi + 1e-9:
                cv.create_line(ml, Y(v), W - mr, Y(v), fill=t["grid"])
                cv.create_text(ml - 6, Y(v), text=fx(v, dec), anchor="e", fill=t["muted"], font=fs)
        xt, xa, xb, _ = nice_ticks(t0, t1, max(2, min(6, iw // 80)))
        for v in xt:
            if t0 - 1e-9 <= v <= t1 + 1e-9:
                x = ml + (v - t0) / (t1 - t0) * iw
                cv.create_line(x, mt + ih, x, mt + ih + 4, fill=t["line"])
                cv.create_text(x, mt + ih + 6, text=f"{fx(v, 0)}s", anchor="n", fill=t["muted"], font=fs)
        cv.create_line(ml, mt + ih, W - mr, mt + ih, fill=t["line"])
        for s in vis:
            col, seg = t["c"][s["c"]], []
            for i, v in enumerate(list(s["y"]) + [None]):
                if v is None:
                    if len(seg) >= 2:
                        cv.create_line(*[p for xy in seg for p in xy], fill=col, width=2, dash=s.get("dash"),
                                       capstyle="round", joinstyle="round")
                    elif len(seg) == 1:
                        x, y = seg[0]
                        cv.create_oval(x - 3, y - 3, x + 3, y + 3, fill=col, outline=col)
                    seg = []
                else:
                    seg.append((X(i), Y(v)))
        self._g = (X, Y, vis, ml, mt, iw, ih, W)

    def on_move(self, e):
        if not self._g:
            return
        X, Y, vis, ml, mt, iw, ih, W = self._g
        cv, t, d, cfg = self.cv, self.app.t, self.app.data, self.cfg
        cv.delete("hv")
        if not (ml <= e.x <= ml + iw):
            return
        bi = min(range(d.n), key=lambda i: abs(X(i) - e.x))
        x = X(bi)
        cv.create_line(x, mt, x, mt + ih, fill=t["muted"], tags="hv")
        lines = [f"{d.clock[bi]} · {fx(d.T[bi], 1)}秒" + (" · 負荷区間" if d.in_phase(bi) else "")]
        unit = cfg.get("unit", "")
        for s in vis:
            v = s["y"][bi]
            if v is not None:
                y = Y(v)
                cv.create_oval(x - 4, y - 4, x + 4, y + 4, fill=t["c"][s["c"]], outline=t["surface"], width=2, tags="hv")
            lines.append(f"● {s['name']}: {fx(v, cfg.get('dec', 1))} {unit}".rstrip())
        self.app.tooltip(cv, e.x, e.y, lines, W)


# ---------------------------------------------------------------- app
class App:
    def __init__(self, root, start=None):
        self.root = root
        root.title("システムモニタ ビューア")
        root.geometry("1240x860")
        root.minsize(900, 600)
        self.raw = {k: None for k in KEYS + ["meta"]}
        self.data = Data(self.raw)
        self.dark = tk.BooleanVar(value=False)
        self.t = LIGHT
        fams = set(tkfont.families())
        pick = lambda cands, dflt: next((c for c in cands if c in fams), dflt)  # noqa: E731
        base = tkfont.nametofont("TkDefaultFont").actual("family")
        self.ff = pick(["Yu Gothic UI", "Meiryo UI", "Meiryo", "Hiragino Sans", "Noto Sans CJK JP", "Noto Sans JP", "IPAexGothic"], base)
        self.fm = pick(["Consolas", "Menlo", "DejaVu Sans Mono", "Noto Sans Mono CJK JP"], tkfont.nametofont("TkFixedFont").actual("family"))
        self.f_small = (self.ff, 9)
        self.f_tick = (self.fm, 8)
        self.f_mono = (self.fm, 9)
        self.style = ttk.Style()
        self.style.theme_use("clam")
        self.hm_metric = tk.StringVar(value="usage")
        self.psort = ("avg", True)
        self.charts = {}
        self.build_ui()
        self.apply_theme()
        if start:
            self.load_paths(start)

    # ---- UI construction
    def build_ui(self):
        top = ttk.Frame(self.root, padding=(14, 10, 14, 4))
        top.pack(fill="x")
        left = ttk.Frame(top)
        left.pack(side="left", fill="x", expand=True)
        ttk.Label(left, text="システムモニタ ビューア", style="H1.TLabel").pack(anchor="w")
        self.meta_lbl = ttk.Label(left, text="CSVを読み込むと表示されます", style="MutedBg.TLabel")
        self.meta_lbl.pack(anchor="w")
        self.files_lbl = ttk.Label(left, text="", style="MutedBg.TLabel")
        self.files_lbl.pack(anchor="w")
        right = ttk.Frame(top)
        right.pack(side="right")
        btns = ttk.Frame(right)
        btns.pack(anchor="e")
        ttk.Button(btns, text="フォルダを開く…", command=self.open_folder).pack(side="left", padx=4)
        ttk.Button(btns, text="ファイルを選ぶ…", command=self.open_files).pack(side="left", padx=4)
        ttk.Checkbutton(btns, text="ダークモード", variable=self.dark, command=self.apply_theme).pack(side="left", padx=(8, 0))

        self.nb = ttk.Notebook(self.root)
        self.nb.pack(fill="both", expand=True, padx=14, pady=(6, 14))
        self.tab_over, self.tab_ts, self.tab_hm, self.tab_pr, self.tab_meta = (ttk.Frame(self.nb, padding=10) for _ in range(5))
        for tab, name in [(self.tab_over, "概要"), (self.tab_ts, "時系列"), (self.tab_hm, "コア別"),
                          (self.tab_pr, "プロセス"), (self.tab_meta, "計測条件")]:
            self.nb.add(tab, text=f"  {name}  ")

        # 概要
        self.kpi_fr = ttk.Frame(self.tab_over)
        self.kpi_fr.pack(fill="x")
        box = ttk.Frame(self.tab_over, style="Card.TFrame", padding=14)
        box.pack(fill="x", pady=(12, 0))
        ttk.Label(box, text="この計測の要点", style="CardB.TLabel").pack(anchor="w")
        self.insight = tk.Text(box, wrap="word", height=8, relief="flat", borderwidth=0, highlightthickness=0,
                               padx=0, pady=6, spacing3=6, cursor="arrow")
        self.insight.pack(fill="x")

        # 時系列 (3行 x 2列)
        defs = [("cpu", "CPU使用率"), ("pow", "電力"), ("tmp", "温度"), ("frq", "CPU周波数"), ("ld", "ロードアベレージ"), ("mem", "メモリ使用量")]
        for i, (k, title) in enumerate(defs):
            c = LineChart(self.tab_ts, self, title)
            c.grid(row=i // 2, column=i % 2, sticky="nsew", padx=6, pady=6)
            self.charts[k] = c
        for r in range(3):
            self.tab_ts.rowconfigure(r, weight=1, uniform="r")
        for c in range(2):
            self.tab_ts.columnconfigure(c, weight=1, uniform="c")

        # コア別
        bar = ttk.Frame(self.tab_hm)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, text="指標:", style="MutedBg.TLabel").pack(side="left")
        for val, lab in [("usage", "使用率"), ("freq", "周波数"), ("temp", "温度")]:
            ttk.Radiobutton(bar, text=lab, value=val, variable=self.hm_metric, command=self.draw_heat).pack(side="left", padx=8)
        self.hm_note = ttk.Label(bar, text="行=論理CPU(P=高性能 / E=高効率)、列=計測時刻。セルにカーソルで値を表示", style="MutedBg.TLabel")
        self.hm_note.pack(side="right")
        self.hm = tk.Canvas(self.tab_hm, highlightthickness=0)
        self.hm.pack(fill="both", expand=True)
        self.hm.bind("<Configure>", lambda e: self.draw_heat())
        self.hm.bind("<Motion>", self.on_heat_move)
        self.hm.bind("<Leave>", lambda e: self.hm.delete("hv"))
        self.hm_cells = []

        # プロセス
        ptop = ttk.Frame(self.tab_pr)
        ptop.pack(fill="x", pady=(0, 6))
        ttk.Label(ptop, text="検索:", style="MutedBg.TLabel").pack(side="left")
        self.psearch = tk.StringVar()
        self.psearch.trace_add("write", lambda *_: self.fill_procs())
        ttk.Entry(ptop, textvariable=self.psearch, width=28).pack(side="left", padx=6)
        ttk.Label(ptop, text="CPU% は 1コア=100% 基準。列見出しで並べ替え", style="MutedBg.TLabel").pack(side="right")
        self.pchart = LineChart(self.tab_pr, self, "プロセス別CPU", "上位4プロセス")
        self.pchart.pack(fill="x", pady=(0, 8))
        self.pchart.cv.configure(height=150)
        wrap = ttk.Frame(self.tab_pr)
        wrap.pack(fill="both", expand=True)
        cols = [("name", "プロセス", 260, "w"), ("pid", "PID", 70, "e"), ("avg", "平均CPU%", 90, "e"), ("max", "最大CPU%", 90, "e"),
                ("share", "全体比", 80, "e"), ("rss", "平均RSS(MiB)", 110, "e"), ("thr", "スレッド", 70, "e")]
        self.tree = ttk.Treeview(wrap, columns=[c[0] for c in cols], show="headings", height=10)
        for key, lab, w, anc in cols:
            sortable = key in ("name", "avg", "max", "rss")
            self.tree.heading(key, text=lab, command=(lambda k=key: self.sort_procs(k)) if sortable else "")
            self.tree.column(key, width=w, anchor=anc, stretch=(key == "name"))
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        # 計測条件
        self.mtree = ttk.Treeview(self.tab_meta, columns=("k", "v"), show="headings")
        self.mtree.heading("k", text="項目")
        self.mtree.heading("v", text="値")
        self.mtree.column("k", width=220, stretch=False)
        self.mtree.column("v", width=800)
        self.mtree.pack(fill="both", expand=True)

        # ツールチップ用(Canvas上に描くので共通処理のみ)
        self.root.bind("<Control-o>", lambda e: self.open_folder())

    # ---- theme
    def apply_theme(self):
        self.t = DARK if self.dark.get() else LIGHT
        t, s = self.t, self.style
        self.root.configure(bg=t["bg"])
        ff = self.ff
        s.configure(".", background=t["bg"], foreground=t["fg"], fieldbackground=t["surface"], bordercolor=t["line"],
                    lightcolor=t["bg"], darkcolor=t["bg"], troughcolor=t["grid"], font=(ff, 10))
        s.configure("TFrame", background=t["bg"])
        s.configure("Card.TFrame", background=t["surface"], bordercolor=t["line"], relief="solid", borderwidth=1)
        s.configure("Plain.TFrame", background=t["surface"], borderwidth=0, relief="flat")
        s.configure("TLabel", background=t["bg"], foreground=t["fg"])
        s.configure("H1.TLabel", background=t["bg"], font=(ff, 16, "bold"))
        s.configure("MutedBg.TLabel", background=t["bg"], foreground=t["muted"], font=(self.fm, 9))
        s.configure("Card.TLabel", background=t["surface"], foreground=t["fg"])
        s.configure("CardB.TLabel", background=t["surface"], foreground=t["fg"], font=(ff, 11, "bold"))
        s.configure("Muted.TLabel", background=t["surface"], foreground=t["muted"], font=(ff, 9))
        s.configure("KpiL.TLabel", background=t["surface"], foreground=t["muted"], font=(ff, 9))
        s.configure("KpiV.TLabel", background=t["surface"], foreground=t["fg"], font=(self.fm, 20))
        s.configure("KpiS.TLabel", background=t["surface"], foreground=t["muted"], font=(self.fm, 9))
        s.configure("TCheckbutton", background=t["bg"], foreground=t["fg"])
        s.configure("Card.TCheckbutton", background=t["surface"], foreground=t["fg"], font=(ff, 9))
        s.map("TCheckbutton", background=[("active", t["bg"])])
        s.map("Card.TCheckbutton", background=[("active", t["surface"])])
        s.configure("TRadiobutton", background=t["bg"], foreground=t["fg"])
        s.map("TRadiobutton", background=[("active", t["bg"])])
        s.configure("TButton", background=t["surface"], foreground=t["fg"], bordercolor=t["line"], padding=(10, 4))
        s.map("TButton", background=[("active", t["sel"])])
        s.configure("TNotebook", background=t["bg"], bordercolor=t["line"])
        s.configure("TNotebook.Tab", background=t["grid"], foreground=t["muted"], padding=(8, 4))
        s.map("TNotebook.Tab", background=[("selected", t["surface"])], foreground=[("selected", t["fg"])])
        s.configure("Treeview", background=t["surface"], fieldbackground=t["surface"], foreground=t["fg"],
                    rowheight=24, bordercolor=t["line"], font=(ff, 10))
        s.configure("Treeview.Heading", background=t["grid"], foreground=t["fg"], font=(ff, 9, "bold"), relief="flat")
        s.map("Treeview", background=[("selected", t["sel"])], foreground=[("selected", t["fg"])])
        s.configure("TEntry", fieldbackground=t["surface"], foreground=t["fg"])
        s.configure("Vertical.TScrollbar", background=t["grid"], troughcolor=t["bg"], bordercolor=t["bg"], arrowcolor=t["muted"])
        self.insight.configure(bg=t["surface"], fg=t["fg"], font=(self.ff, 11))
        self.hm.configure(bg=t["bg"])
        self.refresh(rebuild_only=True)

    # ---- loading
    def open_folder(self):
        d = filedialog.askdirectory(title="計測CSVのあるフォルダを選択")
        if d:
            self.load_paths([d])

    def open_files(self):
        fl = filedialog.askopenfilenames(title="計測CSV / metadata.json を選択",
                                         filetypes=[("計測データ", "*.csv *.json"), ("すべて", "*.*")])
        if fl:
            self.load_paths(list(fl))

    def load_paths(self, paths):
        files = []
        for p in map(Path, paths):
            if p.is_dir():
                files += sorted(q for q in p.iterdir() if q.is_file())
            elif p.is_file():
                files.append(p)
        found, warns = {}, []
        for p in files:
            kind = classify(p)
            if not kind:
                continue
            try:
                found[kind] = json.loads(p.read_text(encoding="utf-8-sig")) if kind == "meta" else read_csv(p)
            except Exception as e:  # 壊れたファイルは警告にとどめる
                warns.append(f"{p.name}: 読み込めませんでした ({e})")
        if not any(k in found for k in KEYS):
            messagebox.showwarning("読み込めません", "対象のCSV(summary / cpus / power / temperatures / processes)が見つかりませんでした。\n" + "\n".join(warns))
            return
        self.raw = {k: found.get(k) for k in KEYS + ["meta"]}
        self.data = Data(self.raw)
        self.refresh()
        if warns:
            messagebox.showwarning("一部を読み込めませんでした", "\n".join(warns))

    # ---- rendering
    def refresh(self, rebuild_only=False):
        d, M = self.data, self.data.meta
        parts = [M.get("hostname"), M.get("cpu_model")]
        if d.n:
            first = (self.raw["summary"] or [{}])[0].get("timestamp_jst") or M.get("started_jst", "")
            parts += [f"{d.n}サンプル / {fx(d.T[-1] - d.T[0], 0)}秒", first[:19].replace("T", " ") if first else None,
                      f"論理CPU {d.ncpu}" if d.ncpu else None]
        parts = [p for p in parts if p]
        self.meta_lbl.configure(text=" · ".join(parts) if parts else "CSVを読み込むと表示されます")
        self.files_lbl.configure(text="  ".join(f"{'●' if self.raw.get(k) else '○'}{k}" for k in KEYS + ["meta"]).replace("meta", "metadata"))
        self.draw_kpis()
        self.insight.configure(state="normal")
        self.insight.delete("1.0", "end")
        for line in d.insights() or ["データがありません"]:
            self.insight.insert("end", "・" + line + "\n")
        self.insight.configure(state="disabled")
        self.set_charts()
        self.draw_heat()
        self.fill_procs()
        self.mtree.delete(*self.mtree.get_children())
        for k, v in M.items():
            self.mtree.insert("", "end", values=(k, json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else str(v)))

    def draw_kpis(self):
        d = self.data
        for w in self.kpi_fr.winfo_children():
            w.destroy()
        K = []
        if d.cpu:
            K.append(("CPU使用率(平均)", f"{fx(mean(d.cpu))} %", f"最大 {fx(vmax(d.cpu))} %"))
        if d.pkg:
            K.append(("パッケージ電力(平均)", f"{fx(mean(d.pkg))} W", f"最大 {fx(vmax(d.pkg))} W"))
        if d.t_pkg:
            K.append(("パッケージ温度(最大)", f"{fx(vmax(d.t_pkg), 0)} ℃", f"最小 {fx(vmin(d.t_pkg), 0)} ℃"))
        if d.mem:
            K.append(("メモリ使用(最大)", f"{fx(vmax(d.mem) / 2 ** 30, 2)} GiB",
                      f"搭載の {fx(vmax(d.mem) / d.mem_total * 100)} %" if d.mem_total else ""))
        if d.l1:
            K.append(("ロード 1分(最大)", fx(vmax(d.l1), 2), f"15分 最大 {fx(vmax(d.l15), 2)}"))
        for i, (l, v, s) in enumerate(K):
            c = ttk.Frame(self.kpi_fr, style="Card.TFrame", padding=(14, 10))
            c.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            self.kpi_fr.columnconfigure(i, weight=1, uniform="k")
            ttk.Label(c, text=l, style="KpiL.TLabel").pack(anchor="w")
            ttk.Label(c, text=v, style="KpiV.TLabel").pack(anchor="w")
            ttk.Label(c, text=s, style="KpiS.TLabel").pack(anchor="w")

    def set_charts(self):
        d, C = self.data, self.charts
        S = lambda i, name, y, **kw: dict(id=kw.pop("id", name), name=name, c=i, dash=DASHES[i], y=y, **kw)  # noqa: E731
        C["cpu"].set_config(dict(unit="%", ymin=0, ymax=100, dec=1, series=[S(0, "CPU使用率", d.cpu)] + ([S(1, "iowait", d.iow)] if d.iow else [])) if d.cpu else None, "全論理CPUの平均")
        C["pow"].set_config(dict(unit="W", ymin=0, dec=1, series=[S(i, n, y) for i, (n, y) in enumerate(d.power[:4])]) if d.power else None, "RAPL(区間平均)")
        if d.temps:
            ser = []
            for nm, y in (("パッケージ", d.t_pkg), ("Pコア平均", d.t_p), ("Eコア平均", d.t_e)):
                if y:
                    ser.append(S(len(ser), nm, y))
            for o in d.t_other:
                ser.append(S(len(ser), o.split(" · ")[0], d.temps[o], id=o, off="nvme" not in o.lower()))
            for s in ser:
                s["c"] = min(s["c"], 6)
                s["dash"] = DASHES[s["c"]]
            C["tmp"].set_config(dict(unit="℃", dec=1, series=ser), "凡例のチェックで表示切替")
        else:
            C["tmp"].set_config(None)
        fs = ([S(0, "Pコア平均", d.fP)] if d.fP else []) + ([S(1, "Eコア平均", d.fE)] if d.fE else [])
        C["frq"].set_config(dict(unit="MHz", ymin=0, dec=0, series=fs) if fs else None, "カーネル報告値")
        C["ld"].set_config(dict(unit="", ymin=0, dec=2, series=[S(0, "1分", d.l1), S(1, "5分", d.l5), S(2, "15分", d.l15)]) if d.l1 else None, "1分 / 5分 / 15分")
        C["mem"].set_config(dict(unit="GiB", ymin=0, dec=2, series=[S(0, "使用量", [None if v is None else v / 2 ** 30 for v in d.mem])]) if d.mem else None,
                            f"搭載 {fx(d.mem_total / 2 ** 30)} GiB" if d.mem_total else "")
        top = sorted(d.procs, key=lambda p: -p["avg"])[:4]
        top = [p for p in top if p["avg"] > 0]
        self.pchart.set_config(dict(unit="%", ymin=0, dec=1, series=[S(i, f"{p['name']} ({p['pid']})", p["cpu"], id=p["pid"]) for i, p in enumerate(top)]) if top else None)

    # ---- tooltip (canvas items)
    def tooltip(self, cv, x, y, lines, W):
        t = self.t
        txt = cv.create_text(0, 0, text="\n".join(lines), anchor="nw", fill=t["fg"], font=self.f_small, tags="hv")
        x0, y0, x1, y1 = cv.bbox(txt)
        w, h = x1 - x0 + 14, y1 - y0 + 10
        px = x + 14 if x + 14 + w < W else x - 14 - w
        py = max(2, y - h - 6)
        cv.coords(txt, px + 7, py + 5)
        box = cv.create_rectangle(px, py, px + w, py + h, fill=t["surface"], outline=t["line"], tags="hv")
        cv.tag_raise(txt, box)

    # ---- heatmap
    def draw_heat(self):
        cv, d, t = self.hm, self.data, self.t
        cv.delete("all")
        self.hm_cells = []
        W, H = cv.winfo_width(), cv.winfo_height()
        if W < 100 or H < 60:
            return
        if not d.cpu_ids:
            cv.create_text(W / 2, H / 2, text="cpus.csv が読み込まれていません", fill=t["muted"], font=self.f_small)
            return
        m = self.hm_metric.get()
        rows = []
        for cid in d.cpu_ids:
            v = d.use[cid] if m == "usage" else d.freq[cid] if m == "freq" else d.t_core.get(cid)
            rows.append((cid, d.cpu_info[cid], v))
        vals = [x for _, _, v in rows if v for x in v if x is not None]
        if not vals:
            cv.create_text(W / 2, H / 2, text="この指標のデータがありません", fill=t["muted"], font=self.f_small)
            return
        unit = {"usage": "%", "freq": " MHz", "temp": " ℃"}[m]
        ci = {"usage": 0, "freq": 2, "temp": 1}[m]
        lo = 0 if m == "usage" else math.floor(min(vals))
        hi = 100 if m == "usage" else math.ceil(max(vals))
        if hi <= lo:
            hi = lo + 1
        lm, tm, bm, gap = 80, 6, 44, 8
        n = d.n
        rh = max(8, min(22, (H - tm - bm - gap) / len(rows)))
        cw = (W - lm - 8) / n
        y, prev = tm, None
        for cid, (grp, core), v in rows:
            if prev and prev != grp:
                y += gap
            cv.create_text(lm - 8, y + rh / 2, text=f"{grp} · CPU {cid}", anchor="e", fill=t["muted"], font=self.f_tick)
            for i in range(n):
                x0 = lm + i * cw
                val = v[i] if v else None
                if val is None:
                    col = t["grid"]
                else:
                    col = blend(t["surface"], t["c"][ci], 0.06 + 0.94 * min(1, max(0, (val - lo) / (hi - lo))))
                cv.create_rectangle(x0, y, x0 + cw - 1, y + rh - 1, fill=col, width=0)
                if val is not None:
                    self.hm_cells.append((x0, y, x0 + cw, y + rh, cid, grp, core, i, val))
            y += rh
            prev = grp
        step = max(1, math.ceil(n / max(1, int((W - lm) / 48))))
        for i in range(0, n, step):
            cv.create_text(lm + i * cw + cw / 2, y + 4, text=f"{fx(d.T[i], 0)}s", anchor="n", fill=t["muted"], font=self.f_tick)
        ly = y + 24
        cv.create_text(lm, ly, text=f"{lo}{unit}", anchor="e", fill=t["muted"], font=self.f_tick)
        for k in range(60):
            cv.create_rectangle(lm + 6 + k * 3, ly - 4, lm + 9 + k * 3, ly + 4, fill=blend(t["surface"], t["c"][ci], 0.06 + 0.94 * k / 59), width=0)
        cv.create_text(lm + 6 + 180 + 6, ly, text=f"{hi}{unit}", anchor="w", fill=t["muted"], font=self.f_tick)
        self._hm_unit, self._hm_metric = unit, m

    def on_heat_move(self, e):
        cv = self.hm
        cv.delete("hv")
        for x0, y0, x1, y1, cid, grp, core, i, val in self.hm_cells:
            if x0 <= e.x < x1 and y0 <= e.y < y1:
                d = self.data
                self.tooltip(cv, e.x, e.y, [f"{d.clock[i]} · {fx(d.T[i], 1)}秒", f"{grp}コア · CPU {cid}(物理コア {core})",
                                            f"{fx(val, 0 if self._hm_metric == 'freq' else 1)}{self._hm_unit}"], cv.winfo_width())
                return

    # ---- processes
    def sort_procs(self, key):
        self.psort = (key, not self.psort[1]) if self.psort[0] == key else (key, key != "name")
        self.fill_procs()

    def fill_procs(self):
        d = self.data
        self.tree.delete(*self.tree.get_children())
        q = self.psearch.get().strip().lower()
        L = [p for p in d.procs if not q or q in p["name"].lower() or q in p["pid"]]
        key, desc = self.psort
        kf = {"name": lambda p: p["name"].lower(), "avg": lambda p: p["avg"], "max": lambda p: p["max"], "rss": lambda p: p["rss_avg"]}[key]
        L.sort(key=kf, reverse=desc)
        for p in L[:300]:
            self.tree.insert("", "end", values=(p["name"], p["pid"], fx(p["avg"]), fx(p["max"], 0),
                                                f"{fx(p['avg'] / d.ncpu)}%" if d.ncpu else "–",
                                                fx(p["rss_avg"] / 2 ** 20) if p["rss_avg"] else "–",
                                                int(p["thr"]) if p["thr"] is not None else "–"))


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    selftest = "--selftest" in args
    tab = next((int(a.split("=")[1]) for a in args if a.startswith("--tab=")), None)  # 起動時に開くタブ(0〜4)
    dark = "--dark" in args
    args = [a for a in args if a != "--selftest" and not a.startswith("--tab=") and a != "--dark"]
    root = tk.Tk()
    app = App(root, args or None)
    if dark:
        app.dark.set(True)
        app.apply_theme()
    if tab is not None:
        app.nb.select(tab)
    if selftest:  # 動作確認用: 描画してから要約を出力して終了
        root.update()
        for tab in (app.tab_ts, app.tab_hm, app.tab_pr):
            app.nb.select(tab)
            root.update()
        print("samples:", app.data.n, "| heat cells:", len(app.hm_cells), "| proc rows:", len(app.tree.get_children()))
        print("charts with data:", [k for k, c in app.charts.items() if c.cfg])
        return 0
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())