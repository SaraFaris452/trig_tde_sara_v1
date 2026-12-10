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
    return deepcopy(s.DEFAULTS)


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


def test_conflicting_independent_band_trends_are_held(config):
    data = pd.concat([lightcurve("LSST", "g", rate=.05), lightcurve("LSST", "r", rate=-.04)])
    fit = s.joint_trend(s.nightly_bins(data, config, ASOF), config, ASOF)
    assert fit["trend"] in {"conflicting", "variable"}
    assert fit["rising_series"] and fit["fading_series"]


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


def test_atlas_only_top3_and_reuses_queued_jobs(config, tmp_path, monkeypatch):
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
    assert submissions == top.object_key.head(3).tolist()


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


def test_latest_significant_decline_overrides_earlier_brightening(config):
    data = lightcurve(ages=(5.5, 4., 2., .2), rate=.15)
    last = data.mjd.idxmax()
    data.loc[last, "flux_ujy"] = s.ab_to_ujy(19.7)
    data.loc[last, "fluxerr_ujy"] = s.ab_to_ujy(19.7) * .01
    fit = s.joint_trend(s.nightly_bins(data, config, ASOF), config, ASOF)
    assert fit["trend"] == "fading"


def test_half_day_bins_keep_different_halves_of_same_utc_day(config):
    data = lightcurve(ages=(3.1, 2.9))
    assert len(s.nightly_bins(data, config, ASOF)) == 2
    config["cuts"]["bin_days"] = 1.
    assert len(s.nightly_bins(data, config, ASOF)) == 1


def test_unfetched_history_is_not_recorded_as_a_measured_colour_failure(config):
    target = pd.DataFrame([candidate("LSST:unknown", "LSST", 10., "2026unknown")])
    review, top, _, _ = s.evaluate(target, s.empty_photometry(), config, ASOF)
    row = review.iloc[0]
    assert not len(top)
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
