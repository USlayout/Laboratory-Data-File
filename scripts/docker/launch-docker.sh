#!/usr/bin/env bash
# =============================================================================
# launch-docker.sh
# Host Ubuntu 側から Docker コンテナを統一条件（--cpuset-cpus, --network,
# --memory, バインドマウント）で起動し、ホスト側の Docker/CPU 証跡も同時に保存します。
# =============================================================================
set -euo pipefail

DOCKER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS_ROOT="$(cd "${DOCKER_DIR}/.." && pwd)"

if (( $# == 0 )) || [[ "$1" == "--help" || "$1" == "-h" ]]; then
    cat <<EOF
Usage: bash $0 P|E cpu|memory|fio|iperf3|all [--runs N] [--cooldown SEC] [--monitor-url URL] [LABEL]

Host Ubuntu 側から Docker ベンチマーク用コンテナを起動します。
設定ファイル: ${DOCKER_DIR}/docker.conf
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
source "${DOCKER_DIR}/docker.conf"

if ! command -v docker >/dev/null 2>&1; then
    echo "ERROR: docker is not installed on Host." >&2
    exit 1
fi

case "${CORE_TYPE}" in
    P) TARGET_CPUS="${HOST_P_CPUS}" ;;
    E) TARGET_CPUS="${HOST_E_CPUS}" ;;
    *) echo "ERROR: Core type must be P or E." >&2; exit 1 ;;
esac

RESULTS_DIR="${BENCHMARK_OUTPUT_DIR:-${DOCKER_HOST_RESULTS_DIR}}"
FIO_HOST_DIR="${BENCHMARK_FIO_DIR:-${DOCKER_HOST_FIO_DIR}}"
mkdir -p "${RESULTS_DIR}"

# ホスト側のコンテキスト証跡を一時ディレクトリへ収集し、コンテナ内から結果フォルダへコピーさせる
HOST_CTX_DIR="$(mktemp -d "${RESULTS_DIR}/.docker-host-context.XXXXXXXX")"
cleanup_ctx() {
    rm -rf "${HOST_CTX_DIR}"
}
trap cleanup_ctx EXIT

{
    echo "timestamp_jst=$(TZ="Asia/Tokyo" date -Iseconds)"
    echo "core_type=${CORE_TYPE}"
    echo "cpuset_cpus=${TARGET_CPUS}"
    echo "docker_image=${DOCKER_IMAGE}"
    echo "docker_network=${DOCKER_NETWORK}"
    echo "docker_memory_limit=${DOCKER_MEMORY_LIMIT:-unlimited}"
    echo "docker_memory_swap=${DOCKER_MEMORY_SWAP:-default}"
    echo
    echo "===== docker version ====="
    docker version 2>&1 || true
    echo
    echo "===== docker image inspect ====="
    docker image inspect "${DOCKER_IMAGE}" --format 'Id={{.Id}} Created={{.Created}} Architecture={{.Architecture}}' 2>&1 || true
    echo
    echo "===== docker network inspect ${DOCKER_NETWORK} ====="
    docker network inspect "${DOCKER_NETWORK}" 2>&1 || true
} > "${HOST_CTX_DIR}/host_docker_meta.txt" 2>&1

{
    echo "===== Intel hybrid PMU ====="
    for f in /sys/bus/event_source/devices/cpu_core/cpus /sys/bus/event_source/devices/cpu_atom/cpus; do
        [[ -r "$f" ]] && printf '%s: %s\n' "$f" "$(cat "$f")"
    done
    echo
    echo "===== Host cpufreq / turbo / smt ====="
    for f in /sys/devices/system/cpu/smt/active \
             /sys/devices/system/cpu/intel_pstate/no_turbo \
             /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor; do
        [[ -r "$f" ]] && printf '%s: %s\n' "$f" "$(cat "$f")"
    done
    echo
    echo "===== Other running containers/VMs ====="
    docker ps --format '{{.Names}} ({{.Image}})' 2>&1 || true
    if command -v virsh >/dev/null 2>&1; then
        virsh list --state-running 2>&1 || true
    fi
} > "${HOST_CTX_DIR}/host_hardware_state.txt" 2>&1

docker_args=(
    run --rm
    --cpuset-cpus="${TARGET_CPUS}"
    --network "${DOCKER_NETWORK}"
    --add-host=host.docker.internal:host-gateway
    --mount "type=bind,src=${SCRIPTS_ROOT},dst=/scripts,readonly"
    --mount "type=bind,src=${RESULTS_DIR},dst=/results"
    --mount "type=bind,src=${HOST_CTX_DIR},dst=/external_context,readonly"
    -e BENCHMARK_OUTPUT_DIR=/results
    -e BENCHMARK_EXTERNAL_CONTEXT_DIR=/external_context
    -e BENCHMARK_IPERF_SERVER="${IPERF_SERVER_IP}"
    -e BENCHMARK_DOCKER_IMAGE="${DOCKER_IMAGE}"
    -e BENCHMARK_DOCKER_NETWORK="${DOCKER_NETWORK}"
)

if [[ -n "${DOCKER_MEMORY_LIMIT}" ]]; then
    docker_args+=(--memory="${DOCKER_MEMORY_LIMIT}")
fi
if [[ -n "${DOCKER_MEMORY_SWAP}" ]]; then
    docker_args+=(--memory-swap="${DOCKER_MEMORY_SWAP}")
fi
if [[ -n "${FIO_HOST_DIR}" ]]; then
    if [[ ! -d "${FIO_HOST_DIR}" ]]; then
        echo "ERROR: DOCKER_HOST_FIO_DIR does not exist: ${FIO_HOST_DIR}" >&2
        exit 1
    fi
    docker_args+=(
        --mount "type=bind,src=${FIO_HOST_DIR},dst=/bench-data"
        -e BENCHMARK_FIO_DIR=/bench-data
    )
fi
if [[ -n "${MONITOR_URL:-}" ]]; then
    docker_args+=(-e BENCHMARK_MONITOR_URL="${MONITOR_URL}")
fi

echo "[$(TZ="Asia/Tokyo" date -Iseconds)] Launching Docker benchmark (core=${CORE_TYPE}, cpus=${TARGET_CPUS}, workload=${WORKLOAD}, image=${DOCKER_IMAGE})"
docker "${docker_args[@]}" "${DOCKER_IMAGE}" bash /scripts/docker/run-docker.sh "${CORE_TYPE}" "${WORKLOAD}" "$@"
