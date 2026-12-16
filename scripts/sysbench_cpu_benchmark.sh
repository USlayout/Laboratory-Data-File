#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "${SCRIPT_DIR}/common.sh"

parse_benchmark_args "$@"
start_benchmark sysbench-cpu sysbench "${MONITOR_TARGET_NAMES:-sysbench}"

for ((RUN_NUMBER=1; RUN_NUMBER<=BENCHMARK_RUNS; RUN_NUMBER++)); do
    OUT_DIR="${RUN_DIR}/sysbench/run$(printf '%02d' "${RUN_NUMBER}")"
    mkdir -p "${OUT_DIR}/cpu"
    log "sysbench CPU: run ${RUN_NUMBER}/${BENCHMARK_RUNS}"

    record_timeline_event "run_start" "sysbench-cpu" "${RUN_NUMBER}" "cpu" "" "" ""
    "${CPU_PREFIX[@]}" sysbench cpu \
        --cpu-max-prime="${SYSBENCH_CPU_MAX_PRIME}" \
        --threads="${SYSBENCH_THREADS}" \
        --time="${SYSBENCH_CPU_TIME}" \
        run \
        > "${OUT_DIR}/cpu/sysbench_cpu_result.txt" 2>&1 &
    bench_pid=$!
    record_timeline_event "process_spawned" "sysbench-cpu" "${RUN_NUMBER}" "cpu" "${bench_pid}" "" ""
    wait "${bench_pid}"
    record_timeline_event "run_end" "sysbench-cpu" "${RUN_NUMBER}" "cpu" "${bench_pid}" "0" ""

    cooldown_between_runs "${RUN_NUMBER}"
done

finish_benchmark
