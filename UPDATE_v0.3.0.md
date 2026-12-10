# Update 0.3.0 — inclusive screening and two brightness stages

This update follows Sara's 10 December instructions. It does not enable a daily
schedule or Collector publication.

- Discovery now covers **30 days to 23 mag**, while the final observing list
  requires the newest usable detection to be **≤21 mag** and no older than 3 days.
- Missing colour, rate, ML or history remains provisional. Flat/uncertain and
  mixed rising/fading trends are kept. Only convincing recent fading is rejected.
- Two detections at epochs separated by 0.5 day can establish a trend. Polynomial
  fits measure rates; fit residuals do not veto an observed trend.
- Broader colour OR thresholds are g-r 0.3, r-i 0.2, i-z 0.2, allowing uncertainty.
- The rise ceiling remains 0.4 mag/day, with an uncertainty check.
- Available ALeRCE contaminant probabilities >0.5 reject. Every ML SN class and
  missing ML stays. Model names/versions and actually supplied TDE scores are saved.
- ATLAS requests the **first 10 provisional candidates**. Ready data are merged
  before recalculating features/ranking. A later ATLAS-only refresh avoids
  repeating Lasair/TNS/ML requests or submitting duplicate pending tasks.
- History fetching rotates across surveys and previously unattempted seeds.
  Cached histories and partial query pages survive quota problems.
- E+A matching uses the supplied table. Known-TDE matching uses the one supplied
  reference object and available TNS TDE classifications; it is not comprehensive.

The distinction between provisional candidates and observing targets is visible
in CSVs, log counts and validation.json. Review the first 30 in
`ranked_candidates.csv`; the final TRIGGER schema is in `*_targets.csv`.

The updated files are `selector.py`, `config.yaml`, `run_utah.sh`,
`tests/test_selector.py`, `README.md`, `UTAH_SETUP.md`, `VALIDATION.md`, this note,
`.gitignore`, and `data/known_tdes.csv`. Keep your existing environment,
`credentials.env`, `slurm_live.sbatch`, cache and previous runs.

See VALIDATION.md for the exact offline test/replay evidence. A new live run on
Utah is still required. Do not infer a complete or current TDE sample from the
saved-data replay, and do not rerun several jobs simultaneously.
