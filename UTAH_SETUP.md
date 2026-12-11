# Update and recover on Utah — v0.4.6

1. Extract the v0.4.6 update ZIP on your Mac and upload its extracted contents
   to the root of the existing GitHub repository. Commit the upload. In
   particular replace selector.py, config.yaml and run_utah.sh together.
2. In the existing Utah project directory run this block once:

```bash
git pull --ff-only &&
.venv/bin/python -c 'import selector; assert selector.VERSION == "0.4.6", "Wrong version: stop"; print(selector.VERSION)' &&
TDE_RECOVER_RUN=20261211T071744_430746-0700 sbatch slurm_live.sbatch
```

Do not continue after a Git error; preserve local changes. No reset, new clone,
new environment or cache deletion is required. Do not resubmit a second job.
The existing slurm_live.sbatch calls the updated run_utah.sh and exports the
recovery variable. It still uses Python 3.12.4 and the existing virtualenv.

Recovery uses the actual saved candidate_audit.csv, combined_photometry.csv,
validation.json and metadata in that full run folder on Utah. It does not
repeat the discovery/TNS download. It reevaluates the photometry, checks ML,
requests/reuses top-10 ATLAS jobs, and exports a new top-30 list. Its cutoff is
the original run's cutoff; this is saved-input recovery, not a fresh search.

Replace NEW_JOB_ID with the job number returned above:

```bash
squeue -M notchpeak -j NEW_JOB_ID
tail -f slurm-trig_tde_sara-NEW_JOB_ID.out
```

Ctrl+C stops only the log viewer. Once the job leaves the queue:

```bash
sacct -M notchpeak -j NEW_JOB_ID --format=JobID,State,ExitCode,Elapsed
```

The log prints the new output folder and target count. Open its
ranked_candidates.csv, candidate_audit.csv, atlas_status.csv and validation.json.
New folders use compact whole-second names such as 20261211T071744-0700.
For valid current live outputs, the nightly metadata file ends in _meta.yaml,
as requested by Tom for TheBroom. The metadata's datafile points to the matching
targets CSV. Coverage warnings and publication readiness remain explicit.
`Final exported targets: 30; ML rejections: 5` means 30 retained for export
and 5 removed by ML. The number after ML rejections is not the target count.
Exit 3 means partial coverage with saved output, not necessarily zero targets.

For this recovery, cached classifier results are applied before ranking and
new classifier lookups can check replacements. Known stellar vetoes override
blue colours; the eligible top ten are then considered for ATLAS. Existing
ATLAS jobs/results are reused. This is a saved-data recovery at today's original
cutoff, not a new discovery/TNS search.

The new log includes `ML cache: loaded ... before ranking` when cache entries
are available and `ATLAS submission outcomes: ...`. In atlas_status.csv,
`queued` includes the accepted task_url; `reusing_existing_request` identifies
the prior task. `deferred_time_budget` explicitly means no POST was sent.
Inherited source-coverage warnings can remain after successful recovery.

To verify how many targets were written, replace NEW_OUTPUT_FOLDER:

```bash
.venv/bin/python - <<'PY'
import json
from pathlib import Path
folder = Path("NEW_OUTPUT_FOLDER")
v = json.loads((folder / "validation.json").read_text())
print("Final observing targets:", v["targets"])
print("ML rejections:", v["selection_summary"]["assessment_counts"].get("ml_rejected", 0))
PY
```

ATLAS is asynchronous. After recovery finishes, use the actual new folder:

```bash
TDE_REFRESH_RUN=YOUR_RECOVERY_OUTPUT_FOLDER sbatch slurm_live.sbatch
```

This collects ready ATLAS results, reranks the full saved pool and makes no new
ATLAS submissions. ML may be checked for newly entering shortlist candidates.

A fresh search up to now is simply:

```bash
sbatch slurm_live.sbatch
```

Credentials stay outside GitHub at ~/TDE_private/credentials.env, mode 600.
The existing .venv and dependencies are unchanged. Daily scheduling and
production observing are separate from creating metadata for Collector testing.
