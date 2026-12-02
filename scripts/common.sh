#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_FILE="${SCRIPT_DIR}/benchmark.conf"

# =============================================================================
# 設定読み込み
# =============================================================================

if [ ! -f "${CONFIG_FILE}" ]; then
    echo "ERROR: Configuration file not found:"
    echo "${CONFIG_FILE}"
    exit 1
fi

# shellcheck source=/dev/null
source "${CONFIG_FILE}"
BENCHMARK_CPU_CORES="${BENCHMARK_PROFILE_CPUS:-${BENCHMARK_CPU_CORES:-}}"

if [ -z "${SYSBENCH_THREADS:-}" ]; then
    SYSBENCH_THREADS=$(nproc)
fi

# CPU affinity: use guest-visible CPU IDs inside VMs/containers
CPU_PREFIX=()
if [ -n "${BENCHMARK_CPU_CORES:-}" ]; then
    command -v taskset >/dev/null || { echo "ERROR: taskset missing" >&2; exit 1; }
    CPU_PREFIX=(taskset -c "${BENCHMARK_CPU_CORES}")
fi

# Linux may silently intersect a requested affinity with a container's cpuset.
cpu_list_count() {
    local list="$1" item first last count=0
    local -a items
    IFS=, read -ra items <<< "$list"
    for item in "${items[@]}"; do
        first="${item%-*}"
        last="${item#*-}"
        count=$((count + last - first + 1))
    done
    echo "$count"
}



# =============================================================================
# ログ
# =============================================================================

log() {
    echo "[$(date +'%Y-%m-%d %H:%M:%S')] $*"
}

# 各スクリプトの共通CLI。ラベルのみの指定も可能。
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
            --help|-h)
                echo "Usage: $0 [--runs 1|10] [LABEL]"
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
    if [[ "${LABEL}" == *'/'* || "${LABEL}" == *'\\'* ]]; then
        echo 'ERROR: Label must not contain path separators' >&2
        exit 1
    fi
}

start_benchmark() {
    local kind="$1"
    require_command "$2"
    if (( ${#CPU_PREFIX[@]} )); then
        EFFECTIVE_CPU_CORES=$("${CPU_PREFIX[@]}" awk '/^Cpus_allowed_list:/ {print $2}' /proc/self/status)
    fi
    if [[ -n "${BENCHMARK_ENVIRONMENT:-}" ]]; then
        if [[ $(cpu_list_count "${EFFECTIVE_CPU_CORES:-}") -ne 4 ]]; then
            log "ERROR: Requested $BENCHMARK_CPU_CORES but got ${EFFECTIVE_CPU_CORES:-none}"
            exit 1
        fi
        case "$BENCHMARK_ENVIRONMENT" in
            Docker|DOK)
                local inherited
                inherited=$(awk '/^Cpus_allowed_list:/ {print $2}' /proc/self/status)
                if [[ "$inherited" != "$EFFECTIVE_CPU_CORES" ]]; then
                    log "ERROR: Start the container with --cpuset-cpus=$BENCHMARK_CPU_CORES (got $inherited)"
                    exit 1
                fi
                ;;
        esac
        kind+="-$BENCHMARK_ENVIRONMENT-$BENCHMARK_CORE_TYPE"
    fi
    if [[ "${BENCHMARK_LOCAL_ONLY:-0}" != 1 ]]; then require_command git; fi
    init_experiment "${kind}${LABEL:+-${LABEL}}"
    collect_system_info
    write_metadata
    "$2" --version > "${RUN_DIR}/system_info/tool_version.txt" 2>&1 || true
}

finish_benchmark() {
    touch "${RUN_DIR}/COMPLETE"
    if [[ "${BENCHMARK_LOCAL_ONLY:-0}" != 1 ]]; then upload_to_github; fi
    log "Benchmark complete: ${RUN_DIR}"
}


# =============================================================================
# 必要コマンド確認
# =============================================================================

require_command() {
    local cmd="$1"

    if ! command -v "${cmd}" &> /dev/null; then
        log "ERROR: '${cmd}' is not installed."
        exit 1
    fi
}


# =============================================================================
# 実験ディレクトリ作成
# =============================================================================

init_experiment() {
    LABEL="${1:-}"

    TIMESTAMP=$(date +"%Y-%m-%d")

    if [ -n "${LABEL}" ]; then
        RUN_NAME="${TIMESTAMP}-${LABEL}"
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
        if [ ! -e "${GITHUB_RUN_DIR}" ] && mkdir "${RUN_DIR}" 2>/dev/null; then
            break
        fi
        if [ ! -e "${RUN_DIR}" ] && [ ! -e "${GITHUB_RUN_DIR}" ]; then
            log "ERROR: Cannot create experiment directory: ${RUN_DIR}"
            return 1
        fi
        RUN_NAME="${base_run_name}-${suffix}"
        suffix=$((suffix + 1))
    done

    export LABEL
    export TIMESTAMP
    export RUN_NAME
    export RUN_DIR
    export GITHUB_RUN_DIR

    log "Experiment directory: ${RUN_DIR}"
}


# =============================================================================
# システム情報収集
# =============================================================================

collect_system_info() {
    log "Collecting system information..."

    local info_dir="${RUN_DIR}/system_info"

    mkdir -p "${info_dir}"

    {
        echo "===== hostname ====="
        hostname

        echo
        echo "===== uname ====="
        uname -a

        echo
        echo "===== OS ====="
        cat /etc/os-release
    } > "${info_dir}/os_info.txt" 2>&1


    lscpu > "${info_dir}/cpu_info.txt" 2>&1
    lscpu -e > "${info_dir}/cpu_topology.txt" 2>&1 || true
    cat /proc/self/cgroup > "${info_dir}/cgroup_membership.txt"
    for setting in cpuset.cpus.effective cpu.max memory.max memory.swap.max; do
        if [[ -r "/sys/fs/cgroup/$setting" ]]; then
            printf '%s: %s\n' "$setting" "$(cat "/sys/fs/cgroup/$setting")"
        fi
    done > "${info_dir}/cgroup_limits.txt"


    {
        echo "===== free -h ====="
        free -h

        echo
        echo "===== /proc/meminfo ====="
        cat /proc/meminfo
    } > "${info_dir}/memory_info.txt" 2>&1


    {
        echo "===== df -h ====="
        df -h

        echo
        echo "===== lsblk ====="
        lsblk || true
    } > "${info_dir}/disk_info.txt" 2>&1


    ip a > "${info_dir}/network_info.txt" 2>&1 || true

    top -b -n 1 \
        > "${info_dir}/top_snapshot.txt" 2>&1 || true

    ps aux --sort=-%cpu \
        > "${info_dir}/process_list_by_cpu.txt" 2>&1 || true

    ps aux --sort=-%mem \
        > "${info_dir}/process_list_by_mem.txt" 2>&1 || true

    systemctl list-units \
        --type=service \
        --state=running \
        > "${info_dir}/running_services.txt" 2>&1 || true


    {
        echo "===== systemd-detect-virt ====="
        systemd-detect-virt 2>&1 || true

        echo
        echo "===== hypervisor flag ====="
        grep -o 'hypervisor' /proc/cpuinfo \
            | head -1 \
            || echo "Not detected"

        echo
        echo "===== docker ps -a ====="

        if command -v docker &> /dev/null; then
            docker ps -a 2>&1 || true
        else
            echo "docker is not installed"
        fi

        echo
        echo "===== virsh list --all ====="

        if command -v virsh &> /dev/null; then
            virsh list --all 2>&1 || true
        else
            echo "virsh is not installed"
        fi

    } > "${info_dir}/virtualization_info.txt"


    uptime > "${info_dir}/uptime.txt" 2>&1 || true


    if [ -d /sys/fs/cgroup ]; then
        find /sys/fs/cgroup \
            -maxdepth 1 \
            > "${info_dir}/cgroup_list.txt" 2>&1 || true
    fi

    log "System information collection complete"
}


# =============================================================================
# メタデータ
# =============================================================================

write_metadata() {
    cat > "${RUN_DIR}/metadata.txt" <<EOF
実行日時       : $(date -Iseconds)
ホスト名       : $(hostname)
実行ユーザー   : $(whoami)
ラベル         : ${LABEL:-なし}
CPUスレッド数  : ${SYSBENCH_THREADS}
CPU affinity   : ${BENCHMARK_CPU_CORES:-none}
Effective CPUs : ${EFFECTIVE_CPU_CORES:-unrestricted}
Environment    : ${BENCHMARK_ENVIRONMENT:-unspecified}
Core type      : ${BENCHMARK_CORE_TYPE:-unspecified}
Host CPU IDs   : ${BENCHMARK_HOST_CPUS:-unspecified}
実行回数       : ${BENCHMARK_RUNS}

[sysbench]
CPU max prime  : ${SYSBENCH_CPU_MAX_PRIME}
CPU time       : ${SYSBENCH_CPU_TIME}
Memory size    : ${SYSBENCH_MEMORY_TOTAL_SIZE}

[fio]
Size           : ${FIO_SIZE}
Runtime        : ${FIO_RUNTIME}
Work directory : ${FIO_WORK_DIR:-inside result directory}

[iperf3]
Server         : ${IPERF_SERVER_IP}
Duration       : ${IPERF_DURATION}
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

    # pull後に結果をコピーすることで、結果データがstashに巻き込まれない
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
