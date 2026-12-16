#!/usr/bin/env bash
# =============================================================================
# web_nginx_benchmark.sh
# 外部負荷生成機から Nginx 静的配信を wrk で測定するスクリプトです。
# ウォームアップ30秒＋本測定60秒を各同時接続数（既定: 16,128）で実行し、
# runs_timeline.csv と resource-monitor-20261116 への同期マーカーを自動記録します。
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "${SCRIPT_DIR}/common.sh"

WEB_TARGET_URL=""
WEB_CONCURRENCIES="${BENCHMARK_WRK_CONCURRENCIES:-16,128}"
WEB_THREADS="${BENCHMARK_WRK_THREADS:-4}"
WEB_WARMUP="${BENCHMARK_WRK_WARMUP:-30s}"
WEB_DURATION="${BENCHMARK_WRK_DURATION:-60s}"
WEB_TIMEOUT="${BENCHMARK_WRK_TIMEOUT:-5s}"
TARGET_ENV="Host"
TARGET_CORE="P"
TARGET_HOST_CPUS="${HOST_P_CPUS}"
LABEL=""

usage() {
    cat <<EOF
Usage: bash $0 --url URL --env Host|KVM|Docker|DOK --core P|E [options] [LABEL]

Options:
  --url URL            測定対象URL（例: http://192.168.50.13/bench.bin）
  --env ENV            対象環境（Host | KVM | Docker | DOK）
  --core P|E           対象コア種別（P | E）
  --runs N             反復回数（既定: ${BENCHMARK_RUNS}）
  --conns LIST         同時接続数カンマ区切り（既定: ${WEB_CONCURRENCIES}）
  --threads N          wrkスレッド数（既定: ${WEB_THREADS}）
  --warmup DUR         ウォームアップ時間（既定: ${WEB_WARMUP}）
  --duration DUR       本測定時間（既定: ${WEB_DURATION}）
  --cooldown SEC       run間クールダウン秒（既定: ${BENCHMARK_COOLDOWN_SECONDS}）
  --monitor-url URL    対象ホストの resource-monitor URL（例: http://192.168.50.13:8765）
EOF
}

while (( $# )); do
    case "$1" in
        --url) WEB_TARGET_URL="$2"; shift 2 ;;
        --env) TARGET_ENV="$2"; shift 2 ;;
        --core) TARGET_CORE="$2"; shift 2 ;;
        --runs) BENCHMARK_RUNS="$2"; shift 2 ;;
        --conns) WEB_CONCURRENCIES="$2"; shift 2 ;;
        --threads) WEB_THREADS="$2"; shift 2 ;;
        --warmup) WEB_WARMUP="$2"; shift 2 ;;
        --duration) WEB_DURATION="$2"; shift 2 ;;
        --cooldown) BENCHMARK_COOLDOWN_SECONDS="$2"; shift 2 ;;
        --monitor-url) MONITOR_URL="$2"; shift 2 ;;
        --help|-h) usage; exit 0 ;;
        -*) echo "ERROR: Unknown option: $1" >&2; exit 1 ;;
        *) LABEL="$1"; shift ;;
    esac
done

if [[ -z "${WEB_TARGET_URL}" ]]; then
    echo "ERROR: --url is required." >&2
    usage
    exit 1
fi
case "${TARGET_CORE}" in
    P) TARGET_HOST_CPUS="${HOST_P_CPUS}" ;;
    E) TARGET_HOST_CPUS="${HOST_E_CPUS}" ;;
    *) echo "ERROR: --core must be P or E." >&2; exit 1 ;;
esac

export BENCHMARK_ENVIRONMENT="${TARGET_ENV}"
export BENCHMARK_CORE_TYPE="${TARGET_CORE}"
export BENCHMARK_HOST_CPUS="${TARGET_HOST_CPUS}"
export BENCHMARK_LOCAL_ONLY=1
CPU_PREFIX=()
validate_environment() { :; }

if [[ "${TARGET_ENV}" == "KVM" || "${TARGET_ENV}" == "DOK" ]]; then
    MONITOR_NAMES="qemu-system-x86,vhost"
else
    MONITOR_NAMES="nginx"
fi

start_benchmark web-nginx wrk "${MONITOR_NAMES}"

# 事前疎通確認（HTTP 200 とSHA-256記録）
if command -v curl >/dev/null 2>&1; then
    curl -fsSI --max-time 5 "${WEB_TARGET_URL}" > "${RUN_DIR}/system_info/web_preflight_headers.txt"
    curl -fsS --max-time 10 "${WEB_TARGET_URL}" | sha256sum > "${RUN_DIR}/system_info/web_preflight_sha256.txt"
fi

IFS=',' read -r -a CONN_LIST <<< "${WEB_CONCURRENCIES}"

for ((RUN_NUMBER=1; RUN_NUMBER<=BENCHMARK_RUNS; RUN_NUMBER++)); do
    OUT_DIR="${RUN_DIR}/wrk/run$(printf '%02d' "${RUN_NUMBER}")"
    mkdir -p "${OUT_DIR}"
    record_timeline_event "run_start" "web-nginx" "${RUN_NUMBER}" "all" "" "" "url=${WEB_TARGET_URL}"

    for conn in "${CONN_LIST[@]}"; do
        log "wrk warmup: run ${RUN_NUMBER}/${BENCHMARK_RUNS}, c=${conn} (${WEB_WARMUP})"
        record_timeline_event "phase_start" "web-nginx" "${RUN_NUMBER}" "warmup_c${conn}" "" "" "c=${conn} t=${WEB_THREADS} d=${WEB_WARMUP}"
        wrk -t"${WEB_THREADS}" -c"${conn}" -d"${WEB_WARMUP}" --timeout "${WEB_TIMEOUT}" "${WEB_TARGET_URL}" \
            > "${OUT_DIR}/wrk_c${conn}_warmup.txt" 2>&1
        record_timeline_event "phase_end" "web-nginx" "${RUN_NUMBER}" "warmup_c${conn}" "" "0" ""

        log "wrk measure: run ${RUN_NUMBER}/${BENCHMARK_RUNS}, c=${conn} (${WEB_DURATION})"
        record_timeline_event "phase_start" "web-nginx" "${RUN_NUMBER}" "measure_c${conn}" "" "" "c=${conn} t=${WEB_THREADS} d=${WEB_DURATION}"
        wrk -t"${WEB_THREADS}" -c"${conn}" -d"${WEB_DURATION}" --timeout "${WEB_TIMEOUT}" --latency "${WEB_TARGET_URL}" \
            > "${OUT_DIR}/wrk_c${conn}.txt" 2>&1
        record_timeline_event "phase_end" "web-nginx" "${RUN_NUMBER}" "measure_c${conn}" "" "0" ""
    done

    record_timeline_event "run_end" "web-nginx" "${RUN_NUMBER}" "all" "" "0" ""
    cooldown_between_runs "${RUN_NUMBER}"
done

finish_benchmark
