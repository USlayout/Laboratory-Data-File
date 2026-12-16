#!/usr/bin/env bash
# =============================================================================
# env_host.sh (Host ベアメタル環境専用の検証・システム情報収集)
# =============================================================================

_cpu_in_sysfs_list() {
    local target_cpu="$1"
    local sysfs_file="$2"
    if [[ ! -r "${sysfs_file}" ]]; then
        return 2
    fi
    local content
    content="$(tr -d '[:space:]' < "${sysfs_file}")"
    local cpu
    while IFS= read -r cpu; do
        if [[ "${cpu}" == "${target_cpu}" ]]; then
            return 0
        fi
    done < <(expand_cpu_list "${content}")
    return 1
}

validate_environment() {
    # 1. コンテナやVM内で誤って Host スクリプトを実行していないか確認
    if [[ -f /.dockerenv ]]; then
        log "ERROR: Detected /.dockerenv. Do not run Host benchmark inside a Docker container (use docker/run-docker.sh or dok/run-dok.sh)."
        exit 1
    fi
    if command -v systemd-detect-virt >/dev/null 2>&1; then
        local virt
        virt="$(systemd-detect-virt 2>/dev/null || true)"
        if [[ -n "${virt}" && "${virt}" != "none" ]]; then
            log "ERROR: Virtualization detected (${virt}). Do not run Host benchmark inside a VM/container."
            exit 1
        fi
    fi

    # 2. 実効CPU数=4の検証
    if [[ $(cpu_list_count "${EFFECTIVE_CPU_CORES:-}") -ne 4 ]]; then
        log "ERROR: Host benchmark requested ${BENCHMARK_CPU_CORES} but effective CPUs are ${EFFECTIVE_CPU_CORES:-none}"
        exit 1
    fi

    # 3. Intel hybrid PMU (cpu_core / cpu_atom) と指定 P/E コアの整合性検証
    local core_file=""
    if [[ "${BENCHMARK_CORE_TYPE:-}" == "P" ]]; then
        core_file="/sys/bus/event_source/devices/cpu_core/cpus"
    elif [[ "${BENCHMARK_CORE_TYPE:-}" == "E" ]]; then
        core_file="/sys/bus/event_source/devices/cpu_atom/cpus"
    fi

    if [[ -n "${core_file}" && -r "${core_file}" ]]; then
        local cpu rc
        for cpu in ${BENCHMARK_CPU_CORES//,/ }; do
            rc=0
            _cpu_in_sysfs_list "${cpu}" "${core_file}" || rc=$?
            if [[ "${rc}" -eq 1 ]]; then
                log "ERROR: CPU ${cpu} is NOT in ${core_file} ($(cat "${core_file}")). Fix HOST_${BENCHMARK_CORE_TYPE}_CPUS in scripts/host/host.conf."
                exit 1
            fi
        done
        log "Verified all requested CPUs (${BENCHMARK_CPU_CORES}) belong to ${BENCHMARK_CORE_TYPE}-core list (${core_file})."
    fi

    # 4. 干渉元（稼働中のVM・Dockerコンテナ）のチェック
    local active_vms="" active_containers=""
    if command -v virsh >/dev/null 2>&1; then
        active_vms="$(virsh list --name --state-running 2>/dev/null | sed '/^$/d' || true)"
    fi
    if command -v docker >/dev/null 2>&1; then
        active_containers="$(docker ps --format '{{.Names}}' 2>/dev/null || true)"
    fi
    if [[ -n "${active_vms}" || -n "${active_containers}" ]]; then
        log "WARN: Background VMs/containers detected during Host benchmark! VMs=[${active_vms:-none}] Containers=[${active_containers:-none}]"
        if [[ "${HOST_STRICT_IDLE_CHECK:-1}" == "2" ]]; then
            log "ERROR: Stopping because HOST_STRICT_IDLE_CHECK=2. Stop VMs/containers before Host measurement."
            exit 1
        fi
    fi
}

collect_env_system_info() {
    local info_dir="$1"

    # 1. Host CPUトポロジー・P/Eコア・周波数・ガバナー・Turbo・SMT
    {
        echo "===== Intel hybrid PMU ====="
        for f in /sys/bus/event_source/devices/cpu_core/cpus /sys/bus/event_source/devices/cpu_atom/cpus \
                 /sys/devices/cpu_core/cpus /sys/devices/cpu_atom/cpus; do
            if [[ -r "$f" ]]; then
                printf '%s: %s\n' "$f" "$(cat "$f")"
            fi
        done

        echo
        echo "===== lscpu -e=CPU,CORE,SOCKET,NODE,ONLINE,MAXMHZ,MINMHZ ====="
        lscpu -e=CPU,CORE,SOCKET,NODE,ONLINE,MAXMHZ,MINMHZ 2>&1 || lscpu -e 2>&1 || true

        echo
        echo "===== SMT / Turbo / Scaling Driver ====="
        for f in /sys/devices/system/cpu/smt/active \
                 /sys/devices/system/cpu/smt/control \
                 /sys/devices/system/cpu/intel_pstate/status \
                 /sys/devices/system/cpu/intel_pstate/no_turbo \
                 /sys/devices/system/cpu/intel_pstate/hwp_dynamic_boost \
                 /sys/devices/system/cpu/cpufreq/boost; do
            if [[ -r "$f" ]]; then
                printf '%s: %s\n' "$f" "$(cat "$f")"
            fi
        done

        echo
        echo "===== Selected CPUs (${BENCHMARK_CPU_CORES}) cpufreq & topology ====="
        local cpu
        for cpu in ${BENCHMARK_CPU_CORES//,/ }; do
            local base="/sys/devices/system/cpu/cpu${cpu}"
            printf 'cpu%s: core_id=%s pkg=%s siblings=%s driver=%s gov=%s epp=%s min=%s max=%s cur=%s\n' \
                "${cpu}" \
                "$(cat "${base}/topology/core_id" 2>/dev/null || echo NA)" \
                "$(cat "${base}/topology/physical_package_id" 2>/dev/null || echo NA)" \
                "$(cat "${base}/topology/thread_siblings_list" 2>/dev/null || echo NA)" \
                "$(cat "${base}/cpufreq/scaling_driver" 2>/dev/null || echo NA)" \
                "$(cat "${base}/cpufreq/scaling_governor" 2>/dev/null || echo NA)" \
                "$(cat "${base}/cpufreq/energy_performance_preference" 2>/dev/null || echo NA)" \
                "$(cat "${base}/cpufreq/cpuinfo_min_freq" 2>/dev/null || echo NA)" \
                "$(cat "${base}/cpufreq/cpuinfo_max_freq" 2>/dev/null || echo NA)" \
                "$(cat "${base}/cpufreq/scaling_cur_freq" 2>/dev/null || echo NA)"
        done
    } > "${info_dir}/host_cpu_hardware.txt" 2>&1

    # 2. メモリ・NUMA・THP
    {
        echo "===== transparent_hugepage ====="
        for f in /sys/kernel/mm/transparent_hugepage/enabled /sys/kernel/mm/transparent_hugepage/defrag; do
            [[ -r "$f" ]] && printf '%s: %s\n' "$f" "$(cat "$f")"
        done
        echo
        echo "===== numactl --hardware ====="
        if command -v numactl >/dev/null 2>&1; then
            numactl --hardware 2>&1 || true
        else
            echo "numactl not installed"
        fi
    } > "${info_dir}/host_memory_numa.txt" 2>&1

    # 3. 物理ストレージ詳細
    {
        echo "===== lsblk detail ====="
        lsblk -o NAME,MODEL,SIZE,ROTA,DISC-GRAN,TRAN,FSTYPE,MOUNTPOINT 2>&1 || lsblk 2>&1 || true
        echo
        echo "===== block schedulers ====="
        for f in /sys/block/*/queue/scheduler; do
            [[ -r "$f" ]] && printf '%s: %s\n' "$f" "$(cat "$f")"
        done
    } > "${info_dir}/host_storage_hardware.txt" 2>&1

    # 4. 物理NIC詳細 (ethtool)
    {
        local nic="${HOST_NIC:-}"
        if [[ -z "${nic}" ]] && command -v ip >/dev/null 2>&1; then
            nic="$(ip route get "${IPERF_SERVER_IP}" 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="dev") {print $(i+1); exit}}' || true)"
        fi
        echo "detected_nic=${nic:-unknown}"
        if [[ -n "${nic}" ]] && command -v ethtool >/dev/null 2>&1; then
            echo "===== ethtool ${nic} ====="
            ethtool "${nic}" 2>&1 || true
            echo
            echo "===== ethtool -i ${nic} ====="
            ethtool -i "${nic}" 2>&1 || true
        else
            echo "ethtool unavailable or NIC undetected"
        fi
    } > "${info_dir}/host_network_hardware.txt" 2>&1

    # 5. ホスト稼働サービス・他VM/コンテナ確認
    {
        echo "===== systemd-detect-virt ====="
        systemd-detect-virt 2>&1 || true
        echo
        echo "===== virsh list --all ====="
        if command -v virsh >/dev/null 2>&1; then
            virsh list --all 2>&1 || true
        else
            echo "virsh not installed"
        fi
        echo
        echo "===== docker ps -a ====="
        if command -v docker >/dev/null 2>&1; then
            docker ps -a 2>&1 || true
        else
            echo "docker not installed"
        fi
        echo
        echo "===== running systemd services ====="
        systemctl list-units --type=service --state=running --no-pager 2>&1 || true
    } > "${info_dir}/host_interference_and_services.txt" 2>&1
}

collect_env_phase_snapshot() {
    local phase="$1"
    local snap_dir="$2"

    # Host 温度・RAPL・選択CPU現在クロックのスナップショット
    {
        echo "timestamp_jst=$(jst_now)"
        echo "===== selected CPU frequencies (kHz) ====="
        local cpu
        for cpu in ${BENCHMARK_CPU_CORES//,/ }; do
            printf 'cpu%s_scaling_cur_freq=%s\n' "${cpu}" "$(cat "/sys/devices/system/cpu/cpu${cpu}/cpufreq/scaling_cur_freq" 2>/dev/null || echo NA)"
        done
        echo "===== hwmon temperatures (millidegree C) ====="
        local hw name t label val
        for hw in /sys/class/hwmon/hwmon*; do
            [[ -d "${hw}" ]] || continue
            name="$(cat "${hw}/name" 2>/dev/null || basename "${hw}")"
            for t in "${hw}"/temp*_input; do
                [[ -r "${t}" ]] || continue
                label="$(cat "${t%_input}_label" 2>/dev/null || basename "${t%_input}")"
                val="$(cat "${t}" 2>/dev/null || echo NA)"
                printf '%s | %s = %s\n' "${name}" "${label}" "${val}"
            done
        done
        echo "===== RAPL energy_uj ====="
        local rapl
        for rapl in /sys/class/powercap/intel-rapl*/energy_uj /sys/class/powercap/intel-rapl*/*/energy_uj; do
            [[ -r "${rapl}" ]] || continue
            printf '%s (%s) = %s\n' "${rapl}" "$(cat "$(dirname "${rapl}")/name" 2>/dev/null || echo NA)" "$(cat "${rapl}" 2>/dev/null || echo NA)"
        done
    } > "${snap_dir}/host_thermal_power_${phase}.txt" 2>&1
}
