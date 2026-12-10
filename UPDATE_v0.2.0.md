# Update the existing Sara TDE selector

Keep the existing repository and the existing Utah checkout:
https://github.com/SaraFaris452/trig_tde_sara_v1

No new Python environment or dependency installation is needed. Keep
`credentials.env` in `~/TDE_private/`; it is not included in this update.

## 1. Upload the replacements to the same GitHub repository

Unzip the update on your Mac. In the existing GitHub repository use **Add file →
Upload files**, upload the extracted contents, and commit the changes. Preserve
the `tests/` folder. The essential runtime replacements are `selector.py` and
`config.yaml`; upload both together. The README and tests document the new rules.
The ZIP itself is not the source code that Utah should clone.

## 2. Update your existing Utah checkout

In your SSH terminal:

```bash
cd /uufs/chpc.utah.edu/common/home/sdss10/sdss6work/due/selectors/u6080952/trig_tde_sara
git pull --ff-only
source .venv/bin/activate
```

If `git pull` reports a local modification/conflict, keep the files and share
that message. Do not reset the checkout or delete your previous runs.

## 3. First replay the real observations already saved on Utah

```bash
python selector.py --mode replay \
  --replay-run 20261209T063837_497849-0700 \
  --output-root replay_tests --cache-dir replay_cache
```

This reads the existing run's real photometry at its original UTC cutoff. It
makes no new API requests, needs no credentials, and submits no ATLAS jobs. It
uses your revised cuts, and saves results under a fresh timestamp in
`replay_tests/`. This is not a synthetic demo and is not a fresh live search.
Replays cannot write a Collector `_meta.yaml` publication marker.

The original source-coverage warnings are retained. Exit status 3 means
incomplete input coverage; exported CSVs can still be inspected.

Look for `selected 1` when replaying these exact original inputs/settings. The
saved-data check in this update selected **AT2026akxw**, with recent LSST z-band
brightening **0.0710 ± 0.0030 mag/day** over about 1.97 days. It has only two
recent z-band bins, so the linear rate has no residual fit-quality check. Its
available colour measurements are about nine days old and its TNS classification
was not rechecked. Those are explicit review flags, not proof of a TDE or a
current classification recommendation.

Inspect the new run's:

- `ranked_candidates.csv`: passing candidates, ranking, rates and review flags.
- `trend_series.csv`: separate observed trends and fits for each band/series.
- `candidate_audit.csv`: cut reasons, including **not assessed** for missing histories.
- `*_targets.csv`: the SDSS target-table format, now checked with a populated row.
- `validation.json`: schema checks, source issues and assessment counts.

## 4. After reviewing the replay, repeat the one-off live Slurm test

The existing `slurm_live.sbatch` and `run_utah.sh` can be reused:

```bash
sbatch slurm_live.sbatch
```

This makes a new live search and may submit ATLAS jobs for the current top
three. Save the returned job number and inspect its log as before. API caps,
missing histories, classifications and current sky conditions can change the
result; a populated replay does not guarantee a populated new live run.

Daily scheduling and Confluence selector registration come after this review.
This update installs neither a recurring schedule nor a Collector publication.

## What changed

- Discovery remains a rolling **20-day activity window**; pool retention is 30 days.
- Flux bins are **0.5 day**, separated by survey/filter/reference/native object.
- Brightening is a time-ordered comparison of flux measurements, not a demand
  that the entire light curve follow a straight line. It uses the most recent
  six days and requires supported history and a current detection.
- Polynomial fits measure rates separately in each series. A quadratic needs
  at least five recent bins; otherwise a linear fit is used. The interval-average
  rate and endpoint derivative have distinct output fields.
- High reduced chi-square is a warning, rather than a veto on observed brightening.
- The maximum supported rising-band interval-average rate remains **0.4 mag/day**.
- Unfetched histories are marked **not assessed**, and incomplete coverage stays visible.
- Output is up to **30 passing candidates**; failed objects never fill the list.

These screening settings are provisional science choices and require validation
on known rising, fading and flat sources. They are not additional SDSS rules.
