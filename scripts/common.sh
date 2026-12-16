#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_FILE="${SCRIPT_DIR}/benchmark.conf"

# =============================================================================
# 設定読み込み（共通既定値 -> 環境別設定ファイル -> 環境変数オーバーライド）
# =============================================================================

if [ ! -f "${CONFIG_FILE}" ]; then
    echo "ERROR: Configuration file not found: ${CONFIG_FILE}" >&2
    exit 1
fi

# shellcheck source=/dev/null
source "${CONFIG_FILE}"

# 環境別設定ファイル（例: host/host.conf, kvm/kvm.conf, docker/docker.conf, dok/dok.conf）
if [[ -n "${BENCHMARK_ENV_CONFIG:-}" ]]; then
    if [[ ! -f "${BENCHMARK_ENV_CONFIG}" ]]; then
        echo "ERROR: Environment config file not found: ${BENCHMARK_ENV_CONFIG}" >&2
        exit 1
    fi
    # shellcheck source=/dev/null
    source "${BENCHMARK_ENV_CONFIG}"
fi

# 環境別モジュール（例: host/env_host.sh）を読み込み、検証・情報収集関数を有効化
if [[ -n "${BENCHMARK_ENV_MODULE:-}" ]]; then
    if [[ ! -f "${BENCHMARK_ENV_MODULE}" ]]; then
        echo "ERROR: Environment module not found: ${BENCHMARK_ENV_MODULE}" >&2
        exit 1
    fi
    # shellcheck source=/dev/null
    source "${BENCHMARK_ENV_MODULE}"
fi

# 環境変数による明示オーバーライド（Docker/CLI実行時の優先適用）
BASE_DIR="${BENCHMARK_OUTPUT_DIR:-${BASE_DIR}}"
FIO_WORK_DIR="${BENCHMARK_FIO_DIR:-${FIO_WORK_DIR:-}}"
IPERF_SERVER_IP="${BENCHMARK_IPERF_SERVER:-${IPERF_SERVER_IP}}"
IPERF_UDP_TARGET_RATE="${BENCHMARK_IPERF_UDP_RATE:-${IPERF_UDP_TARGET_RATE:-1G}}"
MONITOR_URL="${BENCHMARK_MONITOR_URL:-${MONITOR_URL:-}}"
MONITOR_AUTO_RECORD="${BENCHMARK_MONITOR_AUTO_RECORD:-${MONITOR_AUTO_RECORD:-1}}"
MONITOR_PROCESS_LOG_MODE="${BENCHMARK_MONITOR_PROCESS_LOG_MODE:-${MONITOR_PROCESS_LOG_MODE:-active}}"
BENCHMARK_CPU_CORES="${BENCHMARK_PROFILE_CPUS:-${BENCHMARK_CPU_CORES:-}}"

if [ -z "${SYSBENCH_THREADS:-}" ]; then
    SYSBENCH_THREADS=$(nproc)
fi

# CPU affinity: use environment-visible logical CPU IDs
CPU_PREFIX=()
if [ -n "${BENCHMARK_CPU_CORES:-}" ]; then
    command -v taskset >/dev/null || { echo "ERROR: taskset missing" >&2; exit 1; }
    CPU_PREFIX=(taskset -c "${BENCHMARK_CPU_CORES}")
fi

# =============================================================================
# ユーティリティ
# =============================================================================

jst_now() {
    # Avoid %3N due to Ubuntu 26.04 uutils date 0.10.0 dropping leading zeros in %3N.
    local ts_sec ts_ns
    read -r ts_sec ts_ns <<< "$(TZ="Asia/Tokyo" date +"%Y-%m-%dT%H:%M:%S %N")"
    if [[ "${ts_ns}" =~ ^[0-9]{3} ]]; then
        printf '%s.%s+09:00\n' "${ts_sec}" "${ts_ns:0:3}"
    else
        printf '%s+09:00\n' "${ts_sec}"
    fi
}

epoch_now() {
    local ts_sec ts_ns
    read -r ts_sec ts_ns <<< "$(date +"%s %N")"
    if [[ "${ts_ns}" =~ ^[0-9]{3} ]]; then
        printf '%s.%s\n' "${ts_sec}" "${ts_ns:0:3}"
    else
        printf '%s\n' "${ts_sec}"
    fi
}

log() {
    echo "[$(jst_now)] $*"
}

cpu_list_count() {
    local list="$1" item first last count=0
    if [[ -z "$list" ]]; then
        echo 0
        return
    fi
    local -a items
    IFS=, read -ra items <<< "$list"
    for item in "${items[@]}"; do
        first="${item%-*}"
        last="${item#*-}"
        count=$((count + last - first + 1))
    done
    echo "$count"
}

expand_cpu_list() {
    local list="$1" item first last i
    local -a items
    if [[ -z "$list" ]]; then
        return
    fi
    IFS=, read -ra items <<< "$list"
    for item in "${items[@]}"; do
        first="${item%-*}"
        last="${item#*-}"
        for ((i=first; i<=last; i++)); do
            echo "$i"
        done
    done
}

validate_four_distinct_cpus() {
    local ids="$1" label="$2"
    local four_ids='^(0|[1-9][0-9]*)(,(0|[1-9][0-9]*)){3}$'
    if [[ ! "$ids" =~ $four_ids ]] ||
        [[ $(tr ',' '\n' <<< "$ids" | sort -u | wc -l) -ne 4 ]]; then
        echo "ERROR: ${label} must specify four distinct comma-separated logical CPU IDs (got: '${ids}')." >&2
        return 1
    fi
}

require_command() {
    local cmd="$1"
    if ! command -v "${cmd}" &> /dev/null; then
        log "ERROR: '${cmd}' is not installed."
        exit 1
    fi
}

# =============================================================================
# CLI引数解析
# =============================================================================

parse_benchmark_args() {
    LABEL=""
    local label_seen=0
    while (( $# )); do
        case "$1" in
            --runs)
                if (( $# < 2 )); then echo 'ERROR: --runs requires a number' >&2; exit 1; fi
                BENCHMARK_RUNS="$2"
                shift 2
                ;;
            --cooldown)
                if (( $# < 2 )); then echo 'ERROR: --cooldown requires seconds' >&2; exit 1; fi
                BENCHMARK_COOLDOWN_SECONDS="$2"
                shift 2
                ;;
            --monitor-url)
                if (( $# < 2 )); then echo 'ERROR: --monitor-url requires a URL' >&2; exit 1; fi
                MONITOR_URL="$2"
                shift 2
                ;;
            --help|-h)
                echo "Usage: $0 [--runs 1|10] [--cooldown SEC] [--monitor-url URL] [LABEL]"
                exit 0
                ;;
            -*) echo "ERROR: Unknown option: $1" >&2; exit 1 ;;
            *)
                if (( label_seen )); then echo 'ERROR: Specify only one label' >&2; exit 1; fi
                LABEL="$1"
                label_seen=1
                shift
                ;;
        esac
    done
    if [[ ! "${BENCHMARK_RUNS}" =~ ^[1-9][0-9]*$ ]]; then
        echo 'ERROR: Run count must be a positive integer' >&2
        exit 1
    fi
    if [[ ! "${BENCHMARK_COOLDOWN_SECONDS}" =~ ^(0|[1-9][0-9]*)$ ]]; then
        echo 'ERROR: Cooldown seconds must be a nonnegative integer' >&2
        exit 1
    fi
    if [[ "${LABEL}" == *'/'* || "${LABEL}" == *'\\'* ]]; then
        echo 'ERROR: Label must not contain path separators' >&2
        exit 1
    fi
}

# =============================================================================
# タイムライン記録（resource-monitor CSV との1秒単位突合用）
# =============================================================================

init_timeline() {
    TIMELINE_FILE="${RUN_DIR}/runs_timeline.csv"
    printf 'timestamp_jst,unix_epoch_s,event,workload,run_number,phase,pid,exit_code,note\n' > "${TIMELINE_FILE}"
}

record_timeline_event() {
    local event="$1"
    local workload="$2"
    local run_number="${3:-}"
    local phase="${4:-}"
    local pid="${5:-}"
    local exit_code="${6:-}"
    local note="${7:-}"
    local ts epoch
    ts="$(jst_now)"
    epoch="$(epoch_now)"
    note="${note//,/ ;}"
    printf '%s,%s,%s,%s,%s,%s,%s,%s,%s\n' \
        "${ts}" "${epoch}" "${event}" "${workload}" "${run_number}" "${phase}" "${pid}" "${exit_code}" "${note}" \
        >> "${TIMELINE_FILE}"
    monitor_send_mark "${event}" "${workload}" "${run_number}" "${phase}" "${note}"
}

# =============================================================================
# resource-monitor-20261116 連携（任意）
# =============================================================================

MONITOR_STARTED_BY_SCRIPT=0

_monitor_post_json() {
    local route="$1"
    local json_body="$2"
    if [[ -z "${MONITOR_URL:-}" ]]; then
        return 0
    fi
    local url="${MONITOR_URL%/}${route}"
    if command -v python3 >/dev/null 2>&1; then
        python3 - "${url}" "${json_body}" <<'PY' >/dev/null 2>&1 || return 1
import sys, urllib.request
url, body = sys.argv[1], sys.argv[2].encode("utf-8")
req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
with urllib.request.urlopen(req, timeout=5) as resp:
    resp.read()
PY
        return 0
    elif command -v curl >/dev/null 2>&1; then
        curl -fsS --max-time 5 -H "Content-Type: application/json" -d "${json_body}" "${url}" >/dev/null 2>&1 || return 1
        return 0
    fi
    return 1
}

monitor_start_recording() {
    local workload="$1"
    local target_names="$2"
    if [[ -z "${MONITOR_URL:-}" || "${MONITOR_AUTO_RECORD:-1}" != "1" ]]; then
        return 0
    fi
    local target_cpus="${BENCHMARK_HOST_CPUS:-${BENCHMARK_CPU_CORES:-}}"
    local payload
    if command -v python3 >/dev/null 2>&1; then
        payload=$(python3 - "${RUN_NAME}" "${BENCHMARK_ENVIRONMENT:-unspecified}" "${BENCHMARK_CORE_TYPE:-unspecified}" "${workload}" "${target_names}" "${target_cpus}" "${MONITOR_PROCESS_LOG_MODE:-active}" <<'PY'
import json, sys
run_name, env, core, workload, names, cpus, proc_mode = sys.argv[1:8]
name_list = [x.strip() for x in names.split(",") if x.strip()]
cpu_list = [int(x.strip()) for x in cpus.split(",") if x.strip().isdigit()]
print(json.dumps({
    "target_pids": [],
    "target_names": name_list,
    "target_cpus": cpu_list,
    "track_children": True,
    "process_log_mode": proc_mode,
    "label": run_name,
    "context": {
        "environment": env,
        "core_type": core,
        "workload": workload,
        "run_name": run_name,
    },
}, ensure_ascii=False))
PY
        )
        if _monitor_post_json "/api/recording/start" "${payload}"; then
            MONITOR_STARTED_BY_SCRIPT=1
            log "Started resource-monitor recording at ${MONITOR_URL} (label=${RUN_NAME})"
        else
            log "WARN: Could not start resource-monitor at ${MONITOR_URL} (already recording or unreachable); will still try sending marks."
        fi
    fi
}

monitor_send_mark() {
    local event="$1" workload="$2" run_number="${3:-}" phase="${4:-}" note="${5:-}"
    if [[ -z "${MONITOR_URL:-}" ]]; then
        return 0
    fi
    if command -v python3 >/dev/null 2>&1; then
        local payload
        payload=$(python3 - "${event}" "${workload}" "${run_number}" "${phase}" "${note}" "${BENCHMARK_ENVIRONMENT:-}" "${BENCHMARK_CORE_TYPE:-}" <<'PY'
import json, sys
event, workload, run_num, phase, note, env, core = sys.argv[1:8]
print(json.dumps({
    "event": event,
    "workload": workload,
    "run_number": run_num,
    "phase": phase,
    "note": note,
    "environment": env,
    "core_type": core,
}, ensure_ascii=False))
PY
        )
        _monitor_post_json "/api/recording/mark" "${payload}" || true
    fi
}

monitor_stop_recording() {
    if [[ "${MONITOR_STARTED_BY_SCRIPT}" -eq 1 && -n "${MONITOR_URL:-}" ]]; then
        if _monitor_post_json "/api/recording/stop" "{}"; then
            log "Stopped resource-monitor recording at ${MONITOR_URL}"
        else
            log "WARN: Failed to stop resource-monitor recording at ${MONITOR_URL}"
        fi
        MONITOR_STARTED_BY_SCRIPT=0
    fi
}

# =============================================================================
# ベンチマークライフサイクル
# =============================================================================

start_benchmark() {
    local kind="$1"
    local tool="$2"
    local monitor_names="${3:-${tool}}"
    CURRENT_WORKLOAD="${kind}"
    require_command "${tool}"

    if (( ${#CPU_PREFIX[@]} )); then
        EFFECTIVE_CPU_CORES=$("${CPU_PREFIX[@]}" awk '/^Cpus_allowed_list:/ {print $2}' /proc/self/status)
    else
        EFFECTIVE_CPU_CORES=$(awk '/^Cpus_allowed_list:/ {print $2}' /proc/self/status)
    fi

    # 環境別の事前検証フック（env_host.sh / env_kvm.sh / env_docker.sh / env_dok.sh で定義）
    if declare -F validate_environment >/dev/null 2>&1; then
        validate_environment
    elif [[ -n "${BENCHMARK_ENVIRONMENT:-}" ]]; then
        if [[ $(cpu_list_count "${EFFECTIVE_CPU_CORES:-}") -ne 4 ]]; then
            log "ERROR: Requested ${BENCHMARK_CPU_CORES} but got ${EFFECTIVE_CPU_CORES:-none}"
            exit 1
        fi
    fi

    local dir_kind="${kind}"
    if [[ -n "${BENCHMARK_ENVIRONMENT:-}" ]]; then
        dir_kind+="-${BENCHMARK_ENVIRONMENT}-${BENCHMARK_CORE_TYPE}"
    fi
    if [[ "${BENCHMARK_LOCAL_ONLY:-0}" != 1 ]]; then
        require_command git
    fi

    init_experiment "${dir_kind}${LABEL:+-${LABEL}}"
    init_timeline
    collect_system_info
    save_config_snapshot
    write_metadata
    "${tool}" --version > "${RUN_DIR}/system_info/tool_version.txt" 2>&1 || true

    # 測定前スナップショット（温度・割り込み・メモリ/swap/pgmajfault）
    collect_phase_snapshot "before"

    # resource-monitor 連携
    trap 'monitor_stop_recording' EXIT
    monitor_start_recording "${kind}" "${monitor_names}"
    record_timeline_event "benchmark_start" "${kind}" "" "" "$$" "0" "env=${BENCHMARK_ENVIRONMENT:-unspecified} core=${BENCHMARK_CORE_TYPE:-unspecified}"
}

finish_benchmark() {
    record_timeline_event "benchmark_end" "${CURRENT_WORKLOAD:-unknown}" "" "" "$$" "0" ""
    collect_phase_snapshot "after"
    monitor_stop_recording
    trap - EXIT
    touch "${RUN_DIR}/COMPLETE"
    if [[ "${BENCHMARK_LOCAL_ONLY:-0}" != 1 ]]; then
        upload_to_github
    fi
    log "Benchmark complete: ${RUN_DIR}"
}

cooldown_between_runs() {
    local run_number="$1"
    if (( run_number < BENCHMARK_RUNS && BENCHMARK_COOLDOWN_SECONDS > 0 )); then
        log "Cooling down for ${BENCHMARK_COOLDOWN_SECONDS}s before next run..."
        record_timeline_event "cooldown_start" "${CURRENT_WORKLOAD:-unknown}" "${run_number}" "cooldown" "" "" "${BENCHMARK_COOLDOWN_SECONDS}s"
        sleep "${BENCHMARK_COOLDOWN_SECONDS}"
        record_timeline_event "cooldown_end" "${CURRENT_WORKLOAD:-unknown}" "${run_number}" "cooldown" "" "" ""
    fi
}

# =============================================================================
# 実験ディレクトリ作成
# =============================================================================

init_experiment() {
    local run_label="${1:-}"
    TIMESTAMP=$(TZ="Asia/Tokyo" date +"%Y-%m-%d")

    if [ -n "${run_label}" ]; then
        RUN_NAME="${TIMESTAMP}-${run_label}"
    else
        RUN_NAME="${TIMESTAMP}"
    fi

    # 同日の再実行は連番にして、既存の測定結果への上書きを防ぐ。
    local base_run_name="${RUN_NAME}"
    local suffix=2
    mkdir -p "${BASE_DIR}"
    while true; do
        RUN_DIR="${BASE_DIR}/${RUN_NAME}"
        GITHUB_RUN_DIR="${GITHUB_REPO_DIR}/${RUN_NAME}"
        if [[ "${BENCHMARK_LOCAL_ONLY:-0}" == 1 ]]; then
            if mkdir "${RUN_DIR}" 2>/dev/null; then
                break
            fi
        else
            if [ ! -e "${GITHUB_RUN_DIR}" ] && mkdir "${RUN_DIR}" 2>/dev/null; then
                break
            fi
        fi
        if [ ! -e "${RUN_DIR}" ] && { [[ "${BENCHMARK_LOCAL_ONLY:-0}" == 1 ]] || [ ! -e "${GITHUB_RUN_DIR}" ]; }; then
            log "ERROR: Cannot create experiment directory: ${RUN_DIR}"
            return 1
        fi
        RUN_NAME="${base_run_name}-${suffix}"
        suffix=$((suffix + 1))
    done

    export TIMESTAMP
    export RUN_NAME
    export RUN_DIR
    export GITHUB_RUN_DIR

    log "Experiment directory: ${RUN_DIR}"
}

# =============================================================================
# システム情報収集（共通最小情報 + 環境固有モジュールフック）
# =============================================================================

collect_common_system_info() {
    local info_dir="${RUN_DIR}/system_info"
    mkdir -p "${info_dir}"

    {
        echo "===== timestamp_jst ====="
        jst_now
        echo
        echo "===== hostname ====="
        hostname
        echo
        echo "===== uname ====="
        uname -a
        echo
        echo "===== OS ====="
        cat /etc/os-release
    } > "${info_dir}/os_info.txt" 2>&1

    lscpu > "${info_dir}/cpu_info.txt" 2>&1 || true
    lscpu -e > "${info_dir}/cpu_topology.txt" 2>&1 || true
    cat /proc/self/status > "${info_dir}/self_status.txt" 2>&1 || true
    cat /proc/self/cgroup > "${info_dir}/cgroup_membership.txt" 2>&1 || true

    {
        echo "===== free -h ====="
        free -h
        echo
        echo "===== swapon --show ====="
        swapon --show 2>&1 || true
        echo
        echo "===== /proc/meminfo ====="
        cat /proc/meminfo
    } > "${info_dir}/memory_info.txt" 2>&1

    {
        echo "===== df -h ====="
        df -h
        echo
        echo "===== findmnt ====="
        findmnt 2>&1 || true
    } > "${info_dir}/disk_info.txt" 2>&1

    {
        echo "===== ip -br link ====="
        ip -br link 2>&1 || true
        echo
        echo "===== ip a ====="
        ip a 2>&1 || true
        echo
        echo "===== ip route get ${IPERF_SERVER_IP} ====="
        ip route get "${IPERF_SERVER_IP}" 2>&1 || true
    } > "${info_dir}/network_info.txt" 2>&1

    uptime > "${info_dir}/uptime.txt" 2>&1 || true
    ps aux --sort=-%cpu | head -n 40 > "${info_dir}/process_list_by_cpu.txt" 2>&1 || true
    ps aux --sort=-%mem | head -n 40 > "${info_dir}/process_list_by_mem.txt" 2>&1 || true
}

collect_system_info() {
    log "Collecting system information (${BENCHMARK_ENVIRONMENT:-legacy})..."
    collect_common_system_info
    if declare -F collect_env_system_info >/dev/null 2>&1; then
        collect_env_system_info "${RUN_DIR}/system_info"
    fi
    log "System information collection complete"
}

collect_phase_snapshot() {
    local phase="$1"
    local snap_dir="${RUN_DIR}/system_info/snapshots"
    mkdir -p "${snap_dir}"
    {
        echo "timestamp_jst=$(jst_now)"
        echo "loadavg=$(cat /proc/loadavg 2>/dev/null || echo unknown)"
        grep -E '^(MemTotal|MemFree|MemAvailable|SwapTotal|SwapFree|Dirty|Writeback):' /proc/meminfo 2>/dev/null || true
        grep -E '^(pgfault|pgmajfault|pswpin|pswpout|oom_kill) ' /proc/vmstat 2>/dev/null || true
    } > "${snap_dir}/vm_mem_${phase}.txt" 2>&1

    if [[ -r /proc/interrupts ]]; then
        cp /proc/interrupts "${snap_dir}/interrupts_${phase}.txt" 2>/dev/null || true
    fi
    if [[ -r /proc/softirqs ]]; then
        cp /proc/softirqs "${snap_dir}/softirqs_${phase}.txt" 2>/dev/null || true
    fi
    if declare -F collect_env_phase_snapshot >/dev/null 2>&1; then
        collect_env_phase_snapshot "${phase}" "${snap_dir}"
    fi
}

save_config_snapshot() {
    local info_dir="${RUN_DIR}/system_info"
    mkdir -p "${info_dir}"
    cp "${CONFIG_FILE}" "${info_dir}/benchmark.conf.snapshot" 2>/dev/null || true
    if [[ -n "${BENCHMARK_ENV_CONFIG:-}" && -f "${BENCHMARK_ENV_CONFIG}" ]]; then
        cp "${BENCHMARK_ENV_CONFIG}" "${info_dir}/$(basename "${BENCHMARK_ENV_CONFIG}").snapshot" 2>/dev/null || true
    fi
    if [[ -n "${BENCHMARK_EXTERNAL_CONTEXT_DIR:-}" && -d "${BENCHMARK_EXTERNAL_CONTEXT_DIR}" ]]; then
        cp -a "${BENCHMARK_EXTERNAL_CONTEXT_DIR}" "${info_dir}/external_context" 2>/dev/null || true
    fi
}

# =============================================================================
# メタデータ
# =============================================================================

write_metadata() {
    cat > "${RUN_DIR}/metadata.txt" <<EOF
実行日時(JST)  : $(jst_now)
ホスト名       : $(hostname)
実行ユーザー   : $(whoami)
ラベル         : ${LABEL:-なし}
CPUスレッド数  : ${SYSBENCH_THREADS}
CPU affinity   : ${BENCHMARK_CPU_CORES:-none}
Effective CPUs : ${EFFECTIVE_CPU_CORES:-unrestricted}
Environment    : ${BENCHMARK_ENVIRONMENT:-unspecified}
Core type      : ${BENCHMARK_CORE_TYPE:-unspecified}
Host CPU IDs   : ${BENCHMARK_HOST_CPUS:-unspecified}
Env config     : ${BENCHMARK_ENV_CONFIG:-benchmark.conf}
実行回数       : ${BENCHMARK_RUNS}
クールダウン秒 : ${BENCHMARK_COOLDOWN_SECONDS}
Monitor URL    : ${MONITOR_URL:-none}

[sysbench]
CPU max prime  : ${SYSBENCH_CPU_MAX_PRIME}
CPU time       : ${SYSBENCH_CPU_TIME}
Memory size    : ${SYSBENCH_MEMORY_TOTAL_SIZE}
Memory block   : ${SYSBENCH_MEMORY_BLOCK_SIZE:-256M}
Memory scope   : ${SYSBENCH_MEMORY_SCOPE:-local}

[fio]
Size           : ${FIO_SIZE}
Runtime        : ${FIO_RUNTIME}
Work directory : ${FIO_WORK_DIR:-inside result directory}

[iperf3]
Server         : ${IPERF_SERVER_IP}
Duration       : ${IPERF_DURATION}
UDP target rate: ${IPERF_UDP_TARGET_RATE}
Interval       : ${IPERF_INTERVAL_SECONDS}
Retries        : ${IPERF_RETRIES}
Retry interval : ${IPERF_RETRY_INTERVAL_SECONDS}
EOF
}

# =============================================================================
# GitHubアップロード
# =============================================================================

upload_to_github() {
    log "Uploading experiment to GitHub..."

    require_command git

    if [ ! -d "${GITHUB_REPO_DIR}/.git" ]; then
        log "ERROR: ${GITHUB_REPO_DIR} is not a Git repository."
        exit 1
    fi

    pushd "${GITHUB_REPO_DIR}" > /dev/null

    log "git fetch..."
    git fetch "${GIT_REMOTE}"

    log "git pull..."
    if ! git pull "${GIT_REMOTE}" "${GIT_BRANCH}"; then
        log "Pull failed. Stashing local changes..."
        git stash push \
            --include-untracked \
            -m "auto-stash before benchmark upload ${RUN_NAME}"
        git pull "${GIT_REMOTE}" "${GIT_BRANCH}"
        git stash pop || true
    fi

    mkdir -p "${GITHUB_RUN_DIR}"
    cp -a "${RUN_DIR}/." "${GITHUB_RUN_DIR}/"

    git add "${RUN_NAME}"

    if git diff --cached --quiet; then
        log "No changes to commit"
    else
        git commit -m "Benchmark data ${RUN_NAME}"
        log "git push..."
        git push "${GIT_REMOTE}" "${GIT_BRANCH}"
    fi

    popd > /dev/null
    log "GitHub upload complete"
}
