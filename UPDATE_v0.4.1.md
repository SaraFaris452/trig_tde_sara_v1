# v0.4.1 — fix the ML timeout/export failure

- Remove the ML-pending target/ATLAS export gate. Preserve missing/deferred ML
  as a flag rather than making an otherwise valid list empty.
- Keep ML AGN, all SN, NT and unknown cases in both surveys. Reject only the
  specified QSO/YSO/blazar/CV/nova/VS/variable probabilities strictly above 0.5.
- Add only a tiny TDE bonus (maximum 0.01); missing LSST TDE scores are neutral.
- Use preferred full light-curve and latest stamp models, not old versions or
  conditional taxonomy branch probabilities as independent overall scores.
- Disable E+A/EP/known-TDE catalogue inputs; remove E+A/EP score contributions.
- Run ML before optional TNS photometry, bound TNS time and reserve output time.
- Add --recover-run / TDE_RECOVER_RUN to reuse the failed run's saved real
  photometry, recheck ML and request/reuse top-10 ATLAS jobs without discovery.
- Avoid repeated identical feature evaluations when no new ATLAS data arrived.

127 tests pass, including the exhausted-ML-budget and saved-input recovery
regressions. No new dependencies, credentials, scheduler or batch-file changes.
Replace selector.py, config.yaml and run_utah.sh together; preserve the cache.
