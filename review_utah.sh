#!/usr/bin/env bash
# Download the latest completed Utah run, then plot it locally. Read-only on Utah.
set -euo pipefail
repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$repo_dir"
tde_python="${TDE_PYTHON:-${repo_dir}/.venv/bin/python}"
tde_local_root="${TDE_LOCAL_ROOT:-${HOME}/TDE_selector_runs}"
tde_remote="${TDE_UTAH_SSH:-u6080952@granite1.chpc.utah.edu}"
tde_utah_root="${TDE_UTAH_ROOT:-/uufs/chpc.utah.edu/common/home/sdss10/sdss6work/due/selectors/u6080952/trig_tde_sara}"
if [[ ! -x "$tde_python" ]]; then
  echo 'Create the Mac environment first; see MAC_SETUP.md.' >&2
  exit 1
fi
"$tde_python" -c 'from review_candidates import check_dependencies; check_dependencies()' \
  2>/dev/null || { echo 'Install plotting packages first: uv pip install --python .venv/bin/python -r requirements-review.txt' >&2; exit 1; }
# Short private socket path works within macOS's SSH socket-length limit.
tde_socket_dir="$(mktemp -d /tmp/tde-review.XXXXXX)"
chmod 700 "$tde_socket_dir"
tde_ssh_options=(-o ControlMaster=auto -o ControlPersist=120 -o "ControlPath=${tde_socket_dir}/socket")
cleanup() {
  if [[ -S "${tde_socket_dir}/socket" ]]; then
    ssh "${tde_ssh_options[@]}" -O exit -- "$tde_remote" >/dev/null 2>&1 || true
  fi
  rm -f -- "${tde_socket_dir}/socket"
  rmdir -- "$tde_socket_dir" 2>/dev/null || true
}
trap cleanup EXIT
printf -v tde_root_quoted '%q' "$tde_utah_root"
# config_used.yaml is written atomically after the target/validation exports.
printf -v tde_pattern_quoted '%q' "${tde_utah_root}/20*T*/config_used.yaml"
tde_completed="$(ssh "${tde_ssh_options[@]}" -- "$tde_remote" \
  "find ${tde_root_quoted} -mindepth 2 -maxdepth 2 -type f -name config_used.yaml -path ${tde_pattern_quoted} -print | LC_ALL=C sort | tail -n 1")"
tde_run_path="${tde_completed%/config_used.yaml}"
tde_run_name="${tde_run_path##*/}"
if [[ ! "$tde_run_name" =~ ^[0-9]{8}T[0-9]{6}(_[0-9]{6})?[-+][0-9]{4}(_[0-9]+)?$ ]]; then
  echo 'No completed timestamped Utah run found, or unexpected SSH output. See MAC_SETUP.md for manual copying.' >&2
  exit 1
fi
mkdir -p "${tde_local_root}/utah"
echo "Downloading Utah run ${tde_run_name}"
scp "${tde_ssh_options[@]}" -r -- "${tde_remote}:${tde_run_path}" "${tde_local_root}/utah/"
cleanup
trap - EXIT
"$tde_python" "${repo_dir}/review_candidates.py" \
  --run-dir "${tde_local_root}/utah/${tde_run_name}" --open "$@"
