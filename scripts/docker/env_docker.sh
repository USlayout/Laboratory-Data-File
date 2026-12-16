#!/usr/bin/env bash
# =============================================================================
# env_docker.sh (Host 上の Docker コンテナ内専用検証・システム情報収集)
# =============================================================================

validate_environment() {
    # 1. コンテナ内であることを確認
    local in_container=0
    if [[ -f /.dockerenv ]] || grep -qaE 'docker|containerd|kubepods' /proc/1/cgroup 2>/dev/null; then
        in_container=1
    elif command -v systemd-detect-virt >/dev/null 2>&1 && systemd-detect-virt -c >/dev/null 2>&1; then
        in_container=1
    fi
    if [[ "${in_container}" -ne 1 ]]; then
        log "ERROR: Not running inside a Docker container. Use scripts/docker/launch-docker.sh on Host, or scripts/host/run-host.sh for Host."
        exit 1
    fi

    # 2. ハイパーバイザ（KVM）上でないことを確認（DOKとの取り違え防止）
    if grep -qw 'hypervisor' /proc/cpuinfo 2>/dev/null; then
        log "ERROR: Hypervisor CPU flag detected inside Docker container. For Docker on KVM, use scripts/dok/run-dok.sh (or launch-dok.sh)."
        exit 1
    fi

    # 3. コンテナの --cpuset-cpus 実効設定が指定CPUと完全一致することを確認
    if [[ $(cpu_list_count "${EFFECTIVE_CPU_CORES:-}") -ne 4 ]]; then
        log "ERROR: Docker benchmark requested ${BENCHMARK_CPU_CORES} but got ${EFFECTIVE_CPU_CORES:-none}"
        exit 1
    fi
    local inherited
    inherited="$(awk '/^Cpus_allowed_list:/ {print $2}' /proc/self/status)"
    if [[ "${inherited}" != "${EFFECTIVE_CPU_CORES}" ]]; then
        log "ERROR: Container cpuset mismatch. Start container with --cpuset-cpus=${BENCHMARK_CPU_CORES} (inherited='${inherited}', effective='${EFFECTIVE_CPU_CORES}')."
        exit 1
    fi

    log "Verified Host-Docker container environment (cpuset=${inherited}, core_type=${BENCHMARK_CORE_TYPE})."
}

collect_env_system_info() {
    local info_dir="$1"

    # 1. コンテナ cgroup v2 制限値・実効 cpuset / memory / swap / pids
    {
        echo "===== Container Identity ====="
        echo "HOSTNAME=$(hostname)"
        echo "DOCKERENV=$( [[ -f /.dockerenv ]] && echo present || echo absent )"
        echo "DECLARED_HOST_CORE_TYPE=${BENCHMARK_CORE_TYPE:-unspecified}"
        echo "DECLARED_HOST_CPUS=${BENCHMARK_HOST_CPUS:-unspecified}"
        echo "DOCKER_IMAGE=${DOCKER_IMAGE:-unspecified}"
        echo "DOCKER_NETWORK=${DOCKER_NETWORK:-unspecified}"

        echo
        echo "===== /proc/self/status (Cpus/Mems allowed) ====="
        grep -E '^(Cpus_allowed|Mems_allowed)' /proc/self/status 2>/dev/null || true

        echo
        echo "===== /proc/1/cgroup ====="
        cat /proc/1/cgroup 2>/dev/null || true

        echo
        echo "===== cgroup v2 limits (/sys/fs/cgroup) ====="
        local setting
        for setting in cpuset.cpus cpuset.cpus.effective cpuset.mems cpuset.mems.effective \
                       cpu.max cpu.weight memory.max memory.swap.max memory.current pids.max; do
            if [[ -r "/sys/fs/cgroup/${setting}" ]]; then
                printf '%s: %s\n' "${setting}" "$(cat "/sys/fs/cgroup/${setting}")"
            fi
        done
    } > "${info_dir}/docker_container_cgroup.txt" 2>&1

    # 2. コンテナ内のファイルシステム・バインドマウント・overlayfs 確認
    {
        echo "===== findmnt (overlayfs vs bind mounts) ====="
        findmnt -o TARGET,SOURCE,FSTYPE,OPTIONS 2>&1 || mount 2>&1 || true
        echo
        echo "===== /proc/self/mountinfo ====="
        cat /proc/self/mountinfo 2>/dev/null || true
    } > "${info_dir}/docker_container_storage.txt" 2>&1

    # 3. コンテナネットワーク・MTU・DNS・経路
    {
        echo "===== ip -br link ====="
        ip -br link 2>&1 || true
        echo
        echo "===== ip route ====="
        ip route 2>&1 || true
        echo
        echo "===== ip route get ${IPERF_SERVER_IP} ====="
        ip route get "${IPERF_SERVER_IP}" 2>&1 || true
        echo
        echo "===== /etc/resolv.conf ====="
        cat /etc/resolv.conf 2>/dev/null || true
    } > "${info_dir}/docker_container_network.txt" 2>&1
}

collect_env_phase_snapshot() {
    local phase="$1"
    local snap_dir="$2"
    {
        echo "timestamp_jst=$(jst_now)"
        for f in cpu.stat memory.stat memory.events memory.current memory.swap.current; do
            if [[ -r "/sys/fs/cgroup/${f}" ]]; then
                echo "===== cgroup ${f} ====="
                cat "/sys/fs/cgroup/${f}" 2>/dev/null || true
            fi
        done
    } > "${snap_dir}/docker_cgroup_stat_${phase}.txt" 2>&1
}
