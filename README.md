# Sara's nuclear-transient TDE selector

Version **0.4.0**. A live candidate selector for review before SDSS Collector
registration. Search the last **30 days**, keep TNS-reported nuclear transients,
request ATLAS for the **top 10** in this test and export up to **30 observing
targets** after combining available photometry.

## Selection and ranking

| Step | Default behaviour |
| --- | --- |
| Discovery | LSST/ZTF detections **m ≤23** in the rolling 30-day pool. Require TNS membership in the broker query before its row limit. |
| Context | Sherlock **NT or SN**, nuclear offset <1 arcsec and a positionally consistent TNS association. Exclude confirmed TNS SNe, stellar variables and known AGN/QSO context. |
| Trend | Compare time-ordered fluxes in independent epochs at least **0.5 day** apart, separately by survey, filter and subtraction reference. Recent window **6 days**; history features **30 days**. |
| Keep | Rising, mixed rising/fading, flat, uncertain and missing-feature candidates. Unfetched histories remain pending without a measured rank. |
| Reject | Convincing recent fading, confidently very red primary colour, explicit context/ML contaminants, or a rise whose **2σ lower rate bound exceeds 0.4 mag/day**. |
| Colour | Prefer reliable **g−r**, falling back to r−i or i−z when g−r is missing or too uncertain. Blue thresholds: **g−r ≤0.3**, **r−i ≤0.2**, **i−z ≤0.2**. Slightly red or uncertain objects remain lower in the ranking. |
| Very red | Reject recent reliable primary **g−r >0.6**, or fallback **r−i / i−z >0.5**, when subtracting 2σ still leaves it above its blue threshold. A secondary pair cannot override reliable red g−r. |
| Rate fit | Quadratic when adequately sampled, otherwise linear. **Neither χ² nor fit significance decides whether the object is rising.** Fits measure the rate. |
| ML | Veto AGN/QSO/blazar, CV/nova, YSO or stellar-variable class probabilities **>0.5**. Keep **all ML SN classes** and unavailable ML. A never-attempted lookup is pending. |
| ATLAS | Request only the first **10 provisionally ranked** objects. Reuse queued requests. Add returned results, recalculate features and rerank the **whole retained pool**, preserving the rest. |
| Final brightness | **Newest usable calibrated detection m ≤21**. A newer faint detection supersedes an old bright peak. Age >3 days is flagged for refresh, not a hidden rejection. A broker summary alone cannot establish brightness. |

Measured blue risers rank first, then blue possible/mixed/extended-rise cases, risers
with uncertain colour, blue plateaus and other assessed candidates. Within
these groups, combine bluer primary colour and slower measured positive rise,
with small bonuses for E+A matches, actual ML TDE probability and a supported
brightening baseline longer than **15 days**. Both early and late portions
must brighten; discovery age alone earns no bonus. This is not an SN Ia veto.

An early-to-late flux increase between 1σ and 2σ with a positive latest
independent change is labelled **possible_rise**, not called confidently rising
or silently grouped with a plateau. It receives a smaller rise-score bonus.

Base score: 0.5 colour + 0.5 rise, E+A bonus 0.03, ML TDE bonus up to 0.05 and
extended-rise bonus 0.03. Exported `merit` follows the resulting rank; it is
**not a TDE probability**. Component scores remain available. These thresholds
and weights are editable prototype choices, not a calibrated classifier or
universal TDE rise-rate distribution.

## Photometry and coverage

Combine available ZTF, Rubin/LSST, calibrated TNS detections and returned ATLAS
data before recalculating features. Preserve signed flux, errors, quality,
native identifiers, reference images and LSST TAI→UTC conversion. Remove
duplicate exposures. Use **0.5-day flux bins** separately by measurement series.
Different filters or references cannot create an artificial rise. Colours use
same-survey measurements at most one day apart. Use **i−z**, with the usual
blue-minus-red sign. ATLAS c/o/w data supply their own trends and brightness,
not invented g/r/i colours.

Public ALeRCE histories are attempted across eligible native counterparts,
with caching, paced requests and bounded concurrent I/O. ZTF Lasair fallback
batches 10 objects per request; LSST fallback uses bounded individual requests.
The previous arbitrary 60-history sample is removed. Explicit request, row and
runtime limits remain; unavailable histories stay pending in the audit.

TNS position/classification metadata applies across the matched pool. New TNS
photometry requests cover the preliminary top 30; cached photometry is reused.
All reports are saved with calibration decisions. Only supported units, bands,
errors and transient/host-subtracted calibration enter features. Unknown,
Vega or host-total measurements are not silently treated as AB difference
photometry. Public histories retain 120 days; trend features use the last 30.

ML screening checks the brightness-qualified shortlist and ATLAS request
candidates, then checks replacements after vetoes. Unavailable ML is retained;
time-deferred lookups stay pending. Model probabilities are saved separately.

## Output files

| File | Contents |
| --- | --- |
| **`ranked_candidates.csv`** | **Final top 30** satisfying screening, latest brightness and attempted ML lookup; same objects as `observing_candidates.csv`. |
| `*_targets.csv` | Those observing candidates in the TRIGGER schema. |
| `pre_atlas_ranked_candidates.csv` | Provisional ranking before newly collected ATLAS results; preserved across refreshes. |
| `provisional_candidates.csv` | All retained objects, including those awaiting brightness/history/ML. |
| `candidate_audit.csv` | Every object, features, pre/post ranks, flags and exact rejection reasons. |
| `classification_conflicts.csv` | Known TDEs conflicting with the requested ML contaminant veto, for explicit human review. |
| `atlas_status.csv`, `atlas_enriched_candidates.csv` | Queue/collection states and retained objects with incorporated ATLAS data. |
| `combined_photometry.csv`, `nightly_bins.csv` | Merged observations and 0.5-day bins. |
| `colour_measurements.csv`, `trend_series.csv` | Colour pairs and per-series trend/rate measurements. |
| `ml_probabilities.csv`, `ml_status.csv` | Classifier/model probabilities, versions, native sources and lookup status. |
| `history_status.csv`, `tns_reports.csv` | Actual history coverage and TNS calibration decisions. |
| `validation.json`, `config_used.yaml` | Counts, source problems, schema checks and applied settings. |

Export 30 rows **when at least 30 eligible candidates exist**. Do not pad with
rejected or unmeasured objects. A 30-row partial-data run is not a complete
survey search. Final CSV `rank` runs 1–30; `provisional_rank` preserves its rank
in the larger scientific pool. The audit also contains `observing_rank`.

## One live test on Utah

Reuse the existing environment, credentials and batch script. After the
revised files are on GitHub, use `git pull --ff-only`; see
[UTAH_SETUP.md](UTAH_SETUP.md). Submit **one** job:

```bash
sbatch slurm_live.sbatch
```

Read its **new job ID** log. `tail -f` stays open after completion; Ctrl+C stops
the viewer without cancelling Slurm. Logs report history coverage and separate
provisional/observing counts.

ATLAS is asynchronous. After that job finishes, use its actual output folder:

```bash
TDE_REFRESH_RUN=YOUR_NEW_RUN_FOLDER sbatch slurm_live.sbatch
```

This checks existing ATLAS tasks once, submits no new jobs, repeats no
Lasair/TNS discovery and reranks all saved candidates. It may check ML for
replacement objects entering the final shortlist. Pending results stay pending.
Later, change `atlas.top_n` to 30 if desired.

For an offline comparison at an old run's original cutoff:

```bash
python selector.py --mode replay --replay-run YOUR_RUN_FOLDER \
  --output-root replay_tests --cache-dir replay_cache
```

Replay makes no network requests. Live mode defaults to now; `--as-of` sets a
UTC cutoff. Demo mode is explicitly synthetic. Exit **3** means saved output
with incomplete source coverage; Slurm records it as FAILED. Exit 1 indicates
an execution error; inspect the new log and `failure.json`.

## Context catalogues and registration

The supplied E+A catalogue has 1,683 entries, matched within 2 arcsec. The local
known-TDE table contains **one reference object, AT2019ehz**; matched TNS TDE
types are tagged too. This is not a complete known-TDE catalogue. ML E+A and
DESI AGN files are header-only; EP notices are empty. Missing inputs are not
reported as completed searches.

Test runs write `*_draft.yaml`. BOSS IR settings and actual Collector ingestion
still need programme validation. `--publish` writes `*_meta.yaml` only after its
source/schema/config checks pass. Recurrence and registration are not enabled.
The later requested schedule is **11:00 Utah local time (America/Denver)**.

See [VALIDATION.md](VALIDATION.md) for the actual checks and real-data diagnostic.
Technical references: [ALeRCE client](https://github.com/alercebroker/alerce_client),
[ZTF Lasair API](https://lasair.readthedocs.io/en/develop/core_functions/rest-api.html),
[LSST Lasair API](https://lasair-lsst.readthedocs.io/en/develop/core_functions/rest-api.html),
[TNS getting started](https://www.wis-tns.org/content/tns-getting-started).
