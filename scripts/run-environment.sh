#!/usr/bin/env bash
# 後方互換用ラッパー：環境別ディレクトリ配下の専用スクリプトへ委譲します。
# 新規実行時は scripts/host/run-host.sh, scripts/kvm/run-kvm.sh,
# scripts/docker/launch-docker.sh, scripts/dok/launch-dok.sh を直接利用してください。

run_environment() {
    local env_name="${1:-}"
    shift || true
    local script_dir
    script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    case "${env_name}" in
        Host)   bash "${script_dir}/host/run-host.sh" "$@" ;;
        KVM)    bash "${script_dir}/kvm/run-kvm.sh" "$@" ;;
        Docker) bash "${script_dir}/docker/run-docker.sh" "$@" ;;
        DOK)    bash "${script_dir}/dok/run-dok.sh" "$@" ;;
        *)
            echo "ERROR: Unknown environment '${env_name}'. Expected Host, KVM, Docker, or DOK." >&2
            return 1
            ;;
    esac
}
