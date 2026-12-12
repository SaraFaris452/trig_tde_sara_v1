# Run and review the TDE selector on your Mac

Use the same GitHub repository and the same science configuration as Utah.
The Mac runner uses a normal Python environment; Slurm and Utah modules are
only needed for the Utah job. Local runs use v0.4.7: a 20-day active pool, ML before histories and bounded ATLAS waiting. Use --no-atlas-wait for a deliberately asynchronous local test. Offline review still makes no astronomy API requests.

The update adds three workflows:

| Command | What happens | New astronomy API requests? |
| --- | --- | --- |
| `bash review_utah.sh` | Download Utah's latest completed output and open all final light curves | No; SSH/scp download only |
| `bash run_local.sh --open-review` | Run a fresh live search on the Mac and open its light curves | Yes; includes configured top-10 ATLAS requests/reuse |
| `bash run_local.sh --replay-latest DIRECTORY --open-review` | Apply your current parameters to the latest saved run in that directory | No; original data cutoff and saved photometry |

## 1. One-time Mac setup

First upload this update's extracted files into the existing GitHub repository
and commit them, including review_candidates.py, requirements-review.txt and
the two new shell helpers. Run the following in a **new Mac Terminal window,
outside your SSH session**.

If you do not have uv on your Mac, use its official installer:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
```

Clone the existing repository locally:

```bash
git clone https://github.com/SaraFaris452/trig_tde_sara_v1.git ~/trig_tde_sara
cd ~/trig_tde_sara
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements-review.txt
```

If this Mac already has that clone, enter its existing folder and use
`git pull --ff-only` instead of cloning it again. Create the environment only
if it does not already exist; rerun the dependency-install command after this
update. The plotting requirements also include all ordinary selector packages.
The commands below use .venv/bin/python directly, so activation is optional.

Your Mac clone, Python environment, outputs and cache are separate from Utah's.
By default, all downloaded/generated data live under `~/TDE_selector_runs/`.
The code stays in `~/trig_tde_sara/`.

## 2. Daily review of Utah's list

In the Mac project folder:

```bash
bash review_utah.sh
```

Sign in to Utah with the usual SSH password and Duo approval if requested.
The helper finds the newest completed timestamped run, downloads that directory
to `~/TDE_selector_runs/utah/`, then opens its interactive review in your browser.
It reuses one short-lived SSH connection for listing and copying where supported.
It reads Utah files; it does not submit Slurm jobs or repeat API/ATLAS queries.

This workflow needs your Utah login, but not your astronomy credentials file.
Every final observing candidate is plotted, including any with returned ATLAS
data. If the run contains fewer than 30 valid targets, the actual count is shown.
Older v0.3 previews are not mistaken for the final observing list.

Manual fallback, replacing RUN_FOLDER with the actual timestamp:

```bash
mkdir -p ~/TDE_selector_runs/utah
scp -r u6080952@granite1.chpc.utah.edu:/uufs/chpc.utah.edu/common/home/sdss10/sdss6work/due/selectors/u6080952/trig_tde_sara/RUN_FOLDER ~/TDE_selector_runs/utah/
.venv/bin/python review_candidates.py --latest ~/TDE_selector_runs/utah --open
```

Already downloaded a complete output directory somewhere else? Use:

```bash
.venv/bin/python review_candidates.py --run-dir /full/path/to/RUN_FOLDER --open
```

## 3. Run a fresh live search on the Mac

Use the existing credentials.env file from your laptop. The runner defaults
to `~/TDE_private/credentials.env`, outside GitHub. If it is already there,
skip the copy. Otherwise this block opens a Mac file chooser:

```bash
umask 077
mkdir -p ~/TDE_private
chmod 700 ~/TDE_private
tde_local_credentials="$(osascript -e 'POSIX path of (choose file with prompt "Select your existing credentials.env")')"
cp "$tde_local_credentials" "$HOME/TDE_private/credentials.env"
chmod 600 ~/TDE_private/credentials.env
```

Then run:

```bash
bash run_local.sh --open-review
```

This runs the real live selector up to the current time, using the configured
last-30-day discovery window. It writes timestamped outputs beneath
`~/TDE_selector_runs/live/` and uses `~/TDE_selector_runs/cache/`. When it
finishes, the final light curves open automatically. No Slurm submission is
needed on the Mac. A one-off run does not install a daily schedule.

Mac and Utah live runs use the same remote API credentials/quota. For routine
daily inspection, download Utah's run; use a fresh Mac live run when you need
new data. Run one live workflow at a time. Keep each machine's cache so it can
reuse its histories and ATLAS job IDs; copying only GitHub code does not copy
Utah's cache. The local review itself never creates an ATLAS request.

## 4. Change parameters and test them without querying again

Make a local configuration once:

```bash
mkdir -p ~/TDE_selector_runs
cp config.yaml ~/TDE_selector_runs/config_local.yaml
open -e ~/TDE_selector_runs/config_local.yaml
```

The Mac runner automatically uses this file when it exists. For example,
change `ranking.blue_preference`, the colour/rise weights, or `ranking.top_n`.
Keep colour/rise weights summing to one. Save the file in TextEdit as plain text.
This private copy stays outside GitHub, so pulling code updates does not overwrite it.

To rerank the latest downloaded Utah dataset with those parameters:

```bash
bash run_local.sh --replay-latest ~/TDE_selector_runs/utah --open-review
```

Or rerank the latest dataset originally generated on this Mac:

```bash
bash run_local.sh --replay-latest ~/TDE_selector_runs/live --open-review
```

Replay recomputes trends, colours, cuts and ranks from the saved combined
photometry, including saved ATLAS measurements. It writes a new output folder
and keeps the old one. It makes no new broker/TNS/ML requests or ATLAS jobs.
It keeps the original observation cutoff; a fresh live run is needed for new
data. Changes to discovery queries/crossmatches or photometry availability
cannot be tested fully by replaying an already gathered candidate pool.

Once you choose parameters for production, update the repository's config.yaml
with those intended values and pull that update on Utah. Your local experimental
copy does not automatically change Utah's configuration.

## 5. ATLAS and the plots

ATLAS remains asynchronous and applies to the configured top ten. Returned
photometry is included in the combined light curves, then the full retained
pool is reranked and the final brightness gate applied. The final list is up
to 30; it is not limited to the ten ATLAS requests.

For a run made on your Mac, collect ready ATLAS results later using the same
Mac cache and the actual output folder:

```bash
bash run_local.sh --refresh-run ~/TDE_selector_runs/live/RUN_FOLDER --open-review
```

This collects existing ready jobs, updates the saved candidates and reranks;
it does not submit additional ATLAS jobs. It can query ML for new replacements.
Pending ATLAS jobs are labelled and do not supply invented measurements.
Downloading a Utah output folder alone does not transfer Utah's ATLAS queue;
refresh a Utah-origin request on Utah, then download that refreshed output.

Check a live run's atlas_status.csv for submission evidence. `queued` is
recorded after ATLAS returns an accepted task URL. `reusing_existing_request`
means a pending or sufficiently recent matching request was kept; the default
`atlas.refresh_days: 1` uses a one-day coverage interval. `not_configured`
means ATLAS_TOKEN was missing. A replay makes no submissions; a refresh only
collects existing jobs. Slurm finishing does not by itself imply a new ATLAS job.
`deferred_time_budget` explicitly means no POST was sent. New queued/reused
rows include task_url for matching the request in your ATLAS account.

New live runs first load usable ML cache entries before any ranking. A missing
lookup in this run does not erase an available cached stellar classification.
Offline replay intentionally uses its saved ML records; use a live saved-run
recovery with the original machine's cache to obtain or reuse classifier results.

The run's `review/` directory contains:

- `index.html`: a self-contained interactive viewer for every observing target.
  Select a table row or use Previous/Next. Hover for values, zoom, toggle
  survey/filter traces, and switch between full history, 120, 30 and six days.
- `light_curves.pdf`: one page per candidate, with full saved history,
  recent 30-day magnitudes and recent signed flux.
- `review_summary.csv`: the ranked measurements and ATLAS/ML status for Excel.
- `review_summary.json`: source cutoff, target count and review provenance.

New run directory/file timestamps omit fractional seconds, and valid current
live metadata ends in _meta.yaml. The Utah download helper also accepts the
older names containing fractional seconds. Offline replay/demo metadata keeps
the draft suffix so those outputs are distinct from live Collector inputs.

Main plots use the selector's own 0.5-day flux binning, quality cuts,
calibration rules and exposure deduplication. Survey/filter/reference series
remain separate. Positive detections have magnitude error bars; low-S/N
points have limiting-magnitude markers. Signed flux retains negative ATLAS
measurements. Grey shading marks the six-day recent-trend interval.
Uncalibrated/total-flux TNS points remain in combined_photometry.csv rather
than being overlaid as comparable transient magnitudes. Saved colour ages,
rise rates, ML states and review flags are shown without silently refitting them.

The view contains the history actually saved by the selector; it cannot show
unretrieved measurements. It displays the exact data cutoff prominently.

Exit 3 from the selector means partial source coverage with saved outputs;
the light-curve review still opens. Exit 4 means targets were saved but the
optional plot rendering failed; run review_candidates.py separately.

References: [uv installation](https://docs.astral.sh/uv/getting-started/installation/),
[uv environments](https://docs.astral.sh/uv/pip/environments/),
[Plotly offline HTML](https://plotly.com/python/interactive-html-export/).
