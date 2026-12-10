# Basic TRIGGER TDE selector

Prototype v0.2.0 prepared for Sara Faris (`u6080952`), 9 December 2026. This is a small
GitHub-ready replacement for the discovery/automatic-selection workflow, with
**one runtime Python file**, one editable configuration, and no notebooks,
browser previews, plots, ML jobs, or emails. It runs once and exits.

It identifies nuclear, blue, significantly rising transients, ranks the passing
objects using the manual notebook's colour/rise rule, and exports **up to 30**.
It never fills the list with failing objects to reach 30. A rank is a heuristic
priority, **not a TDE classification or probability**.

## Start with the offline example

Python 3.10 or later is required. Use a dedicated environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python selector.py --mode demo
```

Demo mode needs no credentials and makes **no network requests**, including no
ATLAS submissions. Its 40 synthetic objects include blue risers, a fading object,
an object rising at 0.5 mag/day, a red object, and a non-nuclear object. It exports
30 synthetic targets. See `examples/demo/` for an already generated run.

## Science settings and ranking

Edit `config.yaml`. Values are provisional, taken primarily from the supplied
`01_discover_and_prioritize.ipynb`; the rise ceiling follows Sara's subsequent
request. A missed measurement is never interpreted as evidence for a blue rise.

| Setting | Initial value |
| --- | --- |
| Nuclear association | Sherlock `NT` or `SN`, offset strictly below 1 arcsec |
| Exclusions | Known AGN/stellar context and configured TNS prefixes; classified SNe |
| TNS membership | Reported objects, matching the supplied manual notebook; configurable |
| Optical magnitude | At least one recent usable band brighter than 21 AB mag |
| Detections / nights | At least 2 good detections on at least 2 UTC nights |
| Blue evidence | At least one measured configured colour; all available configured colours must pass |
| Colour limits | `g-r <= 0.1`, `r-i <= 0.1`, `u-g <= 0.0` |
| Colour pairing | Same survey/instrument family, within 1 day; use latest supported pair |
| History / bins | Last 14 days; inverse-variance **0.5-day** bins of signed transient flux |
| Rise evidence | Per series: at least 3 history bins spanning 2 days; compare time-ordered flux means within the last 6 days, with at least 2 recent bins spanning 1 day and positive change above 2 measurement-error sigma |
| Rate fit | Each series separately; quadratic with at least 5 recent bins, otherwise linear. Report interval-average and endpoint rates separately |
| Maximum rise rate | **0.4 mag/day**; positive means brightening |
| Current magnitude | A valid detection within the last 3 days |
| Declination | Configurable; check the final `dec_min` / `dec_max` in `config.yaml` |
| Ranked output | Up to 30 passing objects, highest merit first |
| ATLAS | Request only the pre-ATLAS top 3; reuse a request for 7 days |

The configured discovery lookback is the last **20 days of activity**, not a requirement that an
object first appeared in that interval. A persistent 30-day candidate pool allows old,
still-interesting objects to be reconsidered between new alerts. Changing this
pool retention does not impose a first-detection age cut on newly discovered seeds.

The default budget processes up to 60 basic-eligible seed objects, prioritized by
broker summary brightness before downloading histories. A larger input sample
than that is explicitly marked incomplete; the top 30 are then only from the
processed sample. Adjust this cap and the API budget together. Pagination also
records a truncated query rather than treating it as a complete search.

The merit reproduces the manual notebook's scoring shape, using freshly measured
features and the configured hard-colour limits:

```text
colour_score = mean(logistic((colour_limit - colour) / hypot(0.15, colour_error)))
rise_score   = 0.5 + 0.5 * exp(-rise_rate / 0.05)   # for established risers
merit        = 0.5 * colour_score + 0.5 * rise_score
```

Thus bluer colours and slower established rises score more highly. Brightness is
a cut and a tie-breaker, not an extra score. Optional E+A and EP bonuses start at
zero; enabling a bonus is an explicit configuration change. Merit stays in [0,1].

## How histories are combined

1. Discover through Lasair LSST and ZTF, and recent public TNS reports.
2. Find counterparts with batched sky-position queries. Require an unambiguous
   match within 0.7 arcsec. Cross-survey native IDs are never equated. Neighbour
   chains, multiple matches in one survey, and conflicting TNS names are held.
3. Merge the accepted LSST, ZTF and TNS histories. Preserve survey, filter,
   reference, native source, units, measurement identity and quality flags.
   Convert LSST nJy to microJy and TAI epochs to UTC. Retain negative subtraction
   fluxes and upper limits without treating them as positive detections. Prefer
   native measurements to copied TNS reports of the same exposure.
4. Compute time bins, colours and the recent rise **after** this merge. Within
   each survey/filter/reference/native series, split recent bins chronologically
   into disjoint earlier/later halves and compare inverse-variance flux means.
   Their difference must exceed twice its propagated measurement uncertainty.
   A significant decline between the latest two bins overrides an older rise.
   Conflicting independently supported band trends are held. One-point series
   cannot establish a rise, and old rises cannot substitute for recent evidence.
5. Apply the cuts and rank. If earlier ATLAS results are ready, merge them and
   recompute the same features. Newly queued jobs are checked once, without a
   polling loop. The requested top 3 are defined before new ATLAS results arrive.

These are provisional screening rules, not SDSS requirements or a calibrated
TDE probability. A time-ordered comparison can include a plateau or noisy last
pair; `latest_pair_change_not_significant` flags that ambiguity for review. A
two-bin recent comparison is vulnerable to an outlier and needs image/LC review.

The brightening decision is independent of rate-fit quality. The magnitude fit
uses each band's own slope/curvature; no common colour evolution is assumed.
`rate_fit_order: 2` permits a quadratic only with at least `min_quadratic_bins: 5`
recent bins. Sparse series use a line. Two-bin rates propagate the photometric
errors but have no residual degrees of freedom and are explicitly flagged.
`max_reduced_chi2: 25` is now a **warning threshold**, not a selection veto.
Fit errors are enlarged by sqrt(max(1, reduced chi-square)) when available.

`rise_rate` is the fitted **interval-average** brightening in mag/day, from the
best-supported rising series (most bins, then longest span, then smallest error).
`instantaneous_rise_rate` is its endpoint derivative and can differ substantially
for a quadratic. `rise_rate_series` identifies the reported band. All band rates
and fit windows are saved in `trend_series.csv`; any supported rising-band
interval-average rate above **0.4 mag/day** fails the ceiling. A good rise test
does not make a poor polynomial rate precise: inspect `fit_flags`, `review_flags`
and the photometry before treating it as a reliable rate or classification.

Only same-survey near-time pairs are used for colours, with no conversion of
Rubin filters into ZTF filters. Colours still use the available 14-day history;
`colour_measurements_not_current` flags colours older than the 3-day current-
detection threshold. This is a review flag rather than a new colour-age cut.

Unfetched or failed histories are labelled **not assessed**, rather than
being recorded as measured failures of the colour/rise cuts. They remain in
`candidate_audit.csv`. `validation.json` contains separate assessment counts.

## Reprocess your saved real observations first

This is an offline **replay of real data**, not synthetic demo mode. It reuses
the original UTC cutoff, inherited source issues, and saved classification
information; it does not refresh TNS classifications, make API requests, or
submit ATLAS jobs. Replay output is always draft-only and cannot be published.

From your existing Utah repository:

```bash
source .venv/bin/activate
python selector.py --mode replay \
  --replay-run 20261209T063837_497849-0700 \
  --output-root replay_tests --cache-dir replay_cache
```

The original run directory must contain `candidate_audit.csv`,
`combined_photometry.csv`, `validation.json`, and its metadata YAML. If the
metadata is unavailable, pass the original UTC `--as-of` explicitly. A missing
original validation file is recorded as unverified source coverage. Inspect
`ranked_candidates.csv`, `trend_series.csv` and the target CSV in the new run.
Exit code 3 means saved outputs have incomplete/unverified input coverage.
It does not mean the export failed. Daily automation comes after reviewing
the replay and another one-off live run.

TNS is a reporting service, not a uniform survey. All returned reports are saved.
An AB magnitude or physical flux is eligible for the transient fits only when its
host subtraction is documented by the report, or the instrument is explicitly
listed in `tns.trusted_difference_instruments`. Unknown/total photometry, Vega
magnitudes, unsupported filters, upper-limit-only reports, and missing errors
remain in the audit with a reason. The default trust list is empty. This avoids
guessing the flux type of the supplied TNS/GOTO and other heterogeneous reports.

## Live test

The credentials file is supplied separately and never committed. See
[UTAH_SETUP.md](UTAH_SETUP.md) for its location and transfer commands.

```bash
python selector.py --mode live --env-file ~/TDE_private/credentials.env
```

Required variables are shown, with empty values, in `.env.example`. Separate
Lasair tokens are used for LSST and ZTF. TNS object photometry requires a bot ID,
name and API key. Public TNS snapshots use your full name. ATLAS uses the existing
`ATLAS_TOKEN`; this selector never asks for a password interactively.

Live mode requests ATLAS forced photometry for the highest three passing targets
when the token is present. For a read-only connectivity/selection test:

```bash
python selector.py --mode live --env-file ~/TDE_private/credentials.env --no-atlas
```

TNS catalogue updates use the available full snapshot, daily deltas to bridge
any missing days, and every completed hourly delta for the current UTC day.
Official file timestamps are validated; missing deltas are recorded as
incomplete coverage. An empty delta with a valid timestamp still covers its
interval. This avoids omitting intervening discoveries or classifications when
the full snapshot lags.

Requests have timeouts, a per-run budget and a persistent local hourly ledger.
On a rate limit the script saves what it has and exits; it does not wait an hour.
The ledger cannot account for other software using the same token. The runtime
budget is checked between requests, so an in-flight timeout may extend it. Use
the central runner's timeout as the final wall-clock limit.

ATLAS jobs persist in `cache/atlas_jobs.json`. They are checked once per run and
reused across runs. A submission with an uncertain outcome is not retried blindly.
Pending ATLAS data are optional and do not block the initial LSST/ZTF/TNS ranking.
Keep the cache between runs; do not upload it to GitHub. A local `flock` prevents
overlapping runs from this selector using the same cache.

## Outputs and the supplied SDSS specification

Each run writes a timestamped directory. Outputs include:

| File | Purpose |
| --- | --- |
| `ranked_candidates.csv` | Top 30 or fewer; rank, merit, measured rates, colour evidence and source context |
| `candidate_audit.csv` | All considered candidates, including exclusion reasons and unsupported histories |
| `combined_photometry.csv` | Combined measurements and their provenance |
| `nightly_bins.csv`, `colour_measurements.csv` | Inputs used to derive the features |
| `tns_reports.csv` | TNS reports with eligibility/exclusion flags |
| `atlas_status.csv`, `history_status.csv` | Queued/deferred/failed/collected work |
| `trig_tde_sara_<timestamp>_targets.csv` | TRIGGER target columns and optional magnitude triples |
| `trig_tde_sara_<timestamp>_draft.yaml` | Exact documented run keys, plus prototype diagnostics |
| `validation.json`, `config_used.yaml`, `run.log` | Validation, reproducibility and failures |

The target CSV includes `sel_objid`, `ra`, `dec`, `merit`, `cadence`, `n_exposures`,
`dark_only`, `opt_brightness`, `ir_brightness`, `fiber_type`, `observe_from` and
`observe_until`. Optional magnitudes use `sel_mag_<survey_band>`,
`sel_mag_err_<survey_band>` and `sel_mag_mjd_<survey_band>`, with bandpass metadata.
CSV numeric precision preserves ICRS coordinates and decimal UTC MJDs; binary
float32 storage is not imposed on MJD timestamps.

Metadata uses the SDSS-VI example's actual keys under `selector_run`:
`selector`, `repo`, `tag`, `time_started`, `time_datafile`, `chpc_username`, `mode`,
`datafile`, plus `cmd` and `logfile`. Times include the **America/Denver** UTC
offset. Data and logfile paths are relative to the metadata file, as permitted
by the specification. Target CSV is complete before any Collector marker appears.

The mode is **singular**: each run is a full current shortlist; previously active
objects can reappear. This is distinct from a cumulative stream of changes.

Prototype observing settings are `dark_1x4`, four 15-minute exposures, dark sky,
BOSS, and a two-day MJD window. Optical brightness uses B below 13, I from 13
through below 16, F from 16 upward; this resolves the equality boundaries left
open in the supplied guidelines. IR class **F is an explicit test placeholder**,
not an inferred IR measurement. `ir_policy_confirmed: false` keeps it a draft.
Confirm the required BOSS IR policy with the team and supply the actual repo URL.

`--publish` changes the suffix to `_meta.yaml` only for a live run with complete
input coverage, valid target columns, a real configured repository URL, and a
confirmed IR policy. Otherwise the draft and diagnostics are retained and the
command returns a nonzero status. This local check is not a Collector integration
test or an observation submission. The default draft suffix is outside the
recommended Collector `*_meta.yaml` matching pattern.

Exit statuses: 0 completed; 1 failed; 2 requested publication was incomplete;
3 results saved with incomplete source coverage. An empty **complete** singular
run is permitted and means the selector currently proposes no targets.

## E+A, AGN and Einstein Probe context

These checks are functions in the same `selector.py`. The supplied spectroscopic
E+A table is included with its existing provenance columns. Matches use sky
coordinates with a configurable 2-arcsec radius. The supplied ML E+A and AGN
templates contain no rows. AGN catalogue checking is off until a populated file
is configured; Sherlock/TNS AGN exclusions remain active.

The supplied EP notice file is empty, so the correct state is `no_notice_data`.
Populate the JSONL file with the existing workflow's WXT/FXT notices to enable
space/time association. It supports circular/elliptical `ra_dec_error` in degrees,
trigger time, retractions and test-notice filtering. A positional/time association
is a possible counterpart, not a confirmation. There is no automatic GCN consumer
in this basic version.

## Daily execution

This repository provides **one command to run once**. It contains no self-running
scheduler or GitHub Actions schedule. Utah's central runner should invoke
`run_utah.sh`. The supplied slides and tables do not establish that the runner
is already active, the service account it uses, or its authoritative timezone.
Confirm those with the team before adding any independent scheduling.

See [UTAH_SETUP.md](UTAH_SETUP.md) for the exact deployment sequence and the
proposed Collector registration stanza. That stanza is for the Collector owner
to review; it does not modify the Collector's repository.

## Validation

```bash
python -m pip install -r requirements-test.txt
python -m pytest -q
```

Tests cover false rises from filter switches or reference changes, joint fit
recovery, negative flux, time/flux units, TNS calibration, duplicate measurements,
RA wrap, ambiguous associations, the 0.4 rise cut, top-30 export/schema, empty
snapshots, incomplete-run publication, and ATLAS top-3 request reuse. See
`VALIDATION.md` for the actual checks performed on this release.

Source interfaces were checked against the provided project and these primary
references; external endpoints still need testing from Utah:

- [Lasair REST API](https://lasair-lsst.readthedocs.io/en/main/core_functions/rest-api.html)
- [Lasair light-curve units](https://lasair.readthedocs.io/en/main/concepts/lightcurve.html)
- [TNS APIs](https://www.wis-tns.org/content/tns-getting-started)
- [ATLAS forced photometry](https://fallingstar-data.com/forcedphot/)

The TRIGGER requirements are based on the user-supplied SDSS-VI draft dated
23 November 2026. A final live Collector ingest remains a team integration step.
