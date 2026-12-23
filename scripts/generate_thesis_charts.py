#!/usr/bin/env python3
"""Generate publication-quality charts (PNG 300dpi + SVG) for graduation thesis."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def configure_fonts():
    # Use Japanese-capable fonts available on Windows / Linux
    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["font.sans-serif"] = [
        "Yu Gothic", "Meiryo", "MS Gothic",
        "Noto Sans CJK JP", "IPAGothic", "DejaVu Sans",
    ]
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["figure.dpi"] = 150
    plt.rcParams["savefig.dpi"] = 300
    plt.rcParams["axes.grid"] = True
    plt.rcParams["grid.alpha"] = 0.25


def save_fig(fig, out_dir: Path, stem: str):
    fig.tight_layout()
    fig.savefig(out_dir / f"{stem}.png", dpi=300, bbox_inches="tight")
    fig.savefig(out_dir / f"{stem}.svg", bbox_inches="tight")
    plt.close(fig)


def plot_cpu_mem_pe(b, m, out_dir: Path):
    envs = ["Host", "Docker", "KVM", "DOK"]
    x = np.arange(len(envs))
    w = 0.36

    fig, axes = plt.subplots(2, 2, figsize=(13, 9))
    c_p, c_e = "#0ea5a4", "#2563eb"

    # (0,0) CPU events/sec
    ax = axes[0, 0]
    p_med = [b[e]["P"]["cpu_eps"]["median"] for e in envs]
    e_med = [b[e]["E"]["cpu_eps"]["median"] for e in envs]
    ax.bar(x - w / 2, p_med, w, label="Pコア (0,2,4,6)", color=c_p)
    ax.bar(x + w / 2, e_med, w, label="Eコア (8,10,12,14)", color=c_e)
    ax.set_title("sysbench CPU 処理性能（中央値, n=10）")
    ax.set_ylabel("events / sec")
    ax.set_ylim(0, max(e_med) * 1.25)
    ax.set_xticks(x, envs)
    ax.legend(loc="upper right", ncol=2, frameon=True)

    # (0,1) CPU Power Efficiency (events/sec/W)
    ax = axes[0, 1]
    p_eff = [b[e]["P"]["cpu_eps"]["median"] / m[f"2026-12-16-sysbench-cpu-{e}-P-n10"]["avg_pkg_w"] for e in envs]
    e_eff = [b[e]["E"]["cpu_eps"]["median"] / m[f"2026-12-16-sysbench-cpu-{e}-E-n10"]["avg_pkg_w"] for e in envs]
    ax.bar(x - w / 2, p_eff, w, label="Pコア (41.3–42.0W)", color=c_p)
    ax.bar(x + w / 2, e_eff, w, label="Eコア (30.2–30.9W)", color=c_e)
    ax.set_title("sysbench CPU 電力効率（Perf/W, n=10）")
    ax.set_ylabel("events / sec / Watt")
    ax.set_ylim(0, max(e_eff) * 1.25)
    ax.set_xticks(x, envs)
    ax.legend(loc="upper right", ncol=2, frameon=True)

    # (1,0) Memory Read/Write
    ax = axes[1, 0]
    p_mr = [b[e]["P"]["mem_read_mibs"]["median"] for e in envs]
    e_mr = [b[e]["E"]["mem_read_mibs"]["median"] for e in envs]
    ax.bar(x - w / 2, p_mr, w, label="Pコア Read", color=c_p)
    ax.bar(x + w / 2, e_mr, w, label="Eコア Read", color=c_e)
    ax.set_title("sysbench Memory READ 転送速度（100G, n=10）")
    ax.set_ylabel("MiB / sec")
    ax.set_xticks(x, envs)
    ax.set_ylim(0, 46000)
    ax.legend(loc="upper right", ncol=2, frameon=True)

    # (1,1) Memory Read Power Efficiency
    ax = axes[1, 1]
    p_me = [b[e]["P"]["mem_read_mibs"]["median"] / m[f"2026-12-16-sysbench-memory-{e}-P-n10"]["avg_pkg_w"] for e in envs]
    e_me = [b[e]["E"]["mem_read_mibs"]["median"] / m[f"2026-12-16-sysbench-memory-{e}-E-n10"]["avg_pkg_w"] for e in envs]
    ax.bar(x - w / 2, p_me, w, label="Pコア (37.3–37.5W)", color=c_p)
    ax.bar(x + w / 2, e_me, w, label="Eコア (25.3–25.6W)", color=c_e)
    ax.set_title("sysbench Memory READ 電力効率（Perf/W, n=10）")
    ax.set_ylabel("MiB / sec / Watt")
    ax.set_ylim(0, max(e_me) * 1.25)
    ax.set_xticks(x, envs)
    ax.legend(loc="upper right", ncol=2, frameon=True)

    fig.suptitle("図1. CPU・メモリ性能および電力効率（4環境 × P/E, n=10）", fontsize=14, fontweight="bold")
    save_fig(fig, out_dir, "fig01_cpu_memory_pe_perf_per_watt")


def plot_fio_pe_reversal(b, m, out_dir: Path):
    envs = ["Host", "Docker", "KVM", "DOK"]
    x = np.arange(len(envs))
    w = 0.36
    c_p, c_e = "#0ea5a4", "#2563eb"

    fig, axes = plt.subplots(1, 3, figsize=(16, 5))

    # Rand Read IOPS
    ax = axes[0]
    p_iops = [b[e]["P"]["fio"]["rand_read"]["iops"]["median"] / 1000 for e in envs]
    e_iops = [b[e]["E"]["fio"]["rand_read"]["iops"]["median"] / 1000 for e in envs]
    ax.bar(x - w / 2, p_iops, w, label="Pコア (p-shared)", color=c_p)
    ax.bar(x + w / 2, e_iops, w, label="Eコア (e-shared)", color=c_e)
    ax.set_title("fio Random READ IOPS（kIOPS）")
    ax.set_ylabel("kIOPS（中央値）")
    ax.set_xticks(x, envs)
    ax.legend()

    # Rand Read p99 Latency
    ax = axes[1]
    p_p99 = [b[e]["P"]["fio"]["rand_read"]["clat_p99_us"]["median"] for e in envs]
    e_p99 = [b[e]["E"]["fio"]["rand_read"]["clat_p99_us"]["median"] for e in envs]
    ax.bar(x - w / 2, p_p99, w, label="Pコア (p-shared)", color=c_p)
    ax.bar(x + w / 2, e_p99, w, label="Eコア (e-shared)", color=c_e)
    ax.set_title("fio Random READ p99 テール遅延（低いほど良）")
    ax.set_ylabel("p99 Latency (µs)")
    ax.set_xticks(x, envs)
    ax.legend()

    # Rand Read IOPS / W
    ax = axes[2]
    p_pw = [b[e]["P"]["fio"]["rand_read"]["iops"]["median"] / m[f"2026-12-16-fio-{e}-P-n10"]["avg_pkg_w"] / 1000 for e in envs]
    e_pw = [b[e]["E"]["fio"]["rand_read"]["iops"]["median"] / m[f"2026-12-16-fio-{e}-E-n10"]["avg_pkg_w"] / 1000 for e in envs]
    ax.bar(x - w / 2, p_pw, w, label="Pコア", color=c_p)
    ax.bar(x + w / 2, e_pw, w, label="Eコア", color=c_e)
    ax.set_title("fio Random READ 電力効率（kIOPS/W）")
    ax.set_ylabel("kIOPS / Watt")
    ax.set_xticks(x, envs)
    ax.legend()

    fig.suptitle("図2. ストレージ（fio, cache=none io=native）の4環境 × P/E 比較（n=10）", fontsize=14, fontweight="bold")
    save_fig(fig, out_dir, "fig02_fio_4env_pe_p99_efficiency")


def plot_offload_comparison(b, m, ext, out_dir: Path):
    # Build entries dynamically: KVM (and DOK if extended JSON exists)
    entries = [
        ("KVM\ne-shared", b["KVM"]["E"]["fio"], m["2026-12-16-fio-KVM-E-n10"]["avg_pkg_w"], "#64748b"),
        ("KVM\np-shared", b["KVM"]["P"]["fio"], m["2026-12-16-fio-KVM-P-n10"]["avg_pkg_w"], "#0ea5a4"),
        ("KVM\np-offload-e\n(提案)", b["KVM_offload_e"], m["2026-12-16-fio-KVM-P-opt2-p-offload-e-n10"]["avg_pkg_w"], "#f59e0b"),
    ]
    if ext:
        eb, em = ext.get("benchmarks", {}), ext.get("monitor", {})
        if "KVM_iothread_e" in eb:
            entries.append(("KVM\np-offload-e\n+IOThread(E)", eb["KVM_iothread_e"], em[ext["labels"]["KVM_iothread_e"]]["avg_pkg_w"], "#ef4444"))
        entries.append(("DOK\np-shared", b["DOK"]["P"]["fio"], m["2026-12-16-fio-DOK-P-n10"]["avg_pkg_w"], "#0284c7"))
        if "DOK_offload_e" in eb:
            entries.append(("DOK\np-offload-e\n(提案)", eb["DOK_offload_e"], em[ext["labels"]["DOK_offload_e"]]["avg_pkg_w"], "#f97316"))
        if "DOK_iothread_e" in eb:
            entries.append(("DOK\np-offload-e\n+IOThread(E)", eb["DOK_iothread_e"], em[ext["labels"]["DOK_iothread_e"]]["avg_pkg_w"], "#dc2626"))

    labels = [e[0] for e in entries]
    x = np.arange(len(labels))
    colors = [e[3] for e in entries]

    fig, axes = plt.subplots(1, 3, figsize=(max(14, len(entries) * 2.5), 5.2))

    # (0) Rand Read & Write IOPS
    ax = axes[0]
    w = 0.38
    rr = [e[1]["rand_read"]["iops"]["median"] / 1000 for e in entries]
    rw = [e[1]["rand_write"]["iops"]["median"] / 1000 for e in entries]
    rr_sd = [e[1]["rand_read"]["iops"]["sd"] / 1000 for e in entries]
    rw_sd = [e[1]["rand_write"]["iops"]["sd"] / 1000 for e in entries]
    ax.bar(x - w / 2, rr, w, yerr=rr_sd, capsize=3, label="Rand Read", color="#2563eb")
    ax.bar(x + w / 2, rw, w, yerr=rw_sd, capsize=3, label="Rand Write", color="#10b981")
    ax.set_title("Random IOPS（中央値 ± SD, n=10）")
    ax.set_ylabel("kIOPS")
    ax.set_xticks(x, labels, fontsize=9)
    ax.legend()

    # (1) p99 Tail Latency
    ax = axes[1]
    p99_r = [e[1]["rand_read"]["clat_p99_us"]["median"] for e in entries]
    p99_w = [e[1]["rand_write"]["clat_p99_us"]["median"] for e in entries]
    ax.bar(x - w / 2, p99_r, w, label="Rand Read p99", color="#dc2626")
    ax.bar(x + w / 2, p99_w, w, label="Rand Write p99", color="#f59e0b")
    ax.set_title("p99 テール遅延（低いほど良）")
    ax.set_ylabel("p99 Latency (µs)")
    ax.set_xticks(x, labels, fontsize=9)
    ax.legend()

    # (2) Rand Read Power Efficiency (kIOPS/W)
    ax = axes[2]
    eff = [e[1]["rand_read"]["iops"]["median"] / e[2] / 1000 for e in entries]
    bars = ax.bar(x, eff, 0.55, color=colors)
    for bar, val, e in zip(bars, eff, entries):
        ax.text(bar.get_x() + bar.get_width() / 2, val + 0.25, f"{val:.1f}\n({e[2]:.1f}W)", ha="center", va="bottom", fontsize=8.5)
    ax.set_title("Rand Read 電力効率（kIOPS/W & 平均電力）")
    ax.set_ylabel("kIOPS / Watt")
    ax.set_ylim(0, max(eff) * 1.25)
    ax.set_xticks(x, labels, fontsize=9)

    fig.suptitle("図3. ハイブリッドCPU非対称オフロード（p-offload-e / IOThread分離）の効果（n=10）", fontsize=14, fontweight="bold")
    save_fig(fig, out_dir, "fig03_asymmetric_offload_iothread")


def plot_iperf3(b, m, out_dir: Path):
    envs = ["Host", "Docker", "KVM", "DOK"]
    x = np.arange(len(envs))
    w = 0.36
    c_p, c_e = "#0ea5a4", "#2563eb"

    fig, axes = plt.subplots(1, 3, figsize=(16, 5))

    ax = axes[0]
    p_tcp = [b[e]["P"]["iperf_tcp_mbps"]["median"] for e in envs]
    e_tcp = [b[e]["E"]["iperf_tcp_mbps"]["median"] for e in envs]
    ax.bar(x - w / 2, p_tcp, w, label="Pコア", color=c_p)
    ax.bar(x + w / 2, e_tcp, w, label="Eコア", color=c_e)
    ax.set_title("iperf3 TCP 受信スループット（n=10）")
    ax.set_ylabel("Mbit / sec")
    ax.set_ylim(800, 960)
    ax.set_xticks(x, envs)
    ax.legend()

    ax = axes[1]
    p_loss = [b[e]["P"]["iperf_udp_loss_pct"]["median"] for e in envs]
    e_loss = [b[e]["E"]["iperf_udp_loss_pct"]["median"] for e in envs]
    ax.bar(x - w / 2, p_loss, w, label="Pコア", color=c_p)
    ax.bar(x + w / 2, e_loss, w, label="Eコア", color=c_e)
    ax.set_title("iperf3 UDP 1G パケット損失率（低いほど良）")
    ax.set_ylabel("UDP Loss (%)")
    ax.set_xticks(x, envs)
    ax.legend()

    ax = axes[2]
    p_w = [m[f"2026-12-16-iperf3-{e}-P-n10"]["avg_pkg_w"] for e in envs]
    e_w = [m[f"2026-12-16-iperf3-{e}-E-n10"]["avg_pkg_w"] for e in envs]
    ax.bar(x - w / 2, p_w, w, label="Pコア", color=c_p)
    ax.bar(x + w / 2, e_w, w, label="Eコア", color=c_e)
    ax.set_title("iperf3 実行時 RAPL パッケージ平均電力")
    ax.set_ylabel("Power (Watt)")
    ax.set_xticks(x, envs)
    ax.legend()

    fig.suptitle("図4. ネットワーク性能・UDP損失率・消費電力（4環境 × P/E, n=10）", fontsize=14, fontweight="bold")
    save_fig(fig, out_dir, "fig04_iperf3_4env_pe_loss_power")


def plot_opt4_network(opt4, out_dir: Path):
    pa, sw = opt4["part_a"], opt4["sweep"]
    fig, axes = plt.subplots(1, 3, figsize=(16.5, 5.2))

    # (0) Part A: Docker & DOK bridge vs host UDP 1G Loss (%)
    ax = axes[0]
    groups = ["Docker P", "Docker E", "DOK P", "DOK E"]
    x = np.arange(len(groups))
    w = 0.36
    b_vals = [pa["Docker"]["P"]["bridge"]["udp_loss_pct"]["median"],
              pa["Docker"]["E"]["bridge"]["udp_loss_pct"]["median"],
              pa["DOK"]["P"]["bridge"]["udp_loss_pct"]["median"],
              pa["DOK"]["E"]["bridge"]["udp_loss_pct"]["median"]]
    h_vals = [pa["Docker"]["P"]["host"]["udp_loss_pct"]["median"],
              pa["Docker"]["E"]["host"]["udp_loss_pct"]["median"],
              pa["DOK"]["P"]["host"]["udp_loss_pct"]["median"],
              pa["DOK"]["E"]["host"]["udp_loss_pct"]["median"]]
    b_sd = [pa["Docker"]["P"]["bridge"]["udp_loss_pct"]["sd"],
            pa["Docker"]["E"]["bridge"]["udp_loss_pct"]["sd"],
            pa["DOK"]["P"]["bridge"]["udp_loss_pct"]["sd"],
            pa["DOK"]["E"]["bridge"]["udp_loss_pct"]["sd"]]
    h_sd = [pa["Docker"]["P"]["host"]["udp_loss_pct"]["sd"],
            pa["Docker"]["E"]["host"]["udp_loss_pct"]["sd"],
            pa["DOK"]["P"]["host"]["udp_loss_pct"]["sd"],
            pa["DOK"]["E"]["host"]["udp_loss_pct"]["sd"]]
    ax.bar(x - w / 2, b_vals, w, yerr=b_sd, capsize=3, label="--network bridge", color="#ef4444")
    ax.bar(x + w / 2, h_vals, w, yerr=h_sd, capsize=3, label="--network host", color="#0ea5a4")
    ax.set_title("OPT-4a: UDP 1G 損失率（bridge vs host, n=5）")
    ax.set_ylabel("UDP Loss (%)")
    ax.set_ylim(0, 8.0)
    ax.set_xticks(x, groups)
    ax.legend(loc="upper left")

    # (1) Part B: UDP Rate Sweep (P-core)
    rates = ["200M", "500M", "800M", "1G"]
    rx = np.arange(len(rates))
    styles = [
        ("Host", "#0ea5a4", "o", "-"),
        ("Docker-host", "#10b981", "s", "--"),
        ("Docker-bridge", "#f59e0b", "^", "-"),
        ("KVM", "#2563eb", "D", "-"),
        ("DOK-bridge", "#ef4444", "v", "-"),
        ("DOK-host", "#8b5cf6", "x", ":"),
    ]
    for idx, core, title in [(1, "P", "OPT-4b: UDP レート別損失率（Pコア, n=3）"),
                             (2, "E", "OPT-4c: UDP レート別損失率（Eコア, n=3）")]:
        ax = axes[idx]
        for env, col, mk, ls in styles:
            ys = [sw[env][core][r]["loss_pct"]["median"] for r in rates]
            ax.plot(rx, ys, marker=mk, linestyle=ls, color=col, linewidth=2, markersize=6, label=env)
        ax.set_title(title)
        ax.set_ylabel("UDP Loss (%)")
        ax.set_xlabel("目標送信レート")
        ax.set_ylim(0, 7.5)
        ax.set_xticks(rx, rates)
        ax.legend(loc="upper left", fontsize=8.5, ncol=2)

    fig.suptitle("図5. ネットワーク最適化（OPT-4: bridge vs host & UDP レートスイープ 200M–1G）", fontsize=14, fontweight="bold")
    save_fig(fig, out_dir, "fig05_opt4_network_host_bridge_udp_sweep")


def _p3_color(key: str) -> str:
    if "p-offload-e" in key:
        return "#f97316"  # orange: proposed asymmetric offload + IOThread(E)
    if key.endswith("_E") or "e-shared" in key:
        return "#2563eb"  # blue: E-core
    return "#0ea5a4"      # teal: P-core


def _p3_label(key: str) -> str:
    mapping = {
        "Host_P": "Host (P)",
        "Host_E": "Host (E)",
        "Docker-bridge_P": "Docker-bridge (P)",
        "Docker-bridge_E": "Docker-bridge (E)",
        "Docker-host_P": "Docker-host (P)",
        "Docker-host_E": "Docker-host (E)",
        "KVM_p-shared": "KVM (p-shared)",
        "KVM_e-shared": "KVM (e-shared)",
        "KVM_p-offload-e": "KVM (p-offload-e+IOE)",
        "DOK-bridge_p-shared": "DOK-bridge (p-shared)",
        "DOK-bridge_e-shared": "DOK-bridge (e-shared)",
        "DOK-bridge_p-offload-e": "DOK-bridge (p-offload-e+IOE)",
        "DOK-host_p-offload-e": "DOK-host (p-offload-e+IOE)",
    }
    return mapping.get(key, key)


def plot_phase3_nginx(p3_hd: dict, p3_kd: dict, out_dir: Path):
    all_nx = {**p3_hd["nginx"], **p3_kd["nginx"]}
    order = [
        "Host_P", "Host_E",
        "Docker-bridge_P", "Docker-bridge_E",
        "Docker-host_P", "Docker-host_E",
        "KVM_p-shared", "KVM_e-shared", "KVM_p-offload-e",
        "DOK-bridge_p-shared", "DOK-bridge_e-shared", "DOK-bridge_p-offload-e",
        "DOK-host_p-offload-e",
    ]
    keys = [k for k in order if k in all_nx]
    labels = [_p3_label(k) for k in keys]
    colors = [_p3_color(k) for k in keys]
    y = np.arange(len(keys))

    rps = [all_nx[k]["concurrencies"]["c128"]["req_per_sec"]["median"] / 1000.0 for k in keys]
    rps_sd = [all_nx[k]["concurrencies"]["c128"]["req_per_sec"]["sd"] / 1000.0 for k in keys]
    watts = [all_nx[k]["monitor"]["phases"]["measure_c128"]["avg_pkg_w"] for k in keys]
    eff = [all_nx[k]["concurrencies"]["c128"]["req_per_sec"]["median"] / w for k, w in zip(keys, watts)]

    fig, axes = plt.subplots(1, 3, figsize=(16.5, 6.2), sharey=True)

    # (0) Throughput (k req/s)
    ax = axes[0]
    ax.barh(y, rps, xerr=rps_sd, color=colors, capsize=2.5, height=0.72)
    ax.set_yticks(y, labels)
    ax.invert_yaxis()
    ax.set_xlabel("スループット（×1,000 req/s）")
    ax.set_title("Nginx c=128 スループット（中央値±SD）")
    ax.set_xlim(0, 275)
    for yi, v, s in zip(y, rps, rps_sd):
        ax.text(v + s + 3.5, yi, f"{v:.1f}k", va="center", fontsize=8.5)

    # (1) RAPL Power (W)
    ax = axes[1]
    ax.barh(y, watts, color=colors, height=0.72)
    ax.set_xlabel("RAPL パッケージ消費電力（W）")
    ax.set_title("Nginx c=128 消費電力（低いほど省電力）")
    ax.set_xlim(0, 72)
    for yi, v in zip(y, watts):
        ax.text(v + 1.0, yi, f"{v:.1f} W", va="center", fontsize=8.5)

    # (2) Power Efficiency (req/s / W)
    ax = axes[2]
    ax.barh(y, eff, color=colors, height=0.72)
    ax.set_xlabel("電力効率（req/s / Watt）")
    ax.set_title("Nginx c=128 電力効率（高いほど高効率）")
    ax.set_xlim(0, 10800)
    for yi, v in zip(y, eff):
        ax.text(v + 140, yi, f"{v:,.0f}", va="center", fontsize=8.5)

    from matplotlib.patches import Patch
    handles = [
        Patch(facecolor="#0ea5a4", label="Pコア（0,2,4,6）"),
        Patch(facecolor="#2563eb", label="Eコア（8,10,12,14）"),
        Patch(facecolor="#f97316", label="提案構成: p-offload-e + IOThread(E)"),
    ]
    fig.legend(handles=handles, loc="lower center", ncol=3, bbox_to_anchor=(0.5, 0.01), frameon=True)
    fig.suptitle("図6. 実用Webサーバー性能（Phase 3A: Nginx + wrk 64B, c=128, n=5）", fontsize=14, fontweight="bold")
    fig.tight_layout(rect=[0, 0.06, 1, 0.94])
    out_dir.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_dir / "fig06_phase3_nginx_4env_pe_power.png", dpi=220)
    fig.savefig(out_dir / "fig06_phase3_nginx_4env_pe_power.svg")
    plt.close(fig)


def plot_phase3_postgres(p3_hd: dict, p3_kd: dict, out_dir: Path):
    all_pg = {**p3_hd["pgbench"], **p3_kd["pgbench"]}
    order = [
        "Host_P", "Host_E",
        "Docker-bridge_P", "Docker-bridge_E",
        "Docker-host_P", "Docker-host_E",
        "KVM_p-shared", "KVM_e-shared", "KVM_p-offload-e",
        "DOK-bridge_p-shared", "DOK-bridge_e-shared", "DOK-bridge_p-offload-e",
        "DOK-host_p-offload-e",
    ]
    keys = [k for k in order if k in all_pg]
    labels = [_p3_label(k) for k in keys]
    colors = [_p3_color(k) for k in keys]
    y = np.arange(len(keys))

    sel_tps = [all_pg[k]["modes"]["select-only"]["tps"]["median"] / 1000.0 for k in keys]
    sel_sd = [all_pg[k]["modes"]["select-only"]["tps"]["sd"] / 1000.0 for k in keys]
    tpc_tps = [all_pg[k]["modes"]["tpcb-like"]["tps"]["median"] for k in keys]
    tpc_sd = [all_pg[k]["modes"]["tpcb-like"]["tps"]["sd"] for k in keys]
    tpc_p99 = [all_pg[k]["modes"]["tpcb-like"]["lat_p99_ms"]["median"] for k in keys]
    tpc_w = [all_pg[k]["monitor"]["phases"]["measure_tpcb-like"]["avg_pkg_w"] for k in keys]
    tpc_eff = [t / w for t, w in zip(tpc_tps, tpc_w)]

    fig, axes = plt.subplots(2, 2, figsize=(16.0, 10.2), sharey=True)

    # (0,0) select-only TPS
    ax = axes[0, 0]
    ax.barh(y, sel_tps, xerr=sel_sd, color=colors, capsize=2.5, height=0.72)
    ax.set_yticks(y, labels)
    ax.invert_yaxis()
    ax.set_xlabel("スループット（×1,000 TPS）")
    ax.set_title("select-only（読み取り専用, c=32）: 全環境でPコア優位")
    ax.set_xlim(0, 136)
    for yi, v, s in zip(y, sel_tps, sel_sd):
        ax.text(v + s + 1.8, yi, f"{v:.1f}k", va="center", fontsize=8.5)

    # (0,1) tpcb-like TPS
    ax = axes[0, 1]
    ax.barh(y, tpc_tps, xerr=tpc_sd, color=colors, capsize=2.5, height=0.72)
    ax.set_xlabel("スループット（TPS, fsync=on）")
    ax.set_title("tpcb-like（読み書きOLTP）: 非対称オフロードでKVM +13.8% / DOK +17.8%")
    ax.set_xlim(0, 11800)
    for yi, v, s in zip(y, tpc_tps, tpc_sd):
        ax.text(v + s + 150, yi, f"{v:,.0f}", va="center", fontsize=8.5)

    # (1,0) tpcb-like p99 latency
    ax = axes[1, 0]
    ax.barh(y, tpc_p99, color=colors, height=0.72)
    ax.set_xlabel("p99 トランザクション遅延（ms, 低いほど良好）")
    ax.set_title("tpcb-like p99 テール遅延（中央値）")
    ax.set_xlim(0, 12.0)
    for yi, v in zip(y, tpc_p99):
        ax.text(v + 0.15, yi, f"{v:.2f} ms", va="center", fontsize=8.5)

    # (1,1) tpcb-like Power Efficiency (TPS/W)
    ax = axes[1, 1]
    ax.barh(y, tpc_eff, color=colors, height=0.72)
    ax.set_xlabel("電力効率（TPS / Watt）")
    ax.set_title("tpcb-like 電力効率（TPS/W）＆ RAPL消費電力")
    ax.set_xlim(0, 500)
    for yi, v, w in zip(y, tpc_eff, tpc_w):
        ax.text(v + 6, yi, f"{v:.0f} ({w:.1f}W)", va="center", fontsize=8.2)

    from matplotlib.patches import Patch
    handles = [
        Patch(facecolor="#0ea5a4", label="Pコア（0,2,4,6）"),
        Patch(facecolor="#2563eb", label="Eコア（8,10,12,14）"),
        Patch(facecolor="#f97316", label="提案構成: p-offload-e + IOThread(E)"),
    ]
    fig.legend(handles=handles, loc="lower center", ncol=3, bbox_to_anchor=(0.5, 0.008), frameon=True)
    fig.suptitle("図7. 実用DBサーバー性能（Phase 3B: PostgreSQL 18 + pgbench s=50, c=32, fsync=on, n=5）", fontsize=14, fontweight="bold")
    fig.tight_layout(rect=[0, 0.04, 1, 0.955])
    out_dir.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_dir / "fig07_phase3_postgres_4env_offload_power.png", dpi=220)
    fig.savefig(out_dir / "fig07_phase3_postgres_4env_offload_power.svg")
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n10-json", type=Path, required=True)
    ap.add_argument("--opt2-json", type=Path, default=None)
    ap.add_argument("--opt4-json", type=Path, default=None)
    ap.add_argument("--p3-hd-json", type=Path, default=None)
    ap.add_argument("--p3-kd-json", type=Path, default=None)
    ap.add_argument("--output-dir", type=Path, required=True)
    args = ap.parse_args()

    configure_fonts()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    data = json.loads(args.n10_json.read_text(encoding="utf-8"))
    ext = json.loads(args.opt2_json.read_text(encoding="utf-8")) if args.opt2_json and args.opt2_json.exists() else None
    opt4 = json.loads(args.opt4_json.read_text(encoding="utf-8")) if args.opt4_json and args.opt4_json.exists() else None
    p3_hd = json.loads(args.p3_hd_json.read_text(encoding="utf-8")) if args.p3_hd_json and args.p3_hd_json.exists() else None
    p3_kd = json.loads(args.p3_kd_json.read_text(encoding="utf-8")) if args.p3_kd_json and args.p3_kd_json.exists() else None

    plot_cpu_mem_pe(data["benchmarks"], data["monitor"], args.output_dir)
    plot_fio_pe_reversal(data["benchmarks"], data["monitor"], args.output_dir)
    plot_offload_comparison(data["benchmarks"], data["monitor"], ext, args.output_dir)
    plot_iperf3(data["benchmarks"], data["monitor"], args.output_dir)
    if opt4:
        plot_opt4_network(opt4, args.output_dir)
    if p3_hd and p3_kd:
        plot_phase3_nginx(p3_hd, p3_kd, args.output_dir)
        plot_phase3_postgres(p3_hd, p3_kd, args.output_dir)
    print("Generated charts in:", args.output_dir)


if __name__ == "__main__":
    main()
