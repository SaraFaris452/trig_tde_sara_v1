"""Regressions for Sara's unrequested-ML and pending-ATLAS live run."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
import yaml

from test_selector import s, ROOT, ASOF, named_target, lightcurve, write_ml_cache


@pytest.fixture
def config():
    result = deepcopy(s.DEFAULTS)
    result['selector']['repo'] = 'https://github.com/SaraFaris452/trig_tde_sara_v1'
    result['alerce']['workers'] = 1
    result['alerce']['min_interval_seconds'] = .0001
    return result


def response(records=None, code=200):
    return SimpleNamespace(status_code=code, json=lambda: records or [])


def test_all_eligible_candidates_receive_ml_including_below_top30(config, tmp_path, monkeypatch):
    rows = []
    for i in range(75):
        row = named_target(object_key='TNS:object' + str(i), native_keys='ZTF:ZTF26object' + str(i),
                           last_mjd=ASOF-.1).iloc[0].to_dict()
        rows.append(row)
    calls = []
    def get(url, **kwargs):
        calls.append(url)
        return response([dict(classifier_name='full_lc', classifier_version='1', class_name='CV/Nova' if 'object74/' in url else 'SN', probability=.99)])
    monkeypatch.setattr(s.requests, 'get', get)
    runtime = s.Runtime(config, tmp_path)
    result = s.check_all_candidate_ml(pd.DataFrame(rows), runtime, ASOF)
    assert len(calls) == 75
    assert result.ml_lookup_attempted.all() and result.ml_lookup_completed.all()
    assert s.ml_assessment(result.iloc[-1], config)['ml_veto']
    assert runtime.events[-1]['checked_candidates'] == 75


def test_both_survey_counterparts_checked_and_one_cv_vote_vetoes(config, tmp_path, monkeypatch):
    calls = []
    def get(url, **kwargs):
        calls.append(url)
        label = 'CV/Nova' if '/ztf/' in url else 'AGN'
        return response([dict(classifier_name='full_lc', classifier_version='1', class_name=label, probability=.95)])
    monkeypatch.setattr(s.requests, 'get', get)
    candidate = named_target(native_keys='LSST:123456789;ZTF:ZTF26example', last_mjd=ASOF-.1)
    result = s.check_all_candidate_ml(candidate, s.Runtime(config, tmp_path), ASOF)
    assert len(calls) == 2 and result.ml_lookup_completed.iloc[0]
    assert s.ml_assessment(result.iloc[0], config)['ml_veto']


def test_expired_contaminant_survives_failed_and_empty_refresh(config, tmp_path, monkeypatch):
    key = 'ZTF:ZTF26cached'
    records = [dict(classifier_name='full_lc', classifier_version='1', class_name='CV/Nova', probability=.99)]
    path = write_ml_cache(tmp_path, key, records)
    old = s.time.time() - 30*3600
    os.utime(path, (old, old))
    data = named_target(native_keys=key, last_mjd=ASOF-.1)
    def timeout(*args, **kwargs):
        raise s.requests.Timeout('mock timeout')
    monkeypatch.setattr(s.requests, 'get', timeout)
    failed = s.check_all_candidate_ml(data, s.Runtime(config, tmp_path), ASOF)
    assert failed.ml_lookup_attempted.iloc[0] and not failed.ml_lookup_completed.iloc[0]
    assert failed.ml_status.iloc[0] == 'available_stale'
    assert s.ml_assessment(failed.iloc[0], config)['ml_veto']
    monkeypatch.setattr(s.requests, 'get', lambda *a, **k: response(code=404))
    empty = s.check_all_candidate_ml(data, s.Runtime(config, tmp_path), ASOF)
    assert empty.ml_lookup_completed.iloc[0]
    assert s.ml_assessment(empty.iloc[0], config)['ml_veto']
    saved = json.loads(path.read_text())
    assert not saved['probabilities'] and saved['last_known_probabilities']
    monkeypatch.setattr(s.requests, 'get', lambda *a, **k: pytest.fail('Fresh empty lookup should be cached'))
    again = s.check_all_candidate_ml(data, s.Runtime(config, tmp_path), ASOF)
    assert again.ml_lookup_completed.iloc[0]
    assert s.ml_assessment(again.iloc[0], config)['ml_veto']


def test_genuinely_missing_ml_is_kept_after_completed_lookup(config, tmp_path, monkeypatch):
    monkeypatch.setattr(s.requests, 'get', lambda *a, **k: response(code=404))
    result = s.check_all_candidate_ml(named_target(native_keys='ZTF:ZTF26none', last_mjd=ASOF-.1), s.Runtime(config, tmp_path), ASOF)
    assert result.ml_status.iloc[0] == 'no_classifications'
    assert result.ml_lookup_completed.iloc[0]
    assert not s.ml_assessment(result.iloc[0], config)['ml_veto']


@pytest.mark.parametrize('same_family', [True, False])
def test_fresh_stamp_sn_cannot_erase_an_unrefreshed_lc_cv(config, tmp_path, monkeypatch, same_family):
    key = 'ZTF:ZTF26family'
    path = write_ml_cache(tmp_path, key, [dict(classifier_name='full_lc', classifier_version='1', class_name='CV/Nova', probability=.99)])
    old = s.time.time()-30*3600; os.utime(path, (old, old))
    name = 'full_lc' if same_family else 'stamp_classifier'
    monkeypatch.setattr(s.requests, 'get', lambda *a, **k: response([dict(classifier_name=name, classifier_version='2', class_name='SN', probability=.99)]))
    result = s.check_all_candidate_ml(named_target(native_keys=key, last_mjd=ASOF-.1), s.Runtime(config, tmp_path), ASOF)
    assert result.ml_lookup_completed.iloc[0]
    assert s.ml_assessment(result.iloc[0], config)['ml_veto'] is (not same_family)
    if not same_family:
        assert result.ml_status.iloc[0] == 'available_stale'
        cached = s.load_cached_ml(named_target(native_keys=key), s.Runtime(config, tmp_path))
        assert s.ml_assessment(cached.iloc[0], config)['ml_veto']


def test_corrupt_cache_does_not_prevent_a_real_lookup_attempt(config, tmp_path, monkeypatch):
    key = 'ZTF:ZTF26broken'
    path = tmp_path/'ml'/(hashlib.sha256(key.encode()).hexdigest()+'.json')
    path.parent.mkdir(); path.write_text('{broken json')
    calls = []
    def get(*args, **kwargs):
        calls.append(1)
        return response([dict(classifier_name='full_lc', class_name='SN', probability=.9)])
    monkeypatch.setattr(s.requests, 'get', get)
    result = s.check_all_candidate_ml(named_target(native_keys=key, last_mjd=ASOF-.1), s.Runtime(config, tmp_path), ASOF)
    assert calls == [1] and result.ml_lookup_completed.iloc[0]


def test_provider_rate_limit_is_not_reported_as_completed_ml(config, tmp_path, monkeypatch):
    monkeypatch.setattr(s.requests, 'get', lambda *a, **k: response(code=429))
    result = s.check_all_candidate_ml(named_target(native_keys='ZTF:ZTF26limited', last_mjd=ASOF-.1), s.Runtime(config, tmp_path), ASOF)
    assert result.ml_lookup_attempted.iloc[0]
    assert not result.ml_lookup_completed.iloc[0]


def test_completed_lookup_with_stale_evidence_is_not_requested_again(config, tmp_path, monkeypatch):
    records = [dict(classifier_name='full_lc', class_name='AGN', probability=.99, cache_stale=True)]
    target = named_target(ml_probabilities=json.dumps(records), ml_status='available_stale', ml_lookup_completed=True)
    monkeypatch.setattr(s, 'fetch_ml', lambda *a, **k: pytest.fail('Completed lookup was requested twice'))
    _, review, _, _, _, _, _ = s.screen_shortlist_ml(target, lightcurve(), pd.DataFrame(), s.Runtime(config, tmp_path), ASOF)
    assert review.selected.iloc[0]


def test_counterpart_timeout_leaves_the_full_ml_allowance(config, tmp_path, monkeypatch):
    clock = {'now': 0.}
    monkeypatch.setattr(s.time, 'monotonic', lambda: clock['now'])
    runtime = s.Runtime(config, tmp_path)
    with runtime.limit_stage('counterparts', 90):
        clock['now'] = 91.
        with pytest.raises(s.BudgetExceeded): runtime.check_time()
    runtime.check_time()
    assert runtime.enrichment_deadline() - clock['now'] > config['ml']['max_seconds']
    monkeypatch.setattr(s.requests, 'get', lambda *a, **k: response(code=404))
    result = s.check_all_candidate_ml(named_target(native_keys='ZTF:ZTF26later', last_mjd=ASOF-.1), runtime, ASOF)
    assert result.ml_lookup_completed.iloc[0]


def test_ml_cohort_precedes_native_history_download(config, tmp_path, monkeypatch):
    config['discovery'].update(surveys=['ZTF'], tns_seeds=False)
    config['tns']['photometry'] = False
    order = []
    class Broker:
        calls = 0
        audit = []
        def __init__(self, *a): pass
        def query_pages(self, **kwargs):
            return [dict(object_id='ZTF26one', ra=10., dec=0., n_alerts=2, sherlock='NT', sep_arcsec=.1,
                tns_name='2026one', first_native=ASOF-2+2400000.5, last_native=ASOF-.1+2400000.5,
                g_summary_mag=19., r_summary_mag=19.)], dict(possibly_truncated=False)
        def cached_object(self, *a): return dict(objectId='ZTF26one', candidates=[]), True
    def ml(*a, **k):
        order.append('ML')
        return response([dict(classifier_name='full_lc', class_name='SN', probability=.99)])
    def histories(native, canonical, aliases, runtime, asof):
        order.append('history')
        assert canonical.ml_lookup_completed.all()
        return s.empty_photometry(), pd.DataFrame(), set()
    monkeypatch.setattr(s, 'BoundedLasair', Broker)
    monkeypatch.setattr(s, 'download_tns', lambda *a: pd.DataFrame())
    monkeypatch.setattr(s.requests, 'get', ml)
    monkeypatch.setattr(s, 'alerce_histories', histories)
    monkeypatch.setattr(s, 'prefetch_ztf_batches', lambda *a: True)
    s.live_data(config, ROOT, s.Runtime(config, tmp_path), ASOF)
    assert order == ['ML', 'history']


def atlas_case(config, tmp_path, monkeypatch):
    clock = {'now': 0.}
    monkeypatch.setattr(s.time, 'monotonic', lambda: clock['now'])
    monkeypatch.setattr(s.time, 'sleep', lambda seconds: clock.update(now=clock['now']+seconds))
    monkeypatch.setenv('ATLAS_TOKEN', 'dummy_offline_test')
    config['runtime'].update(max_runtime_seconds=30., reserve_output_seconds=5., reserve_atlas_seconds=10.)
    config['atlas']['poll_seconds'] = 10.
    runtime = s.Runtime(config, tmp_path)
    url = 'https://fallingstar-data.com/forcedphot/queue/123/'
    path = tmp_path/'atlas_jobs.json'
    s.json_file(path, {'job': dict(task_url=url, state='queued', request=dict(ra=10., dec=0., mjd_max=ASOF))})
    submitted = pd.DataFrame([dict(object_key='TNS:example', state='queued', task_url=url)])
    return clock, runtime, path, submitted


def test_atlas_ready_results_are_combined_before_ranking(config, tmp_path, monkeypatch):
    clock, runtime, path, submitted = atlas_case(config, tmp_path, monkeypatch)
    def collect(*args, **kwargs):
        saved = tmp_path/'mock_saved_result.txt'; saved.write_text('mock raw result')
        state = json.loads(path.read_text()); state['job']['result_path'] = str(saved); s.json_file(path, state)
        return lightcurve('ATLAS', 'o', ages=(.1,), offset=1., rate=0.), pd.DataFrame([dict(object_key='TNS:example', state='collected')])
    monkeypatch.setattr(s, 'atlas_histories', collect)
    original = lightcurve(ages=(10.,), offset=4., rate=0.)
    combined, status, changed = s.wait_for_atlas(named_target(), submitted, original, runtime, ASOF)
    assert changed and set(combined.survey) == {'LSST', 'ATLAS'}
    review = s.evaluate(named_target(), combined, config, ASOF)[0]
    assert review.observing_eligible.iloc[0] and review.latest_mag.iloc[0] == pytest.approx(20.)
    assert clock['now'] == 0. and runtime.events[-1]['requests_pending'] == 0


def test_atlas_timeout_keeps_existing_photometry_and_reserves_output(config, tmp_path, monkeypatch):
    clock, runtime, path, submitted = atlas_case(config, tmp_path, monkeypatch)
    calls = []
    def collect(*a, **k):
        calls.append(clock['now'])
        return s.empty_photometry(), pd.DataFrame([dict(object_key='TNS:example', state='pending')])
    monkeypatch.setattr(s, 'atlas_histories', collect)
    original = lightcurve()
    combined, _, changed = s.wait_for_atlas(named_target(), submitted, original, runtime, ASOF)
    assert combined is original and not changed
    assert calls == [0., 10., 20.] and clock['now'] == 25.
    assert runtime.events[-1]['outcome'] == 'deadline' and runtime.events[-1]['requests_pending'] == 1


def test_atlas_retry_after_can_exceed_wait_budget_without_more_requests(config, tmp_path, monkeypatch):
    clock, runtime, path, submitted = atlas_case(config, tmp_path, monkeypatch)
    runtime.atlas_retry_until = 100.
    monkeypatch.setattr(s, 'atlas_histories', lambda *a, **k: pytest.fail('ATLAS Retry-After ignored'))
    s.wait_for_atlas(named_target(), submitted, lightcurve(), runtime, ASOF)
    assert clock['now'] == 25. and runtime.events[-1]['poll_rounds'] == 0


@pytest.mark.parametrize('ready', [True, False])
def test_final_metadata_only_after_atlas_stage_and_fallback_always_written(config, tmp_path, monkeypatch, ready):
    clock = {'now': 0.}
    monkeypatch.setattr(s.time, 'monotonic', lambda: clock['now'])
    monkeypatch.setattr(s.time, 'sleep', lambda seconds: clock.update(now=clock['now']+seconds))
    monkeypatch.setenv('ATLAS_TOKEN', 'dummy_offline_test')
    config['ml']['enabled'] = False
    config['runtime'].update(max_runtime_seconds=30., reserve_output_seconds=5., reserve_atlas_seconds=10.)
    config['atlas']['poll_seconds'] = 10.
    cfg = tmp_path/'config.yaml'; cfg.write_text(yaml.safe_dump(config))
    output = tmp_path/'outputs'; cache = tmp_path/'cache'
    asof = float(s.Time.now().mjd)
    data = s.demo_data(config, asof)
    monkeypatch.setattr(s, 'live_data', lambda *a: data)
    submitted = {'done': False}
    url = 'https://fallingstar-data.com/forcedphot/queue/1/'
    key = data[0].object_key.iloc[0]
    def atlas(candidates, top, runtime, cutoff, submit=False, collect=True):
        if submit:
            submitted['done'] = True
            s.json_file(cache/'atlas_jobs.json', {'j': dict(task_url=url, state='queued', request=dict(ra=20., dec=30., mjd_max=cutoff))})
            return s.empty_photometry(), pd.DataFrame([dict(object_key=key, state='queued', task_url=url)])
        if not submitted['done']:
            return s.empty_photometry(), pd.DataFrame()
        run = next(output.iterdir())
        assert not list(run.glob('*_meta.yaml'))
        assert list((run/'provisional').glob('*_draft.yaml'))
        assert not list((run/'provisional').glob('*_meta.yaml'))
        if ready:
            saved = tmp_path/'mock_result.txt'; saved.write_text('mock raw result')
            state = json.loads((cache/'atlas_jobs.json').read_text()); state['j']['result_path'] = str(saved); s.json_file(cache/'atlas_jobs.json', state)
            return lightcurve('ATLAS', 'o', ages=(.1,), key=key), pd.DataFrame([dict(object_key=key, state='collected')])
        return s.empty_photometry(), pd.DataFrame([dict(object_key=key, state='pending')])
    monkeypatch.setattr(s, 'atlas_histories', atlas)
    status = s.main(['--mode', 'live', '--config', str(cfg), '--env-file', str(tmp_path/'absent.env'),
                     '--output-root', str(output), '--cache-dir', str(cache)])
    assert status == 0
    run = next(output.iterdir())
    validation = json.loads((run/'validation.json').read_text())
    assert validation['targets'] == 30 and validation['collector_marker_written']
    assert list(run.glob('*_meta.yaml'))
    assert clock['now'] == (0. if ready else 25.)


def test_older_than_twenty_day_candidate_is_explicitly_outside_pool(config):
    target = named_target(last_mjd=ASOF-25)
    review = s.evaluate(target, lightcurve(ages=(25.,)), config, ASOF)[0]
    assert not review.selected.iloc[0]
    assert 'discovery window' in review.reasons.iloc[0]


def test_slurm_templates_match_forty_five_minutes_and_do_not_submit_nested_jobs():
    batch = (ROOT/'slurm_live.sbatch').read_text()
    daily = (ROOT/'slurm_daily.scrontab').read_text()
    assert '#SBATCH --time=00:45:00' in batch
    assert '#SCRON --time=00:45:00' in daily
    command = next(line for line in daily.splitlines() if line.startswith('0 11 '))
    assert 'sbatch ' not in command and 'slurm_live.sbatch' in command
