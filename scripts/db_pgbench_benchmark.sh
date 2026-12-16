#!/usr/bin/env bash
# =============================================================================
# db_pgbench_benchmark.sh
# 外部負荷生成機から PostgreSQL を pgbench で測定するスクリプトです。
# select-only（読み取り専用）および tpcb-like（読み書き混在）を各接続数（既定: 8,32）で
# ウォームアップ30秒＋本測定120秒実行し、取引ログ・runs_timeline.csv・monitorマーカーを保存します。
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "${SCRIPT_DIR}/common.sh"

PG_HOST=""
PG_PORT="${BENCHMARK_PG_PORT:-5432}"
PG_USER="${BENCHMARK_PG_USER:-bench}"
PG_DB="${BENCHMARK_PG_DB:-benchdb}"
PG_CLIENTS="${BENCHMARK_PG_CLIENTS:-8,32}"
PG_JOBS="${BENCHMARK_PG_JOBS:-4}"
PG_WARMUP="${BENCHMARK_PG_WARMUP:-30}"
PG_DURATION="${BENCHMARK_PG_DURATION:-120}"
PG_MODES="${BENCHMARK_PG_MODES:-select-only,tpcb-like}"
PG_RESET_CMD="${BENCHMARK_PG_RESET_CMD:-}"
TARGET_ENV="Host"
TARGET_CORE="P"
TARGET_HOST_CPUS="${HOST_P_CPUS}"
LABEL=""

usage() {
    cat <<EOF
Usage: bash $0 --host DB_HOST --env Host|KVM|Docker|DOK --core P|E [options] [LABEL]

Options:
  --host HOST          PostgreSQL接続先IP/ホスト名
  --port PORT          ポート番号（既定: ${PG_PORT}）
  --user USER          接続ユーザー（既定: ${PG_USER}）
  --db DBNAME          対象DB名（既定: ${PG_DB}）
  --env ENV            対象環境（Host | KVM | Docker | DOK）
  --core P|E           対象コア種別（P | E）
  --runs N             反復回数（既定: ${BENCHMARK_RUNS}）
  --clients LIST       同時接続数カンマ区切り（既定: ${PG_CLIENTS}）
  --jobs N             pgbenchスレッド数（既定: ${PG_JOBS}）
  --modes LIST         負荷種別（既定: ${PG_MODES}）
  --warmup SEC         ウォームアップ秒（既定: ${PG_WARMUP}）
  --duration SEC       本測定秒（既定: ${PG_DURATION}）
  --reset-cmd CMD      tpcb-like各試行前に初期状態へ戻す任意コマンド
  --cooldown SEC       run間クールダウン秒（既定: ${BENCHMARK_COOLDOWN_SECONDS}）
  --monitor-url URL    対象ホストの resource-monitor URL（例: http://192.168.50.13:8765）
EOF
}

while (( $# )); do
    case "$1" in
        --host) PG_HOST="$2"; shift 2 ;;
        --port) PG_PORT="$2"; shift 2 ;;
        --user) PG_USER="$2"; shift 2 ;;
        --db) PG_DB="$2"; shift 2 ;;
        --env) TARGET_ENV="$2"; shift 2 ;;
        --core) TARGET_CORE="$2"; shift 2 ;;
        --runs) BENCHMARK_RUNS="$2"; shift 2 ;;
        --clients) PG_CLIENTS="$2"; shift 2 ;;
        --jobs) PG_JOBS="$2"; shift 2 ;;
        --modes) PG_MODES="$2"; shift 2 ;;
        --warmup) PG_WARMUP="$2"; shift 2 ;;
        --duration) PG_DURATION="$2"; shift 2 ;;
        --reset-cmd) PG_RESET_CMD="$2"; shift 2 ;;
        --cooldown) BENCHMARK_COOLDOWN_SECONDS="$2"; shift 2 ;;
        --monitor-url) MONITOR_URL="$2"; shift 2 ;;
        --help|-h) usage; exit 0 ;;
        -*) echo "ERROR: Unknown option: $1" >&2; exit 1 ;;
        *) LABEL="$1"; shift ;;
    esac
done

if [[ -z "${PG_HOST}" ]]; then
    echo "ERROR: --host is required." >&2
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
    MONITOR_NAMES="postgres"
fi

start_benchmark db-pgbench pgbench "${MONITOR_NAMES}"

# PostgreSQL サーバー設定スナップショット（psqlがあれば取得）
if command -v psql >/dev/null 2>&1; then
    psql -h "${PG_HOST}" -p "${PG_PORT}" -U "${PG_USER}" -d "${PG_DB}" -c \
        "SELECT name, setting, unit FROM pg_settings WHERE name IN ('shared_buffers','max_connections','fsync','synchronous_commit','wal_level','max_wal_size','checkpoint_timeout','effective_cache_size') ORDER BY name;" \
        > "${RUN_DIR}/system_info/postgres_settings.txt" 2>&1 || true
fi

IFS=',' read -r -a CLIENT_LIST <<< "${PG_CLIENTS}"
IFS=',' read -r -a MODE_LIST <<< "${PG_MODES}"

for ((RUN_NUMBER=1; RUN_NUMBER<=BENCHMARK_RUNS; RUN_NUMBER++)); do
    OUT_DIR="${RUN_DIR}/pgbench/run$(printf '%02d' "${RUN_NUMBER}")"
    mkdir -p "${OUT_DIR}"
    record_timeline_event "run_start" "db-pgbench" "${RUN_NUMBER}" "all" "" "" "host=${PG_HOST}"

    for mode in "${MODE_LIST[@]}"; do
        for clients in "${CLIENT_LIST[@]}"; do
            if [[ "${mode}" == "tpcb-like" && -n "${PG_RESET_CMD}" ]]; then
                log "Resetting DB before ${mode} c=${clients}..."
                bash -c "${PG_RESET_CMD}"
            fi

            log "pgbench warmup: run ${RUN_NUMBER}/${BENCHMARK_RUNS}, mode=${mode}, c=${clients} (${PG_WARMUP}s)"
            record_timeline_event "phase_start" "db-pgbench" "${RUN_NUMBER}" "warmup_${mode}_c${clients}" "" "" ""
            pgbench -h "${PG_HOST}" -p "${PG_PORT}" -U "${PG_USER}" \
                -n -b "${mode}" -c "${clients}" -j "${PG_JOBS}" -T "${PG_WARMUP}" "${PG_DB}" \
                > "${OUT_DIR}/pgbench_${mode}_c${clients}_warmup.txt" 2>&1
            record_timeline_event "phase_end" "db-pgbench" "${RUN_NUMBER}" "warmup_${mode}_c${clients}" "" "0" ""

            log "pgbench measure: run ${RUN_NUMBER}/${BENCHMARK_RUNS}, mode=${mode}, c=${clients} (${PG_DURATION}s)"
            record_timeline_event "phase_start" "db-pgbench" "${RUN_NUMBER}" "measure_${mode}_c${clients}" "" "" ""
            pgbench -h "${PG_HOST}" -p "${PG_PORT}" -U "${PG_USER}" \
                -n -b "${mode}" -c "${clients}" -j "${PG_JOBS}" -T "${PG_DURATION}" \
                -l --log-prefix="${OUT_DIR}/txlog_${mode}_c${clients}" "${PG_DB}" \
                > "${OUT_DIR}/pgbench_${mode}_c${clients}.txt" 2>&1
            record_timeline_event "phase_end" "db-pgbench" "${RUN_NUMBER}" "measure_${mode}_c${clients}" "" "0" ""
        done
    done

    record_timeline_event "run_end" "db-pgbench" "${RUN_NUMBER}" "all" "" "0" ""
    cooldown_between_runs "${RUN_NUMBER}"
done

finish_benchmark
