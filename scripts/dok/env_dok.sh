#!/usr/bin/env bash
# =============================================================================
# env_dok.sh (DOK: KVM ゲスト上の Docker コンテナ内専用検証・システム情報収集)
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
        log "ERROR: Not running inside a Docker container. Use scripts/dok/launch-dok.sh on the KVM guest."
        exit 1
    fi

    # 2. 外側がハイパーバイザ（KVM）であることを確認（Host上のDockerとの取り違え防止）
    if ! grep -qw 'hypervisor' /proc/cpuinfo 2>/dev/null; then
        log "ERROR: Hypervisor CPU flag NOT detected. This looks like Docker directly on Host, not Docker on KVM (use scripts/docker/launch-docker.sh)."
        exit 1
    fi

    # 3. ゲスト内4 vCPUへの --cpuset-cpus 一致を厳密確認
    if [[ $(cpu_list_count "${EFFECTIVE_CPU_CORES:-}") -ne 4 ]]; then
        log "ERROR: DOK benchmark requested ${BENCHMARK_CPU_CORES} but got ${EFFECTIVE_CPU_CORES:-none}"
        exit 1
    fi
    local inherited
    inherited="$(awk '/^Cpus_allowed_list:/ {print $2}' /proc/self/status)"
    if [[ "${inherited}" != "${EFFECTIVE_CPU_CORES}" ]]; then
        log "ERROR: DOK container cpuset mismatch. Start container with --cpuset-cpus=${BENCHMARK_CPU_CORES} (inherited='${inherited}', effective='${EFFECTIVE_CPU_CORES}')."
        exit 1
    fi

    log "Verified DOK (Docker on KVM) environment (guest cpuset=${inherited}, declared host ${BENCHMARK_CORE_TYPE}-CPUs=${BENCHMARK_HOST_CPUS})."
}

collect_env_system_info() {
    local info_dir="$1"

    # 1. 二重仮想化（KVM + Docker）メタデータ・cgroup v2 制限
    {
        echo "===== DOK (Docker on KVM) Identity ====="
        echo "HOSTNAME=$(hostname)"
        echo "KVM_VM_NAME=${KVM_VM_NAME:-unspecified}"
        echo "DECLARED_HOST_CORE_TYPE=${BENCHMARK_CORE_TYPE:-unspecified}"
        echo "DECLARED_HOST_CPUS=${BENCHMARK_HOST_CPUS:-unspecified}"
        echo "GUEST_EFFECTIVE_CPUS=${EFFECTIVE_CPU_CORES:-unspecified}"
        echo "DOCKER_IMAGE=${DOCKER_IMAGE:-unspecified}"
        echo "DOCKER_NETWORK=${DOCKER_NETWORK:-unspecified}"
        echo "NOTE: Verify actual outer-VM host pinning via scripts/kvm/collect_kvm_host_info.sh on the Host."

        echo
        echo "===== hypervisor CPU flag ====="
        grep -E '^(model name|flags)' /proc/cpuinfo | head -n 4 || true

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
    } > "${info_dir}/dok_container_cgroup.txt" 2>&1

    # 2. コンテナ内ファイルシステム・バインドマウント
    {
        echo "===== findmnt (overlayfs vs guest bind mounts) ====="
        findmnt -o TARGET,SOURCE,FSTYPE,OPTIONS 2>&1 || mount 2>&1 || true
        echo
        echo "===== /proc/self/mountinfo ====="
        cat /proc/self/mountinfo 2>/dev/null || true
    } > "${info_dir}/dok_container_storage.txt" 2>&1

    # 3. コンテナ内ネットワーク（コンテナbridge -> KVM virtio_net -> ホスト経路の末端情報）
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
    } > "${info_dir}/dok_container_network.txt" 2>&1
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
    } > "${snap_dir}/dok_cgroup_stat_${phase}.txt" 2>&1
}
