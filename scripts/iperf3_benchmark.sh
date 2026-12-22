#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "${SCRIPT_DIR}/common.sh"

BENCHMARK_RUNS="${IPERF_RUNS}"
parse_benchmark_args "$@"

for value in "${IPERF_INTERVAL_SECONDS}" "${IPERF_RETRIES}" "${IPERF_RETRY_INTERVAL_SECONDS}"; do
    if [[ ! "${value}" =~ ^(0|[1-9][0-9]*)$ ]]; then
        echo 'ERROR: iperf3 intervals and retries must be nonnegative integers' >&2
        exit 1
    fi
done

require_command python3
start_benchmark iperf3 iperf3 "${MONITOR_TARGET_NAMES:-iperf3}"

validate_iperf_json() {
    python3 - "$1" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as result:
    data = json.load(result)
if data.get("error") or not data.get("end"):
    sys.exit(data.get("error") or "iperf3 JSON has no end summary")
PY
}

# 接続確認も測定自体で行う。失敗した試行は別名で保存する。
run_iperf() {
    local protocol="$1"
    shift
    local attempt=1
    local result="${OUT_DIR}/iperf3_${protocol}"
    while true; do
        log "iperf3 ${protocol}: run ${RUN_NUMBER}/${BENCHMARK_RUNS}, attempt ${attempt}"
        record_timeline_event "phase_start" "iperf3" "${RUN_NUMBER}" "${protocol}" "" "" "attempt=${attempt}"
        local rc=0
        "${CPU_PREFIX[@]}" iperf3 -c "${IPERF_SERVER_IP}" \
            -t "${IPERF_DURATION}" -J --get-server-output "$@" \
            > "${result}.attempt${attempt}.json" 2> "${result}.attempt${attempt}.stderr" &
        local bench_pid=$!
        record_timeline_event "process_spawned" "iperf3" "${RUN_NUMBER}" "${protocol}" "${bench_pid}" "" "attempt=${attempt}"
        wait "${bench_pid}" || rc=$?

        if [[ "${rc}" -eq 0 ]] && validate_iperf_json "${result}.attempt${attempt}.json" 2>> "${result}.attempt${attempt}.stderr"; then
            mv "${result}.attempt${attempt}.json" "${result}.json"
            record_timeline_event "phase_end" "iperf3" "${RUN_NUMBER}" "${protocol}" "${bench_pid}" "0" "attempt=${attempt}"
            return 0
        fi
        record_timeline_event "phase_failed" "iperf3" "${RUN_NUMBER}" "${protocol}" "${bench_pid}" "${rc}" "attempt=${attempt}"
        if (( attempt > IPERF_RETRIES )); then
            log "ERROR: ${protocol} failed after ${attempt} attempts"
            echo "${protocol} failed after ${attempt} attempts" > "${OUT_DIR}/FAILED.txt"
            return 1
        fi
        log "Retrying in ${IPERF_RETRY_INTERVAL_SECONDS} seconds..."
        sleep "${IPERF_RETRY_INTERVAL_SECONDS}"
        attempt=$((attempt + 1))
    done
}

for ((RUN_NUMBER=1; RUN_NUMBER<=BENCHMARK_RUNS; RUN_NUMBER++)); do
    OUT_DIR="${RUN_DIR}/iperf3/run$(printf '%02d' "${RUN_NUMBER}")"
    mkdir -p "${OUT_DIR}"
    record_timeline_event "run_start" "iperf3" "${RUN_NUMBER}" "all" "" "" ""
    run_iperf tcp
    sleep "${IPERF_INTERVAL_SECONDS}"
    run_iperf udp -u -b "${IPERF_UDP_TARGET_RATE}"
    record_timeline_event "run_end" "iperf3" "${RUN_NUMBER}" "all" "" "0" ""
    if (( RUN_NUMBER < BENCHMARK_RUNS )); then
        sleep "${IPERF_INTERVAL_SECONDS}"
        cooldown_between_runs "${RUN_NUMBER}"
    fi
done

finish_benchmark
