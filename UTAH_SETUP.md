# GitHub and Utah setup

Sara's existing repository is https://github.com/SaraFaris452/trig_tde_sara_v1
and its Utah checkout is `selectors/u6080952/trig_tde_sara` below `DUE_ROOT`.
For the v0.2.0 update, follow [UPDATE_v0.2.0.md](UPDATE_v0.2.0.md): replace the
existing files, pull the update, replay the saved real observations, then review
another one-off live run. Daily scheduling and Collector registration remain
the next deployment steps. The bootstrap instructions below are reference for
a fresh checkout. Check name availability when registering `trig_tde_sara`.

## 1. Check the project on your Mac

Extract the ZIP and enter the extracted project folder. Install and run the demo
as shown in `README.md`. Review `config.yaml`, especially the colour/rise cuts,
TNS membership, sky range and provisional observing values.

The default searches the full sky as in the manual notebook. To restore the
automated configuration's northern restriction, set `cuts.dec_min: 0.0`.

## 2. Initial repository creation (reference)

Create an **empty** repository in your own GitHub account. Replace the example
address below with its real URL. From the extracted project folder on your Mac:

```bash
git init -b main
git add selector.py config.yaml requirements.txt requirements-test.txt README.md UTAH_SETUP.md VALIDATION.md run_utah.sh .gitignore .env.example tests data examples
git commit -m "Add basic TRIGGER TDE selector prototype"
git remote add origin https://github.com/YOUR_USERNAME/YOUR_REPOSITORY.git
git push -u origin main
```

GitHub may ask you to authenticate. Do that on your Mac using your normal GitHub
access. The real `credentials.env`, caches and live results are not part of this
file list. There is no imposed public software license: choose one before an
open-source release if desired.

After creating the repository, put its real URL into `selector.repo` in
`config.yaml`, commit the edit and push it. Tag a reviewed release and set
`selector.tag` to that version. Until then, `0.2.0` labels this prototype and the
run metadata also contains the source SHA-256.

## 3. Make a private credentials directory on Utah

In your **existing Utah SSH terminal**:

```bash
umask 077
mkdir -p ~/TDE_private
chmod 700 ~/TDE_private
```

## 4. Copy credentials from your Mac

Open a **separate local Mac Terminal tab**, not the SSH session. Replace:

- `/FULL/PATH/TO/credentials.env` with the file's real location on your Mac.
- `UTAH_HOST` with the exact hostname or SSH alias you already use to log in.
  The short prompt name `granite1` does not establish the full SSH hostname.

```bash
scp "/FULL/PATH/TO/credentials.env" u6080952@UTAH_HOST:TDE_private/credentials.env
```

Then, in the **Utah SSH terminal**:

```bash
chmod 600 ~/TDE_private/credentials.env
ls -l ~/TDE_private/credentials.env
```

The file should be owned by `u6080952` and have permissions `-rw-------`.
No need to print its contents. The selector reads it with `python-dotenv`.

The credentials are outside both the Git repository and the shared selector
output directory. If the central runner uses an account other than yours, the
team needs to arrange its supported secret-loading method. Keeping the file
private means another account cannot simply read it; do not resolve that by
making the file group-readable or putting tokens in a shell command.

## 5. Clone the repository onto Utah

In your **Utah SSH terminal**, using the real repository URL:

```bash
cd /uufs/chpc.utah.edu/common/home/sdss10/sdss6work/due/selectors/u6080952/
git clone https://github.com/YOUR_USERNAME/YOUR_REPOSITORY.git trig_tde_sara
cd trig_tde_sara
python3 --version
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python selector.py --mode demo
```

Use a team-approved Python 3.10+ module/environment if Utah's `python3` is older
or virtual environments are unavailable. This guide does not guess an SDSS module
name. A public HTTPS repository normally clones without GitHub authentication;
a private repository needs a separately authorized GitHub access method on Utah.

## 6. Test one live run

Still on Utah, from the repository folder:

```bash
python selector.py --mode live --env-file ~/TDE_private/credentials.env --no-atlas
```

Review `validation.json`, `candidate_audit.csv` and `ranked_candidates.csv` in the
new timestamped `outputs/` directory. No candidates is a legitimate result if
none pass the measured cuts. Input failures, truncation and rate limits are
reported separately from a complete zero-target result.

When ready to include the authorized top-three ATLAS requests:

```bash
python selector.py --mode live --env-file ~/TDE_private/credentials.env
```

ATLAS collection is asynchronous. A job may only appear in a later run; the
script does not wait for its queue to finish and does not submit all 30 targets.

## 7. Give the central runner one command

Load the team-provided `sdss/tree` environment if available. The documentation
says that `DUE_ROOT` is defined in its `sdss6` branch. For a manual test with the
currently assigned path, you can set it explicitly:

```bash
export DUE_ROOT=/uufs/chpc.utah.edu/common/home/sdss10/sdss6work/due
bash run_utah.sh --no-atlas
```

This writes timestamped draft outputs below:

```text
${DUE_ROOT}/selectors/u6080952/trig_tde_sara/<timestamp>/
```

The command for the central scheduler is the full absolute path to this
repository's wrapper, invoked with `bash`, under the agreed execution account.
The wrapper uses the repository's `.venv/bin/python`, an absolute config path,
and a persistent cache, so it does not depend on the scheduler's working directory
or an interactively activated environment. `TDE_PYTHON` and `TDE_ENV_FILE` can
override the interpreter and private credentials path.

The repository provides **run-once execution**, not daily scheduling. The material
provided does not confirm whether the central scheduler is already active.
Ask the team to confirm the registered command, execution account, environment,
wall-clock timeout, and exact timezone. The mentioned 11:00 EST and examples using
Utah/MST are different schedules. Do not add a second cron job before this is
resolved.

## 8. Collector registration and first ingestion

The Collector owner maintains `trigger_program_summary.yml` in The Broom repo.
Give them the actual repository URL, the proposed selector name, owner/UID,
singular mode, output directory and metadata filename pattern. A proposed stanza
for review is in `examples/collector_stanza.yaml`.

Before enabling real Collector metadata, complete the repository URL, release tag
and the programme's IR brightness policy for BOSS. The prototype's IR class `F`
is a required-field example; it is not an IR measurement. Class weights,
cross-selector ranking knobs, carton choice and cadence availability are team
integration settings, not invented by this prototype.

When those values are configured and source/schema checks pass:

```bash
bash run_utah.sh --publish
```

Only then can the run write `*_meta.yaml` instead of `*_draft.yaml`. A local
publication check is not proof that the live Collector has ingested it; have the
team verify the first ingestion and coordinate-based cross-matching.

## Later updates

After reviewing and pushing a change from your Mac, update the clean Utah checkout:

```bash
git pull --ff-only
```

Keep the persistent cache and the separate credentials file. Reinstall requirements
when dependency versions change. Avoid changing tracked configuration independently
on both machines; commit reviewed public settings through GitHub.
