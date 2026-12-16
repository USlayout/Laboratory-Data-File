#!/usr/bin/env bash
# =============================================================================
# collect_kvm_host_info.sh
# ホストUbuntu側で実行し、KVM / DOK の外側VMのピン留め・メモリ・ディスク・NIC設定を
# 証跡として保存する専用スクリプトです。
# =============================================================================
set -euo pipefail

KVM_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "${KVM_DIR}/kvm.conf"

if [[ "${1:-}" == "--help" || "${1:-}" == "-h" ]]; then
    cat <<EOF
Usage: bash $0 [VM_NAME] [OUTPUT_DIR]

ホストUbuntu側で実行し、KVM/DOK実験の証跡（virsh vcpupin, emulatorpin,
iothreadinfo, dominfo, domblklist, domiflist, dumpxml, ホストCPU/温度/割り込み）を保存します。

既定の VM_NAME: ${KVM_VM_NAME}
EOF
    exit 0
fi

VM_NAME="${1:-${KVM_VM_NAME}}"
TIMESTAMP="$(TZ="Asia/Tokyo" date +"%Y%m%d-%H%M%S-JST")"
OUT_DIR="${2:-${HOME}/benchmark-results/kvm-host-evidence/${TIMESTAMP}-${VM_NAME}}"

if ! command -v virsh >/dev/null 2>&1; then
    echo "ERROR: virsh is not installed. Run this script on the KVM Host." >&2
    exit 1
fi

mkdir -p "${OUT_DIR}"

echo "[$(TZ="Asia/Tokyo" date -Iseconds)] Collecting KVM host evidence for VM '${VM_NAME}' -> ${OUT_DIR}"

virsh dominfo "${VM_NAME}" > "${OUT_DIR}/virsh_dominfo.txt" 2>&1 || true
virsh vcpupin "${VM_NAME}" --live > "${OUT_DIR}/virsh_vcpupin_live.txt" 2>&1 || true
virsh emulatorpin "${VM_NAME}" --live > "${OUT_DIR}/virsh_emulatorpin_live.txt" 2>&1 || true
virsh iothreadinfo "${VM_NAME}" --live > "${OUT_DIR}/virsh_iothreadinfo_live.txt" 2>&1 || true
virsh domblklist "${VM_NAME}" --details > "${OUT_DIR}/virsh_domblklist.txt" 2>&1 || true
virsh domiflist "${VM_NAME}" > "${OUT_DIR}/virsh_domiflist.txt" 2>&1 || true
virsh dumpxml "${VM_NAME}" > "${OUT_DIR}/virsh_dumpxml_live.xml" 2>&1 || true
virsh list --all > "${OUT_DIR}/virsh_list_all.txt" 2>&1 || true

{
    echo "timestamp_jst=$(TZ="Asia/Tokyo" date -Iseconds)"
    echo "===== Intel hybrid PMU ====="
    for f in /sys/bus/event_source/devices/cpu_core/cpus /sys/bus/event_source/devices/cpu_atom/cpus; do
        [[ -r "$f" ]] && printf '%s: %s\n' "$f" "$(cat "$f")"
    done
    echo
    echo "===== Host lscpu -e ====="
    lscpu -e=CPU,CORE,SOCKET,NODE,ONLINE,MAXMHZ 2>&1 || lscpu -e 2>&1 || true
    echo
    echo "===== Host cpufreq / turbo / smt ====="
    for f in /sys/devices/system/cpu/smt/active \
             /sys/devices/system/cpu/intel_pstate/no_turbo \
             /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor; do
        [[ -r "$f" ]] && printf '%s: %s\n' "$f" "$(cat "$f")"
    done
} > "${OUT_DIR}/host_cpu_state.txt" 2>&1

cp /proc/interrupts "${OUT_DIR}/host_interrupts.txt" 2>/dev/null || true
cp /proc/softirqs "${OUT_DIR}/host_softirqs.txt" 2>/dev/null || true

echo "Saved KVM host evidence to: ${OUT_DIR}"
