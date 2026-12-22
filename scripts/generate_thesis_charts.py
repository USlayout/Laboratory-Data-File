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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n10-json", type=Path, required=True)
    ap.add_argument("--opt2-json", type=Path, default=None)
    ap.add_argument("--opt4-json", type=Path, default=None)
    ap.add_argument("--output-dir", type=Path, required=True)
    args = ap.parse_args()

    configure_fonts()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    data = json.loads(args.n10_json.read_text(encoding="utf-8"))
    ext = json.loads(args.opt2_json.read_text(encoding="utf-8")) if args.opt2_json and args.opt2_json.exists() else None
    opt4 = json.loads(args.opt4_json.read_text(encoding="utf-8")) if args.opt4_json and args.opt4_json.exists() else None

    plot_cpu_mem_pe(data["benchmarks"], data["monitor"], args.output_dir)
    plot_fio_pe_reversal(data["benchmarks"], data["monitor"], args.output_dir)
    plot_offload_comparison(data["benchmarks"], data["monitor"], ext, args.output_dir)
    plot_iperf3(data["benchmarks"], data["monitor"], args.output_dir)
    if opt4:
        plot_opt4_network(opt4, args.output_dir)
    print("Generated charts in:", args.output_dir)


if __name__ == "__main__":
    main()
