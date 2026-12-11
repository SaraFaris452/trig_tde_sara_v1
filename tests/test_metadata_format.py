"""Collector naming, timestamp precision and old/new download compatibility."""
from copy import deepcopy
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess

import pandas as pd
import pytest
import yaml


ASOF = 61385.609244123
STARTED = datetime(2026, 12, 11, 14, 17, 44, 430746, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parents[1]


def test_compact_run_names_omit_fractional_seconds_without_collisions(tmp_path):
    import selector as s
    first = s.create_run_folder(tmp_path, STARTED)
    second = s.create_run_folder(tmp_path, STARTED)
    assert first.name == '20261211T071744-0700'
    assert second.name == '20261211T071744-0700_2'
    assert first != second and first.is_dir() and second.is_dir()


@pytest.fixture
def metadata_case(tmp_path, monkeypatch):
    import selector as s
    config = deepcopy(s.DEFAULTS)
    config['selector']['repo'] = 'https://github.com/SaraFaris452/trig_tde_sara_v1'
    monkeypatch.setattr(s.Time, 'now', classmethod(lambda cls: cls(ASOF, format='mjd')))
    candidates, phot, status, reports = s.demo_data(config, ASOF)
    review, top, bins, colours = s.evaluate(candidates, phot, config, ASOF)
    runtime = s.Runtime(config, tmp_path / 'cache')
    def export(mode='live', publish=False, cutoff=ASOF):
        folder = s.create_run_folder(tmp_path, STARTED)
        result = s.export_run(folder, review, top, bins, phot, colours, reports,
            status, pd.DataFrame(), config, runtime, STARTED, mode, cutoff, publish=publish)
        return folder, result
    return config, review, runtime, export


def test_valid_live_metadata_uses_meta_and_second_precision(metadata_case):
    config, _, runtime, export = metadata_case
    runtime.issue('history coverage', 'Partial source coverage retained for Collector testing')
    folder, result = export()
    assert result['collector_marker_written']
    assert not result['publication_checks_passed']
    assert result['metadata'] == 'trig_tde_sara_20261211T071744-0700_meta.yaml'
    meta = yaml.safe_load((folder / result['metadata']).read_text())
    for key in ('time_started', 'time_datafile'):
        assert datetime.fromisoformat(meta['selector_run'][key]).microsecond == 0
        assert '.' not in meta['selector_run'][key]
    assert meta['selector_run']['time_started'] == '2026-12-11T07:17:44-07:00'
    assert meta['prototype']['search_end_mjd_utc'] == ASOF
    assert meta['prototype']['source_issues']
    assert (folder / meta['selector_run']['datafile']).is_file()


@pytest.mark.parametrize('mode', ['demo', 'replay'])
def test_offline_metadata_remains_outside_collector_pattern(metadata_case, mode):
    _, _, _, export = metadata_case
    folder, result = export(mode=mode)
    assert result['metadata'].endswith('_draft.yaml')
    assert not result['collector_marker_written']
    assert not list(folder.glob('*_meta.yaml'))


@pytest.mark.parametrize('blocked', ['schema', 'stale', 'repo'])
def test_invalid_or_stale_live_export_does_not_emit_collector_metadata(metadata_case, blocked):
    config, review, _, export = metadata_case
    cutoff = ASOF
    if blocked == 'schema':
        review.loc[:, 'ra'] = 400.
    elif blocked == 'stale':
        cutoff = ASOF - 10
    else:
        config['selector']['repo'] = ''
    folder, result = export(cutoff=cutoff)
    assert not result['collector_marker_written']
    assert result['metadata'].endswith('_draft.yaml')
    assert not list(folder.glob('*_meta.yaml'))


@pytest.mark.parametrize('run_name', ['20261211T071744_430746-0700',
                                    '20261211T071744-0700', '20261211T071744-0700_2'])
def test_utah_download_helper_accepts_old_and_compact_run_names(tmp_path, run_name):
    commands = tmp_path / 'commands'; commands.mkdir()
    fake_python = commands / 'python'
    fake_python.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$@" >> "$TDE_TEST_PY_LOG"\n')
    (commands / 'ssh').write_text('#!/usr/bin/env bash\nprintf "%s/config_used.yaml\\n" "$TDE_TEST_SOURCE"\n')
    (commands / 'scp').write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$@" > "$TDE_TEST_SCP_LOG"\n')
    for path in commands.iterdir():
        path.chmod(0o755)
    local = tmp_path / 'local'
    env = {**os.environ, 'PATH': str(commands) + os.pathsep + os.environ['PATH'],
           'TDE_PYTHON': str(fake_python), 'TDE_LOCAL_ROOT': str(local),
           'TDE_UTAH_ROOT': '/example/root', 'TDE_TEST_SOURCE': '/example/root/' + run_name,
           'TDE_TEST_PY_LOG': str(tmp_path / 'python.log'), 'TDE_TEST_SCP_LOG': str(tmp_path / 'scp.log')}
    subprocess.run(['bash', str(ROOT / 'review_utah.sh')], env=env, capture_output=True, text=True, check=True)
    assert '/example/root/' + run_name in (tmp_path / 'scp.log').read_text()
    assert str(local / 'utah' / run_name) in (tmp_path / 'python.log').read_text()
