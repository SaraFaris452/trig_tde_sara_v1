# v0.4.6 - Tom's Collector metadata convention

- Shorten run identifiers from, for example,
  20261211T071744_430746-0700 to 20261211T071744-0700.
- Write YAML time_started and time_datafile at whole-second precision.
  Scientific observation times and MJD cutoffs retain their original precision.
- Use *_meta.yaml by default for valid current live outputs, including
  TheBroom development/testing. Preserve source warnings and an explicit
  publication_checks_passed flag. The optional --publish strict mode still
  requires all readiness checks to pass.
- Keep offline/demo, invalid-schema and stale output outside the Collector
  metadata pattern. Existing archived runs are not renamed.
- Support compact and older timestamped run names in the Mac download helper.
  Same-second collisions receive a simple counter, never overwrite a run.

178 tests passed, including new filename, precision, live/offline metadata,
strict-readiness and old/new download-compatibility checks. This package
includes the v0.4.5 ML-cache/ATLAS-budget fixes and the Mac light-curve viewer.
Selection cuts and ranking calculations follow v0.4.5.

Upload these extracted files to the existing GitHub repository and follow
UTAH_SETUP.md. No new dependencies, credential changes or daily schedule are
required for this format update.
