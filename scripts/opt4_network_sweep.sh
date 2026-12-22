#!/usr/bin/env bash
# =============================================================================
# opt4_network_sweep.sh
# Phase 2 ネットワーク最適化実験（OPT-4）を一括実行するスクリプトです：
#   1. Docker --network bridge vs --network host 比較（P/E）
#   2. UDP 目標送信レートスイープ（200M / 500M / 800M / 1G）＋ --get-server-output
# ※実行前に対向機 (192.168.50.65) で `iperf3 -s` を起動しておいてください。
# =============================================================================
set -euo pipefail

SCRIPTS_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "${SCRIPTS_ROOT}/benchmark.conf"

RUNS=5
RATES="200M,500M,800M,1G"
CORES="P,E"
INCLUDE_KVM=1
KVM_SSH_TARGET="${BENCHMARK_KVM_SSH:-benchmark@192.168.122.241}"

while (( $# )); do
    case "$1" in
        --runs) RUNS="$2"; shift 2 ;;
        --rates) RATES="$2"; shift 2 ;;
        --cores) CORES="$2"; shift 2 ;;
        --no-kvm) INCLUDE_KVM=0; shift ;;
        --help|-h)
            cat <<EOF
Usage: bash $0 [--runs N] [--rates 200M,500M,800M,1G] [--cores P,E] [--no-kvm]
対向機 ${IPERF_SERVER_IP}:5201 で iperf3 -s が稼働している状態で Host 上から実行します。
EOF
            exit 0
            ;;
        *) echo "ERROR: Unknown option: $1" >&2; exit 1 ;;
    esac
done

echo "[$(TZ="Asia/Tokyo" date -Iseconds)] Checking iperf3 server ${IPERF_SERVER_IP}:5201 ..."
if ! timeout 3 bash -c "</dev/tcp/${IPERF_SERVER_IP}/5201" 2>/dev/null; then
    echo "ERROR: ${IPERF_SERVER_IP}:5201 is unreachable. Start 'iperf3 -s' on the peer PC first." >&2
    exit 1
fi

IFS=',' read -r -a RATE_ARR <<< "${RATES}"
IFS=',' read -r -a CORE_ARR <<< "${CORES}"

# 1. Host & Docker (bridge vs host)
for core in "${CORE_ARR[@]}"; do
    for rate in "${RATE_ARR[@]}"; do
        echo "=== OPT-4 Host core=${core} udp=${rate} (runs=${RUNS}) ==="
        BENCHMARK_IPERF_UDP_RATE="${rate}" bash "${SCRIPTS_ROOT}/host/run-host.sh" "${core}" iperf3 --runs "${RUNS}" "opt4-udp-${rate}"
        sleep 4

        echo "=== OPT-4 Docker(bridge) core=${core} udp=${rate} (runs=${RUNS}) ==="
        BENCHMARK_DOCKER_NETWORK="bridge" BENCHMARK_IPERF_UDP_RATE="${rate}" \
            bash "${SCRIPTS_ROOT}/docker/launch-docker.sh" "${core}" iperf3 --runs "${RUNS}" "opt4-bridge-udp-${rate}"
        sleep 4

        echo "=== OPT-4 Docker(host) core=${core} udp=${rate} (runs=${RUNS}) ==="
        BENCHMARK_DOCKER_NETWORK="host" BENCHMARK_IPERF_UDP_RATE="${rate}" \
            BENCHMARK_MONITOR_URL="http://127.0.0.1:8765" \
            bash "${SCRIPTS_ROOT}/docker/launch-docker.sh" "${core}" iperf3 --runs "${RUNS}" "opt4-hostnet-udp-${rate}"
        sleep 4
    done
done

# 2. KVM & DOK (bridge vs host)
if [[ "${INCLUDE_KVM}" -eq 1 ]]; then
    for core in "${CORE_ARR[@]}"; do
        pin_mode="p-shared"
        [[ "${core}" == "E" ]] && pin_mode="e-shared"
        bash "${SCRIPTS_ROOT}/kvm/set_kvm_pinning.sh" "${pin_mode}" ubuntu-bench
        for rate in "${RATE_ARR[@]}"; do
            echo "=== OPT-4 KVM core=${core} udp=${rate} (runs=${RUNS}) ==="
            ssh -o BatchMode=yes "${KVM_SSH_TARGET}" \
                "cd ~/Laboratory-Data-File && BENCHMARK_IPERF_UDP_RATE=${rate} bash scripts/kvm/run-kvm.sh ${core} iperf3 --runs ${RUNS} opt4-udp-${rate}"
            sleep 4

            echo "=== OPT-4 DOK(bridge) core=${core} udp=${rate} (runs=${RUNS}) ==="
            ssh -o BatchMode=yes "${KVM_SSH_TARGET}" \
                "cd ~/Laboratory-Data-File && BENCHMARK_DOCKER_NETWORK=bridge BENCHMARK_IPERF_UDP_RATE=${rate} bash scripts/dok/launch-dok.sh ${core} iperf3 --runs ${RUNS} opt4-bridge-udp-${rate}"
            sleep 4

            echo "=== OPT-4 DOK(host) core=${core} udp=${rate} (runs=${RUNS}) ==="
            ssh -o BatchMode=yes "${KVM_SSH_TARGET}" \
                "cd ~/Laboratory-Data-File && BENCHMARK_DOCKER_NETWORK=host BENCHMARK_IPERF_UDP_RATE=${rate} bash scripts/dok/launch-dok.sh ${core} iperf3 --runs ${RUNS} opt4-hostnet-udp-${rate}"
            sleep 4
        done
    done
fi

echo "[$(TZ="Asia/Tokyo" date -Iseconds)] OPT-4 network optimization sweep complete!"
