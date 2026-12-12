# Upgrade the existing Utah checkout to v0.4.7

20-day active pool; ML for every eligible candidate before histories; top-ten
ATLAS collection and reranking within a 40-minute total selector budget.
45-minute Slurm limit. Stellar veto stays strictly >0.3, not 0.2.

## 1. Update GitHub

If the update was not pushed directly, extract the v0.4.7 ZIP and upload its
contents to the existing repository root, replacing files with the same names.
Commit the upload. Keep selector.py and config.yaml together. Never upload
credentials.env, .venv, caches or nightly outputs.

## 2. Back up the untracked manual batch file, then pull

Run in the existing Utah checkout:

```bash
cd /uufs/chpc.utah.edu/common/home/sdss10/sdss6work/due/selectors/u6080952/trig_tde_sara

if [ -f slurm_live.sbatch ] && ! git ls-files --error-unmatch slurm_live.sbatch >/dev/null 2>&1; then
    tde_batch_backup="$HOME/TDE_private/slurm_live_before_v047_$(date -u +%Y%m%dT%H%M%SZ).sbatch"
    mv -- slurm_live.sbatch "$tde_batch_backup"
    echo "Saved the previous manual batch file at $tde_batch_backup"
fi

git pull --ff-only &&
.venv/bin/python - <<'PY'
from pathlib import Path
import selector
c = selector.read_config(Path('config.yaml'))
assert selector.VERSION == c['selector']['tag'] == '0.4.7', 'Stop: incomplete update'
assert c['discovery']['lookback_days'] == c['discovery']['pool_days'] == 20
assert c['ml']['stellar_probability'] == 0.3
assert c['runtime']['max_runtime_seconds'] == 2400
assert c['atlas']['wait_for_results']
print('v0.4.7 verified: 20 days, stellar >0.3, 40-minute total selector budget')
PY
```

The backup avoids a collision when Git first tracks slurm_live.sbatch. If Git
reports other local changes, preserve them and stop before the next steps;
no reset, cache deletion, new clone or new virtualenv is needed. No new core
dependencies. Scripts still load Python 3.12.4 and the existing .venv.

## 3. Update the recurring entry to 45 minutes

Use the verified Notchpeak configuration from Granite:

```bash
SLURM_CONF=/uufs/notchpeak.peaks/sys/var/slurm/etc/slurm.conf \
.venv/bin/python install_daily_schedule.py --install
```

The installer privately backs up the prior schedule, preserves unrelated jobs,
and replaces only the marked trig_tde_sara_daily block. It adds no immediate
test job. The recurrence stays 0 11 * * *. Fresh daily jobs clear recovery/
refresh variables and execute the current checkout's manual batch file.

```bash
SLURM_CONF=/uufs/notchpeak.peaks/sys/var/slurm/etc/slurm.conf scrontab -l
TZ=America/Denver squeue -M notchpeak -u u6080952 --name=trig_tde_sara_daily -O JobID:18,TimeLimit:12,EligibleTime:24,StartTime:24,ReasonList:30
```

Verify TimeLimit=45 minutes and EligibleTime=11:00 Utah time. StartTime can be
later due to queueing. Recurrence uses the controller's timezone; TZ here
controls only display. A recurring ID can be reused, so its outer log appends.
Each selector occurrence has its own timestamped directory and run.log.

Editing GitHub's schedule or #SBATCH lines does not change an installed #SCRON
limit. Rerun the installer for changed resource settings. GitHub code/config
updates require git pull on Utah; the daily job does not pull automatically.

## 4. Optional one-off live test

Only when you want an additional immediate test:

```bash
sbatch slurm_live.sbatch
squeue -M notchpeak -j NEW_JOB_ID
tail -f slurm-trig_tde_sara-NEW_JOB_ID.out
```

Replace NEW_JOB_ID with the returned ID. For the recurring job, the log is
slurm-trig_tde_sara-daily-JOB_ID.out. Ctrl+C closes only the viewer. The job
continues with the Mac off and SSH disconnected.

## 5. Verify results

ML coverage appears before history retrieval and distinguishes attempted from
completed checks. Provider limits/failures remain explicit. ATLAS logs report
collected/pending top-ten tasks, ending early if ready or by minute 37 to leave
three minutes for final recalculation/export.

The parent folder's ranked_candidates.csv is the actual up-to-30 observing
list. provisional/ is the earlier snapshot with draft metadata. Final valid
live Collector metadata is *_meta.yaml. MJDs retain full scientific precision;
filenames and YAML dates use seconds.

```bash
sacct -M notchpeak -j NEW_JOB_ID --format=JobID,State,ExitCode,Elapsed
```

Exit 3 means output saved with service-coverage warnings. Check target count,
validation.json and candidate_audit.csv rather than reading FAILED as zero.

Optional later collection of remaining jobs uses the actual completed folder:

```bash
TDE_REFRESH_RUN=NEW_OUTPUT_FOLDER sbatch slurm_live.sbatch
```

This reranks saved discovery after ready ATLAS results; no new discovery/TNS
requests or ATLAS POSTs. A refresh can check ML for the reused candidate pool.

References: https://slurm.schedmd.com/scrontab.html and
https://www.chpc.utah.edu/documentation/guides/notchpeak.php.
