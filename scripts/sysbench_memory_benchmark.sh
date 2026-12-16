#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "${SCRIPT_DIR}/common.sh"

MEMORY_BLOCK_SIZE="${SYSBENCH_MEMORY_BLOCK_SIZE:-256M}"
MEMORY_SCOPE="${SYSBENCH_MEMORY_SCOPE:-local}"

parse_benchmark_args "$@"
start_benchmark sysbench-memory sysbench "${MONITOR_TARGET_NAMES:-sysbench}"

for ((RUN_NUMBER=1; RUN_NUMBER<=BENCHMARK_RUNS; RUN_NUMBER++)); do
    OUT_DIR="${RUN_DIR}/sysbench/run$(printf '%02d' "${RUN_NUMBER}")"
    mkdir -p "${OUT_DIR}/memory"

    log "sysbench memory WRITE: run ${RUN_NUMBER}/${BENCHMARK_RUNS}"
    record_timeline_event "run_start" "sysbench-memory" "${RUN_NUMBER}" "write" "" "" "bs=${MEMORY_BLOCK_SIZE} scope=${MEMORY_SCOPE}"
    "${CPU_PREFIX[@]}" sysbench memory \
        --memory-block-size="${MEMORY_BLOCK_SIZE}" \
        --memory-scope="${MEMORY_SCOPE}" \
        --memory-total-size="${SYSBENCH_MEMORY_TOTAL_SIZE}" \
        --memory-oper=write \
        --threads="${SYSBENCH_THREADS}" \
        --time=0 \
        run \
        > "${OUT_DIR}/memory/sysbench_memory_write.txt" 2>&1 &
    bench_pid=$!
    record_timeline_event "process_spawned" "sysbench-memory" "${RUN_NUMBER}" "write" "${bench_pid}" "" ""
    wait "${bench_pid}"
    record_timeline_event "run_end" "sysbench-memory" "${RUN_NUMBER}" "write" "${bench_pid}" "0" ""

    log "sysbench memory READ: run ${RUN_NUMBER}/${BENCHMARK_RUNS}"
    record_timeline_event "run_start" "sysbench-memory" "${RUN_NUMBER}" "read" "" "" "bs=${MEMORY_BLOCK_SIZE} scope=${MEMORY_SCOPE}"
    "${CPU_PREFIX[@]}" sysbench memory \
        --memory-block-size="${MEMORY_BLOCK_SIZE}" \
        --memory-scope="${MEMORY_SCOPE}" \
        --memory-total-size="${SYSBENCH_MEMORY_TOTAL_SIZE}" \
        --memory-oper=read \
        --threads="${SYSBENCH_THREADS}" \
        --time=0 \
        run \
        > "${OUT_DIR}/memory/sysbench_memory_read.txt" 2>&1 &
    bench_pid=$!
    record_timeline_event "process_spawned" "sysbench-memory" "${RUN_NUMBER}" "read" "${bench_pid}" "" ""
    wait "${bench_pid}"
    record_timeline_event "run_end" "sysbench-memory" "${RUN_NUMBER}" "read" "${bench_pid}" "0" ""

    cooldown_between_runs "${RUN_NUMBER}"
done

finish_benchmark
