# Sara's TRIGGER TDE selector — v0.4.7

Find TNS-reported nuclear transients active within the last **20 days**.
Check ML for the eligible candidate pool, retrieve usable LSST/ZTF/TNS light
curves, rank candidates, request/reuse ATLAS for the top ten, wait within the
run budget and rerank the full retained pool. Export **up to 30** observing
targets. The main selector remains one Python file.

## Timing and output

The daily schedule is 11:00 Utah time on Notchpeak. Both Slurm templates allow
one CPU, 4 GB and **45 minutes**. The selector's **40-minute total budget**
includes discovery, ML, histories and ATLAS waiting. Polling stops by minute
37 to reserve three minutes for recalculation/export. Export earlier when
all watched tasks finish. ATLAS completion within this interval is not guaranteed.

Save an early snapshot under provisional/ with *_draft.yaml. Final valid live
*_meta.yaml is written only after the ATLAS stage. Incorporate completed
results even if other requests remain queued. Other retained candidates stay
available when only ten receive ATLAS requests. Pending jobs remain cached.

Follow [UTAH_SETUP.md](UTAH_SETUP.md) to upgrade the existing checkout and
[MAC_SETUP.md](MAC_SETUP.md) for local execution and light-curve review.
Credentials stay outside GitHub at ~/TDE_private/credentials.env.

## Science rules

- TNS reported; Sherlock NT/SN; nuclear offset <1 arcsec. Exclude ambiguous
  positions, known stellar TNS types, confirmed TNS SNe and configured known
  AGN context. ML AGN is a separate prediction and is retained.
- Initial magnitude <=23; final observing magnitude <=21 from the latest
  usable calibrated transient detection within the 20-day active window.
  Detections older than three days are flagged; that age is not a hard veto.
- Use difference/host-subtracted photometry and half-day inverse-variance
  flux bins. Magnitude features require S/N>=5. Preserve signed flux limits.
  Different surveys, filters and references do not form an artificial slope.
- Determine temporal behaviour from independent flux changes in the last
  six days. Keep flat/mixed/possible/uncertain and insufficient cases; reject
  convincing fading. Fits measure interval-average rise rates. Reduced chi2
  only adds a flag. Reject a positive rate whose two-sigma lower bound is >0.4
  mag/day. No arbitrary preference for ever slower positive fitted rates.
- Prefer g-r<=0.2; use r-i<=0.1 or i-z<=0.1 when reliable g-r is unavailable.
  Pair same-survey measurements within one day. Missing/slightly red colours
  remain lower priority. A recent primary colour >0.6 in g-r, or >0.5 in the
  fallback pairs, is vetoed only when its two-sigma lower bound also exceeds
  the broad comparison limit (0.3/0.2/0.2).
- Rank with 0.65*colour + 0.35*rising evidence, +0.03 for supported brightening
  over >15 days, and at most 0.01*P(TDE) from fresh ML. Blue rising/possible/mixed
  candidates lead. Merit is relative rank, not P(TDE). E+A/EP do not affect merit.

The 20-day settings limit discovery, the reused candidate pool and feature
history. Longer raw light curves and ATLAS history remain available for
inspection. Existing saved runs and caches are not deleted by the upgrade.

## ML coverage

Check every eligible recent TNS nuclear candidate before expensive history
retrieval. Check each available LSST/ZTF counterpart. Reuse fresh cached
responses; otherwise request public ALeRCE probabilities. Evaluate all returned
full classifier families using their latest versions; conditional taxonomy
branches are not independent classifiers.

- Any stellar/CV/nova/YSO/VS/stellar-variable probability **strictly >0.3**
  vetoes. QSO/quasar/blazar/BL Lac use **strictly >0.5**. Equality stays.
- ML AGN/SN/NT and genuinely absent classifications remain allowed.
- Stamp SN cannot override a veto from another full light-curve classifier.
- 2026wlj's saved ATAT CV/Nova=0.24567196 is below the explicitly retained 0.3
  veto. There is no target-name exception or blacklist.
- Expired model evidence remains labelled last-known for at most 30 days
  while refreshing. Failed/empty refreshes cannot erase known contamination.
  A new prediction supersedes the same classifier family; a fresh stamp SN
  does not erase an unrefreshed LC CV prediction. Stale TDE scores add no bonus.

Logs and ml_status.csv distinguish attempted/completed lookups, cache use,
no classifier, failures and deferred requests. Provider outages/limits can
prevent completion; the code reports this instead of claiming all objects
were checked. Missing ML alone does not force an empty observing list.
ML cannot guarantee removal of every star or confirm a TDE classification.

## Run and inspect

```bash
sbatch slurm_live.sbatch
```

One manual live run. The installed Slurm recurring entry provides daily runs.
GitHub updates require git pull on Utah. Resource changes require reinstalling
that entry too; there is no automatic Git pull inside the job.

Options: --no-atlas-wait deliberately submits asynchronously. --refresh-run
RUN_FOLDER collects ready ATLAS data and reranks saved inputs without discovery,
TNS downloads or new ATLAS submissions. --recover-run RUN_FOLDER retains the
original cutoff and can reuse/request top-ten ATLAS jobs. --mode replay
--replay-run RUN_FOLDER is completely offline with the original data cutoff.

Inspect final ranked_candidates.csv / observing_candidates.csv (actual final
up-to-30), candidate_audit.csv (reasons/flags), combined_photometry.csv,
nightly_bins.csv, trend_series.csv, colour_measurements.csv, ml_status.csv,
ml_probabilities.csv, atlas_status.csv, validation.json, config_used.yaml and
run.log. Exit 3 means saved output with coverage warnings, not zero targets.

Use --review / --open-review or review_candidates.py for an offline interactive
viewer and PDF of final candidates, including saved ATLAS data. Plotting needs
requirements-review.txt; core selector requirements are unchanged.
