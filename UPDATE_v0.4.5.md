# v0.4.5 - apply known stellar vetoes and protect ATLAS time

The supplied 11 December audit showed ML enabled but `not_requested` for
2026alww, 2026aaac and 2018lvk. The supplied ATLAS status showed 19 collected
result sets, one reused request and nine submissions prevented by the local
time limit. These were workflow failures, not a reason to change colour cuts.

- Load available fresh classifier cache entries before ranking, even when
  the network allowance is exhausted. Preserve carried predictions.
- Start the ML request allowance after the first photometric evaluation.
  Reuse photometric features when only ML results change; reapply vetoes,
  bonuses and ranks without fitting all light curves again.
- Keep colour/rise weights at 0.65/0.35 and the tiny TDE bonus. Any current
  full classifier can veto stellar probabilities >0.3 or QSO/blazar >0.5.
  Keep ML AGN/SN/NT and genuinely missing classifications with flags.
- Reserve 180 seconds for ATLAS separately from 120 seconds for output.
  Bound preceding history/ML/TNS requests, remove duplicate evaluations, and
  submit the revised top ten before optional baseline refitting.
- Label budget-skipped ATLAS requests `deferred_time_budget`: no POST was
  sent and no uncertain cache entry is created. Log submission counts and
  include accepted/reused task URLs in atlas_status.csv.

168 automated tests passed. An expired-clock simulation with actual saved
classifier responses rejects 2026aaac, 2018lvk and 2018hnx, retains 2026alww,
and exports 30 targets without network calls. It is a controlled saved-data
check, not a newly completed Utah run.

This package includes the v0.4.4 Mac/light-curve viewer. Upload the extracted
files together; keep the existing credentials, environment and cache. Follow
UTAH_SETUP.md to recover 20261211T071744_430746-0700 once, without repeating
discovery or TNS downloads. ATLAS completion remains asynchronous.
