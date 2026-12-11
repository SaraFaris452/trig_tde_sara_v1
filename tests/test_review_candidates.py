"""Scientific plotting and offline-review regressions, without credentials."""
from copy import deepcopy
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path

import pandas as pd
import pytest
import requests
import yaml

import review_candidates as r

ASOF = 61384.75
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def saved_run(tmp_path):
    import selector as s
    folder = tmp_path / "run"
    folder.mkdir()
    targets = pd.DataFrame([
        dict(object_key="TNS:2026one", rank=1, tns_name="2026one", trend="rising", latest_mag=19.,
             latest_band="g", latest_survey="LSST", rise_rate=.1, rise_rate_err=.02,
             rank_colour_pair="g-r", rank_colour_value=-.1, rank_colour_error=.04, ml_status="available"),
        dict(object_key="TNS:2026two", rank=2, tns_name="2026two", trend="insufficient", latest_mag=20., ml_status="not_requested")])
    targets.to_csv(folder / "observing_candidates.csv", index=False)
    # The historical ranked preview may contain non-observing candidates.
    pd.concat([targets, targets.iloc[:1].assign(object_key="TNS:preview_only")]).to_csv(folder / "ranked_candidates.csv", index=False)
    rows = [s._row("TNS:2026one", "LSST", "171234567891234567", "g", ASOF-1., flux=10., err=.5,
                   quality=.99, kind="difference", reference_id="l1"),
            s._row("TNS:2026one", "ATLAS", "atlas", "o", ASOF-100., flux=30., err=2., quality=.99),
            s._row("TNS:2026one", "ATLAS", "atlas", "o", ASOF-.8, flux=-3., err=1., quality=.99),
            s._row("TNS:2026one", "ATLAS", "atlas", "o", ASOF-.1, flux=4., err=1., quality=.99),
            s._row("TNS:2026one", "ATLAS", "atlas", "o", ASOF+2., flux=1.e6, err=1., quality=.99),
            s._row("TNS:2026one", "TNS", "tns", "r", ASOF-.5, flux=1.e5, err=1., quality=.99, kind="unknown")]
    # Native quality flags must remain meaningful when CSV strings are loaded.
    bad = s._row("TNS:2026one", "ZTF", "ztf", "g", ASOF-.2, flux=2.e5, err=1., quality=.99)
    bad["quality_bad"] = True
    rows.append(bad)
    s.rows_to_photometry(rows).to_csv(folder / "combined_photometry.csv", index=False)
    pd.DataFrame([dict(object_key="TNS:2026one", state="collected"),
                  dict(object_key="TNS:2026two", state="queued")]).to_csv(folder / "atlas_status.csv", index=False)
    (folder / "config_used.yaml").write_text(yaml.safe_dump(deepcopy(s.DEFAULTS)))
    (folder / "meta.yaml").write_text(yaml.safe_dump({"prototype": {"search_end_mjd_utc": ASOF},
        "selector_run": {"time_started": "2026-12-10T12:00:00+00:00"}}))
    (folder / "validation.json").write_text(json.dumps({"targets": 2, "mode": "replay", "metadata": "meta.yaml", "source_issues": []}))
    return folder


def test_review_uses_observing_targets_and_preserves_signed_atlas_flux(saved_run):
    review = r.load_review(saved_run)
    assert len(review["summaries"]) == 2
    data = review["curves"][0]
    assert data.mjd.max() <= ASOF
    assert data.mjd.min() == pytest.approx(ASOF-100)
    assert (data.flux_ujy < 0).any()
    assert data.flux_ujy.max() < 1.e5
    assert "TNS" not in set(data.survey)
    assert review["summaries"][0]["atlas_plotted_bins"] == 3
    assert review["summaries"][1]["atlas_plotted_bins"] == 0
    assert review["summaries"][1]["saved_atlas_status"] == "queued"
    assert review["curves"][1].empty


def test_review_makes_no_http_calls_or_source_edits(saved_run, tmp_path, monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("Saved-data review attempted an HTTP request")
    monkeypatch.setattr(requests.sessions.Session, "request", blocked)
    original = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in saved_run.iterdir()}
    output, manifest = r.create_review(saved_run, tmp_path / "review")
    assert manifest["candidate_count"] == 2 and manifest["candidates_with_atlas_bins"] == 1
    assert manifest["new_http_calls"] == manifest["new_atlas_jobs"] == 0
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in saved_run.iterdir()} == original
    import fitz
    with fitz.open(output / "light_curves.pdf") as pdf:
        assert len(pdf) == 2
        assert "2026one" in pdf[0].get_text() and "2026two" in pdf[1].get_text()
    assert len(pd.read_csv(output / "review_summary.csv")) == 2


class Scripts(HTMLParser):
    def __init__(self):
        super().__init__(); self.external = []; self.payload = ""; self.in_payload = False
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script":
            if "src" in attrs: self.external.append(attrs["src"])
            self.in_payload = attrs.get("id") == "review-data"
    def handle_endtag(self, tag):
        if tag == "script": self.in_payload = False
    def handle_data(self, data):
        if self.in_payload: self.payload += data


def test_html_is_self_contained_and_escapes_source_labels(saved_run, tmp_path):
    review = r.load_review(saved_run)
    malicious = "</script><script>window.BAD_REVIEW=1</script>"
    review["summaries"][0]["display_name"] = malicious
    output = tmp_path / "index.html"
    r.write_html(review, output)
    parser = Scripts(); parser.feed(output.read_text())
    assert not parser.external
    records = json.loads(parser.payload)
    assert malicious in records[0]["title"]
    assert "<script>window.BAD_REVIEW=1</script>" not in output.read_text()


def test_recent_ranges_do_not_inherit_an_ancient_bright_flux_scale(saved_run):
    review = r.load_review(saved_run)
    data = review["curves"][0]
    _, full_flux = r.visible_ranges(data, [ASOF-120, ASOF], 5.)
    _, recent_flux = r.visible_ranges(data, [ASOF-6, ASOF], 5.)
    assert recent_flux[1] < full_flux[1]
    assert recent_flux[0] < 0
    fig = r.plotly_figure(data, review["summaries"][0], review)
    assert fig.layout.yaxis.range[0] > fig.layout.yaxis.range[1]
    assert any(any(number < 0 for number in trace.y) for trace in fig.data if trace.yaxis == "y2")


def test_latest_run_uses_metadata_time_with_offsets(saved_run, tmp_path):
    import shutil
    later = tmp_path / "lexically_earlier"
    shutil.copytree(saved_run, later)
    meta = yaml.safe_load((later / "meta.yaml").read_text())
    meta["selector_run"]["time_started"] = "2026-12-10T08:00:00-07:00"
    (later / "meta.yaml").write_text(yaml.safe_dump(meta))
    assert r.latest_run(tmp_path) == later


def test_plot_dependencies_checked_before_a_live_query(tmp_path, monkeypatch):
    import selector as s
    def missing():
        raise ValueError("Install plotting packages first")
    def forbidden(*args, **kwargs):
        pytest.fail("A live query ran before dependency validation")
    monkeypatch.setattr(r, "check_dependencies", missing)
    monkeypatch.setattr(s, "live_data", forbidden)
    result = s.main(["--mode", "live", "--review", "--output-root", str(tmp_path / "out"),
                     "--cache-dir", str(tmp_path / "cache")])
    assert result == 1
    assert not (tmp_path / "out").exists()


def test_optional_plot_failure_preserves_completed_target_export(tmp_path, monkeypatch):
    import selector as s
    monkeypatch.setattr(r, "check_dependencies", lambda: None)
    def broken(folder):
        validation = json.loads((folder / "validation.json").read_text())
        assert validation["targets"] > 0
        raise RuntimeError("render failure")
    monkeypatch.setattr(r, "create_review", broken)
    result = s.main(["--mode", "demo", "--review", "--output-root", str(tmp_path / "out"),
                     "--cache-dir", str(tmp_path / "cache")])
    assert result == 4
    folder = next((tmp_path / "out").iterdir())
    assert not (folder / "failure.json").exists()
    assert json.loads((folder / "validation.json").read_text())["targets"] > 0


def test_empty_export_creates_an_explicit_empty_review(saved_run, tmp_path):
    targets = pd.read_csv(saved_run / "observing_candidates.csv").iloc[:0]
    targets.to_csv(saved_run / "observing_candidates.csv", index=False)
    validation = json.loads((saved_run / "validation.json").read_text())
    validation["targets"] = 0
    (saved_run / "validation.json").write_text(json.dumps(validation))
    output, manifest = r.create_review(saved_run, tmp_path / "empty-review")
    assert manifest["candidate_count"] == 0
    assert manifest["candidates_with_atlas_bins"] == 0
    assert "No observing targets were exported" in (output / "index.html").read_text()
