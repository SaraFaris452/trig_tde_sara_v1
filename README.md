# Sara's TDE selector — version 0.4.6

Find TNS-reported nuclear transients active within the last 30 days using
LSST/ZTF discovery and available calibrated TNS/LSST/ZTF/ATLAS photometry.
Initial discovery m≤23; final latest usable detection m≤21. Keep the top 30
eligible targets and preserve the remaining provisional pool.

Valid, current live runs write `*_meta.yaml` for TheBroom by default. Run names
use whole seconds, for example `20261211T071744-0700`; the YAML start/datafile
times also omit fractional seconds. Observation MJDs retain their precision.
Coverage/readiness issues remain in validation.json and the prototype metadata.
Offline/demo, invalid-schema or stale runs stay outside the Collector pattern.
The optional `--publish` flag retains its strict all-readiness-checks gate.

Available cached ML predictions are loaded before ranking, even if the network
stage has no time left. New ML requests receive their allowance after the first
photometric fit; ML-only updates reuse those photometric features. A configured
three minutes is reserved for ATLAS, separately from output time. Star vetoes
are applied before colour/rise ranking; ML AGN/SN/missing cases remain allowed.

## Mac runs and light-curve review

See [MAC_SETUP.md](MAC_SETUP.md) for one-time local setup. Use the same GitHub
repository with optional plotting packages from requirements-review.txt:

```bash
bash review_utah.sh                    # Download Utah's latest list and view it locally
bash run_local.sh --open-review         # A fresh live run on the Mac
bash run_local.sh --replay-latest ~/TDE_selector_runs/utah --open-review
```

The last command tests your local parameters on saved observations. Reviews
contain an interactive HTML page and a PDF/CSV for every final observing target,
including available ATLAS data. The viewer preserves signed flux and labels
pending ATLAS jobs. Saved-data review/replay makes no new astronomy API calls.
Local runs use the selection and ranking rules below.

## Scientific rules

- Sherlock NT/SN and offset <1 arcsec; exclude confirmed TNS SNe and known
  non-TDE context. An ML AGN prediction is not a known-AGN context classification.
- Keep rising, possible-rise, mixed, flat and uncertain cases. Missing colours
  or rates do not reject candidates. Reject convincing recent fading and very
  red primary colours. Use reliable g−r first, then r−i/i−z when needed.
- Prefer g−r≤0.2 or fallback r−i/i−z≤0.1 in ranking. Bluer values, including
  g−r≤0.1, receive progressively higher colour scores. Mild redness is retained lower.
  `ranking.blue_preference` controls this priority separately from rejection.
  The existing `cuts.blue_limits` (0.3/0.2/0.2) remain the broad comparison
  levels for the strong-red significance check; changing ranking preferences
  never changes the scientific pool membership.
  A current reliable g−r>0.6 or fallback colour>0.5 is rejected only with
  supporting uncertainty evidence. Keep the usual i−z colour sign.
- Use 0.5-day flux bins and independent epochs. Fits measure rise rates;
  reduced χ² never decides whether an object rises. A 2σ lower rate bound
  above 0.4 mag/day is excluded.
- Rank measured blue rising/possible/mixed candidates first. Order the rest
  by their combined score so a red possible-riser cannot bypass the colour
  penalty and overtake a blue flat object merely because of its trend label.
  The score is 0.65×colour + 0.35×rise evidence + bonuses. Rise evidence is
  1 for rising, 0.75 for possible/mixed, and 0.5 for flat/uncertain/missing.
  A 0.3 mag/day rise receives the same rate priority as a 0.03 mag/day rise
  with the same colour and trend evidence. Fits still report their rates.
  A supported >15-day brightening baseline adds 0.03; TDE probability adds
  at most 0.01. The old rise_scale_mag_per_day option is accepted only for
  configuration compatibility and no longer affects the ranking.

The six-day window is the last six days before the data cutoff. Rates use
the actual observed span within that window, separately for each compatible
survey/filter/reference series. The preceding 30-day feature history remains
available for the extended-rise evidence. This is not a fit to the first six
days after discovery. Flat or plateau cases remain in the retained pool.

## Exact ML policy — both LSST and ZTF

**Keep AGN, all SN classes, NT, unknown and missing/unavailable predictions.**
Check the latest full output from **every available classifier**. Reject if
any gives CV/nova, YSO, VS or another configured stellar-variable probability
strictly **>0.3**. QSO/quasar and blazar/BL Lac use **>0.5**. Equality stays.
An SN prediction never overrides a contaminant veto from another classifier.
A TDE probability adds at most **0.01** to the score. No TDE class means zero
bonus, not rejection or a reduction in base score.

Use the latest version within each classifier family and native source.
ATAT, BHRF, older full light-curve and stamp model families all get a vote;
there is no preferred-model shortcut. Beta/stable releases of the same BHRF
family and dated Rubin stamp releases are consolidated to their latest version.
Conditional taxonomy branches are not independent overall class probabilities.
All raw model records are saved; `ml_used_classifiers` identifies those used.

In saved responses, ATAT gives 2018lvk CV/Nova≈0.852 despite a stamp SN≈0.994:
it is rejected. 2026wlj has ATAT CV/Nova≈0.246 and is retained at 0.3; a 0.2
threshold would remove it. These are checks on the saved responses, not a
claim that the thresholds establish astrophysical truth. LSST models without
a TDE class remain eligible and receive no TDE bonus.

**Pending ML never blocks the target export or ATLAS requests.** It is flagged.
ML runs before optional new TNS photometry requests, which have a time limit;
time is reserved for writing output. Existing photometry and caches survive.

**E+A, EP and external known-TDE catalogues are disabled in this selector.**
E+A/EP matches do not affect ranking even if old configuration values remain.
TNS-reported TDE types may still be recorded as context. Separate future
selectors can handle E+A/EP counterparts and known-TDE rebrightenings.

## ATLAS and output

Request/reuse ATLAS jobs for the provisional top 10, then incorporate returned
measurements and rerank the entire retained pool. Do not limit the final list
to those ten. Queue completion is asynchronous; pending data are not invented.

`ranked_candidates.csv` and `*_targets.csv` contain up to 30 final eligible
objects. `provisional_candidates.csv` preserves the rest; `candidate_audit.csv`
explains every decision. Photometry, bins, colours, ML models, ATLAS status and
coverage are saved separately. A >3-day latest detection carries a refresh flag.
Outputs are never padded to reach 30. Merit is a rank, not a TDE probability.

Read `validation.json` → `targets` or `selection_summary.observing_targets`
for the final target count. `assessment_counts.ml_rejected` counts rejected
objects; it is not the retained or exported target count. The supplied
20261210T121807_880285-0700 run contains **30 final targets and 5 ML rejections**.

## Recover the failed run without repeating discovery

After uploading these files to GitHub and pulling them on Utah, use:

```bash
TDE_RECOVER_RUN=20261211T071744_430746-0700 sbatch slurm_live.sbatch
```

This reuses that run's actual saved light curves and original cutoff, checks ML
within budget, requests/reuses top-10 ATLAS jobs and writes a new output folder.
It makes no new Lasair discovery or TNS requests. It does not change the old run.
To collect finished ATLAS results later without new submissions:

```bash
TDE_REFRESH_RUN=YOUR_RECOVERY_OUTPUT_FOLDER sbatch slurm_live.sbatch
```

A normal `sbatch slurm_live.sbatch` performs a fresh live search up to now.
Submit only once. Read the log with the new job ID. No Python dependency change
is required. Keep the existing environment, private credentials, cache and batch
file. See UTAH_SETUP.md and VALIDATION.md.

The metadata filename enables Collector testing; it is not confirmation of
telescope scheduling or scientific classification. Daily scheduling at 11:00 Utah
local time remains separate. Exit 3 means output saved with partial source
coverage; inspect the target count and validation rather than inferring zero
from Slurm's FAILED status.
