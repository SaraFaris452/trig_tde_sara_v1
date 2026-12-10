# Validation of version 0.4.0

Checked on **10 December 2026**. This records automated checks and a real-data
diagnostic, not a completed fresh Utah survey run or a GitHub push.

## Automated checks

**107 tests passed** with Python 3.12.16, NumPy 2.5.5, pandas 2.3.3,
Astropy 7.2.4 and pytest 9.2.0. Python compilation, pyflakes, Bash syntax
and Git whitespace checks passed. No production dependency changes were needed.

Coverage includes:

- Independent epochs, measured rise, weaker possible rise, mixed trends,
  plateaus, missing information and convincing fading without fit-based cuts.
- Curved rate fits, uncertainty propagation, the 0.4 mag/day uncertainty bound,
  0.5-day flux bins, signed flux, quality, references and duplicate exposures.
- Reliable primary g−r over fallback colours; actual 2022ucg colour regression;
  mild redness retained and uncertain colours not called measured blue.
- Supported >15-day brightening bonus, without a duration rejection or a bonus
  based solely on discovery age.
- All ML SN classes retained; explicit contaminants >0.5 vetoed; unavailable
  ML distinguished from a pending lookup; replacements checked after vetoes.
- TNS-only broker queries before row caps, known TNS CV/nova/YSO/variable/LBV
  context rejected even with missing ML, and explicit known-TDE/ML conflicts.
- Public LSST TAI/nJy parsing and flags, cached coverage beyond 60 objects,
  ZTF 10-object fallback batches, new-alert refresh and provider deferral.
- ATLAS top-10 requests and reuse, full-pool reranking with the rest retained,
  and a 23-mag source rescued by new 20-mag data. No padding to reach 30.
- Final top-30 exports, contiguous final ranks, preserved provisional ranks,
  carried ML records, target schema, offline replay and Collector safeguards.

API/queue unit tests use mocked responses and submit no actual ATLAS jobs.

## Live interface checks

Read-only checks confirmed:

- Both revised Lasair discovery queries returned three rows in bounded smoke
  tests, all carrying TNS names.
- The documented ZTF objects batch endpoint returned both requested objects
  in one request.
- Fifteen matching LSST visits had identical raw ALeRCE MJD and Lasair
  midpointMjdTai. The parser therefore treats these LSST timestamps as TAI,
  then converts to UTC; it does not introduce a 37-second mismatch.
- Six existing finished ATLAS tasks matching the saved run's coordinates and
  cutoff were downloaded and parsed, including their quality information.

No new ATLAS job was submitted for these checks. Public ML lookup paths were
checked against the official ALeRCE client and actual returned model records.

## Diagnostic on Sara's actual saved pool

Source: `candidate_audit(1).csv` from Utah run
`20261210T071025_280032-0700`, containing **7,403 candidate records**. Reuse its
photometric cutoff: **2026-12-10 14:10:25.280032 UTC**.

Reconstruct its native counterpart identifiers, obtain public ALeRCE histories,
apply available ML screening, and incorporate six already-finished ATLAS jobs
whose requests used that exact cutoff. Do not rerun discovery, request new TNS
objects, or submit new ATLAS jobs for this diagnostic.

| Check | Result |
| --- | ---: |
| Original candidate records | 7,403 |
| Native counterpart histories checked | 763, spanning 762 original context-eligible objects |
| Histories with measurements | 763; one lagged its broker summary and was flagged stale |
| Public LSST/ZTF measurements retained | 40,772 |
| Existing ATLAS jobs collected | 6 |
| ATLAS raw measurements incorporated | 400 |
| Retained scientific candidates after screening | 671 |
| Final observing candidates before ATLAS | 30 |
| Final observing candidates after ATLAS | 30 |
| Required target-schema issues | 0 |
| New ATLAS jobs / new TNS object requests | 0 / 0 |
| Collector marker written | No |

The final 30 contain **6 rising, 6 possible-rise, 9 flat and 9 insufficient
recent-trend** objects. All 30 have an available ML result in this diagnostic.
Eight have an older (>3-day) latest detection, visibly flagged for refresh.
The final list therefore is not described as 30 measured current blue risers.

Six ATLAS jobs were merged and the entire pool was recalculated; they did not
change final membership in this snapshot. One final candidate has incorporated
ATLAS data. The test of a genuinely ATLAS-rescued source is separate and uses
controlled photometry. No rank change was fabricated to demonstrate a rerank.

## The four named examples

| Object | Result from the available observations |
| --- | --- |
| **2022ucg** | Rejected for reliable red g−r≈0.77. A secondary r−i pair no longer overrides this evidence. |
| **2026amfb** | Retained and present in the final top 30. Blue older g−r≈0.01; observed positive but weak recent brightening is labelled `possible_rise`, not a plateau. Fitted rate ≈0.160±0.077 mag/day. |
| **2026ahxt** | Retained in the full pool; recent coverage is insufficient, its latest detection is older and available g−r≈0.56 is uncertain rather than measured blue. No forced promotion into the top 30. |
| **2026wlj** | Blue g−r≈0.05, but ALeRCE `stamp_classifier_rubin_beta` version 201 reports AGN≈0.770. The requested >0.5 ML veto rejects it despite its TNS TDE type. It is explicitly saved as a classification conflict for review. This is not evidence that the model's AGN classification is correct. |

The code never checks these names to decide selection. Regression tests use
their measurements or the general failure mechanism, not an inclusion list.

## Limits and next live test

This is a real-data enrichment at a fixed photometric cutoff. The original
discovery pool and TNS classifications were retained; public histories and ML
were retrieved later. It is not a contemporaneous frozen ML snapshot, a fresh
complete 23-mag survey, or a live test of new TNS photometry requests. Tests
cover TNS parsing/calibration/merging, but this diagnostic used public native
histories plus ATLAS rather than newly requested TNS photometry.

Known-TDE ML conflicts demonstrate why model probabilities are not reliable
ground truth. Keep them visible for human review; do not silently change the
requested veto or label them confirmed AGN. The rate ceiling, colour boundaries,
six-day current window and scoring weights remain programme choices needing
light-curve inspection. A longer rise alone does not exclude SNe Ia.

After uploading the update and pulling it to Utah, submit one live Slurm test.
Inspect its actual coverage, target table and ATLAS status. Collect ready ATLAS
results with a refresh and inspect light curves before recurrence at 11:00 Utah
or Collector registration. Header/schema validation does not establish actual
Collector ingestion; the BOSS IR policy remains a prototype setting.
