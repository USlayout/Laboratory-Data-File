#!/usr/bin/env bash

run_environment() {
    export BENCHMARK_ENVIRONMENT="$1"
    shift
    local script_dir
    script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    # shellcheck source=/dev/null
    source "$script_dir/benchmark.conf"

    if (( $# == 0 )) || [[ "$1" == --help || "$1" == -h ]]; then
        echo "Usage: bash $0 P|E cpu|memory|fio|iperf3|all [--runs N] [LABEL]"
        echo 'Set HOST_P_CPUS and HOST_E_CPUS in benchmark.conf to verified host CPU IDs.'
        return
    fi
    if (( $# < 2 )); then echo 'ERROR: Specify core type and workload.' >&2; return 1; fi
    export BENCHMARK_CORE_TYPE="$1"
    local workload="$2"
    shift 2
    local host_cpus selected
    case "$BENCHMARK_CORE_TYPE" in
        P) host_cpus="$HOST_P_CPUS" ;;
        E) host_cpus="$HOST_E_CPUS" ;;
        *) echo 'ERROR: Core type must be P or E.' >&2; return 1 ;;
    esac
    case "$BENCHMARK_ENVIRONMENT" in
        Host|Docker) selected="$host_cpus" ;;
        KVM|DOK) selected="$GUEST_CPUS" ;;
    esac
    local four_ids='^(0|[1-9][0-9]*)(,(0|[1-9][0-9]*)){3}$'
    local ids
    for ids in "$HOST_P_CPUS" "$HOST_E_CPUS" "$selected"; do
        if [[ ! "$ids" =~ $four_ids ]] ||
            [[ $(tr ',' '\n' <<< "$ids" | sort -u | wc -l) -ne 4 ]]; then
            echo 'ERROR: Configure four distinct comma-separated logical CPU IDs per condition.' >&2
            return 1
        fi
    done
    local cpu
    for cpu in ${HOST_P_CPUS//,/ }; do
        if [[ ",$HOST_E_CPUS," == *",$cpu,"* ]]; then
            echo 'ERROR: Host P and E CPU lists overlap.' >&2
            return 1
        fi
    done
    if [[ "$SYSBENCH_THREADS" != 4 ]]; then
        echo 'ERROR: These profiles require SYSBENCH_THREADS=4.' >&2
        return 1
    fi
    export BENCHMARK_PROFILE_CPUS="$selected" BENCHMARK_HOST_CPUS="$host_cpus"
    export BENCHMARK_LOCAL_ONLY=1
    local -a scripts
    case "$workload" in
        cpu) scripts=(sysbench_cpu_benchmark.sh) ;;
        memory) scripts=(sysbench_memory_benchmark.sh) ;;
        fio) scripts=(fio_benchmark.sh) ;;
        iperf3) scripts=(iperf3_benchmark.sh) ;;
        all) scripts=(sysbench_cpu_benchmark.sh sysbench_memory_benchmark.sh fio_benchmark.sh iperf3_benchmark.sh) ;;
        *) echo "ERROR: Unknown workload: $workload" >&2; return 1 ;;
    esac
    local script
    for script in "${scripts[@]}"; do bash "$script_dir/$script" "$@"; done
}
