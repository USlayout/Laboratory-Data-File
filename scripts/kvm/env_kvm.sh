#!/usr/bin/env bash
# =============================================================================
# env_kvm.sh (KVM ゲスト環境専用の検証・システム情報収集)
# =============================================================================

validate_environment() {
    # 1. Dockerコンテナ内で誤実行していないか確認（DOKとの取り違え防止）
    if [[ -f /.dockerenv ]]; then
        log "ERROR: Detected /.dockerenv. Inside a container on KVM, use scripts/dok/run-dok.sh instead of run-kvm.sh."
        exit 1
    fi

    # 2. KVM / ハイパーバイザ環境であることを確認（Hostでの誤実行防止）
    local virt=""
    if command -v systemd-detect-virt >/dev/null 2>&1; then
        virt="$(systemd-detect-virt 2>/dev/null || true)"
    fi
    if [[ "${virt}" == "none" ]] || { [[ -z "${virt}" ]] && ! grep -qw 'hypervisor' /proc/cpuinfo; }; then
        log "ERROR: Hypervisor not detected (systemd-detect-virt='${virt:-unknown}'). Run KVM benchmark inside the KVM guest, not on the bare-metal Host."
        exit 1
    fi

    # 3. ゲスト内実効CPU数=4の検証
    if [[ $(cpu_list_count "${EFFECTIVE_CPU_CORES:-}") -ne 4 ]]; then
        log "ERROR: KVM guest requested ${BENCHMARK_CPU_CORES} but effective CPUs are ${EFFECTIVE_CPU_CORES:-none}"
        exit 1
    fi
    local online_cpus
    online_cpus="$(nproc)"
    if [[ "${online_cpus}" -ne 4 ]]; then
        log "WARN: KVM guest has ${online_cpus} vCPUs online (expected 4). Check VM XML <vcpu>."
    fi

    # 4. ゲスト内で不要なDockerコンテナが動いていないか確認（DOK干渉防止）
    if command -v docker >/dev/null 2>&1; then
        local active_containers
        active_containers="$(docker ps --format '{{.Names}}' 2>/dev/null || true)"
        if [[ -n "${active_containers}" ]]; then
            log "WARN: Running Docker containers detected inside KVM guest during KVM-only benchmark: ${active_containers}"
        fi
    fi

    log "Verified KVM guest environment (virt=${virt:-hypervisor}, guest CPUs=${EFFECTIVE_CPU_CORES}, expected host ${BENCHMARK_CORE_TYPE}-CPUs=${BENCHMARK_HOST_CPUS})."
}

collect_env_system_info() {
    local info_dir="$1"

    # 1. KVM ゲスト仮想化・CPU・クロックソース情報
    {
        echo "===== KVM VM Metadata ====="
        echo "KVM_VM_NAME=${KVM_VM_NAME:-unspecified}"
        echo "DECLARED_HOST_CORE_TYPE=${BENCHMARK_CORE_TYPE:-unspecified}"
        echo "DECLARED_HOST_CPUS=${BENCHMARK_HOST_CPUS:-unspecified}"
        echo "GUEST_EFFECTIVE_CPUS=${EFFECTIVE_CPU_CORES:-unspecified}"
        echo "NOTE: Verify actual host vCPU pinning via scripts/kvm/collect_kvm_host_info.sh on the Host."

        echo
        echo "===== systemd-detect-virt ====="
        systemd-detect-virt 2>&1 || true

        echo
        echo "===== hypervisor & model in /proc/cpuinfo ====="
        grep -E '^(model name|flags)' /proc/cpuinfo | head -n 4 || true

        echo
        echo "===== clocksource ====="
        cat /sys/devices/system/clocksource/clocksource0/current_clocksource 2>&1 || true
        cat /sys/devices/system/clocksource/clocksource0/available_clocksource 2>&1 || true

        echo
        echo "===== guest lscpu -e=CPU,CORE,SOCKET,NODE,ONLINE ====="
        lscpu -e=CPU,CORE,SOCKET,NODE,ONLINE 2>&1 || lscpu -e 2>&1 || true
    } > "${info_dir}/kvm_guest_cpu_virt.txt" 2>&1

    # 2. 仮想デバイス (virtio-blk, virtio-scsi, virtio-net, virtio-balloon)
    {
        echo "===== lspci (virtio / storage / network) ====="
        if command -v lspci >/dev/null 2>&1; then
            lspci -nn 2>&1 || true
        else
            echo "lspci not installed"
        fi

        echo
        echo "===== lsblk detail ====="
        lsblk -o NAME,MODEL,SIZE,ROTA,DISC-GRAN,TRAN,FSTYPE,MOUNTPOINT 2>&1 || lsblk 2>&1 || true

        echo
        echo "===== block queue settings ====="
        local q
        for q in /sys/block/*/queue/scheduler; do
            [[ -r "$q" ]] && printf '%s: %s\n' "$q" "$(cat "$q")"
        done
    } > "${info_dir}/kvm_guest_devices.txt" 2>&1

    # 3. KVM ゲストネットワーク (virtio_net ドライバ・オフロード・MTU)
    {
        local nic="${KVM_NIC:-}"
        if [[ -z "${nic}" ]] && command -v ip >/dev/null 2>&1; then
            nic="$(ip route get "${IPERF_SERVER_IP}" 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="dev") {print $(i+1); exit}}' || true)"
        fi
        echo "detected_guest_nic=${nic:-unknown}"
        if [[ -n "${nic}" ]] && command -v ethtool >/dev/null 2>&1; then
            echo "===== ethtool -i ${nic} ====="
            ethtool -i "${nic}" 2>&1 || true
            echo
            echo "===== ethtool -k ${nic} (offloads) ====="
            ethtool -k "${nic}" 2>&1 || true
        else
            echo "ethtool unavailable or NIC undetected"
        fi
    } > "${info_dir}/kvm_guest_network.txt" 2>&1

    # 4. ゲスト内 cgroup・サービス一覧
    {
        for setting in cpuset.cpus.effective cpu.max memory.max memory.swap.max; do
            if [[ -r "/sys/fs/cgroup/${setting}" ]]; then
                printf '%s: %s\n' "${setting}" "$(cat "/sys/fs/cgroup/${setting}")"
            fi
        done
        echo
        echo "===== running systemd services (guest) ====="
        systemctl list-units --type=service --state=running --no-pager 2>&1 || true
    } > "${info_dir}/kvm_guest_services_cgroup.txt" 2>&1
}

collect_env_phase_snapshot() {
    local phase="$1"
    local snap_dir="$2"
    {
        echo "timestamp_jst=$(jst_now)"
        echo "===== guest /proc/stat cpu lines ====="
        grep '^cpu' /proc/stat 2>/dev/null || true
        echo "===== steal / virtio irq summary ====="
        grep -iE 'virtio|vring|timer|rescheduling' /proc/interrupts 2>/dev/null || true
    } > "${snap_dir}/kvm_guest_stat_${phase}.txt" 2>&1
}
