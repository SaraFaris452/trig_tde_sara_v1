#!/usr/bin/env bash
# One invocation, one selector run. The central Utah scheduler calls this file.
set -euo pipefail
repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
: "${DUE_ROOT:?Set DUE_ROOT to the team-provided DUE directory first}"
tde_python="${TDE_PYTHON:-${repo_dir}/.venv/bin/python}"
tde_env="${TDE_ENV_FILE:-${HOME}/TDE_private/credentials.env}"
if [[ -n "${TDE_RECOVER_RUN:-}" ]]; then
  set -- --recover-run "${TDE_RECOVER_RUN}" "$@"
elif [[ -n "${TDE_REFRESH_RUN:-}" ]]; then
  set -- --refresh-run "${TDE_REFRESH_RUN}" "$@"
fi
exec "${tde_python}" "${repo_dir}/selector.py" \
  --mode live \
  --config "${repo_dir}/config.yaml" \
  --env-file "${tde_env}" \
  --output-root "${DUE_ROOT}/selectors/u6080952/trig_tde_sara" \
  --cache-dir "${repo_dir}/cache" "$@"
