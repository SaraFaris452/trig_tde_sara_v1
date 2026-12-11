#!/usr/bin/env bash
# Run the same selector on macOS/Linux, with local output and an offline review.
set -euo pipefail
repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$repo_dir"
tde_python="${TDE_PYTHON:-${repo_dir}/.venv/bin/python}"
tde_local_root="${TDE_LOCAL_ROOT:-${HOME}/TDE_selector_runs}"
tde_env="${TDE_ENV_FILE:-${HOME}/TDE_private/credentials.env}"
tde_config="${TDE_CONFIG:-${tde_local_root}/config_local.yaml}"
if [[ ! -x "$tde_python" ]]; then
  echo 'Create the local environment first; see MAC_SETUP.md.' >&2
  exit 1
fi
if [[ ! -f "$tde_config" ]]; then
  if [[ -n "${TDE_CONFIG:-}" ]]; then
    echo "The requested TDE_CONFIG file does not exist: ${tde_config}" >&2
    exit 1
  fi
  tde_config="${repo_dir}/config.yaml"
fi
if [[ "${1:-}" == "--replay-latest" ]]; then
  if [[ $# -lt 2 ]]; then
    echo 'Usage: bash run_local.sh --replay-latest DIRECTORY [--open-review]' >&2
    exit 1
  fi
  tde_replay_run="$("$tde_python" - "$2" <<'PY'
from review_candidates import latest_run
import sys
print(latest_run(sys.argv[1]))
PY
)"
  shift 2
  set -- --mode replay --replay-run "$tde_replay_run" "$@"
fi
if [[ -n "${TDE_RECOVER_RUN:-}" ]]; then
  set -- --recover-run "${TDE_RECOVER_RUN}" "$@"
elif [[ -n "${TDE_REFRESH_RUN:-}" ]]; then
  set -- --refresh-run "${TDE_REFRESH_RUN}" "$@"
fi
exec "$tde_python" "${repo_dir}/selector.py" \
  --mode live --review --config "$tde_config" --env-file "$tde_env" \
  --output-root "${tde_local_root}/live" --cache-dir "${tde_local_root}/cache" "$@"
