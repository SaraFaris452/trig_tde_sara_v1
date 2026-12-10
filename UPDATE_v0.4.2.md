# v0.4.2 — any-classifier stellar veto

- Check the latest full output of every classifier family, including ATAT,
  BHRF, other full light-curve models and stamp classifiers.
- Reject if any gives CV/nova, YSO, VS or another configured stellar class
  strictly above 0.3. QSO/blazar keep the strictly-above-0.5 threshold.
- An SN classification cannot override a contaminant veto. AGN, SN, NT and
  missing classifications remain allowed unless another model triggers one.
- Keep the tiny TDE bonus and neutral treatment of missing LSST TDE scores.
- Preserve the runtime/ML-pending fix, ATLAS top 10, full-pool reranking,
  top-30 brightness gate and the saved-run recovery command.

147 tests passed. Saved real-score checks reject 2018lvk and retain 2026wlj
and 2026amfb. No new dependencies or credentials are required. Update
selector.py and config.yaml together; keep the existing cache and batch file.
