# Validation of prototype v0.2.0

## Current update: 9 December 2026

Tested locally with Python 3.12.16, NumPy 2.5.5, pandas 2.3.3, Astropy 7.2.4
and pytest 9.2.0. **40 tests passed**. This version has not yet been executed
on Utah or uploaded to Sara's GitHub repository by this assistant.

The regression suite covers curved and linear rises, recent plateaus, latest
declines, different positive rates by filter, conflicting band trends, sparse
two-bin rate warnings, the 0.4 mag/day limit including a fast secondary band,
half-day bins, unfetched histories, UTC offsets, and replay without network
requests or Collector publication. Existing parsing, crossmatching, calibration,
format, demo, API-limit reporting and mocked ATLAS tests still pass.

### Replay of Sara's saved real run

- Input: uploaded `candidate_audit.csv`, `combined_photometry.csv`, and
  `history_status.csv` from Utah run `20261209T063837_497849-0700`.
- Reused UTC cutoff: **2026-12-09 13:38:37.497849 UTC**.
- Candidate records: **1,913**. Selected with the revised cuts: **1**, AT2026akxw.
- Recent rise: **0.071046464 ± 0.003001849 mag/day**, fitted interval-average
  in LSST z over **1.968705928 days**. Positive means brightening.
- Only two recent z bins contribute to this rate: a line is used and the
  lack of residual degrees of freedom is explicitly flagged. A quadratic is
  not forced through three points.
- Its available colour measurements are about **nine days old**; its cached
  TNS classification was not rechecked. Both are review flags. Selection is
  not confirmation of a TDE or a recommendation to observe it now.
- A populated target CSV passed `validate_targets`: **no schema issues**.
- New API requests: **0**. ATLAS submissions: **0**. Collector marker: **false**.
- The uploaded subset did not contain the original `validation.json`, so the
  replay marks original source coverage as unverified. Replaying the full
  original Utah directory preserves its original 18 source warnings instead.

This confirms the revised selection/export path on saved real data, with the
stated review flags. It does not establish survey completeness, TDE purity or
current classification status. The science thresholds remain provisional. The
next validation is an independent one-off live run on Utah and inspection of
its actual candidates and light curves before daily scheduling/registration.

## Historical v0.1.0 checks

Performed 9 December 2026 in the available Linux environment, using Python 3.12.16,
NumPy 2.3.5, pandas 2.2.3 and Astropy 7.2.4. The code was not executed on Utah.

## Offline checks

- `python -m pytest -q`: **28 passed**. One unrelated warning comes from the
  host's preinstalled AnyIO pytest plugin about a future pytest API rename.
- `python -m pyflakes selector.py tests/test_selector.py`: passed.
- `bash -n run_utah.sh`: passed.
- Demo CLI: completed and exported **30 of 40 synthetic candidates**, with
  ranks 1–30, bounded merit and the required TRIGGER target columns.
- Metadata key/CSV round-trip validation passed. The run is clearly labelled
  demo and uses `_draft.yaml`, not the Collector's `_meta.yaml` suffix.
- Empty complete snapshots retain the required CSV header. Incomplete singular
  runs do not publish a Collector marker.
- ATLAS tests use a mock service: exactly the top three receive submissions;
  the next run reuses those jobs. These tests create no actual jobs.

The regression tests include independent survey/filter/reference intercepts,
false rises from filter switching, one-point gap bridging, conflicting band
slopes, stale past rises, superseding non-detections, signed flux, TAI/UTC and nJy
conversion, TNS calibration/host-subtraction flags, duplicated reports, RA wrap,
conflicting identities, the 0.4 mag/day ceiling, and bridging a lagging TNS base
with daily/hourly deltas.

## Live checks with the supplied credentials

No credential values are stored in the source, examples or this report.

| Check | Observed result |
| --- | --- |
| Lasair LSST authentication and filtered query | Successful, HTTP 200 |
| Lasair ZTF filtered query | Successful, HTTP 200; an earlier broad count query timed out |
| Discovery in the live smoke run | 8 LSST rows and 232 ZTF rows at that run's cutoff |
| Native/TNS object history access | 12 successful history retrievals in the first bounded run |
| Combined photometry | 3,736 measurements in that bounded run |
| TNS report audit | 25 reports retained; none had sufficient documented transient calibration for the features |
| Selected targets in the bounded run | 0; the shortlist was not padded with failing candidates |
| ATLAS read-only queue access | Successful, HTTP 200; no real forced-photometry jobs were submitted |
| TNS public full CSV | Successful, HTTP 200; 215,087 objects, snapshot labelled 2026-12-08 00:00 UTC |
| TNS hourly delta examples | Successful, current-day timestamps; one empty covered hour and one with 9 rows |
| TNS missing daily delta for 2026-12-08 | Guest request returned HTTP 401; bot-authenticated fallback returned HTTP 404 |

The smoke run deliberately limited history processing to six seed objects and
TNS discovery seeds to three, and disabled real ATLAS submissions. These are test
limits, not the delivered defaults (60 history seeds, top 30 output, ATLAS top 3).
The first run used the supplied cached TNS snapshot to test the selection path.
A second run used the production snapshot-update path and correctly recorded the
missing daily update plus the deliberate sample caps as incomplete coverage.

These results establish that the API adapters, history merge, ranking/export
path and failure reporting run in this environment. They do **not** establish
complete survey selection, TDE purity/completeness, a real list of 30 TDEs, Utah
network access, a daily scheduler, or successful Collector ingestion. No actual
observations, emails, GitHub publication, Utah uploads or scheduler changes were
made.

## Items for deployment

- Supply the real GitHub URL and reviewed code tag.
- Confirm the required IR brightness field policy for BOSS. The configured F
  is an explicit prototype placeholder, with `ir_policy_confirmed: false`.
- Confirm the intended sky range and observing settings with the team. Full sky
  is the default from the manual notebook; northern-only is configurable.
- Verify current TNS snapshot/delta availability. The code can bridge valid older
  bases with published daily deltas; a genuinely missing delta stays incomplete.
- Run and inspect a live test from Utah, then verify the first Collector ingest.
- Confirm the central runner's account, environment, timezone and timeout. The
  run-once wrapper supplies execution; the central system supplies scheduling.

The required target fields and run metadata keys were checked against the supplied
SDSS-VI TRIGGER output document, whose format was still being finalised as of
23 November 2026. No older SDSS-V ToO fields were substituted for that schema.
