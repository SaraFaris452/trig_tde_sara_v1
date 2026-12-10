# Validation — v0.4.2

Checked 10 December 2026. **147 automated tests passed**; Python compilation,
pyflakes, Bash syntax and Git whitespace checks passed. There is one harmless
pandas FutureWarning in a mocked empty-TNS fixture. No new dependencies.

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

Unit/integration API calls are mocked. These results do not claim a newly
completed live Utah recovery. The exact original combined_photometry.csv is
still on Utah, so the supplied recovery command evaluates those saved
observations directly without spending another discovery run.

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
