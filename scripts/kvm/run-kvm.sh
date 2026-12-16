#!/usr/bin/env bash
set -euo pipefail

KVM_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS_ROOT="$(cd "${KVM_DIR}/.." && pwd)"

if (( $# == 0 )) || [[ "$1" == "--help" || "$1" == "-h" ]]; then
    cat <<EOF
Usage: bash $0 P|E cpu|memory|fio|iperf3|all [--runs N] [--cooldown SEC] [--monitor-url URL] [LABEL]

KVM ゲスト（Ubuntu VM内）専用ベンチマーク実行スクリプトです。
設定ファイル: ${KVM_DIR}/kvm.conf
※測定前後にホスト側で scripts/kvm/collect_kvm_host_info.sh を実行し、
  virsh vcpupin / emulatorpin / domblklist の証跡を保存してください。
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
source "${KVM_DIR}/kvm.conf"

case "${CORE_TYPE}" in
    P) HOST_CPUS="${HOST_P_CPUS}" ;;
    E) HOST_CPUS="${HOST_E_CPUS}" ;;
    *) echo "ERROR: Core type must be P or E." >&2; exit 1 ;;
esac

four_ids='^(0|[1-9][0-9]*)(,(0|[1-9][0-9]*)){3}$'
for pair in "GUEST_CPUS:${GUEST_CPUS}" "HOST_P_CPUS:${HOST_P_CPUS}" "HOST_E_CPUS:${HOST_E_CPUS}"; do
    name="${pair%%:*}"
    val="${pair#*:}"
    if [[ ! "${val}" =~ ${four_ids} ]] || [[ $(tr ',' '\n' <<< "${val}" | sort -u | wc -l) -ne 4 ]]; then
        echo "ERROR: ${name} in ${KVM_DIR}/kvm.conf must be four distinct comma-separated CPU IDs (got: '${val}')." >&2
        exit 1
    fi
done

if [[ "${SYSBENCH_THREADS}" != "4" ]]; then
    echo "ERROR: KVM profile requires SYSBENCH_THREADS=4." >&2
    exit 1
fi

export BENCHMARK_ENVIRONMENT="KVM"
export BENCHMARK_CORE_TYPE="${CORE_TYPE}"
export BENCHMARK_PROFILE_CPUS="${GUEST_CPUS}"
export BENCHMARK_HOST_CPUS="${HOST_CPUS}"
export BENCHMARK_ENV_CONFIG="${KVM_DIR}/kvm.conf"
export BENCHMARK_ENV_MODULE="${KVM_DIR}/env_kvm.sh"
export BENCHMARK_LOCAL_ONLY="${BENCHMARK_LOCAL_ONLY:-1}"

declare -a scripts
case "${WORKLOAD}" in
    cpu)    scripts=(sysbench_cpu_benchmark.sh) ;;
    memory) scripts=(sysbench_memory_benchmark.sh) ;;
    fio)    scripts=(fio_benchmark.sh) ;;
    iperf3) scripts=(iperf3_benchmark.sh) ;;
    all)    scripts=(sysbench_cpu_benchmark.sh sysbench_memory_benchmark.sh fio_benchmark.sh iperf3_benchmark.sh) ;;
    *)      echo "ERROR: Unknown workload: ${WORKLOAD}" >&2; exit 1 ;;
esac

for script in "${scripts[@]}"; do
    bash "${SCRIPTS_ROOT}/${script}" "$@"
done
