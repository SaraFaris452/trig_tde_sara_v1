# Version 0.4.0 — ranking and history coverage

This update fixes two causes of misleading output: only 60 histories were
being fetched, and an uncertain secondary colour could override reliable red
g−r. It also distinguishes weak possible rises from plateaus, without using
a fitted line or χ² to decide the observed trend.

- Search remains TNS-only, last 30 days, initial m≤23 and final latest-detection
  m≤21. Authoritative TNS CV/nova/YSO/variable classifications are excluded even
  when ML is unavailable. All ML SN classes remain allowed.
- Fetch eligible public ALeRCE histories with pacing and caching. Use batched
  ZTF Lasair fallback instead of spending one call on every object. Log actual
  coverage and keep deferred histories pending without fabricated ranks.
- Rank measured blue risers first, then possible/mixed/extended rises, then
  blue plateaus and other retained candidates. Combine colour, positive rise
  rate, ML TDE probability and supplied context bonuses. A >15-day supported
  brightening baseline earns a small bonus, not a hard cut.
- Prefer reliable g−r over fallback colours. Mild redness and missing data
  remain allowed; confidently very red primary colours are rejected.
- Keep flat/uncertain cases and use fits only to measure rate. The configured
  0.4 mag/day maximum is applied to its uncertainty bound, not to χ².
- Request ATLAS for at most the top 10 checked candidates in this test. Merge
  completed data and rerank the full retained pool. Export final top 30 with
  contiguous ranks and preserve every remaining provisional candidate.
- Screen ML for the final shortlist and refill after vetoes. Explicitly export
  known-TDE/ML conflicts instead of hiding why a benchmark target disappeared.
- Save separate pre-ATLAS ranking, full audit, ML provenance, coverage and
  ATLAS status. Age >3 days is a brightness-refresh flag, not a hidden veto.

No Python dependency change is required. Keep the existing `.venv`, private
credentials, cache, run folders and `slurm_live.sbatch`. After these files have
actually been uploaded/committed to GitHub, run `git pull --ff-only` on Utah
and submit one test job. See `UTAH_SETUP.md`.

For finished ATLAS jobs use
`TDE_REFRESH_RUN=YOUR_NEW_RUN_FOLDER sbatch slurm_live.sbatch`. This reuses
discovery/TNS context, submits no ATLAS requests, and may check ML for new
shortlist replacements. A refresh is not a new survey discovery run.

`VALIDATION.md` records the automated checks and diagnostic on the real saved
candidate pool. Recurrence at 11:00 Utah and Collector registration remain
later steps, after light-curve review.
