#!/usr/bin/env bash
# =============================================================================
# launch-dok.sh
# KVM ゲスト Ubuntu 側から DOK (Docker on KVM) コンテナを統一条件で起動し、
# ゲスト側の Docker・virtio・CPU/RAM 証跡も同時に保存します。
# =============================================================================
set -euo pipefail

DOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS_ROOT="$(cd "${DOK_DIR}/.." && pwd)"

if (( $# == 0 )) || [[ "$1" == "--help" || "$1" == "-h" ]]; then
    cat <<EOF
Usage: bash $0 P|E cpu|memory|fio|iperf3|all [--runs N] [--cooldown SEC] [--monitor-url URL] [LABEL]

KVM ゲスト Ubuntu 側から DOK（Docker on KVM）ベンチマーク用コンテナを起動します。
設定ファイル: ${DOK_DIR}/dok.conf
※外側VMのホストピン留め証跡はホスト側で scripts/kvm/collect_kvm_host_info.sh を実行して保存してください。
EOF
    exit 0
fi

if (( $# < 2 )); then
    echo "ERROR: Specify core type (P|E) and workload (cpu|memory|fio|iperf3|all)." >&2
    exit 1
fi

CORE_TYPE="$1"
WORKLOAD="$2"
shift 2

# shellcheck source=/dev/null
source "${SCRIPTS_ROOT}/benchmark.conf"
# shellcheck source=/dev/null
source "${DOK_DIR}/dok.conf"

if ! command -v docker >/dev/null 2>&1; then
    echo "ERROR: docker is not installed inside the KVM guest." >&2
    exit 1
fi
if ! grep -qw 'hypervisor' /proc/cpuinfo 2>/dev/null; then
    echo "ERROR: Hypervisor not detected. Run launch-dok.sh inside the KVM guest, not on bare-metal Host." >&2
    exit 1
fi

case "${CORE_TYPE}" in
    P|E) ;;
    *) echo "ERROR: Core type must be P or E." >&2; exit 1 ;;
esac

RESULTS_DIR="${BENCHMARK_OUTPUT_DIR:-${DOK_GUEST_RESULTS_DIR}}"
FIO_GUEST_DIR="${BENCHMARK_FIO_DIR:-${DOK_GUEST_FIO_DIR}}"
mkdir -p "${RESULTS_DIR}"

# KVMゲスト側のコンテキスト証跡を収集し、コンテナ内の結果フォルダへ引き渡す
GUEST_CTX_DIR="$(mktemp -d "${RESULTS_DIR}/.dok-guest-context.XXXXXXXX")"
cleanup_ctx() {
    rm -rf "${GUEST_CTX_DIR}"
}
trap cleanup_ctx EXIT

{
    echo "timestamp_jst=$(TZ="Asia/Tokyo" date -Iseconds)"
    echo "kvm_vm_name=${KVM_VM_NAME:-unspecified}"
    echo "core_type=${CORE_TYPE}"
    echo "guest_cpuset_cpus=${GUEST_CPUS}"
    echo "docker_image=${DOCKER_IMAGE}"
    echo "docker_network=${DOCKER_NETWORK}"
    echo "docker_memory_limit=${DOCKER_MEMORY_LIMIT:-unlimited}"
    echo "docker_memory_swap=${DOCKER_MEMORY_SWAP:-default}"
    echo
    echo "===== docker version (in KVM guest) ====="
    docker version 2>&1 || true
    echo
    echo "===== docker image inspect ====="
    docker image inspect "${DOCKER_IMAGE}" --format 'Id={{.Id}} Created={{.Created}} Architecture={{.Architecture}}' 2>&1 || true
    echo
    echo "===== docker network inspect ${DOCKER_NETWORK} ====="
    docker network inspect "${DOCKER_NETWORK}" 2>&1 || true
} > "${GUEST_CTX_DIR}/guest_docker_meta.txt" 2>&1

{
    echo "===== KVM guest systemd-detect-virt ====="
    systemd-detect-virt 2>&1 || true
    echo
    echo "===== KVM guest lscpu -e ====="
    lscpu -e=CPU,CORE,ONLINE 2>&1 || lscpu -e 2>&1 || true
    echo
    echo "===== KVM guest free -h & swapon ====="
    free -h 2>&1 || true
    swapon --show 2>&1 || true
    echo
    echo "===== KVM guest lspci ====="
    lspci -nn 2>&1 || true
    echo
    echo "===== KVM guest ip route get ${IPERF_SERVER_IP} ====="
    ip route get "${IPERF_SERVER_IP}" 2>&1 || true
} > "${GUEST_CTX_DIR}/guest_vm_state.txt" 2>&1

docker_args=(
    run --rm
    --cpuset-cpus="${GUEST_CPUS}"
    --network "${DOCKER_NETWORK}"
    --mount "type=bind,src=${SCRIPTS_ROOT},dst=/scripts,readonly"
    --mount "type=bind,src=${RESULTS_DIR},dst=/results"
    --mount "type=bind,src=${GUEST_CTX_DIR},dst=/external_context,readonly"
    -e BENCHMARK_OUTPUT_DIR=/results
    -e BENCHMARK_EXTERNAL_CONTEXT_DIR=/external_context
    -e BENCHMARK_IPERF_SERVER="${IPERF_SERVER_IP}"
    -e BENCHMARK_DOCKER_IMAGE="${DOCKER_IMAGE}"
    -e BENCHMARK_DOCKER_NETWORK="${DOCKER_NETWORK}"
    -e BENCHMARK_KVM_VM_NAME="${KVM_VM_NAME}"
)

if [[ -n "${DOCKER_MEMORY_LIMIT}" ]]; then
    docker_args+=(--memory="${DOCKER_MEMORY_LIMIT}")
fi
if [[ -n "${DOCKER_MEMORY_SWAP}" ]]; then
    docker_args+=(--memory-swap="${DOCKER_MEMORY_SWAP}")
fi
if [[ -n "${FIO_GUEST_DIR}" ]]; then
    if [[ ! -d "${FIO_GUEST_DIR}" ]]; then
        echo "ERROR: DOK_GUEST_FIO_DIR does not exist: ${FIO_GUEST_DIR}" >&2
        exit 1
    fi
    docker_args+=(
        --mount "type=bind,src=${FIO_GUEST_DIR},dst=/bench-data"
        -e BENCHMARK_FIO_DIR=/bench-data
    )
fi
if [[ -n "${MONITOR_URL:-}" ]]; then
    docker_args+=(-e BENCHMARK_MONITOR_URL="${MONITOR_URL}")
fi

echo "[$(TZ="Asia/Tokyo" date -Iseconds)] Launching DOK benchmark (core=${CORE_TYPE}, guest_cpus=${GUEST_CPUS}, workload=${WORKLOAD}, image=${DOCKER_IMAGE})"
docker "${docker_args[@]}" "${DOCKER_IMAGE}" bash /scripts/dok/run-dok.sh "${CORE_TYPE}" "${WORKLOAD}" "$@"
