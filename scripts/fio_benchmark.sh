#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "${SCRIPT_DIR}/common.sh"

parse_benchmark_args "$@"

if [[ -n "${FIO_WORK_DIR}" && ! -d "${FIO_WORK_DIR}" ]]; then
    echo "ERROR: fio work directory must already exist: ${FIO_WORK_DIR}" >&2
    exit 1
fi

start_benchmark fio fio "${MONITOR_TARGET_NAMES:-fio}"
WORK_ROOT="$(cd "${FIO_WORK_DIR:-$RUN_DIR}" && pwd -P)"
findmnt -T "${WORK_ROOT}" > "${RUN_DIR}/system_info/fio_mount.txt" 2>&1 || true
df -h "${WORK_ROOT}" > "${RUN_DIR}/system_info/fio_space.txt" 2>&1 || true

work_dir=''
cleanup_work_dir() {
    if [[ -n "${work_dir}" ]]; then
        rm -f -- "${work_dir}"/bench.*
        rmdir -- "${work_dir}" 2>/dev/null || true
    fi
    monitor_stop_recording
}
trap cleanup_work_dir EXIT

run_job() {
    local name="$1" operation="$2" block="$3" jobs="$4" depth="$5"
    shift 5
    record_timeline_event "phase_start" "fio" "${RUN_NUMBER}" "${name}" "" "" "rw=${operation} bs=${block} jobs=${jobs} iodepth=${depth}"
    "${CPU_PREFIX[@]}" fio \
        --name="${name}" --directory="${work_dir}" --filename_format='bench.$jobnum' \
        --direct=1 --ioengine=libaio --rw="${operation}" --bs="${block}" \
        --size="${FIO_SIZE}" --numjobs="${jobs}" --iodepth="${depth}" \
        --group_reporting --output-format=json --output="${OUT_DIR}/fio_${name}.json" "$@" &
    local bench_pid=$!
    record_timeline_event "process_spawned" "fio" "${RUN_NUMBER}" "${name}" "${bench_pid}" "" ""
    wait "${bench_pid}"
    record_timeline_event "phase_end" "fio" "${RUN_NUMBER}" "${name}" "${bench_pid}" "0" ""
}

for ((RUN_NUMBER=1; RUN_NUMBER<=BENCHMARK_RUNS; RUN_NUMBER++)); do
    OUT_DIR="${RUN_DIR}/fio/run$(printf '%02d' "${RUN_NUMBER}")"
    mkdir -p "${OUT_DIR}"
    work_dir="$(mktemp -d "${WORK_ROOT}/.benchmark-fio.XXXXXXXX")"

    # Fully write one file per job outside the timed measurements.
    log "fio run ${RUN_NUMBER}/${BENCHMARK_RUNS}: preparing four files"
    record_timeline_event "run_start" "fio" "${RUN_NUMBER}" "all" "" "" ""
    run_job prepare write 1M 4 1 --end_fsync=1
    timed=(--runtime="${FIO_RUNTIME}" --time_based --allow_file_create=0 --overwrite=1)
    run_job seq_write write 1M 1 1 "${timed[@]}"
    run_job seq_read read 1M 1 1 "${timed[@]}"
    run_job rand_write randwrite 4k 4 32 "${timed[@]}"
    run_job rand_read randread 4k 4 32 "${timed[@]}"
    record_timeline_event "run_end" "fio" "${RUN_NUMBER}" "all" "" "0" ""

    rm -f -- "${work_dir}"/bench.*
    rmdir -- "${work_dir}" 2>/dev/null || true
    work_dir=''

    cooldown_between_runs "${RUN_NUMBER}"
done

finish_benchmark
