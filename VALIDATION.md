# Validation — v0.4.7

**196 automated tests passed**, with unmocked HTTP forbidden. The existing
pandas FutureWarning occurs in a mocked empty-TNS fixture. Compilation,
pyflakes, shell syntax and whitespace checks accompany this release. No real
ATLAS jobs or other astronomy service requests were made for these checks.

The new tests cover full-pool ML (including objects below the top 30), both
survey counterparts, stale/corrupt caches, failed/empty classifier refreshes,
per-family replacement, attempted versus completed checks, and ordering ML
before histories. They reproduce the deadline failure behind the uploaded
v0.4.6 run: optional counterpart matching cannot consume the later ML budget.

ATLAS tests use a simulated clock. Both early-ready and never-ready paths save
final output; the timeout path preserves existing photometry and output time.
The provisional snapshot has only draft metadata, and the final parent
metadata is written after polling. Retry-After can exceed the waiting budget
without further requests. Slurm templates are checked for 45 minutes and
executing the selector directly, rather than submitting a nested batch job.

## Controlled check of Sara's newest uploaded run

Input: 20261211T101911-0700, verified as v0.4.6 by its source hash. Its actual
output had 29/30 final candidates with zero ML records/not_requested.

A controlled offline check reused that run's saved observations at its original
cutoff. Saved classifier responses were supplied for known examples and
previously checked objects. Missing-response scenarios were mocked, not queried;
this is not a new live survey result or proof of current provider availability.

- 20-day scope: 561 eligible canonical candidates / 565 native counterparts.
- Every simulated lookup completed, with genuine-no-classifier scenarios kept.
- Six previously reported contaminants were vetoed by their saved full-model
  probabilities: 2022wlz, 2019plg, 2024zul, 2018lvk, 2018hnx and 2026aaac.
- 2026wlj remained eligible with saved ATAT CV/Nova=0.24567196, below the
  explicitly retained >0.3 stellar veto. It ranked tenth in this controlled check.
- Thirty observing targets were supported by this saved-data scenario.
  The live run may differ; there is no forced padding to thirty.

A fresh Utah run is still needed to verify live service coverage, first-night
runtime and the installed 45-minute resource setting. The current output
continues to record gaps and source warnings. ML is not a guarantee of purity.

## Earlier validation history

The following sections describe previous versions and their frozen-data tests;
current operation is documented in README.md and UTAH_SETUP.md.

## Historical v0.4.6 validation

Checked against the supplied data and 11 December diagnostics. **178 automated tests passed**; Python compilation,
pyflakes, Bash syntax and Git whitespace checks passed. There is one harmless
pandas FutureWarning in a mocked empty-TNS fixture. Core dependencies are unchanged;
optional plotting packages are listed separately below.

## v0.4.6 metadata-format checks

Tom reported that the tested target files passed the checks currently in
TheBroom and requested shorter timestamps and the _meta.yaml suffix. The
new tests verify compact second-resolution run IDs, unique same-second
folders, second-resolution YAML dates, unchanged fractional MJD cutoffs,
matching datafile pointers, valid live test metadata with visible coverage
warnings, offline/demo separation and rejection of invalid/stale metadata.
Explicit --publish mode still refuses incomplete publication checks.

The Mac Utah-download helper is exercised with mocked SSH/scp for both older
fractional-second names and the new compact names, including collision
counters. No real SSH connection, Collector ingestion or telescope action is
performed by these tests. The existing ML, ATLAS and ranking tests still pass.

## 11 December: confirmed workflow failures and regressions

The supplied audit for 20261211T071744_430746-0700 reports ML enabled but
`ml_status: not_requested` for 2026alww, 2026aaac and 2018lvk. Their veto flags
are false because no model records were applied in that run. The CV/nova
probabilities in previously saved full classifier responses are approximately:

| Object | ATAT | BHRF | Agreed decision when available |
| --- | --- | --- | --- |
| 2026aaac | 1.000 | 0.709 | Reject |
| 2018lvk | 0.852 | 0.363 | Reject |
| 2018hnx | 0.989 | 0.635 | Reject |

The new loader applies fresh available cache entries before ranking or a
deadline decision. ML request time now starts after the initial photometric
evaluation, and ML-only reranking reuses those fitted features. A regression
compares cached-feature reranking with a complete fresh evaluation and obtains
identical results; new photometry/configuration/cutoff invalidates the cache.

An explicit expired-clock simulation seeded 43 fresh native cache entries
from actual previously saved model responses. It rejects all three objects,
retains 2026alww, and produces 30 targets with zero HTTP calls. This is a
controlled cache-availability reproduction, not proof of a completed new Utah
run or the current contents of Utah's cache. Expired cache entries are not
silently labelled current. Genuinely unavailable classifications remain allowed.

Today's 2026alww rank is explained by the supplied audit: r-i=-0.578268+/-0.183665,
rising state, rate 0.088049+/-0.032882 mag/day, colour score 0.989247,
rise score 1 and bonus 0. Thus 0.65*0.989247+0.35*1=0.993011. Merit 1 is
relative priority, not a TDE probability. The 2026aaac mixed/blue score was
0.897143; its known stellar veto must override that ranking when applied.

The supplied atlas_status.csv contains 19 collected result sets, one reused
request and nine `submission_failed_or_uncertain` rows whose details say the
run budget was exhausted. In that code the exception occurred before POST.
New tests reproduce that condition without sending or poisoning a request;
the status is now `deferred_time_budget`. Separate tests verify submissions can
use the reserved ATLAS interval and that TNS requests cannot consume it.
ATLAS is queued before optional baseline refitting and logs accepted/reused/
deferred counts with task URLs. No real ATLAS jobs were submitted in validation.

## v0.4.4 local-run and light-curve review checks

The core environment requirements remain the same. Optional local plotting
packages are listed separately in requirements-review.txt (Matplotlib/Plotly).

- Replayed all 7,451 saved candidate records with HTTP requests blocked and
  generated the new review. It exported 30 targets, with 810 retained and
  380 brightness-eligible, preserving all 13 original source warnings.
- Compared the v0.4.3 and v0.4.4 outputs directly: identical 30 candidates,
  order, merits, combined scores, colours, rise rates and selection counts.
- Generated a 30-page PDF and self-contained HTML for the actual saved top 30.
  Two final candidates have saved usable ATLAS bins: 2026alww and 2026alrr.
  Pending/collected ATLAS status records are carried into offline replays.
- New regressions cover signed negative ATLAS flux, no future observations,
  excluded quality/uncalibrated points, full saved history, original source
  files unchanged, no HTTP requests, old preview versus observing-list counts,
  safe HTML labels, UTC-aware latest-run choice, empty output, and rendering
  failure preserving the completed target export.
- The Python/Plotly serialization, navigation/search/keyboard controller and
  time-window configuration were checked, with the controller executed in a
  mock DOM. PDF pages were rendered with Poppler and visually inspected,
  including an ATLAS example and the last page. Python compilation, pyflakes,
  Bash syntax and Git whitespace checks passed.

This verification ran on Linux. A browser render test could not run here:
the installed Chromium launcher has no browser binary and the browser download
returned HTTP 403. No real Mac session or authenticated Utah SSH download was
performed. The optional local review performs no astronomy API calls; a fresh
live run uses the existing selector API paths and your private credentials.

## New supplied outputs and complete saved-data replay

| Supplied run / verification | Version | Retained pool | Brightness-eligible | Final targets | ML rejections |
| --- | --- | --- | --- | --- | --- |
| 20261210T071025_280032-0700 | 0.3.0 | 721 | 6 | 6 | 40 |
| 20261210T121807_880285-0700 | 0.4.1 | 815 | 385 | 30 | 5 |
| Same newer saved inputs, latest ML | 0.4.2 | 810 | 380 | 30 | 10 |
| Same newer saved inputs, corrected ranking | 0.4.3 | 810 | 380 | 30 | 10 |

The supplied newer ZIP already has 30 targets. Its `ml_rejected: 5` counts
rejected objects. The old v0.3.0 ZIP has a 30-object preview but six final
observing targets. Read `validation.json.targets` or the actual targets CSV.

All 7,451 newer candidate records and their saved photometry were reevaluated.
HTTP requests were blocked: no new broker/TNS data or ATLAS jobs. The original
cutoff is 2026-12-10T17:40:11.216486+00:00, MJD 61384.736240932, inherited from
the earlier run recovered by the supplied v0.4.1 output. This is a saved-data
test, not a fresh live search. It reuses available ATLAS measurements.

The final 30 are unique, numbered 1–30, satisfy the latest usable magnitude
limit ≤21 and have zero target-schema issues. The 13 original source issues
are preserved, producing exit 3 and draft metadata despite the nonempty list.

v0.4.2/v0.4.3 reject five extra objects relative to the supplied v0.4.1:
2018lvk, 2022jqi, 2019aahr, 2018gxf and 2026app. Their latest full model
outputs trigger the agreed stellar veto. Replacements come from the full pool.
Only 42 of 833 context-eligible objects have saved available ML responses;
17 final targets have model records and 13 are pending/missing and kept.

v0.4.3 and v0.4.2 have identical retained and brightness-eligible memberships
on these same inputs. The colour change is a priority change, independent of
the existing strong-red rejection. g−r≤0.2 is the blue-priority boundary,
with bluer measurements scoring higher; fallback r−i/i−z use ≤0.1. A trial
0.1 g−r boundary demoted still-blue 0.1–0.2 risers, so it is not the default.

Regression tests verify that a measured-red possible-riser cannot bypass a
blue flat object by tier, that a 0.15-colour blue riser keeps priority, and
that 0.03 and 0.3 mag/day supported rises have equal rate priority at the same
colour and state. Tightening ranking preferences cannot change the red veto.
The previous 2σ significant-rate ceiling of 0.4 remains configured; no χ² cut.

In the saved-data result, 2026amfb is final rank 6. 2026aiwq is retained lower
and no longer in the final 30. 2026wlj and 2026ahxt remain in the full pool;
neither is guaranteed a top-30 slot. 2022ucg is rejected as strongly red and
2018lvk is rejected for CV/nova predictions.

## Actual cause of the zero-target run

The supplied candidate_audit(2).csv from run
20261210T104011_216486-0700 contains 7,451 records, 820 scientifically retained
objects, and **390 retained objects already satisfying the brightness gate**.
All 390 were blocked only by `ML lookup pending; not yet checked`.
All 7,451 records had ML status `not_requested`.

The supplied log shows public history retrieval, followed by TNS reaching the
global runtime limit, followed by ML finding no time left. The v0.4.0 export
gate converted that unfinished stage into zero targets. This was an
implementation failure, not evidence that all objects failed the science cuts.

## Fixed and tested

- An expired ML runtime is reproduced in an integration test: **30 eligible
  targets are exported**, the source warning remains visible and no
  Collector publication marker is written.
- ML AGN, SN, NT, unknown and missing cases are retained for both LSST and ZTF.
  CV/nova, YSO, VS and stellar-variable classes strictly above 0.3 are
  rejected; QSO/blazar classes retain the strict >0.5 threshold. Any selected
  current full classifier may veto; an SN prediction does not override it. Known TNS/Sherlock context remains a separate scientific check.
- TDE probability adds at most 0.01; absence of a TDE class is neutral.
  Older model versions and conditional taxonomy branches are not independent
  vetoes or TDE scores. Original probabilities and versions remain auditable.
- E+A/EP annotations cannot change the merit, even with nonzero legacy weights.
  Their catalogue inputs default to disabled; no external known-TDE catalogue
  is run. The optional context utilities remain available for separate work.
- ML is attempted before new optional TNS photometry. TNS is bounded to
  90 seconds with 120 seconds reserved for finalization. Budget tests verify
  stage order and that no new TNS request begins inside the reserved interval.
- Saved-input recovery makes no discovery/TNS requests, preserves the original
  cutoff, allows ML AGN predictions, requests only the top-10 ATLAS candidates
  and exports 30 targets in an integration fixture. Completed/pending ATLAS
  requests retain the existing duplicate-submission protections.
- Existing tests continue to cover photometry/time conversion, independent
  epochs, rising/possible/mixed/flat trends, no chi-square selection cut,
  primary colours, latest brightness, top-30 preservation and target schema.

Unit/integration API calls are mocked. The separate full-data replay above
uses the actual uploaded saved photometry. These checks do not claim a newly
completed live Utah recovery. The supplied recovery command runs on Utah
using its existing saved observations and cache without repeating discovery.

## Models actually returned in earlier saved API responses

ZTF had full BHRF and ATAT light-curve models with a TDE class, including
lc_classifier_BHRF_forced_phot 2.1.0. LSST had
stamp_classifier_rubin_beta (201 and a later named beta with version 202),
whose classes were AGN, SN, VS, asteroid and bogus: no TDE class. This statement
is scoped to the actual retrieved responses, not every broker or future model.
An LSST object lacking a TDE probability remains eligible.

No guarantee is made that every future run has 30 eligible targets. Missing
source data remain flagged, and publication/Collector configuration still
requires programme validation. No daily schedule is installed by this update.

## v0.4.2 classifier regressions

The latest full output of each available classifier family is checked, rather
than only one preferred light-curve model. Superseded versions and conditional
branches are not independent vetoes. Tests cover both surveys, strict 0.3 and
0.5 boundaries, and conflicting SN/stellar predictions.

Actual saved scores: 2018lvk is vetoed by ATAT CV/Nova 0.85174274 and BHRF
CV/Nova 0.363448 despite stamp SN 0.99356526. 2026wlj is retained with its
ATAT CV/Nova 0.24567196, as is 2026amfb. These checks use previously retrieved
records; no new broker queries are required to assess cached probabilities.
