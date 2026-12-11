# Validation — v0.4.3

Checked against the supplied 10 December 2026 data. **151 automated tests passed**; Python compilation,
pyflakes, Bash syntax and Git whitespace checks passed. There is one harmless
pandas FutureWarning in a mocked empty-TNS fixture. No new dependencies.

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
