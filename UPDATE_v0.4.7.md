# v0.4.7 — complete-cohort ML and bounded ATLAS reranking

- Active discovery, reused candidate pool and feature window: 20 days.
- ML checks for every eligible candidate precede expensive histories. Separately
  cap optional TNS snapshot and cross-survey matching stages at 90 seconds.
- Report attempted versus completed ML per native counterpart. Fresh cache is
  reused; labelled last-known evidence survives failed/empty refreshes, with
  classifier-family updates superseding older scores. Stale TDE scores add no bonus.
- Stellar veto remains >0.3, explicitly chosen to retain saved 2026wlj
  CV/Nova=0.24567196. QSO/blazar >0.5. ML AGN/SN/NT/missing retained.
- Keep the agreed colour/rise ranking, brightness and nuclear/red/fading rules.
  No name blacklist and no padding to guarantee 30 objects.
- ATLAS top ten: request/reuse, poll without duplicate POSTs, respect Retry-After,
  combine returned measurements and rerank the full retained pool, up to 30.
- Total selector budget: 40 minutes, including all stages. Polling ends by
  minute 37; reserve three minutes for final output. Slurm allows 45 minutes.
- Save a provisional draft snapshot while waiting; final valid live *_meta.yaml
  follows the ATLAS stage. Pending requests remain cached for later collection.
- Add versioned manual/daily Slurm templates and an installer preserving other
  jobs. See UTAH_SETUP.md for the untracked batch-file backup before git pull.

No new core dependencies. Offline tests make no real survey requests. Provider
availability/quotas and usable observations still limit scientific completeness.
