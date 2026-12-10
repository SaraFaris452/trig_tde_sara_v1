# Sara's TRIGGER TDE candidate selector

Version **0.3.0**, 10 December 2026. A single runtime Python script for a
run-once live selector on Utah. Daily scheduling remains a separate step, after
reviewing a live run. The intended daily time is **11:00 Utah local time
(America/Denver, following MST/MDT)**.

The scientific shortlist is deliberately inclusive. Missing measurements remain
flagged candidates; they are not evidence of a blue rise or a TDE. A separate
observing list requires a recent calibrated detection **at or brighter than
21 mag**. No list is padded to reach 30, and merit is not a TDE probability.

## Current selection

| Step | Rule |
| --- | --- |
| Initial discovery | Lasair LSST/ZTF activity within the last **30 days**, to **23 mag inclusive**. A 30-day pool also retains recent previously discovered objects. This is not a first-detection age cut. |
| Nuclear context | Sherlock **NT or SN**, offset **strictly <1 arcsec**. Exclude known AGN/stellar context and ambiguous positional associations. |
| TNS | Require a TNS counterpart by default. Exclude prefixes **SN, CV, VS, AGN**, and TNS-classified SNe. |
| Trend | Use time-ordered flux measurements within each survey/filter/reference series. **Keep rising, mixed, flat, uncertain, or unmeasured trends. Remove convincingly fading trends.** |
| Independent epochs | At least two detections separated by **0.5 day** can establish a trend. Bin signed flux in **0.5-day UTC intervals**; a shared bin boundary alone does not establish an independent epoch. |
| Trend window | Examine the last 6 days within a retained 14-day feature window, with a usable latest visit within 3 days. Sparse or stale coverage remains unknown and is kept. |
| Clear fading | Early-to-late flux decline >3 measurement-error sigma, a consistent latest independent decline >2 sigma, and no significant rising segment. Conflicting bands/segments remain mixed or uncertain. |
| Rate | Independent weighted magnitude fit per series: quadratic with at least 5 bins, otherwise linear. Report interval-average and endpoint rates separately. **The fit and reduced chi-square do not decide the trend.** |
| Maximum rise | Reject a measured positive rate only when its **2-sigma lower bound exceeds 0.4 mag/day**. Missing/uncertain rates remain candidates. Poor fits carry a flag and inflated rate errors. |
| Blue colour | Broad prototype OR rule: **g−r ≤0.3 OR r−i ≤0.2 OR i−z ≤0.2**, allowing 2-sigma measurement uncertainty. The last condition is equivalent to z−i ≥−0.2. A blue-compatible pair wins over other red pairs. |
| Red/missing colour | Reject only when **every available current supported colour** is confidently red. Missing or stale colours are kept and flagged. |
| ML | Use available ALeRCE probabilities. Reject named contaminants with probability **strictly >0.5**: AGN/QSO/blazar, CV/nova, YSO, and configured stellar variables. **Keep every ML SN class and missing ML.** A supplied TDE probability adds a small bonus. |
| ATLAS | Submit only the **first 10 provisionally ranked candidates** in this test. Reuse pending jobs. Merge returned data, then recalculate features, observing brightness and ranking. No queue-waiting loop. |
| Final brightness | The **newest usable calibrated detection**, within 3 days, must be **≤21 mag**. An older bright peak cannot replace a newer faint detection. Missing, stale or fainter brightness stays in the provisional list. |
| Final targets | Up to **30** candidates passing the scientific rules and final brightness gate. This does not imply complete light-curve coverage or a confirmed TDE classification. |

The colour thresholds, error multipliers, windows and scoring weights are
editable prototype settings, not universal TDE boundaries. Blue nuclear SNe can
pass. This is why candidate inspection and classification follow selection.

## Photometry and ranking

Available LSST, ZTF, TNS and returned ATLAS measurements are merged before
calculating features. Duplicated copies of an exposure are removed. Flux signs,
errors, quality flags, TAI/UTC conversion, survey filters, native identifiers and
reference images are preserved. Different passbands or subtraction references
are not joined into one artificial slope. Colours use near-time measurements
within the same survey, at most one day apart.

TNS reports are all retained in `tns_reports.csv`. A report contributes to
features only if units, errors, passband and transient/host-subtracted
calibration are supported. Credentials provide access; they cannot supply
missing calibration metadata. Unknown/Vega/total-host measurements are not
silently treated as AB transient photometry. Configurable trusted instruments
must reflect actual documented subtraction. ATLAS c/o bands contribute their
own trends and brightness; they are not substituted for g/r/i/z colours.

Bluer supported colours and slower established positive rises rank first.
Missing/flat trend information receives a neutral score, with review flags.
The colour score uses the strongest supported blue pair, reflecting the OR
selection rule. The base merit is 0.5 colour score + 0.5 rise score, with a
0.03 supplied E+A-match bonus and up to 0.05 for an actually supplied ML TDE
probability. Merit is bounded to [0,1]. ML model names/versions are saved;
probabilities from different models are not averaged or described as calibrated
TDE probabilities.

## What the output files mean

Each run writes a new Utah-time timestamped directory. Open CSVs in Excel.

| File | Contents |
| --- | --- |
| `ranked_candidates.csv` | First 30 **provisional** candidates, including cases needing ATLAS or missing features. |
| `provisional_candidates.csv` | All candidates retained by the scientific screening, with rank and review flags. |
| `observing_candidates.csv` | Up to 30 retained candidates with a confirmed recent detection ≤21 mag. |
| `*_targets.csv` | The observing candidates in the documented TRIGGER target schema. |
| `candidate_audit.csv` | Every candidate, including precise scientific rejection and separate observing-brightness reasons. |
| `atlas_status.csv` | Submitted, pending, collected, unavailable or failed ATLAS status. |
| `atlas_enriched_candidates.csv` | Retained candidates for which ATLAS photometry was collected. |
| `combined_photometry.csv`, `nightly_bins.csv` | Raw merged measurements and 0.5-day flux bins. |
| `colour_measurements.csv`, `trend_series.csv` | Colour pairs and per-series temporal/rate measurements. |
| `ml_probabilities.csv`, `ml_status.csv` | Model/class probabilities and lookup status; missing ML is retained. |
| `history_status.csv`, `tns_reports.csv` | History-fetch coverage and all TNS report/calibration decisions. |
| `validation.json`, `config_used.yaml` | Counts, source problems, format checks, applied settings and file paths. |

`selected` means retained provisionally. `observing_eligible` additionally
requires the final brightness check. **Not assessed is not a failed measured
colour/rise cut.** The final target list can be empty while useful provisional
candidates await data; both counts are explicitly logged.

## Live use on Utah

Your environment and credentials are already installed. See
[UTAH_SETUP.md](UTAH_SETUP.md) for exact commands and one-time setup references.
From the existing checkout, submit **one** job:

```bash
sbatch slurm_live.sbatch
```

Read the log using the new job ID returned by `sbatch`, not an earlier ID.
Do not immediately submit a second copy. A foreground `tail -f` remains open
after the job ends; Ctrl+C stops the viewer without cancelling Slurm.

ATLAS is asynchronous. After the first job finishes, collect queued results
using its output folder, without repeating Lasair/TNS/ML requests or submitting
new ATLAS jobs:

```bash
TDE_REFRESH_RUN=YOUR_RUN_FOLDER sbatch slurm_live.sbatch
```

The wrapper reads `TDE_REFRESH_RUN`. This refresh creates a new output directory,
keeps the old outputs, merges any ready ATLAS results and reranks. A still-pending
job remains pending. To increase the next live run's requested candidates to 30,
change `atlas.top_n` in `config.yaml` after reviewing this test.

For a network-free comparison of an old run:

```bash
python selector.py --mode replay --replay-run YOUR_RUN_FOLDER \
  --output-root replay_tests --cache-dir replay_cache
```

Replay reuses the original cutoff; it is not a search up to now. A normal live
Slurm invocation defaults to the current time. `--as-of` can set an explicit UTC
cutoff. `--mode demo` is explicitly synthetic; live is the CLI default.

## API limits and coverage

The default fetch cap is 60 seed objects per run. Requests are shared across
surveys in rotation, rather than assigned to the 60 brightest ZTF summaries.
Previously unattempted objects get a turn on subsequent runs. Cached histories
are reused beyond this cap without an HTTP request; a new broker alert prompts
refresh. Successful histories survive an hourly rate-limit wait, and completed
query pages are not discarded if a later page fails. Deferred objects stay
provisional. TNS requests follow quota headers and a short minimum interval;
long quota waits are deferred rather than occupying the whole Slurm job.

Caps, provider outages and shared-token use still limit coverage. A small
shortlist is not a complete survey result. `validation.json` records these
limits. Exit **3** means outputs were saved with incomplete source coverage;
Slurm records that as FAILED even though files exist. Exit 1 indicates an
execution error; `failure.json` provides the redacted error. Neither status
should be diagnosed from the target count alone.

## Context catalogues and Collector status

The supplied E+A table has 1,683 entries and is position-matched within 2 arcsec.
The supplied known-TDE CSV contains **one reference object, AT2019ehz**, and is
position-matched within 1 arcsec. Available matched TNS TDE classifications are
also tagged. This is **not a complete known-TDE catalogue**. The supplied ML
E+A and DESI AGN CSVs are header-only; the EP notice file is empty. No missing
catalogue or notice file is represented as a completed external crossmatch.

Tests write `*_draft.yaml`, not an active Collector marker. The BOSS IR policy
and first ingestion still need programme validation. `--publish` can write
`*_meta.yaml` only for a current live run with complete source/schema/config
checks. Daily scheduling and Confluence registration are not enabled by this
update. Schema checks alone do not establish successful SDSS ingestion.

Technical references: [ALeRCE client](https://github.com/alercebroker/alerce_client),
[ALeRCE API documentation](https://alerce.readthedocs.io/en/latest/apis.html),
[Lasair API](https://lasair-lsst.readthedocs.io/en/main/core_functions/rest-api.html),
and [TNS getting started](https://www.wis-tns.org/content/tns-getting-started).
