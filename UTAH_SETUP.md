# Utah commands for Sara's selector

Version 0.4.0, 10 December 2026. **Your clone, environment and private credentials
already exist. Do not repeat the initial setup for each run.**

## Update the existing checkout

After the reviewed files have actually been committed to GitHub:

```bash
cd /uufs/chpc.utah.edu/common/home/sdss10/sdss6work/due/selectors/u6080952/trig_tde_sara
git status --short
git pull --ff-only
```

If Git reports local changes or conflicts, preserve them and inspect the message;
do not use a hard reset or delete the cache. The update does not change Python
dependencies. The existing `slurm_live.sbatch` continues to call `run_utah.sh`.
An activated virtual environment does not prevent `git pull`; `deactivate` is
optional.

Check the actual settings without printing credentials:

```bash
.venv/bin/python -c 'import selector as s; c=s.read_config("config.yaml"); print(s.VERSION); print("days",c["discovery"]["lookback_days"],"discovery mag",c["discovery"]["mag_limit"],"observing mag",c["cuts"]["mag_limit"],"ATLAS top",c["atlas"]["top_n"])'
```

Expected: `0.4.0`, days 30, discovery mag 23, observing mag 21, ATLAS top 10.

## Submit one live test

From the project directory on Utah:

```bash
sbatch slurm_live.sbatch
```

Record the **new job ID** from `Submitted batch job ...`, then replace
`NEW_JOB_ID` in these commands:

```bash
squeue -M notchpeak -j NEW_JOB_ID
tail -n 80 slurm-trig_tde_sara-NEW_JOB_ID.out
tail -f slurm-trig_tde_sara-NEW_JOB_ID.out
```

`PD` means pending; `R` means running. `tail -f` displays new messages when they
are written. Ctrl+C stops only that viewer. Once the job leaves `squeue`:

```bash
sacct -M notchpeak -j NEW_JOB_ID --format=JobID,State,ExitCode,Elapsed
```

The log reports **provisional candidates and observing targets separately**, and
gives the new output folder. Inspect that folder's `validation.json`,
`ranked_candidates.csv`, `observing_candidates.csv`, `candidate_audit.csv` and
`atlas_status.csv`. Exit 3 means partial source coverage with saved outputs;
read the warnings before deciding whether to rerun.

There is no daily schedule in this submission. Do not submit another job while
one is running, and avoid notebooks sharing the API credentials during the test.

## Collect ATLAS after the first run

Use the actual new folder printed by the first job. For example, with a shell
variable set to that folder name:

```bash
tde_run=YOUR_NEW_RUN_FOLDER
TDE_REFRESH_RUN="$tde_run" sbatch slurm_live.sbatch
```

This uses the updated `run_utah.sh`; your existing batch file already exports
ALL environment variables. It checks pending ATLAS tasks once, merges ready
results and writes a new output folder. It makes **no new Lasair/TNS requests
or ATLAS submissions**. It may check ML for replacements entering the final
shortlist. Results may still be pending. The full candidate pool is reranked,
not just the ten ATLAS request objects.

## Download results to your Mac

In a **separate local Mac Terminal**, replace `YOUR_NEW_RUN_FOLDER` with the
folder printed in the log:

```bash
scp -r u6080952@granite1.chpc.utah.edu:/uufs/chpc.utah.edu/common/home/sdss10/sdss6work/due/selectors/u6080952/trig_tde_sara/YOUR_NEW_RUN_FOLDER ~/Downloads/
```

Open the downloaded folder and its CSVs in Excel. Start with
`ranked_candidates.csv` for the final top 30 candidates satisfying brightness
and screening. `provisional_candidates.csv` preserves the rest, and
`pre_atlas_ranked_candidates.csv` records the earlier provisional ranking. The
`*_targets.csv` file contains only the TRIGGER observing columns. Keep the old
run folders for comparisons.

## Initial setup reference — already completed

Connect from your Mac:

```bash
ssh u6080952@granite1.chpc.utah.edu
```

Use the university password and the offered Duo method at the terminal prompts.
Do not record the password in documentation. The CHPC profile page is
https://portal.chpc.utah.edu/users/profile ; follow university instructions for
account/password recovery.

If a new shell exposes only the old Modules system, initialize the installed
Lmod version used successfully in this session:

```bash
tde_lmod_root=/uufs/chpc.utah.edu/sys/installdir/lmod/9.4.2-r8
for tde_init in "$tde_lmod_root/init/bash" "$tde_lmod_root/lmod/init/bash" "$tde_lmod_root/lmod/lmod/init/bash"; do
    if [ -r "$tde_init" ]; then
        source "$tde_init"
        break
    fi
done
module load python/3.12.4
module load uv
```

Only when creating a fresh environment:

```bash
uv venv --python 3.12.4 .venv
uv pip install --python .venv/bin/python -r requirements.txt --link-mode=copy
source .venv/bin/activate
```

`uv venv` is the command; the directory is `.venv`. For later interactive
sessions, load the Python module and activate the existing environment. Slurm's
existing batch script loads Python and the wrapper uses `.venv/bin/python`
directly; it does not need an interactively activated shell.

Credentials stay at `~/TDE_private/credentials.env`, outside GitHub and the
shared project. Initial creation on Utah:

```bash
umask 077
mkdir -p ~/TDE_private
chmod 700 ~/TDE_private
```

Initial transfer in a **local Mac Terminal** (not the SSH terminal):

```bash
tde_creds_path="$(osascript -e 'POSIX path of (choose file with prompt "Select credentials.env")')"
scp "$tde_creds_path" u6080952@granite1.chpc.utah.edu:TDE_private/credentials.env
```

Then on Utah:

```bash
chmod 600 ~/TDE_private/credentials.env
ls -l ~/TDE_private/credentials.env
```

The real keys are loaded using `python-dotenv`. Expected environment variable
names include `LASAIR_LSST_TOKEN`, `LASAIR_ZTF_TOKEN`, `TNS_API_KEY`, `TNS_BOT_ID`,
`TNS_BOT_NAME`, `TNS_USER_NAME` and `ATLAS_TOKEN`; values must not be committed.

## Later steps

After inspecting this live test and its light curves, configure one daily
schedule at **11:00 Utah local time (America/Denver)**. Verify the Slurm
controller's timezone and the existing team scheduler before adding recurrence.
Then register the tested selector in the implementation table with its actual
repository, output path, status and search description. This update enables
neither scheduling nor Collector publication automatically.
