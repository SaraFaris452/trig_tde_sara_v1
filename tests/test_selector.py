"""Scientific and integration regressions; no network or credentials needed."""
from copy import deepcopy
from datetime import datetime, timezone
import importlib.util
from pathlib import Path
import sys
import json
import io
import zipfile

import numpy as np
import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("selector", ROOT / "selector.py")
s = importlib.util.module_from_spec(spec)
sys.modules["selector"] = s
spec.loader.exec_module(s)

ASOF = 61383.5


@pytest.fixture
def config():
    config = deepcopy(s.DEFAULTS)
    config["alerce"]["enabled"] = False
    return config


def lightcurve(survey="LSST", band="g", ages=(8, 6, 4, 2, .2), rate=.04,
               offset=0., key="TNS:example", reference="a", kind="difference"):
    rows = []
    for age in ages:
        t = ASOF - age
        mag = 19. + rate * age + offset
        f = s.ab_to_ujy(mag)
        rows.append(s._row(key, survey, "native", band, t, flux=f,
            err=f * np.log(10) / 2.5 * .02, quality=.99, kind=kind,
            series=f"{survey}:{band}:{reference}", reference_id=reference,
            origin_id=survey + "_id", measurement_id=f"{survey}:{band}:{age}"))
    return s.rows_to_photometry(rows)


def test_joint_slope_survives_large_filter_and_survey_offsets(config):
    parts = [lightcurve("LSST", "g", offset=-1.2), lightcurve("LSST", "r", offset=.7),
             lightcurve("ZTF", "g", offset=.4)]
    bins = s.nightly_bins(s.clean_photometry(pd.concat(parts)), config, ASOF)
    fit = s.joint_trend(bins, config, ASOF)
    assert fit["trend"] == "rising"
    assert fit["rise_rate"] == pytest.approx(.04, abs=1e-10)
    assert fit["n_fit_series"] == 3


def test_band_switch_alone_cannot_create_a_rise(config):
    parts = [lightcurve("ZTF", "r", ages=(10, 8, 6), rate=0., offset=1.),
             lightcurve("LSST", "g", ages=(4, 2, .2), rate=0., offset=-1.)]
    fit = s.joint_trend(s.nightly_bins(pd.concat(parts), config, ASOF), config, ASOF)
    assert fit["trend"] in {"flat", "insufficient"}
    assert abs(fit["rise_rate"]) < 1e-10


def test_single_visit_per_survey_cannot_bridge_an_unmeasured_gap(config):
    parts = [lightcurve("ZTF", ages=(8,), offset=1.), lightcurve("LSST", ages=(.2,), offset=-1.)]
    fit = s.joint_trend(s.nightly_bins(pd.concat(parts), config, ASOF), config, ASOF)
    assert fit["trend"] == "insufficient"


def test_conflicting_independent_band_trends_are_mixed_and_kept(config):
    data = pd.concat([lightcurve("LSST", "g", rate=.05), lightcurve("LSST", "r", rate=-.04)])
    fit = s.joint_trend(s.nightly_bins(data, config, ASOF), config, ASOF)
    assert fit["trend"] == "mixed"
    assert fit["rising_series"] and (fit["fading_series"] or fit["uncertain_series"])
    target = pd.DataFrame([candidate("TNS:example", "LSST", 10., "2026example")])
    assert s.evaluate(target, data, config, ASOF)[0].selected.iloc[0]


def test_future_and_total_flux_do_not_change_current_trend(config):
    native = lightcurve()
    extra = lightcurve(ages=(-1, -2, -3), rate=-2.)
    total = lightcurve("TNS_total", kind="unknown", rate=-2.)
    bins = s.nightly_bins(pd.concat([native, extra, total]), config, ASOF)
    assert bins.mjd.le(ASOF).all()
    assert set(bins.survey) == {"LSST"}
    assert s.joint_trend(bins, config, ASOF)["rise_rate"] == pytest.approx(.04)


def test_reference_change_has_its_own_intercept(config):
    data = pd.concat([lightcurve(ages=(10, 8, 6), rate=0., offset=2., reference="old"),
                      lightcurve(ages=(4, 2, .2), rate=0., offset=-2., reference="new")])
    fit = s.joint_trend(s.nightly_bins(data, config, ASOF), config, ASOF)
    assert fit["trend"] == "flat"


def test_lsst_flux_time_and_repeated_alert_forced_visit():
    payload = {"diaSourcesList": [{"band": "g", "midpointMjdTai": ASOF, "psfFlux": 10000.,
               "psfFluxErr": 100., "diaSourceId": 171234567891234567, "visit": 99}],
               "diaForcedSourcesList": [{"band": "g", "midpointMjdTai": ASOF, "psfFlux": 10000.,
               "psfFluxErr": 100., "diaForcedSourceId": 88, "visit": 99}]}
    data = s.parse_lsst(payload, "LSST:171234567891234567")
    assert data.flux_ujy.iloc[0] == 10.
    assert (ASOF - data.mjd.iloc[0]) * 86400 == pytest.approx(37., abs=1e-5)
    assert data.measurement_id.iloc[0] == "171234567891234567"
    assert len(s.clean_photometry(data)) == 1


def test_negative_ztf_subtraction_stays_negative(config):
    data = s.parse_ztf({"candidates": [{"fid": 1, "jd": ASOF + 2400000.5,
        "magpsf": 19., "sigmapsf": .05, "isdiffpos": "f", "candid": 123, "drb": .9}]}, "ZTF:one")
    assert data.flux_ujy.iloc[0] < 0
    assert np.isnan(data.mag.iloc[0])
    bins = s.nightly_bins(data, config, ASOF + .01)
    assert bins.snr.iloc[0] < 0


@pytest.mark.parametrize("documented", [False, True])
def test_tns_calibration_and_host_subtraction_are_explicit(config, documented):
    point = {"jd": ASOF + 2400000.5, "flux": 19., "fluxerr": .1,
             "flux_unit": {"name": "ABMag"}, "instrument": {"name": "ZTF-Cam"}, "filters": {"name": "g"}}
    if documented:
        point["flux_type"] = {"name": "difference"}
    phot, reports = s.parse_tns_reports({"objname": "2026example", "photometry": [point]}, "TNS:example", config)
    assert reports[0]["used_for_features"] is documented
    assert phot.quality_bad.iloc[0] == (not documented)


def test_vega_tns_report_not_silently_treated_as_ab(config):
    point = {"jd": ASOF + 2400000.5, "flux": 19., "fluxerr": .1, "flux_type": "difference",
             "flux_unit": "VegaMag", "instrument": "UVOT", "filters": "u"}
    phot, reports = s.parse_tns_reports({"objname": "example", "photometry": [point]}, "TNS:example", config)
    assert not reports[0]["used_for_features"]
    assert np.isnan(phot.flux_ujy.iloc[0])


def test_native_and_copied_tns_measurement_count_once():
    native = lightcurve(ages=(2.,))
    copy = native.copy()
    copy["broker"] = "TNS"
    copy["origin_object_id"] = "example"
    copy["measurement_id"] = "report"
    copy["mjd"] += 10 / 86400
    copy["flux_ujy"] *= 1.001
    assert len(s.clean_photometry(pd.concat([native, copy], ignore_index=True))) == 1


def candidate(key, survey, ra, name=""):
    return dict(object_key=key, object_id=key, survey=survey, ra=ra, dec=0.,
        tns_name=name, tns_type="", tns_prefix="AT" if name else "", sherlock="NT", sep_arcsec=.1, last_mjd=ASOF)


def test_positional_matching_across_ra_wrap_ignores_unrelated_native_ids():
    seeds = pd.DataFrame([candidate("LSST:171234567891234567", "LSST", 359.99999),
                          candidate("ZTF:ZTF26example", "ZTF", .00001)])
    result, mapping = s.canonicalize(seeds, .7)
    assert len(result) == 1
    assert len(set(mapping.values())) == 1


def test_same_external_name_at_different_positions_does_not_merge():
    seeds = pd.DataFrame([candidate("a", "LSST", 10., "2026one"), candidate("b", "ZTF", 11., "2026one")])
    result, mapping = s.canonicalize(seeds, .7)
    assert len(result) == 2
    # Duplicate named identities are diagnosed before any collector publication.
    assert len(mapping) == 2
    assert mapping["a"] != mapping["b"]
    assert result.identity_ambiguous.all()


def test_chain_of_neighbours_does_not_merge_distinct_targets():
    seeds = pd.DataFrame([candidate("a", "LSST", 10.), candidate("b", "ZTF", 10. + .5 / 3600),
                          candidate("c", "TNS", 10. + 1. / 3600)])
    result, mapping = s.canonicalize(seeds, .7)
    assert len(result) == 3
    assert result.identity_ambiguous.all()


def test_conflicting_tns_names_or_repeated_native_survey_are_held():
    seeds = pd.DataFrame([candidate("a", "LSST", 10., "2026one"), candidate("b", "ZTF", 10., "2026two")])
    result, _ = s.canonicalize(seeds, .7)
    assert result.identity_ambiguous.all()
    seeds.tns_name = ""
    seeds.survey = "LSST"
    assert s.canonicalize(seeds, .7)[0].identity_ambiguous.all()


def test_maximum_rise_point_four_is_applied_after_combination(config):
    candidates, _, _, _ = s.demo_data(config, ASOF)
    target = candidates.iloc[:1]
    for rate, expected in ((.25, True), (.45, False)):
        data = pd.concat([lightcurve("LSST", "g", rate=rate, offset=0., key=target.object_key.iloc[0]),
                          lightcurve("LSST", "r", rate=rate, offset=.2, key=target.object_key.iloc[0])])
        review, _, _, _ = s.evaluate(target, data, config, ASOF)
        assert bool(review.selected.iloc[0]) is expected


def test_demo_top30_schema_and_metadata_round_trip(config, tmp_path):
    candidates, phot, status, reports = s.demo_data(config, ASOF)
    review, top, bins, colours = s.evaluate(candidates, phot, config, ASOF)
    assert len(top) == 30
    assert top.merit.is_monotonic_decreasing
    assert top["rank"].tolist() == list(range(1, 31))
    assert not review.loc[review.object_key.isin(["TNS:demo_036", "TNS:demo_037", "TNS:demo_038", "TNS:demo_039"]), "selected"].any()
    runtime = s.Runtime(config, tmp_path / "cache")
    result = s.export_run(tmp_path, review, top, bins, phot, colours, reports, status,
        pd.DataFrame(), config, runtime, datetime.now(timezone.utc), "demo", ASOF)
    assert not result["target_schema_issues"]
    assert not result["collector_marker_written"]
    meta = yaml.safe_load((tmp_path / result["metadata"]).read_text())
    required = {"selector", "repo", "tag", "time_started", "time_datafile", "chpc_username", "mode", "datafile"}
    assert required <= set(meta["selector_run"])
    assert meta["selector_run"]["mode"] == "singular"
    assert meta["selector_run"]["chpc_username"] == "u6080952"
    target_file = tmp_path / meta["selector_run"]["datafile"]
    target = pd.read_csv(target_file)
    assert len(target) == 30
    assert not s.validate_targets(target)
    assert target.sel_objid.str.len().le(32).all()
    assert target.merit.between(0, 1).all()
    assert "sel_mag_lsst_g" in target


def test_incomplete_singular_run_does_not_publish_a_replacement(config, tmp_path):
    config["selector"]["repo"] = "https://github.com/example/example"
    config["observing"]["ir_policy_confirmed"] = True
    candidates, phot, status, reports = s.demo_data(config, ASOF)
    review, top, bins, colours = s.evaluate(candidates, phot, config, ASOF)
    runtime = s.Runtime(config, tmp_path)
    runtime.issue("LSST", "Rate limit reached")
    result = s.export_run(tmp_path, review, top, bins, phot, colours, reports, status,
        pd.DataFrame(), config, runtime, datetime.now(timezone.utc), "live", s.Time.now().mjd, publish=True)
    assert not result["collector_marker_written"]
    assert result["metadata"].endswith("_draft.yaml")
    assert not list(tmp_path.glob("*_meta.yaml"))


def test_atlas_only_top10_and_reuses_queued_jobs(config, tmp_path, monkeypatch):
    candidates, phot, _, _ = s.demo_data(config, ASOF)
    _, top, _, _ = s.evaluate(candidates, phot, config, ASOF)
    submissions = []
    class FakeAtlas:
        def __init__(self, state_path, **kwargs):
            self.path = Path(state_path)
        def submit(self, key, ra, dec, first, last):
            submissions.append(key)
            state = json.loads(self.path.read_text()) if self.path.exists() else {}
            state[key] = {"object_key": key, "request": dict(ra=ra, dec=dec, mjd_min=first, mjd_max=last), "task_url": "https://fallingstar-data.com/forcedphot/queue/1/"}
            s.json_file(self.path, state)
        def download_if_ready(self, *args):
            return None
    monkeypatch.setenv("ATLAS_TOKEN", "test_only_dummy")
    monkeypatch.setattr(s, "AtlasClient", FakeAtlas)
    runtime = s.Runtime(config, tmp_path)
    s.atlas_histories(candidates, top, runtime, ASOF, submit=True)
    s.atlas_histories(candidates, top, runtime, ASOF + .1, submit=True)
    assert submissions == top.object_key.head(10).tolist()


def test_bad_config_and_invalid_merit_fail_clearly(config, tmp_path):
    p = tmp_path / "wrong.yaml"
    p.write_text("cuts:\n  max_rise_rat: 0.4\n")
    with pytest.raises(ValueError, match="Unknown option"):
        s.read_config(p)
    candidates, phot, _, _ = s.demo_data(config, ASOF)
    _, top, bins, _ = s.evaluate(candidates, phot, config, ASOF)
    target, _ = s.target_table(top, bins, config, ASOF)
    target.loc[target.index[0], "merit"] = 1.1
    assert "Invalid merit" in s.validate_targets(target)


def test_complete_empty_snapshot_retains_required_columns(config, tmp_path):
    review, top, bins, colours = s.evaluate(s.empty_candidates(), s.empty_photometry(), config, ASOF)
    assert review.empty and top.empty
    result = s.export_run(tmp_path, review, top, bins, s.empty_photometry(), colours,
        pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), config, s.Runtime(config, tmp_path),
        datetime.now(timezone.utc), "demo", ASOF)
    target = pd.read_csv(tmp_path / result["paths"][config["selector"]["name"] + "_" + tmp_path.name + "_targets"])
    assert set(s.REQUIRED_TARGET_COLUMNS) <= set(target)
    assert len(target) == 0


def test_colour_requires_near_time_measurements_within_same_survey(config):
    data = pd.concat([lightcurve("LSST", "g", ages=(12, 10, 8)),
                      lightcurve("LSST", "r", ages=(4, 2, .2), offset=.4),
                      lightcurve("ZTF", "r", ages=(12, 10, 8), offset=.4)])
    bins = s.nightly_bins(data, config, ASOF)
    assert s.measure_colours(bins, config, ASOF) == []


def test_staged_tns_csv_and_sexagesimal_positions(tmp_path):
    p = tmp_path / "tns.csv"
    p.write_text('2026-12-09 00:00:00\n"name","ra","declination","discoverydate","discoverymag","name_prefix","type"\n'
                 '"2026one","23:59:59.99","+30:00:00","2026-12-08 00:00:00","19.0","AT",""\n')
    staged = s.read_tns_staged(p)
    positions = s.staged_positions(staged)
    assert positions.ra.iloc[0] == pytest.approx(359.9999583333333)
    assert positions.dec.iloc[0] == pytest.approx(30.)


def test_old_rise_does_not_override_current_flat_band(config):
    old = lightcurve("LSST", "g", ages=(12, 10, 8), rate=.15)
    current = lightcurve("ZTF", "r", rate=0.)
    fit = s.joint_trend(s.nightly_bins(pd.concat([old, current]), config, ASOF), config, ASOF)
    assert fit["trend"] == "flat"


def test_last_non_detection_supersedes_previous_rise(config):
    data = lightcurve()
    latest = data.iloc[-1:].copy()
    latest["mjd"] = ASOF - .01
    latest["flux_ujy"] = -1.
    latest["fluxerr_ujy"] = .5
    latest["measurement_id"] = "latest_negative"
    bins = s.nightly_bins(pd.concat([data[data.mjd.lt(ASOF - 1)], latest]), config, ASOF)
    fit = s.joint_trend(bins, config, ASOF)
    assert fit["trend"] == "insufficient"


def curved_lightcurve(ages, quadratic=.02, error_mag=.01):
    data = lightcurve(ages=ages)
    age = ASOF - data.mjd.to_numpy()
    flux = s.ab_to_ujy(19. + .03 * age + quadratic * age ** 2)
    data["flux_ujy"] = flux
    data["fluxerr_ujy"] = flux * np.log(10) / 2.5 * error_mag
    return data


def test_curved_observed_rise_survives_poor_linear_rate_fit(config):
    data = curved_lightcurve((5.5, 3., .2), error_mag=.001)
    fit = s.joint_trend(s.nightly_bins(data, config, ASOF), config, ASOF)
    assert fit["trend"] == "rising"
    assert fit["rate_fit_order"] == 1
    assert fit["trend_chi2"] > config["cuts"]["max_reduced_chi2"]
    assert "poor_rate_fit" in fit["fit_flags"]


def test_well_sampled_quadratic_reports_average_and_endpoint_rates(config):
    ages = (5.8, 4.5, 3.2, 2., .5)
    data = curved_lightcurve(ages, quadratic=.025)
    fit = s.joint_trend(s.nightly_bins(data, config, ASOF), config, ASOF)
    assert fit["trend"] == "rising"
    assert fit["rate_fit_order"] == 2
    assert fit["rise_rate"] == pytest.approx(.03 + .025 * (5.8 + .5), abs=1e-9)
    assert fit["instantaneous_rise_rate"] == pytest.approx(.03 + .05 * .5, abs=1e-9)
    assert fit["rise_rate_kind"] == "fitted_interval_average"
    assert fit["trend_chi2"] < 1e-10


def test_three_bins_do_not_force_an_exact_quadratic(config):
    fit = s.joint_trend(s.nightly_bins(curved_lightcurve((5.5, 3., .2)), config, ASOF), config, ASOF)
    assert fit["rate_fit_order"] == 1
    details = json.loads(fit["trend_series"])
    assert details[0]["rate_fit_dof"] == 1


def test_different_positive_band_rates_do_not_require_a_shared_shape(config):
    data = pd.concat([lightcurve("LSST", "g", rate=.04), lightcurve("LSST", "r", rate=.12)])
    fit = s.joint_trend(s.nightly_bins(data, config, ASOF), config, ASOF)
    assert fit["trend"] == "rising"
    rates = {x["band"]: x["rise_rate"] for x in json.loads(fit["trend_series"])}
    assert rates["g"] == pytest.approx(.04)
    assert rates["r"] == pytest.approx(.12)


def test_fast_rising_band_is_not_hidden_by_a_slower_reported_band(config):
    targets, _, _, _ = s.demo_data(config, ASOF)
    target = targets.iloc[:1]
    key = target.object_key.iloc[0]
    data = pd.concat([lightcurve("LSST", "g", rate=.04, key=key),
                      lightcurve("LSST", "r", rate=.5, offset=.2, key=key)])
    review, top, _, _ = s.evaluate(target, data, config, ASOF)
    assert not len(top)
    assert review.rise_rate_max.iloc[0] == pytest.approx(.5)
    assert "rise faster than configured maximum" in review.reasons.iloc[0]


def test_two_recent_bins_are_explicitly_flagged_without_a_quadratic(config):
    data = lightcurve(ages=(10., 2.7, .2))
    fit = s.joint_trend(s.nightly_bins(data, config, ASOF), config, ASOF)
    assert fit["trend"] == "rising"
    assert fit["rise_rate"] == pytest.approx(.04)
    assert fit["rate_fit_order"] == 1
    assert "two_bin_rate_no_residual_check" in fit["fit_flags"]
    assert np.isnan(fit["trend_chi2"])


def test_recent_plateau_is_not_selected_from_an_older_rise(config):
    data = lightcurve(ages=(12., 10., 8., 5., 3., .2), rate=.1)
    recent = data.mjd.ge(ASOF - 6)
    data.loc[recent, "flux_ujy"] = s.ab_to_ujy(19.)
    data.loc[recent, "fluxerr_ujy"] = s.ab_to_ujy(19.) * .01
    fit = s.joint_trend(s.nightly_bins(data, config, ASOF), config, ASOF)
    assert fit["trend"] == "flat"


def test_latest_decline_after_an_observed_rise_is_mixed(config):
    data = lightcurve(ages=(5.5, 4., 2., .2), rate=.15)
    last = data.mjd.idxmax()
    data.loc[last, "flux_ujy"] = s.ab_to_ujy(19.7)
    data.loc[last, "fluxerr_ujy"] = s.ab_to_ujy(19.7) * .01
    fit = s.joint_trend(s.nightly_bins(data, config, ASOF), config, ASOF)
    assert fit["trend"] == "mixed"


def test_half_day_bins_keep_different_halves_of_same_utc_day(config):
    data = lightcurve(ages=(3.1, 2.9))
    assert len(s.nightly_bins(data, config, ASOF)) == 2
    config["cuts"]["bin_days"] = 1.
    assert len(s.nightly_bins(data, config, ASOF)) == 1


def test_unfetched_history_is_not_recorded_as_a_measured_colour_failure(config):
    target = pd.DataFrame([candidate("LSST:unknown", "LSST", 10., "2026unknown")])
    review, top, _, _ = s.evaluate(target, s.empty_photometry(), config, ASOF)
    row = review.iloc[0]
    assert len(top) == 1
    assert row.selected
    assert not row.observing_eligible
    assert row.assessment_state == "not_assessed"
    assert row.trend == "not_assessed"
    assert row.history_state == "not_processed"
    assert "blue colour not established" not in row.reasons
    assert "rise not established" not in row.reasons


def test_replay_keeps_identifiers_cutoff_and_source_issues_without_network(config, tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    candidates, photometry, _, _ = s.demo_data(config, ASOF)
    original_id = "171264332352454737"
    photometry["origin_object_id"] = original_id
    candidates.to_csv(source / "candidate_audit.csv", index=False)
    photometry.to_csv(source / "combined_photometry.csv", index=False)
    pd.DataFrame([dict(object_key=candidates.object_key.iloc[0], state="queued", detail="saved request")]).to_csv(source / "atlas_status.csv", index=False)
    s.atomic_text(source / "original_draft.yaml", yaml.safe_dump({"prototype": {"search_end_mjd_utc": ASOF}}))
    s.json_file(source / "validation.json", {"metadata": "original_draft.yaml",
                "source_issues": [{"stage": "original run", "detail": "History cap reached"}]})
    loaded = s.replay_inputs(source)
    assert loaded[4] == ASOF
    assert set(loaded[1].origin_object_id) == {original_id}
    def blocked(*args, **kwargs):
        pytest.fail("Offline replay attempted a network call")
    monkeypatch.setattr(s.requests, "get", blocked)
    monkeypatch.setattr(s.requests, "post", blocked)
    result = s.main(["--mode", "replay", "--replay-run", str(source), "--config", str(ROOT / "config.yaml"),
                     "--output-root", str(tmp_path / "output"), "--cache-dir", str(tmp_path / "cache"), "--publish"])
    assert result == 2
    runs = list((tmp_path / "output").iterdir())
    validation = json.loads((runs[0] / "validation.json").read_text())
    assert validation["mode"] == "replay"
    assert not validation["collector_marker_written"]
    assert validation["source_issues"][0]["detail"] == "History cap reached"
    assert "trend_series" in validation["paths"]
    assert pd.read_csv(runs[0] / "atlas_status.csv").state.tolist() == ["queued"]


def test_explicit_replay_cutoff_accepts_iso_offsets_and_utc_z():
    expected = s.utc_cutoff("2026-12-09T13:38:37.497849Z")
    assert s.utc_cutoff("2026-12-09T13:38:37.497849+00:00") == expected
    assert s.utc_cutoff("2026-12-09T15:38:37.497849+02:00") == expected
    assert s.utc_cutoff("2026-12-09T13:38:37.497849") == expected


@pytest.mark.parametrize("missing_hour", [False, True])
def test_tns_lagging_base_is_bridged_by_daily_then_hourly_deltas(config, tmp_path, monkeypatch, missing_hour):
    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 9, 2, 30, tzinfo=timezone.utc)
    monkeypatch.setattr(s, "datetime", FrozenDatetime)
    monkeypatch.setenv("TNS_USER_NAME", "Test Scientist")
    visited = []
    header = '"name","ra","declination","discoverydate","discoverymag","name_prefix","type"\n'
    def response(url, **kwargs):
        visited.append(url)
        if url.endswith("tns_public_objects.csv.zip"):
            text = '2026-12-08 00:00:00\n' + header + '"2026one","10","20","2026-12-07 00:00:00","19","AT",""\n'
        elif url.endswith("20261208.csv.zip"):
            text = '2026-12-08 00:00:00 - 23:59:59\n' + header + '"2026one","10","20","2026-12-07 00:00:00","19","SN","SN Ia"\n'
        elif url.endswith("_01.csv.zip"):
            text = '2026-12-09 00:00:00 - 01:00:00\n'
        else:
            text = '2026-12-09 01:00:00 - 02:00:00\n' + header + '"2026two","30","40","2026-12-09 01:30:00","19","AT",""\n'
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("objects.csv", text)
        status = 404 if missing_hour and url.endswith("_02.csv.zip") else 200
        return s.SimpleNamespace(status_code=status, content=buffer.getvalue())
    monkeypatch.setattr(s.requests, "get", response)
    runtime = s.Runtime(config, tmp_path)
    table = s.download_tns(runtime, ROOT, ASOF)
    assert any("20261208.csv.zip" in v for v in visited)
    assert table.set_index("name").loc["2026one", "type"] == "SN Ia"
    assert bool(runtime.issues) is missing_hour
    assert ("2026two" in set(table.name)) is (not missing_hour)


def named_target(**extra):
    return pd.DataFrame([{**candidate("TNS:example", "LSST", 10., "2026example"), **extra}])


def test_two_independent_epochs_and_missing_colour_are_kept(config):
    data = lightcurve(ages=(2., .2), rate=.06)
    review, top, _, _ = s.evaluate(named_target(), data, config, ASOF)
    assert len(top) == 1 and review.trend.iloc[0] == "rising"
    assert review.rise_rate.iloc[0] == pytest.approx(.06)
    assert "colour_missing_kept" in review.review_flags.iloc[0]
    assert len(s.observing_top(review, config)) == 1


def test_clear_recent_fading_is_rejected_without_using_a_rate_fit(config, monkeypatch):
    def no_rate(*args):
        raise ValueError("No fit available")
    monkeypatch.setattr(s, "fit_series_rate", no_rate)
    review, top, _, _ = s.evaluate(named_target(), lightcurve(rate=-.2), config, ASOF)
    assert not len(top)
    assert review.trend.iloc[0] == "fading"
    assert "convincingly fading" in review.reasons.iloc[0]


def test_missing_rate_and_a_recent_plateau_stay_provisional(config, monkeypatch):
    def no_rate(*args):
        raise ValueError("No fit available")
    monkeypatch.setattr(s, "fit_series_rate", no_rate)
    review, top, _, _ = s.evaluate(named_target(), lightcurve(rate=0.), config, ASOF)
    assert len(top) == 1
    assert review.trend.iloc[0] == "flat"
    assert np.isnan(review.rise_rate.iloc[0])
    assert review.rise_score.iloc[0] == .5


def test_one_compatible_blue_colour_wins_over_other_red_colours(config):
    data = pd.concat([lightcurve(band="g"), lightcurve(band="r", offset=.1),
                      lightcurve(band="i", offset=-.8), lightcurve(band="z", offset=-1.6)])
    review, top, _, colours = s.evaluate(named_target(), data, config, ASOF)
    assert len(top) == 1
    assert colours.set_index("pair").loc["r-i", "colour"] > .8
    assert review.colour_state.iloc[0] == "measured_blue"


def test_colour_uncertainty_is_allowed_and_clear_red_is_rejected(config):
    for offset, expected in ((-.34, True), (-1., False)):
        data = pd.concat([lightcurve(band="g"), lightcurve(band="r", offset=offset)])
        review, _, _, _ = s.evaluate(named_target(), data, config, ASOF)
        assert bool(review.selected.iloc[0]) is expected


def test_rate_limit_uses_uncertainty_not_a_noisy_point_estimate(config, monkeypatch):
    original = s.fit_series_rate
    def uncertain_rate(group, cuts):
        fit = original(group, cuts)
        fit.update(rise_rate=.43, rise_rate_err=.10)
        return fit
    monkeypatch.setattr(s, "fit_series_rate", uncertain_rate)
    assert s.evaluate(named_target(), lightcurve(), config, ASOF)[0].selected.iloc[0]


def test_faint_initial_detection_can_be_rescued_by_new_atlas(config):
    old = lightcurve(ages=(20.,), rate=0., offset=4.)  # 23 mag, twenty days ago
    first, top, _, _ = s.evaluate(named_target(summary_mag=23.), old, config, ASOF)
    assert len(top) == 1
    assert not first.observing_eligible.iloc[0]
    atlas = lightcurve("ATLAS", "o", ages=(.2,), rate=0., offset=1.)  # 20 mag
    merged = s.clean_photometry(pd.concat([old, atlas]))
    final, _, _, _ = s.evaluate(named_target(summary_mag=23.), merged, config, ASOF)
    assert final.latest_mag.iloc[0] == pytest.approx(20.)
    assert final.latest_survey.iloc[0] == "ATLAS"
    assert final.observing_eligible.iloc[0]
    assert final.atlas_points.iloc[0] == 1


def test_newest_faint_detection_is_not_replaced_by_an_old_bright_peak(config):
    data = pd.concat([lightcurve("LSST", "g", ages=(2.,), rate=0., offset=-1.),
                      lightcurve("ATLAS", "o", ages=(.2,), rate=0., offset=2.2)])
    review, top, _, _ = s.evaluate(named_target(), data, config, ASOF)
    assert len(top) == 1  # retained for ATLAS/continued review
    assert review.latest_mag.iloc[0] == pytest.approx(21.2)
    assert not review.observing_eligible.iloc[0]
    assert not len(s.observing_top(review, config))


def test_exactly_21_mag_passes_final_brightness_cut(config):
    data = lightcurve(ages=(.2,), rate=0., offset=2.)
    review, _, _, _ = s.evaluate(named_target(), data, config, ASOF)
    assert review.observing_eligible.iloc[0]


def test_broker_summary_without_a_calibrated_epoch_is_provisional_only(config):
    review, top, _, _ = s.evaluate(named_target(summary_mag=18.), s.empty_photometry(), config, ASOF)
    assert len(top) == 1 and review.selected.iloc[0]
    assert review.brightness_state.iloc[0] == "broker_summary_unverified"
    assert not review.observing_eligible.iloc[0]


@pytest.mark.parametrize("label", ["QSO", "Blazar", "CV/Nova", "Nova", "YSO", "VS", "CV", "LPV", "RR Lyrae", "EB/EW"])
def test_ml_contaminants_above_half_are_removed(config, label):
    probability = json.dumps([dict(classifier_name="test_lc", classifier_version="v1", class_name=label, probability=.51)])
    review, top, _, _ = s.evaluate(named_target(ml_probabilities=probability), lightcurve(), config, ASOF)
    assert not len(top)
    assert review.ml_veto.iloc[0]
    assert label in review.ml_veto_detail.iloc[0]


@pytest.mark.parametrize("label", ["SN", "SN Ia", "SN IIb", "SNIIn", "SLSN", "SNIbc"])
def test_all_ml_sn_predictions_stay(config, label):
    probability = json.dumps([dict(classifier_name="test_lc", classifier_version="v1", class_name=label, probability=.99)])
    review, top, _, _ = s.evaluate(named_target(ml_probabilities=probability), lightcurve(), config, ASOF)
    assert len(top) == 1 and not review.ml_veto.iloc[0]


def test_half_probability_and_missing_classifier_are_not_vetoes(config):
    for records in ([], [dict(classifier_name="model", class_name="AGN", probability=.5)],
                    [dict(class_name="AGN", probability=.99)]):
        review, top, _, _ = s.evaluate(named_target(ml_probabilities=json.dumps(records)), lightcurve(), config, ASOF)
        assert len(top) == 1 and not review.ml_veto.iloc[0]


def test_tns_classified_sn_is_excluded_even_when_ml_sn_predictions_are_allowed(config):
    probability = json.dumps([dict(classifier_name="model", class_name="SN Ia", probability=.99)])
    review, top, _, _ = s.evaluate(named_target(tns_prefix="SN", tns_type="SN Ia", ml_probabilities=probability), lightcurve(), config, ASOF)
    assert not len(top)
    assert "spectroscopically classified SN" in review.reasons.iloc[0]


def test_tde_bonus_only_exists_if_a_model_actually_supplies_tde_probability(config):
    base = s.evaluate(named_target(), lightcurve(), config, ASOF)[0].combined_score.iloc[0]
    probability = json.dumps([dict(classifier_name="new_model", classifier_version="v2", class_name="TDE", probability=.8)])
    review, _, _, _ = s.evaluate(named_target(ml_probabilities=probability), lightcurve(), config, ASOF)
    assert review.ml_tde_class_available.iloc[0]
    assert review.combined_score.iloc[0] == pytest.approx(base + config["ranking"]["tde_bonus"] * .8)


def test_nested_ml_payload_preserves_model_version_and_caches(config, tmp_path, monkeypatch):
    payload = [{"classifier_name": "lc_classifier", "classifier_version": "test_v1",
                "probabilities": [{"class_name": "SN Ia", "probability": .8}, {"class_name": "AGN", "probability": .1}]}]
    calls = []
    def get(url, **kwargs):
        calls.append(url)
        return s.SimpleNamespace(status_code=200, json=lambda: payload)
    monkeypatch.setattr(s.requests, "get", get)
    target = named_target(native_keys="ZTF:ZTF26example")
    review, _, _, _ = s.evaluate(target, lightcurve(), config, ASOF)
    runtime = s.Runtime(config, tmp_path)
    enriched, probabilities, _ = s.fetch_ml(target, review, runtime)
    assert set(probabilities.classifier_version) == {"test_v1"}
    assert len(probabilities) == 2
    assert s.evaluate(enriched, lightcurve(), config, ASOF)[0].selected.iloc[0]
    s.fetch_ml(target, review, runtime)
    assert len(calls) == 1


def test_discovery_is_20_days_to_23_mag_without_an_early_21_mag_cut(config):
    namespace = s.search_namespace(config)
    assert namespace.lookback_days == 20.
    for survey in ("ZTF", "LSST"):
        query = s.build_lasair_query(survey, namespace, ASOF)
        if survey == "ZTF":
            assert "objects.gmag <= 23.000000" in query["conditions"]
            assert "objects.gmag <= 21.000000" not in query["conditions"]
        else:
            assert f"{10**((31.4-23)/2.5):.8f}" in query["conditions"]


def test_history_queue_gives_both_surveys_a_turn_and_rotates(config, tmp_path):
    rows = [candidate(f"ZTF:{i}", "ZTF", 10. + i, f"2026z{i}") for i in range(20)]
    rows += [candidate(f"LSST:{i}", "LSST", 50. + i, f"2026l{i}") for i in range(4)]
    config["discovery"]["max_history_targets"] = 4
    runtime = s.Runtime(config, tmp_path)
    first, _ = s.fair_history_seeds(pd.DataFrame(rows), config, runtime)
    assert first.survey.value_counts().to_dict() == {"LSST": 2, "ZTF": 2}
    s.json_file(tmp_path / "history_progress.json", {key: {"last_attempt": s.time.time()} for key in first.object_key})
    second, _ = s.fair_history_seeds(pd.DataFrame(rows), config, runtime)
    assert not set(first.object_key).intersection(second.object_key)


def test_query_keeps_completed_pages_after_later_rate_limit(tmp_path, monkeypatch):
    client = s.LasairClient("ZTF", token="dummy_for_test", cache_dir=tmp_path)
    def request(method, parameters):
        if parameters["offset"]:
            raise s.BudgetExceeded("try later", 3600)
        return [{"object_id": "one"}, {"object_id": "two"}]
    monkeypatch.setattr(client, "request", request)
    rows, status = client.query_pages("x", "objects", "x > 0", page_size=2, max_rows=6)
    assert len(rows) == 2
    assert status["possibly_truncated"] and "try later" in status["page_error"]


def test_tns_quota_headers_defer_the_next_request_without_another_http_call(tmp_path, monkeypatch):
    for key, value in {"TNS_BOT_ID": "123", "TNS_BOT_NAME": "test_bot", "TNS_API_KEY": "dummy_for_test"}.items():
        monkeypatch.setenv(key, value)
    calls = []
    def post(*args, **kwargs):
        calls.append(1)
        return s.SimpleNamespace(status_code=200, ok=True,
            headers={"x-rate-limit-remaining": "0", "x-rate-limit-reset": "1800"},
            json=lambda: {"id_code": 200, "data": {"objname": "2026one", "photometry": []}})
    monkeypatch.setattr(s.requests, "post", post)
    assert s.tns_object("2026one", tmp_path)["objname"] == "2026one"
    with pytest.raises(s.BudgetExceeded, match="quota reset"):
        s.tns_object("2026two", tmp_path)
    assert len(calls) == 1


def test_supplied_known_tdes_are_matched_by_position_and_tns_type(config, tmp_path):
    pd.DataFrame([dict(tns_name="other_id", ra=10., dec=0.)]).to_csv(tmp_path / "known.csv", index=False)
    config["context"]["known_tde_file"] = "known.csv"
    target = named_target(tns_name="2026different")
    result = s.add_context(target, config, tmp_path)
    assert result.known_tde_match.iloc[0]
    assert result.known_tde_status.iloc[0] == "positional_match"
    target.ra = 20.
    target.tns_type = "TDE"
    assert s.add_context(target, config, tmp_path).known_tde_status.iloc[0] == "TNS_reported_TDE_type"


def test_pending_atlas_is_not_duplicated_after_the_refresh_interval(config, tmp_path, monkeypatch):
    target = named_target()
    s.json_file(tmp_path / "atlas_jobs.json", {"old": {"request": {"ra": 10., "dec": 0., "mjd_max": ASOF - 3.},
                "task_url": "https://fallingstar-data.com/forcedphot/queue/1/"}})
    class PendingAtlas:
        def __init__(self, **kwargs):
            pass
        def submit(self, *args):
            pytest.fail("Pending ATLAS job was duplicated")
        def download_if_ready(self, *args):
            return None
    monkeypatch.setenv("ATLAS_TOKEN", "dummy_for_test")
    monkeypatch.setattr(s, "AtlasClient", PendingAtlas)
    _, status = s.atlas_histories(target, target, s.Runtime(config, tmp_path), ASOF, submit=True)
    assert "reusing_existing_request" in set(status.state)


def test_atlas_only_refresh_rescues_brightness_without_other_services(config, tmp_path, monkeypatch):
    config['ml']['enabled'] = False
    config['selector']['repo'] = 'https://github.com/SaraFaris452/trig_tde_sara_v1'
    config_path = tmp_path / 'atlas_only.yaml'
    config_path.write_text(yaml.safe_dump(config))
    monkeypatch.setattr(s.Time, 'now', classmethod(lambda cls: cls(ASOF, format='mjd')))
    source = tmp_path / "old_run"
    source.mkdir()
    named_target().to_csv(source / "candidate_audit.csv", index=False)
    lightcurve(ages=(20.,), rate=0., offset=4.).to_csv(source / "combined_photometry.csv", index=False)
    s.json_file(source / "validation.json", {"source_issues": []})
    def forbidden(*args, **kwargs):
        pytest.fail("ATLAS-only refresh called another service")
    monkeypatch.setattr(s, "live_data", forbidden)
    monkeypatch.setattr(s.requests, "get", forbidden)
    monkeypatch.setattr(s.requests, "post", forbidden)
    def atlas(candidates, top, runtime, as_of, submit=False, collect=True):
        assert not submit and collect
        return lightcurve("ATLAS", "o", ages=(.1,), rate=0., offset=1.), pd.DataFrame([dict(object_key="TNS:example", state="collected", detail="test")])
    monkeypatch.setattr(s, "atlas_histories", atlas)
    result = s.main(["--mode", "live", "--refresh-run", str(source), "--as-of", s.Time(ASOF, format="mjd").isot,
                     "--config", str(config_path), "--env-file", str(tmp_path / "absent.env"),
                     "--output-root", str(tmp_path / "output"), "--cache-dir", str(tmp_path / "cache")])
    assert result == 0
    run = next((tmp_path / "output").iterdir())
    validation = json.loads((run / "validation.json").read_text())
    assert validation["targets"] == 1
    assert validation["selection_summary"]["provisional_candidates"] == 1
    observing = pd.read_csv(run / "observing_candidates.csv")
    assert observing.latest_mag.iloc[0] == pytest.approx(20.)
    assert observing.latest_survey.iloc[0] == "ATLAS"
    assert validation["collector_marker_written"]
    assert validation["metadata"].endswith("_meta.yaml")
    assert not validation["publication_checks_passed"]


def test_live_retrieval_retains_successes_and_defers_only_the_limited_survey(config, tmp_path, monkeypatch):
    config['ml']['enabled'] = False
    config["tns"]["photometry"] = False
    config["discovery"]["tns_seeds"] = False
    cached, calls = {}, []
    monkeypatch.setattr(s, "download_tns", lambda *args: pd.DataFrame())
    class Broker:
        def __init__(self, survey, runtime):
            self.survey, self.calls, self.audit = survey, 0, []
        def query_pages(self, **query):
            if query["conditions"].startswith("("):
                return [], {"possibly_truncated": False}
            survey = self.survey
            row = dict(object_id="171234567891234567" if survey == "LSST" else "ZTF26example", ra=10. if survey == "LSST" else 20., dec=0.,
                       n_alerts=2, sherlock="NT", sep_arcsec=.1, tns_name="2026one" if survey == "LSST" else "2026two")
            if survey == "LSST":
                row.update(first_native=ASOF - 2., last_native=ASOF - .2, latest_flux_njy=100000.)
            else:
                row.update(first_native=ASOF - 2. + 2400000.5, last_native=ASOF - .2 + 2400000.5, g_summary_mag=19., r_summary_mag=19.2)
            return [row], {"possibly_truncated": False}
        def cached_object(self, oid, last_mjd):
            return cached.get(self.survey), self.survey in cached
        def object(self, oid, refresh=False):
            calls.append(self.survey)
            self.calls += 1
            if self.survey == "ZTF" and calls.count("ZTF") == 1:
                raise s.BudgetExceeded("ZTF rate limited", 3600)
            if self.survey == "LSST":
                payload = {"diaObjectId": oid, "diaSourcesList": [dict(band="g", midpointMjdTai=ASOF-age,
                            psfFlux=100000.-age*1000, psfFluxErr=1000., diaSourceId=i, reliability=.99) for i, age in enumerate((2., .2))]}
            else:
                payload = {"objectId": oid, "candidates": [dict(fid=1, jd=ASOF-age+2400000.5,
                           magpsf=19.+age*.03, sigmapsf=.03, isdiffpos="t", candid=i, drb=.99) for i, age in enumerate((2., .2))]}
            cached[self.survey] = payload
            return payload
    monkeypatch.setattr(s, "BoundedLasair", Broker)
    monkeypatch.setattr(s, "prefetch_ztf_batches", lambda *args: True)
    runtime = s.Runtime(config, tmp_path)
    first, photometry, histories, _ = s.live_data(config, ROOT, runtime, ASOF)
    assert len(first) == 2
    assert set(photometry.survey) == {"LSST"}
    assert "deferred" in set(histories.status)
    assert len([x for x in runtime.issues if "history retrieval" in x["stage"]]) == 1
    second_runtime = s.Runtime(config, tmp_path)
    _, photometry, histories, _ = s.live_data(config, ROOT, second_runtime, ASOF)
    assert set(photometry.survey) == {"LSST", "ZTF"}
    assert "cached" in set(histories.status)
    assert calls.count("LSST") == 1
    assert calls.count("ZTF") == 2


def test_successful_broker_history_survives_an_hour_and_new_alert_invalidates_it(config, tmp_path, monkeypatch):
    monkeypatch.setenv("LASAIR_ZTF_TOKEN", "dummy_for_test")
    client = s.BoundedLasair("ZTF", s.Runtime(config, tmp_path))
    calls = []
    def post(*args, **kwargs):
        calls.append(1)
        return s.SimpleNamespace(status_code=200, ok=True, json=lambda: {"objectId": "ZTF26example", "candidates": []})
    monkeypatch.setattr(client.session, "post", post)
    client.object("ZTF26example")
    path = next(client.cache.glob("*.json"))
    old_time = s.time.time() - 3700
    s.os.utime(path, (old_time, old_time))
    payload, fresh = client.cached_object("ZTF26example", ASOF)
    assert fresh and payload["objectId"] == "ZTF26example"
    assert len(calls) == 1
    _, fresh = client.cached_object("ZTF26example", float(s.Time.now().mjd) + .1)
    assert not fresh


def test_malformed_missing_ml_is_kept_and_exportable(config, tmp_path):
    review, top, bins, colours = s.evaluate(named_target(ml_probabilities="not available"), lightcurve(), config, ASOF)
    assert len(top) == 1
    output = s.export_run(tmp_path, review, top, bins, lightcurve(), colours, pd.DataFrame(), pd.DataFrame(), pd.DataFrame(),
                          config, s.Runtime(config, tmp_path / "cache"), datetime.now(timezone.utc), "replay", ASOF)
    assert output["targets"] == 1 and not output["target_schema_issues"]


def test_2022ucg_real_colour_regression_is_strongly_red(config):
    colours = [dict(survey='ZTF', pair='g-r', colour=.6935997009277344, error=.14820255325921722,
                    limit=.3, mjd=ASOF-.69, dt=.9965),
               dict(survey='ZTF', pair='r-i', colour=.2769012451171875, error=.1409153534941327,
                    limit=.2, mjd=ASOF-1.66, dt=.9487)]
    result=s.colour_evidence(colours,config,ASOF)
    assert result['colour_rejected']
    assert not result['measured_blue']
    assert result['colour_state']=='red'


def test_mildly_red_flat_source_is_kept_below_a_blue_riser(config):
    blue=named_target(); red=named_target()
    red['object_key']='TNS:mild_red';red['tns_name']='2026mildred';red['ra']=20.
    rising=pd.concat([lightcurve(band='g'),lightcurve(band='r',offset=.2)])
    flat=pd.concat([lightcurve(band='g',rate=0.,key='TNS:mild_red'),
                    lightcurve(band='r',rate=0.,offset=-.4,key='TNS:mild_red')])
    review,top,_,_=s.evaluate(pd.concat([blue,red],ignore_index=True),pd.concat([rising,flat]),config,ASOF)
    assert review.selected.all()
    assert top.object_key.iloc[0]=='TNS:example'
    assert review.set_index('object_key').loc['TNS:mild_red','colour_state']=='uncertain'


def test_curved_rise_is_not_selected_or_ranked_by_chi_square(config):
    data=pd.concat([curved_lightcurve((5.5,3.,.2),error_mag=.001),
                    curved_lightcurve((5.5,3.,.2),error_mag=.001).assign(band='r',series_id='LSST:r:a')])
    outputs=[]
    for threshold in [.001,1e20]:
        config['cuts']['max_reduced_chi2']=threshold
        review,_,_,_=s.evaluate(named_target(),data,config,ASOF)
        outputs.append(review.iloc[0])
    assert all(row.selected and row.trend=='rising' for row in outputs)
    assert outputs[0].ranking_tier==outputs[1].ranking_tier==0
    assert outputs[0].combined_score==pytest.approx(outputs[1].combined_score)


def test_long_rise_is_a_bonus_not_a_duration_cut(config):
    data=pd.concat([lightcurve(band='g',ages=(22.,18.,14.,10.,6.,2.,.2),rate=.03),
                    lightcurve(band='r',ages=(22.,18.,14.,10.,6.,2.,.2),rate=.03,offset=.2)])
    review,_,_,_=s.evaluate(named_target(),data,config,ASOF)
    assert review.selected.iloc[0]
    assert review.long_rise_supported.iloc[0]
    assert review.rise_baseline_days.iloc[0]>15
    assert review.long_rise_bonus.iloc[0]==config['ranking']['long_rise_bonus']
    short=s.evaluate(named_target(),pd.concat([lightcurve(band='g'),lightcurve(band='r',offset=.2)]),config,ASOF)[0]
    assert short.selected.iloc[0] and not short.long_rise_supported.iloc[0]


def test_old_discovery_date_alone_does_not_earn_a_long_rise_bonus(config):
    data=lightcurve(ages=(26.,22.,18.,14.,10.,6.,2.,.2),rate=0.)
    bins=s.nightly_bins(data,config,ASOF)
    assert not s.long_rise_evidence(bins,config,ASOF)['long_rise_supported']


def test_atlas_top10_enrichment_keeps_other_candidates_and_top30(config):
    candidates,phot,status,_=s.demo_data(config,ASOF)
    before,top,_,_=s.evaluate(candidates,phot,config,ASOF,status)
    atlas_keys=top.object_key.head(10).tolist()
    extra=pd.concat([lightcurve('ATLAS','o',ages=(2.,.1),rate=.02,key=key) for key in atlas_keys])
    after,ranked,_,_=s.evaluate(candidates,s.clean_photometry(pd.concat([phot,extra])),config,ASOF,status)
    rest=set(before.loc[before.selected,'object_key'])-set(atlas_keys)
    assert rest<=set(after.loc[after.selected,'object_key'])
    assert len(ranked)==30
    assert len(s.observing_top(after,config))==30
    assert len(set(ranked.object_key)-set(atlas_keys))>=20


def test_unprocessed_objects_are_pending_not_given_fake_measured_ranks(config):
    review,top,_,_=s.evaluate(named_target(),s.empty_photometry(),config,ASOF)
    assert top.selected.iloc[0]
    assert top.rank_state.iloc[0]=='pending_history'
    assert pd.isna(top['rank'].iloc[0])
    assert top.merit.iloc[0]==0.


def test_missing_ml_is_kept_but_never_requested_is_marked_pending(config):
    data=lightcurve()
    pending=s.evaluate(named_target(ml_status='not_requested'),data,config,ASOF)[0]
    missing=s.evaluate(named_target(ml_status='no_classifications'),data,config,ASOF)[0]
    assert pending.selected.iloc[0] and missing.selected.iloc[0]
    assert pending.observing_eligible.iloc[0]
    assert 'ML_lookup_pending_kept' in pending.review_flags.iloc[0]
    assert missing.observing_eligible.iloc[0]


def test_reported_only_discovery_prefilters_tns_before_row_cap(config):
    namespace=s.search_namespace(config)
    lsst=s.build_lasair_query('LSST',namespace,ASOF)
    ztf=s.build_lasair_query('ZTF',namespace,ASOF)
    assert "objects.tns_name IS NOT NULL" in lsst['conditions']
    assert 'crossmatch_tns' in ztf['tables']
    assert "crossmatch_tns.tns_name IS NOT NULL" in ztf['conditions']
    assert 'crossmatch_tns' not in s.counterpart_query('ZTF',named_target(),config,ASOF)['tables']


def test_ml_rejection_fetches_replacements_without_resurrecting_contaminants(config,tmp_path,monkeypatch):
    candidates,phot,histories,_=s.demo_data(config,ASOF)
    first=s.evaluate(candidates,phot,config,ASOF,histories)[1]
    bad=set(first.object_key.head(2))
    candidates['ml_status']='not_requested';candidates['ml_probabilities']='[]'
    called=[]
    def classify(candidates,review,runtime,requested_keys=None,deadline=None):
        result=candidates.copy();called.extend(requested_keys)
        for index,row in result.iterrows():
            if row.object_key in requested_keys:
                label='QSO' if row.object_key in bad else 'SN Ia'
                result.loc[index,'ml_status']='available'
                result.loc[index,'ml_probabilities']=json.dumps([dict(classifier_name='test',class_name=label,probability=.99)])
        return result,pd.DataFrame(),pd.DataFrame()
    monkeypatch.setattr(s,'fetch_ml',classify)
    _,review,_,_,_,_,_=s.screen_shortlist_ml(candidates,phot,histories,s.Runtime(config,tmp_path),ASOF)
    final=s.observing_top(review,config)
    assert len(final)==30
    assert not set(final.object_key)&bad
    assert final.ml_status.eq('available').all()
    assert len(set(called))>=32
    assert review.set_index('object_key').loc[list(bad),'ml_veto'].all()


def test_reliable_red_g_r_cannot_be_hidden_by_a_blue_r_i(config):
    colours=[dict(survey='ZTF',pair='g-r',colour=.69,error=.10,limit=.3,mjd=ASOF-.2,dt=.1),
             dict(survey='ZTF',pair='r-i',colour=.19,error=.08,limit=.2,mjd=ASOF-.2,dt=.1)]
    result=s.colour_evidence(colours,config,ASOF)
    assert result['rank_colour_pair']=='g-r'
    assert result['colour_rejected']
    assert result['colour_state']=='red'


def test_noisy_colour_stays_uncertain_instead_of_becoming_blue(config):
    colours=[dict(survey='ZTF',pair='g-r',colour=.1,error=.4,limit=.3,mjd=ASOF-.2,dt=.1)]
    result=s.colour_evidence(colours,config,ASOF)
    assert not result['colour_rejected']
    assert not result['measured_blue']
    assert result['colour_state']=='uncertain'


def test_alerce_lsst_adapter_preserves_native_njy_tai_flags_and_visit_dedup(config):
    record=dict(band=1,band_map={'1':'g'},mjd=ASOF,psfFlux=10000.,psfFluxErr=100.,
                measurement_id=171234567891234567,visit=100,reliability=.9)
    data=s.parse_alerce_lsst({'detections':[record],'forced_photometry':[record]},'TNS:example')
    assert data.flux_ujy.iloc[0]==10.
    assert (ASOF-data.mjd.iloc[0])*86400==pytest.approx(37.,abs=1e-5)
    assert data.measurement_id.iloc[0]=='171234567891234567'
    assert len(s.clean_photometry(data))==1
    bad=s.parse_alerce_lsst({'detections':[{**record,'psfFlux_flag':True}]},'TNS:example')
    assert bad.quality_bad.iloc[0]


def test_alerce_fetch_covers_more_than_60_eligible_objects_and_reuses_cache(config,tmp_path,monkeypatch):
    config['alerce'].update(enabled=True,workers=2,min_interval_seconds=.001)
    candidates=[];native=[];aliases={};calls=[]
    for i in range(70):
        key=f'ZTF:ZTF26unit{i}'
        row=candidate(key,'ZTF',10.+i*.01,f'2026unit{i}')
        row.update(object_id=f'ZTF26unit{i}',native_keys=key)
        candidates.append(row);native.append(row);aliases[key]=key
    def get(url,**kwargs):
        calls.append(url)
        points=[dict(fid=1,mjd=ASOF-age,magpsf=19.+.03*age,sigmapsf=.03,isdiffpos=1,drb=.99,candid=i) for i,age in enumerate((2.,.2))]
        return s.SimpleNamespace(status_code=200,json=lambda:{'detections':points,'non_detections':[]})
    monkeypatch.setattr(s.requests,'get',get)
    runtime=s.Runtime(config,tmp_path)
    phot,status,complete=s.alerce_histories(pd.DataFrame(native),pd.DataFrame(candidates),aliases,runtime,ASOF)
    assert len(complete)==70 and len(status)==70
    assert phot.object_key.nunique()==70
    assert len(calls)==70
    s.alerce_histories(pd.DataFrame(native),pd.DataFrame(candidates),aliases,runtime,ASOF)
    assert len(calls)==70


def test_ztf_batch_histories_cache_each_object_with_one_http_request(config,tmp_path,monkeypatch):
    monkeypatch.setenv('LASAIR_ZTF_TOKEN','dummy_for_test')
    runtime=s.Runtime(config,tmp_path)
    client=s.BoundedLasair('ZTF',runtime)
    native=[];aliases={};keys=set()
    for i in range(10):
        key=f'ZTF:ZTF26unit{i}';native.append(dict(object_key=key,object_id=f'ZTF26unit{i}',survey='ZTF',last_mjd=ASOF))
        aliases[key]=key;keys.add(key)
    requests=[]
    def request(method,parameters,refresh=False):
        requests.append((method,parameters))
        return [dict(objectId=oid,candidates=[]) for oid in parameters['objectIds'].split(',')]
    monkeypatch.setattr(client,'request',request)
    assert s.prefetch_ztf_batches(pd.DataFrame(native),aliases,keys,set(),client,runtime)
    assert len(requests)==1 and requests[0][0]=='objects'
    assert all(client.cached_object(row['object_id'],ASOF)[1] for row in native)


def test_final_ranked_csv_keeps30_while_only10_receive_atlas(config,tmp_path):
    candidates,phot,histories,reports=s.demo_data(config,ASOF)
    review,top,bins,colours=s.evaluate(candidates,phot,config,ASOF,histories)
    result=s.export_run(tmp_path,review,top,bins,phot,colours,reports,histories,pd.DataFrame(),config,
                        s.Runtime(config,tmp_path/'cache'),datetime.now(timezone.utc),'demo',ASOF)
    ranked=pd.read_csv(tmp_path/result['paths']['ranked_candidates'])
    pre=pd.read_csv(tmp_path/result['paths']['pre_atlas_ranked_candidates'])
    assert len(ranked)==30 and len(pre)==30
    assert config['atlas']['top_n']==10
    assert not result['selection_summary']['atlas_results_incorporated']


def test_observing_csv_ranks_are_contiguous_after_brightness_filter(config):
    candidates,phot,histories,_=s.demo_data(config,ASOF)
    review,_,_,_=s.evaluate(candidates,phot,config,ASOF,histories)
    first=s.ranked_provisional(review).index[0]
    review.loc[first,'observing_eligible']=False
    result=s.observing_top(review,config)
    assert result['rank'].tolist()==list(range(1,31))
    assert result['provisional_rank'].iloc[0]==2
    assert review.loc[first,'rank']==1


def test_known_tde_with_ml_agn_is_retained_and_probabilities_are_saved(config,tmp_path):
    probabilities=[dict(classifier_name='stamp_model',classifier_version='201',class_name='AGN',probability=.77)]
    candidates=named_target(known_tde_match=True,ml_status='available',ml_probabilities=json.dumps(probabilities))
    phot=lightcurve()
    review,top,bins,colours=s.evaluate(candidates,phot,config,ASOF)
    assert review.selected.iloc[0] and review.observing_eligible.iloc[0]
    assert not review.ml_veto.iloc[0]
    assert review.classification_conflict.iloc[0]==''
    result=s.export_run(tmp_path,review,top,bins,phot,colours,pd.DataFrame(),pd.DataFrame(),pd.DataFrame(),config,
                        s.Runtime(config,tmp_path/'cache'),datetime.now(timezone.utc),'replay',ASOF,
                        ml_probabilities=pd.DataFrame())
    conflicts=pd.read_csv(tmp_path/result['paths']['classification_conflicts'])
    saved=pd.read_csv(tmp_path/result['paths']['ml_probabilities'])
    assert len(conflicts)==0 and saved.probability.iloc[0]==.77


@pytest.mark.parametrize('classification',['CV','CV/Nova','Nova','YSO','Variable Star','LBV','Impostor-SN','QSO','BL Lac'])
def test_authoritative_tns_contaminants_are_removed_even_if_ml_is_missing(config,classification):
    candidates=named_target(tns_prefix='AT',tns_type=classification,ml_status='no_classifications')
    review,_,_,_=s.evaluate(candidates,lightcurve(),config,ASOF)
    assert not review.selected.iloc[0]
    assert 'TNS classification' in review.reasons.iloc[0] or 'known AGN' in review.reasons.iloc[0]


def test_weak_consistent_brightening_is_possible_rise_and_ranks_above_flat(config):
    weak=named_target()
    flat=named_target();flat['object_key']='TNS:flat_control';flat['tns_name']='2026flatcontrol'
    parts=[lightcurve(band='g',ages=(2.,.2),rate=.02),lightcurve(band='r',ages=(2.,.2),rate=.02,offset=.2),
           lightcurve(band='g',ages=(2.,.2),rate=0.,key='TNS:flat_control'),
           lightcurve(band='r',ages=(2.,.2),rate=0.,offset=.2,key='TNS:flat_control')]
    review,top,_,_=s.evaluate(pd.concat([weak,flat]),pd.concat(parts),config,ASOF)
    assert review.set_index('object_key').loc['TNS:example','trend']=='possible_rise'
    assert review.selected.all() and top.object_key.iloc[0]=='TNS:example'


def test_red_possible_rise_cannot_bypass_a_measured_blue_flat_source(config):
    """The AT2026aiwq failure: rise category cannot override measured redness."""
    red = named_target()
    blue = named_target(); blue['object_key'] = 'TNS:blue_flat'; blue['tns_name'] = '2026blueflat'
    red_data = pd.concat([lightcurve(band='r', ages=(5.5, 3., .2), rate=.08),
                          lightcurve(band='i', ages=(5.5, 3., .2), rate=.08, offset=-.62469)])
    red_data['magerr'] = .165
    red_data['fluxerr_ujy'] = red_data.flux_ujy * np.log(10) / 2.5 * .165
    blue_data = pd.concat([lightcurve(band='g', rate=0., key='TNS:blue_flat'),
                           lightcurve(band='r', rate=0., key='TNS:blue_flat', offset=.1)])
    review, top, _, _ = s.evaluate(pd.concat([red, blue]), pd.concat([red_data, blue_data]), config, ASOF)
    states = review.set_index('object_key')
    assert review.selected.all()
    assert states.loc['TNS:example', 'trend'] in {'rising', 'possible_rise'}
    assert not states.loc['TNS:example', 'measured_blue']
    assert states.loc['TNS:blue_flat', 'trend'] == 'flat'
    assert states.loc['TNS:blue_flat', 'measured_blue']
    assert top.object_key.iloc[0] == 'TNS:blue_flat'


def test_blue_rises_at_point03_and_point3_have_equal_rate_priority(config):
    scores = []
    for rate in (.03, .3):
        data = pd.concat([lightcurve(band='g', ages=(5.5, 3., .2), rate=rate),
                          lightcurve(band='r', ages=(5.5, 3., .2), rate=rate, offset=.2)])
        review = s.evaluate(named_target(), data, config, ASOF)[0]
        assert review.selected.iloc[0] and review.trend.iloc[0] == 'rising'
        assert review.rise_rate.iloc[0] == pytest.approx(rate)
        scores.append(review.combined_score.iloc[0])
    assert scores[0] == pytest.approx(scores[1])


def test_blue_riser_at_gr_point15_keeps_priority_over_blue_flat(config):
    rising = named_target()
    flat = named_target(); flat['object_key'] = 'TNS:flat_control'; flat['tns_name'] = '2026flatcontrol'
    data = pd.concat([lightcurve(band='g', offset=.15), lightcurve(band='r'),
                      lightcurve(band='g', rate=0., key='TNS:flat_control'),
                      lightcurve(band='r', rate=0., offset=.3, key='TNS:flat_control')])
    review, top, _, _ = s.evaluate(pd.concat([rising, flat]), data, config, ASOF)
    target = review.set_index('object_key').loc['TNS:example']
    assert target.selected and target.measured_blue and target.trend == 'rising'
    assert target.rank_colour_value == pytest.approx(.15)
    assert top.object_key.iloc[0] == 'TNS:example'


def test_tight_blue_preference_never_changes_the_red_rejection(config):
    # Nominally red but too uncertain for the established hard veto.
    colours = [dict(survey='ZTF', pair='g-r', colour=.65, error=.2,
                    limit=.3, mjd=ASOF-.2, dt=.1)]
    for preference in (.3, .2, .1):
        config['ranking']['blue_preference']['g-r'] = preference
        evidence = s.colour_evidence(colours, config, ASOF)
        assert not evidence['colour_rejected']
        assert evidence['rank_colour_limit'] == preference
    colours[0]['colour'] = .15
    config['ranking']['blue_preference']['g-r'] = .1
    strict = s.colour_evidence(colours, config, ASOF)
    config['ranking']['blue_preference']['g-r'] = .2
    broad = s.colour_evidence(colours, config, ASOF)
    assert not strict['measured_blue'] and broad['measured_blue']
    assert not strict['colour_rejected'] and not broad['colour_rejected']


@pytest.mark.parametrize('survey',['LSST','ZTF'])
@pytest.mark.parametrize('label',['AGN','SN','NT','Unknown','Unclassified'])
def test_ml_agn_sn_nt_and_unknown_are_kept_in_both_surveys(config,survey,label):
    record=dict(classifier_name='model',classifier_version='1',class_name=label,probability=.99,survey=survey)
    review,_,_,_=s.evaluate(named_target(ml_status='available',ml_probabilities=json.dumps([record])),lightcurve(survey=survey),config,ASOF)
    assert review.selected.iloc[0] and review.observing_eligible.iloc[0]
    assert not review.ml_veto.iloc[0]


@pytest.mark.parametrize('survey',['LSST','ZTF'])
def test_ml_vs_above_half_is_rejected_in_both_surveys(config,survey):
    record=dict(classifier_name='model',class_name='VS',probability=.8,survey=survey)
    review,_,_,_=s.evaluate(named_target(ml_probabilities=json.dumps([record])),lightcurve(survey=survey),config,ASOF)
    assert not review.selected.iloc[0] and review.ml_veto.iloc[0]


def test_no_tde_class_in_lsst_is_neutral_and_tde_bonus_is_tiny(config):
    base=s.evaluate(named_target(),lightcurve(),config,ASOF)[0].combined_score.iloc[0]
    agn=json.dumps([dict(classifier_name='stamp_classifier_rubin_beta',classifier_version='201',class_name='AGN',probability=.99,survey='LSST')])
    result=s.evaluate(named_target(ml_probabilities=agn),lightcurve(),config,ASOF)[0]
    assert result.selected.iloc[0] and result.combined_score.iloc[0]==pytest.approx(base)
    tde=json.dumps([dict(classifier_name='lc_classifier_BHRF_forced_phot',classifier_version='2.1.0',class_name='TDE',probability=.8,survey='ZTF')])
    result=s.evaluate(named_target(ml_probabilities=tde),lightcurve(),config,ASOF)[0]
    assert result.combined_score.iloc[0]-base==pytest.approx(.008)


def test_preferred_models_ignore_obsolete_versions_and_conditional_branches(config):
    records=[dict(classifier_name='lc_classifier_BHRF_forced_phot',classifier_version='2.1.0',class_name='AGN',probability=.9,survey='ZTF'),
             dict(classifier_name='lc_classifier_BHRF_forced_phot',classifier_version='2.0.0',class_name='QSO',probability=.99,survey='ZTF'),
             dict(classifier_name='lc_classifier_BHRF_forced_phot_transient',classifier_version='2.1.0',class_name='TDE',probability=.99,survey='ZTF')]
    result=s.ml_assessment(dict(ml_probabilities=json.dumps(records)),config)
    assert not result['ml_veto'] and not result['ml_tde_class_available']
    assert result['ml_record_count']==1


def test_ea_ep_annotations_cannot_change_this_selectors_ranking(config):
    base=s.evaluate(named_target(),lightcurve(),config,ASOF)[0].combined_score.iloc[0]
    config['ranking'].update(ea_bonus=.9,ep_bonus=.9)
    result=s.evaluate(named_target(ea_match=True,ep_match=True),lightcurve(),config,ASOF)[0]
    assert result.combined_score.iloc[0]==pytest.approx(base)


def test_expired_ml_budget_cannot_empty_an_otherwise_valid_target_list(config,tmp_path,monkeypatch):
    candidates,phot,histories,reports=s.demo_data(config,ASOF)
    candidates['ml_status']='not_requested';candidates['ml_probabilities']='[]'
    runtime=s.Runtime(config,tmp_path/'cache')
    runtime.started-=config['runtime']['max_runtime_seconds']+1
    monkeypatch.setattr(s,'fetch_ml',lambda *a,**k:pytest.fail('Expired run tried an ML network stage'))
    _,review,top,bins,colours,_,_=s.screen_shortlist_ml(candidates,phot,histories,runtime,ASOF)
    assert len(s.observing_top(review,config))==30
    assert any(issue['stage']=='ML coverage' for issue in runtime.issues)
    output=s.export_run(tmp_path,review,top,bins,phot,colours,reports,histories,pd.DataFrame(),config,runtime,
                        datetime.now(timezone.utc),'live',ASOF)
    assert output['targets']==30 and not output['target_schema_issues']
    assert not output['collector_marker_written']


@pytest.mark.parametrize('seconds_left',[900.,200.,60.])
def test_live_ml_precedes_tns_and_tns_reserves_output_time(config,tmp_path,monkeypatch,seconds_left):
    config['discovery'].update(surveys=['LSST'],tns_seeds=False)
    config['tns']['photometry']=True
    calls=[]
    monkeypatch.setattr(s,'download_tns',lambda *a:pd.DataFrame())
    class Broker:
        def __init__(self,*a):self.calls=0;self.audit=[]
        def query_pages(self,**k):
            return [dict(object_id='1234567',ra=10.,dec=0.,n_alerts=2,sherlock='NT',sep_arcsec=.1,tns_name='2026one',
                         first_native=ASOF-2,last_native=ASOF-.2,latest_flux_njy=100000.)],dict(possibly_truncated=False)
        def cached_object(self,*a):
            return dict(diaObjectId='1234567',diaSourcesList=[dict(band='g',midpointMjdTai=ASOF-age,
                        psfFlux=100000.,psfFluxErr=1000.,diaSourceId=i) for i,age in enumerate((2.,.2))]),True
    monkeypatch.setattr(s,'BoundedLasair',Broker)
    def classify(candidates,phot,histories,runtime,asof):
        calls.append('ML')
        return candidates,*s.evaluate(candidates,phot,config,asof,histories),None,None
    def tns(*a,**k):
        calls.append('TNS')
        return dict(objname='2026one',radeg=10.,decdeg=0.,photometry=[],object_type='',name_prefix='AT')
    monkeypatch.setattr(s,'screen_shortlist_ml',classify)
    def cohort(candidates,review,runtime,**kwargs):
        calls.append('ML')
        candidates=candidates.copy()
        candidates['ml_status']='no_classifications'
        candidates['ml_lookup_attempted']=True
        candidates['ml_lookup_completed']=True
        return candidates,pd.DataFrame(),pd.DataFrame()
    monkeypatch.setattr(s,'fetch_ml',cohort)
    monkeypatch.setattr(s,'tns_object',tns)
    runtime=s.Runtime(config,tmp_path)
    runtime.started-=config['runtime']['max_runtime_seconds']-seconds_left
    s.live_data(config,ROOT,runtime,ASOF)
    assert calls[0]=='ML'
    reserve = config['runtime']['reserve_output_seconds'] + config['runtime']['reserve_atlas_seconds']
    assert ('TNS' in calls)==(seconds_left>reserve)


def test_saved_run_recovery_avoids_discovery_reuses_cutoff_and_requests_only_top10(config,tmp_path,monkeypatch):
    monkeypatch.setattr(s.Time, 'now', classmethod(lambda cls: cls(ASOF, format='mjd')))
    source=tmp_path/'failed_run';source.mkdir()
    candidates,phot,_,_=s.demo_data(config,ASOF)
    candidates['ml_status']='not_requested';candidates['ml_probabilities']='[]'
    candidates.to_csv(source/'candidate_audit.csv',index=False)
    phot.to_csv(source/'combined_photometry.csv',index=False)
    s.atomic_text(source/'original_draft.yaml',yaml.safe_dump({'prototype':{'search_end_mjd_utc':ASOF}}))
    s.json_file(source/'validation.json',{'metadata':'original_draft.yaml','source_issues':[]})
    monkeypatch.setattr(s,'live_data',lambda *a,**k:pytest.fail('Recovery repeated discovery'))
    def classify(candidates,review,runtime,requested_keys=None,deadline=None):
        result=candidates.copy()
        for index,row in result.iterrows():
            if row.object_key in requested_keys:
                result.loc[index,'ml_status']='available'
                result.loc[index,'ml_lookup_attempted']=True
                result.loc[index,'ml_lookup_completed']=True
                result.loc[index,'ml_probabilities']=json.dumps([dict(classifier_name='model',class_name='AGN',probability=.99)])
        return result,pd.DataFrame(),pd.DataFrame()
    monkeypatch.setattr(s,'fetch_ml',classify)
    submissions=[]
    def atlas(candidates,top,runtime,asof,submit=False,collect=True):
        assert asof==ASOF
        if submit:submissions.extend(top.object_key.head(runtime.config['atlas']['top_n']))
        return s.empty_photometry(),pd.DataFrame(columns=['object_key','state','detail'])
    monkeypatch.setattr(s,'atlas_histories',atlas)
    status=s.main(['--mode','live','--recover-run',str(source),'--config',str(ROOT/'config.yaml'),
                   '--output-root',str(tmp_path/'outputs'),'--cache-dir',str(tmp_path/'cache')])
    assert status==0
    folder=next((tmp_path/'outputs').iterdir())
    validation=json.loads((folder/'validation.json').read_text())
    ranked=pd.read_csv(folder/validation['paths']['ranked_candidates'])
    assert validation['targets']==30 and len(submissions)==10
    assert len(ranked)==30 and ranked.ml_veto.eq(False).all()
    assert validation['events'][0]['stage']=='saved_run_recovery'
    assert validation['collector_marker_written']
    assert validation['metadata'].endswith('_meta.yaml')
    assert not validation['publication_checks_passed']


def test_2018lvk_atat_cv_veto_wins_over_stamp_sn_and_weak_bhrf_cv(config):
    records=[dict(classifier_name='stamp_classifier_2025_beta',classifier_version='2.1.1_beta',class_name='SN',probability=.99356526,survey='ZTF'),
             dict(classifier_name='lc_classifier_BHRF_forced_phot',classifier_version='2.1.0',class_name='CV/Nova',probability=.363448,survey='ZTF'),
             dict(classifier_name='LC_classifier_ATAT_forced_phot(beta)',classifier_version='1.0.0',class_name='CV/Nova',probability=.85174274,survey='ZTF')]
    # Even the former 0.5 threshold must reject this independent ATAT result.
    config['ml']['stellar_probability']=.5
    result=s.ml_assessment(dict(ml_probabilities=json.dumps(records)),config)
    assert result['ml_veto'] and 'ATAT' in result['ml_veto_detail']
    assert len(json.loads(result['ml_used_classifiers']))==3


@pytest.mark.parametrize('survey',['LSST','ZTF'])
@pytest.mark.parametrize('label',['VS','CV','CV/Nova','Nova','YSO','Periodic-Other','RSCVn'])
def test_stellar_threshold_is_strictly_point_three_for_both_surveys(config,survey,label):
    def assess(probability):
        records=[dict(classifier_name='test_model',classifier_version='1',class_name=label,probability=probability,survey=survey)]
        return s.ml_assessment(dict(ml_probabilities=json.dumps(records)),config)
    assert not assess(.3)['ml_veto']
    assert assess(.300001)['ml_veto']


@pytest.mark.parametrize('label',['QSO','Quasar','Blazar','BL Lac'])
def test_qso_blazar_threshold_stays_strictly_point_five(config,label):
    def assess(probability):
        return s.ml_assessment(dict(ml_probabilities=json.dumps([dict(classifier_name='test_model',class_name=label,probability=probability)])),config)
    assert not assess(.5)['ml_veto']
    assert assess(.500001)['ml_veto']


def test_2026wlj_saved_atat_cv_score_is_kept_at_point_three(config):
    records=[dict(classifier_name='LC_classifier_ATAT_forced_phot(beta)',classifier_version='1.0.0',class_name='CV/Nova',probability=.24567196,survey='ZTF'),
             dict(classifier_name='stamp_classifier_rubin_beta',classifier_version='201',class_name='AGN',probability=.77,survey='LSST')]
    assert not s.ml_assessment(dict(ml_probabilities=json.dumps(records)),config)['ml_veto']
    config['ml']['stellar_probability']=.2
    assert s.ml_assessment(dict(ml_probabilities=json.dumps(records)),config)['ml_veto']


def write_ml_cache(folder, key, records, status='available'):
    import hashlib
    path=folder/'ml'/(hashlib.sha256(key.encode()).hexdigest()+'.json')
    path.parent.mkdir(parents=True,exist_ok=True)
    s.json_file(path,dict(status=status,probabilities=records,fetched_utc=datetime.now(timezone.utc).isoformat()))
    return path


def test_cached_stellar_veto_applies_even_when_ml_run_budget_has_expired(config,tmp_path,monkeypatch):
    data=named_target(native_keys='ZTF:ZTF26cached',ml_status='not_requested',ml_probabilities='[]')
    records=[dict(classifier_name='stamp_classifier',classifier_version='1',class_name='SN',probability=.99),
             dict(classifier_name='LC_classifier_ATAT_forced_phot(beta)',classifier_version='1.0.0',class_name='CV/Nova',probability=.9999)]
    write_ml_cache(tmp_path,'ZTF:ZTF26cached',records)
    runtime=s.Runtime(config,tmp_path)
    runtime.started-=config['runtime']['max_runtime_seconds']+1
    monkeypatch.setattr(s,'fetch_ml',lambda *a,**k:pytest.fail('Fresh cached stellar veto tried a new lookup'))
    _,review,_,_,_,_,_=s.screen_shortlist_ml(data,lightcurve(),pd.DataFrame(),runtime,ASOF)
    assert not review.selected.iloc[0]
    assert review.ml_status.iloc[0]=='available' and review.ml_veto.iloc[0]
    assert 'CV/Nova' in review.ml_veto_detail.iloc[0]
    assert any(e['stage']=='ML cache' and e['new_http_calls']==0 for e in runtime.events)


def test_cached_no_classifications_stays_allowed_without_http(config,tmp_path,monkeypatch):
    data=named_target(native_keys='LSST:1234567',ml_status='not_requested',ml_probabilities='[]')
    write_ml_cache(tmp_path,'LSST:1234567',[],status='no_classifications')
    runtime=s.Runtime(config,tmp_path)
    monkeypatch.setattr(s,'fetch_ml',lambda *a,**k:pytest.fail('Known unavailable ML should use the fresh cached status'))
    _,review,_,_,_,_,_=s.screen_shortlist_ml(data,lightcurve(),pd.DataFrame(),runtime,ASOF)
    assert review.selected.iloc[0] and not review.ml_veto.iloc[0]
    assert review.ml_status.iloc[0]=='no_classifications'


def test_expired_cached_scores_are_not_presented_as_fresh(config,tmp_path):
    import os,time
    records=[dict(classifier_name='model',classifier_version='1',class_name='CV/Nova',probability=.99)]
    path=write_ml_cache(tmp_path,'ZTF:ZTF26cached',records)
    stale=time.time()-config['ml']['cache_hours']*3600-10
    os.utime(path,(stale,stale))
    data=named_target(native_keys='ZTF:ZTF26cached',ml_status='not_requested',ml_probabilities='[]')
    result=s.load_cached_ml(data,s.Runtime(config,tmp_path))
    assert result.ml_status.iloc[0]=='available_stale'
    assert s.ml_assessment(result.iloc[0].to_dict(),config)['ml_veto']
    assert json.loads(result.ml_probabilities.iloc[0])[0]['cache_stale']


def test_photometric_evaluation_does_not_spend_the_ml_request_allowance(config,tmp_path,monkeypatch):
    clock={'now':1000.};calls=[]
    monkeypatch.setattr(s.time,'monotonic',lambda:clock['now'])
    original=s.evaluate
    def costly(*args,**kwargs):
        clock['now']+=config['ml']['max_seconds']+1
        return original(*args,**kwargs)
    def classify(candidates,review,runtime,requested_keys=None,deadline=None):
        assert deadline>clock['now']
        calls.append(requested_keys)
        candidates=candidates.copy()
        candidates['ml_status']='no_classifications';candidates['ml_probabilities']='[]'
        return candidates,pd.DataFrame(),pd.DataFrame()
    monkeypatch.setattr(s,'evaluate',costly)
    monkeypatch.setattr(s,'fetch_ml',classify)
    runtime=s.Runtime(config,tmp_path)
    s.screen_shortlist_ml(named_target(),lightcurve(),pd.DataFrame(),runtime,ASOF)
    assert len(calls)==1


def test_atlas_expired_budget_is_deferred_without_post_or_uncertain_cache(config,tmp_path,monkeypatch):
    class Atlas:
        def __init__(self,**kwargs):pass
        def submit(self,*args):pytest.fail('Expired ATLAS allowance sent a POST')
    monkeypatch.setenv('ATLAS_TOKEN','dummy_for_test')
    monkeypatch.setattr(s,'AtlasClient',Atlas)
    runtime=s.Runtime(config,tmp_path)
    runtime.started-=config['runtime']['max_runtime_seconds']+1
    _,status=s.atlas_histories(named_target(),named_target(),runtime,ASOF,submit=True,collect=False)
    assert status.state.tolist()==['deferred_time_budget']
    assert 'No POST sent' in status.detail.iloc[0]
    assert not (tmp_path/'atlas_jobs.json').exists()
    assert runtime.events[-1]['accepted']==0 and runtime.events[-1]['deferred_before_post']==1


def test_atlas_can_use_its_reserved_time_after_enrichment_stops(config,tmp_path,monkeypatch):
    called=[]
    class Atlas:
        def __init__(self,state_path,**kwargs):self.path=state_path
        def submit(self,key,ra,dec,first,last):
            called.append(key)
            job=dict(task_url='https://fallingstar-data.com/forcedphot/queue/123/',
                     request=dict(ra=ra,dec=dec,mjd_min=first,mjd_max=last))
            s.json_file(self.path,{'accepted':job})
            return job
    monkeypatch.setenv('ATLAS_TOKEN','dummy_for_test')
    monkeypatch.setattr(s,'AtlasClient',Atlas)
    runtime=s.Runtime(config,tmp_path)
    runtime.started-=config['runtime']['max_runtime_seconds']-(config['runtime']['reserve_output_seconds']+30)
    assert s.time.monotonic()>runtime.enrichment_deadline()
    _,status=s.atlas_histories(named_target(),named_target(),runtime,ASOF,submit=True,collect=False)
    assert called==['TNS:example'] and status.state.tolist()==['queued']
    assert status.task_url.iloc[0].endswith('/queue/123/')


def test_ml_only_changes_reuse_photometric_fits_and_match_full_evaluation(config,tmp_path,monkeypatch):
    calls=[];original=s.joint_trend
    def counted(*args,**kwargs):
        calls.append(1)
        return original(*args,**kwargs)
    def classify(candidates,review,runtime,**kwargs):
        candidates=candidates.copy()
        candidates['ml_status']='available'
        candidates['ml_probabilities']=json.dumps([dict(classifier_name='LC_classifier_ATAT_forced_phot(beta)',
            classifier_version='1.0.0',class_name='CV/Nova',probability=.99)])
        return candidates,pd.DataFrame(),pd.DataFrame()
    monkeypatch.setattr(s,'joint_trend',counted)
    monkeypatch.setattr(s,'fetch_ml',classify)
    phot=lightcurve()
    candidates,review,_,_,_,_,_=s.screen_shortlist_ml(named_target(),phot,pd.DataFrame(),s.Runtime(config,tmp_path),ASOF)
    assert len(calls)==1 and review.ml_veto.iloc[0]
    expected=s.evaluate(candidates,phot,config,ASOF)[0]
    pd.testing.assert_frame_equal(review,expected)


def test_feature_cache_invalidates_for_new_data_or_cutoff_configuration(config):
    cache={};target=named_target();phot=lightcurve()
    first=s.evaluate(target,phot,config,ASOF,_feature_cache=cache)[0]
    assert first.trend.iloc[0]=='rising'
    config['cuts']['recent_rise_window_days']=1.
    second=s.evaluate(target,phot,config,ASOF,_feature_cache=cache)[0]
    assert second.trend.iloc[0]=='insufficient'
    config['cuts']['recent_rise_window_days']=6.
    faded=lightcurve(rate=-.06)
    third=s.evaluate(target,faded,config,ASOF,_feature_cache=cache)[0]
    assert third.trend.iloc[0]=='fading' and not third.selected.iloc[0]
