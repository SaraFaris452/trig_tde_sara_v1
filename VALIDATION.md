# Validation of version 0.3.0

Prepared and checked on **10 December 2026**. This report describes local
verification of the update, not a completed fresh run on Utah or a GitHub push.

## Automated checks

**79 tests passed** with Python 3.12.16, NumPy 2.5.5, pandas 2.3.3, Astropy 7.2.4
and pytest 9.2.0. `pyflakes` and Bash syntax checks passed.

The suite covers:

- Two independent epochs, missing colours/rates/ML/history retained, plateaus,
  mixed band/segment trends and convincing fading independent of a rate fit.
- Curved versus linear rate fits, error propagation, the 0.4 mag/day ceiling,
  0.5-day bins, quality flags, signed flux, UTC/TAI conversion and deduplication.
- Broad OR colours, allowed uncertainty, clear red rejection and missing/stale
  measurements. Different survey filters/reference images cannot create a rise.
- Explicit ML contaminant probabilities above 0.5 rejected, every tested ML SN
  class retained, exactly 0.5 retained, missing/invalid ML retained, model/version
  provenance and a TDE bonus only if a model supplies that class.
- A **23-mag detection twenty days earlier rescued by new 20-mag ATLAS data**;
  exactly 21 mag accepted; an old bright peak cannot replace a newer faint point.
  An unverified broker summary alone is not final brightness confirmation.
- Top-10 ATLAS submissions and reuse, including an old still-pending request.
  An ATLAS-only refresh writes a rescued target with no Lasair/TNS/ML calls.
- Cross-survey history rotation, retaining successful cached histories when the
  other survey is limited, reuse after more than one hour, new-alert cache
  invalidation, partial query pages and proactive TNS quota-header deferral.
- Positional identities and catalogue matches, required TRIGGER output columns,
  valid metadata, offline replay and blocked Collector publication for partial
  sources/offline runs/ATLAS-only refreshes.

Service/queue tests use mocked responses and create no actual ATLAS jobs.
Production endpoint paths for ML were checked against the official ALeRCE
Python client 2.4.0 source. Live availability/model coverage still requires a
Utah test; an unavailable classifier is retained with a flag.

## Replay of Sara's saved real data

Input files were the supplied `candidate_audit.csv`, `combined_photometry.csv`
and `history_status.csv` from Utah run `20261209T063837_497849-0700`.
The original cutoff was explicitly reused: **2026-12-09 13:38:37.497849 UTC**.
The observations are real; no network request, new ML lookup or ATLAS request
was made during this replay.

| Check | Result |
| --- | ---: |
| Candidate records | 1,913 |
| Context rejected | 1,502 |
| Provisionally retained | **408** |
| Provisional preview rows | 30 |
| Observing candidates with a usable recent detection ≤21 mag | **11** |
| Non-context scientific rejections | 3: two clearly fading, one too rapid |
| Required target-schema issues | **0** |
| Collector marker written | No |

Among the 408 provisional entries, **373 were not assessed because histories
were unavailable/unfetched**, and 25 had insufficient trend data. They remain
explicitly flagged; they are not described as measured blue risers. Thirteen
objects in the original input could have trends assessed under the revised
rules. The separate final brightness gate admits 11 of the provisionally kept
objects and leaves 397 awaiting current brightness confirmation.

The target table was round-tripped through CSV and validated. The first 30
provisional candidates were ranked independently of final brightness. The
replay source did not include its original `validation.json`, so original
coverage is marked unverified. Replaying the original complete Utah directory
will instead preserve its original source warnings.

These numbers verify the selection/export path on the supplied snapshot. They
are **not 11 confirmed TDEs**, are not a fresh December 10 search, and do not
establish TDE purity, complete 23-mag discovery, current TNS classifications or
current ML decisions. The old discovery input used a brighter limit; a new live
run is needed to add candidates newly admitted by the 23-mag search.

## Remaining live review

Run the updated selector once on Utah. Inspect actual per-candidate review
flags, rejection/brightness reasons, ML status and queued ATLAS requests.
Collect ATLAS results in a separate refresh, then inspect light curves before
setting the 11:00 Utah daily schedule or registering the selector for ingestion.

The supplied known-TDE local catalogue contains one reference object, and the
other optional empty catalogues/notices remain clearly unavailable. The
required BOSS IR class is still a prototype configuration; publication remains
blocked until programme settings and coverage checks pass. No assertion is made
that the live Collector has ingested these outputs.
