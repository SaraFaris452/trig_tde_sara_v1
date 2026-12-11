# v0.4.3 — colour priority and clearer target counts

- A blue preference of g−r≤0.2 or fallback r−i/i−z≤0.1 changes ranking only.
  Progressively bluer values receive higher colour scores, so g−r≤0.1
  gains priority without demoting every 0.1–0.2 blue riser to the general tier.
  Mildly red, flat, uncertain and missing-colour cases stay in the pool.
  Strong-red rejection and its uncertainty test retain their earlier limits.
- Blue rising/possible/mixed candidates lead; all other assessed candidates
  share the combined-score ordering. A red possible-riser cannot skip the
  colour penalty by occupying a separate trend tier.
- Combine 65% colour and 35% observed rise evidence. Remove the automatic
  preference for arbitrarily slow positive rates. The existing >0.4 mag/day
  significant-rate rejection remains configured; fits and their errors are
  still exported. No χ² selection cut.
- Keep the all-classifier ML policy from v0.4.2: stellar >0.3, QSO/blazar >0.5;
  retain ML AGN/SN/NT/unknown/missing. Keep +0.03 supported long-rise and
  +0.01×P(TDE) bonuses; no E+A/EP ranking.
- Preserve top-10 asynchronous ATLAS enrichment, reranking the full retained
  pool and exporting up to 30 brightness-eligible targets. No padding.
- Print final exported count separately from the ML rejection count.

The supplied newer ZIP identifies itself as v0.4.1 and already contains 30
final targets; its `ml_rejected: 5` means five rejected objects. The older
v0.3.0 ZIP contains a 30-object preview but only six final observing targets.

Upload the extracted update files together, keep the existing cache and
environment, then use the commands in UTAH_SETUP.md. This does not enable a
daily schedule or publish to the Collector.
