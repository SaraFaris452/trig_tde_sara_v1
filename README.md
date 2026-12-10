# Sara's TDE selector — version 0.4.2

Find TNS-reported nuclear transients active within the last 30 days using
LSST/ZTF discovery and available calibrated TNS/LSST/ZTF/ATLAS photometry.
Initial discovery m≤23; final latest usable detection m≤21. Keep the top 30
eligible targets and preserve the remaining provisional pool.

## Scientific rules

- Sherlock NT/SN and offset <1 arcsec; exclude confirmed TNS SNe and known
  non-TDE context. An ML AGN prediction is not a known-AGN context classification.
- Keep rising, possible-rise, mixed, flat and uncertain cases. Missing colours
  or rates do not reject candidates. Reject convincing recent fading and very
  red primary colours. Use reliable g−r first, then r−i/i−z when needed.
- Prefer g−r≤0.3 or fallback r−i/i−z≤0.2. Mild redness is retained lower.
  A current reliable g−r>0.6 or fallback colour>0.5 is rejected only with
  supporting uncertainty evidence. Keep the usual i−z colour sign.
- Use 0.5-day flux bins and independent epochs. Fits measure rise rates;
  reduced χ² never decides whether an object rises. A 2σ lower rate bound
  above 0.4 mag/day is excluded.
- Rank measured blue risers first, followed by possible/mixed rises and other
  retained candidates. Combine colour and slower positive rise rate. A
  supported >15-day brightening baseline earns a small bonus, not a hard cut.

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

## Recover the failed run without repeating discovery

After uploading these files to GitHub and pulling them on Utah, use:

```bash
TDE_RECOVER_RUN=20261210T104011_216486-0700 sbatch slurm_live.sbatch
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

Draft output is not Collector registration. Daily scheduling at 11:00 Utah
local time remains separate. Exit 3 means output saved with partial source
coverage; inspect the target count and validation rather than inferring zero
from Slurm's FAILED status.
