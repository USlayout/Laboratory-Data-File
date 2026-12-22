#!/usr/bin/env bash
# =============================================================================
# set_kvm_pinning.sh
# ホストUbuntu側で実行し、KVM/DOK 外側VMの CPU ピニングを安全に切り替え、
# 切り替え直後の証跡を自動保存します（Phase 1 & Phase 2 OPT-1/OPT-2 対応）。
# =============================================================================
set -euo pipefail

KVM_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "${KVM_DIR}/kvm.conf"

if (( $# == 0 )) || [[ "$1" == "--help" || "$1" == "-h" ]]; then
    cat <<EOF
Usage: bash $0 <MODE> [VM_NAME] [--config]

Modes:
  p-shared     : vCPU=P(0,2,4,6), emulator=P(0,2,4,6)   [Phase 1 Pコアベースライン]
  e-shared     : vCPU=E(8,10,12,14), emulator=E(8,10,12,14) [Phase 1 Eコアベースライン]
  p-offload-e  : vCPU=P(0,2,4,6), emulator=E(8,10,12,14) [Phase 2 独自提案: 非対称オフロード]
  e-offload-p  : vCPU=E(8,10,12,14), emulator=P(0,2,4,6) [対照実験: 逆非対称配置]
  unpinned     : vCPU=0-19, emulator=0-19               [Phase 2 OPT-1: ピニングなし]

Options:
  --config     : ライブ適用に加え、VM停止後も維持されるよう永続XMLにも反映する
                 （既定は --live のみ）

既定 VM_NAME: ${KVM_VM_NAME}
EOF
    exit 0
fi

MODE="$1"
shift
VM_NAME="${KVM_VM_NAME}"
PERSIST=0

while (( $# )); do
    case "$1" in
        --config) PERSIST=1; shift ;;
        *) VM_NAME="$1"; shift ;;
    esac
done

if ! command -v virsh >/dev/null 2>&1; then
    echo "ERROR: virsh is not installed. Run this script on the KVM Host." >&2
    exit 1
fi

IFS=',' read -r -a P_ARR <<< "${HOST_P_CPUS}"
IFS=',' read -r -a E_ARR <<< "${HOST_E_CPUS}"

if [[ "${#P_ARR[@]}" -ne 4 || "${#E_ARR[@]}" -ne 4 ]]; then
    echo "ERROR: HOST_P_CPUS and HOST_E_CPUS in ${KVM_DIR}/kvm.conf must each have 4 CPUs." >&2
    exit 1
fi

declare -a VCPU_TARGETS
EMU_TARGET=""

case "${MODE}" in
    p-shared)
        VCPU_TARGETS=("${P_ARR[@]}")
        EMU_TARGET="${HOST_P_CPUS}"
        ;;
    e-shared)
        VCPU_TARGETS=("${E_ARR[@]}")
        EMU_TARGET="${HOST_E_CPUS}"
        ;;
    p-offload-e)
        VCPU_TARGETS=("${P_ARR[@]}")
        EMU_TARGET="${HOST_E_CPUS}"
        ;;
    e-offload-p)
        VCPU_TARGETS=("${E_ARR[@]}")
        EMU_TARGET="${HOST_P_CPUS}"
        ;;
    unpinned)
        ALL_RANGE="0-$(($(nproc) - 1))"
        VCPU_TARGETS=("${ALL_RANGE}" "${ALL_RANGE}" "${ALL_RANGE}" "${ALL_RANGE}")
        EMU_TARGET="${ALL_RANGE}"
        ;;
    *)
        echo "ERROR: Unknown mode '${MODE}'. Use --help for valid modes." >&2
        exit 1
        ;;
esac

FLAGS=(--live)
if [[ "${PERSIST}" -eq 1 ]]; then
    FLAGS+=(--config)
fi

echo "[$(TZ="Asia/Tokyo" date -Iseconds)] Applying KVM pinning mode='${MODE}' to VM '${VM_NAME}' (flags: ${FLAGS[*]})"
for idx in 0 1 2 3; do
    virsh vcpupin "${VM_NAME}" "${idx}" "${VCPU_TARGETS[${idx}]}" "${FLAGS[@]}"
done
virsh emulatorpin "${VM_NAME}" "${EMU_TARGET}" "${FLAGS[@]}"

# 専用 IOThread が存在する場合はすべて EMU_TARGET へピン留めする
iothread_ids=$(virsh iothreadinfo "${VM_NAME}" --live 2>/dev/null | awk 'NR>2 && $1 ~ /^[0-9]+$/ {print $1}' || true)
if [[ -n "${iothread_ids}" ]]; then
    for tid in ${iothread_ids}; do
        virsh iothreadpin "${VM_NAME}" "${tid}" "${EMU_TARGET}" "${FLAGS[@]}"
    done
fi

echo "===== Current Live Pinning (${VM_NAME}) ====="
virsh vcpupin "${VM_NAME}" --live
virsh emulatorpin "${VM_NAME}" --live
if [[ -n "${iothread_ids}" ]]; then
    virsh iothreadinfo "${VM_NAME}" --live
fi

TIMESTAMP="$(TZ="Asia/Tokyo" date +"%Y%m%d-%H%M%S-JST")"
EVIDENCE_DIR="${HOME}/benchmark-results/kvm-host-evidence/${TIMESTAMP}-${VM_NAME}-${MODE}"
bash "${KVM_DIR}/collect_kvm_host_info.sh" "${VM_NAME}" "${EVIDENCE_DIR}"
