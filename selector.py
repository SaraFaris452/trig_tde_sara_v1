#!/usr/bin/env python3
"""Basic SDSS TRIGGER TDE selector: a single run, one runtime Python file.

Survey parsers and the bounded Lasair/ATLAS clients adapt Sara Faris's supplied
nuclear_tde_pipeline_v5 (December 2026). Missing measurements stay provisional.
"""
from __future__ import annotations
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import fcntl
import hashlib
import html
import io
from io import StringIO
import json
import logging
import math
import os
from pathlib import Path
import re
import shlex
import sqlite3
import sys
import time
import threading
from types import SimpleNamespace
from urllib.parse import quote, urljoin, urlparse
from zoneinfo import ZoneInfo
import zipfile
import numpy as np
import pandas as pd
import requests
import yaml
from astropy.coordinates import SkyCoord, search_around_sky
from astropy import units as u
from astropy.time import Time
from astropy.utils import iers
from dotenv import load_dotenv
iers.conf.auto_download = False
VERSION = "0.4.7"
LOG = logging.getLogger("trig_tde_sara")
ENDPOINTS = {"LSST": "https://api.lasair.lsst.ac.uk/api", "ZTF": "https://lasair-ztf.lsst.ac.uk/api"}
DEFAULTS = {
    "selector": {"name": "trig_tde_sara", "owner": "Sara Faris", "chpc_username": "u6080952",
                 "repo": "", "tag": VERSION, "mode": "singular"},
    "discovery": {"lookback_days": 20., "pool_days": 20., "mag_limit": 23., "surveys": ["LSST", "ZTF"],
                  "max_query_rows": 10000, "page_size": 1000, "max_history_targets": 1000,
                  "tns_mode": "reported", "tns_seeds": True, "max_tns_seeds": 30,
                  "tns_staged_file": None, "crossmatch_radius_arcsec": .7,
                  "history_batch_size": 10, "counterpart_max_seconds": 90.},
    "cuts": {"mag_limit": 21., "nuclear_radius_arcsec": 1., "min_detections": 2,
             "min_nights": 2, "sherlock_classes": ["NT", "SN"], "include_agn": False,
             "excluded_tns_prefixes": ["SN", "CV", "VS", "AGN"], "exclude_confirmed_sne": True,
             "blue_limits": {"g-r": .3, "r-i": .2, "i-z": .2}, "colour_dt_days": 1.,
             "red_limits": {"g-r": .6, "r-i": .5, "i-z": .5},
             "max_colour_error": .25, "possible_rise_sigma": 1.,
             "colour_sigma": 2., "rise_window_days": 20., "min_rise_span_days": .5,
             "min_rise_bins": 2, "trend_sigma": 2., "fade_sigma": 3., "rate_sigma": 2., "max_rise_rate": .4,
             "max_reduced_chi2": 25., "bin_days": .5, "snr_min": 5., "quality_min": .5,
             "recent_rise_window_days": 6., "min_recent_rise_span_days": .5,
             "rate_fit_order": 2, "min_quadratic_bins": 5,
             "max_current_mag_age_days": 3., "dec_min": -90., "dec_max": 90.},
    "ranking": {"top_n": 30, "colour_weight": .65, "rise_weight": .35,
                "blue_preference": {"g-r": .2, "r-i": .1, "i-z": .1},
                "colour_scale_mag": .15, "rise_scale_mag_per_day": .05,
                "ea_bonus": 0., "ep_bonus": 0., "tde_bonus": .01,
                "order": "blue_rising_first", "long_rise_bonus": .03, "long_rise_min_days": 15.},
    "context": {"ea_file": None, "ea_radius_arcsec": 2.,
                "known_tde_file": None, "known_tde_radius_arcsec": 1.,
                "agn_file": None, "ep_file": None, "ep_max_dt_days": 30.},
    "tns": {"photometry": True, "trusted_difference_instruments": [], "band_map": {},
            "cache_hours": 24., "min_request_interval_seconds": 3., "max_new_objects": 30, "max_seconds": 90.,
            "snapshot_max_seconds": 90.},
    "ml": {"enabled": True, "max_targets": 10000, "max_seconds": 600., "shortlist_max_seconds": 90.,
           "cache_hours": 24., "stale_cache_hours": 720., "contaminant_probability": .5,
           "stellar_probability": .3,
           "stellar_classes": ["CV", "CV/Nova", "Nova", "YSO", "VS", "Star", "Stellar", "Variable", "Variable Star",
                               "LPV", "Mira", "SR", "RRL", "RR Lyrae", "RRab", "RRc", "RRLab", "RRLc", "CEP", "Cepheid",
                               "DSCT", "delta Scuti", "EA", "EB/EW", "ECL", "EB", "EW", "Periodic-Other", "RSCVn"],
           "contaminant_classes": ["QSO", "Quasar", "Blazar", "BL Lac", "CV", "CV/Nova", "Nova", "YSO",
                                   "VS", "Variable Star", "LPV", "Mira", "SR", "RRL", "RR Lyrae", "RRab", "RRc", "RRLab", "RRLc",
                                   "CEP", "Cepheid", "DSCT", "delta Scuti", "EA", "EB/EW", "ECL", "EB", "EW"],
           "lightcurve_classifier_priority": ["lc_classifier_BHRF_forced_phot", "LC_classifier_BHRF_forced_phot(beta)",
                                              "LC_classifier_ATAT_forced_phot(beta)", "lc_classifier"],
           "stamp_classifier_priority": ["stamp_classifier_rubin_beta_20260421", "stamp_classifier_rubin_beta",
                                         "stamp_classifier_2025_beta", "stamp_classifier"]},
    "atlas": {"enabled": True, "top_n": 10, "lookback_days": 120., "refresh_days": 1.,
              "max_pending_checks": 10, "wait_for_results": True, "poll_seconds": 60.},
    "observing": {"cadence": "dark_1x4", "n_exposures": 4, "dark_only": True,
                  "fiber_type": "BOSS", "ir_brightness": "F", "ir_policy_confirmed": False,
                  "valid_days": 2., "search_radius": 1.},
    "runtime": {"output_root": "outputs", "cache_dir": "cache", "hourly_budget": 85,
                "request_budget": 80, "history_cache_hours": 168., "timeout_seconds": 30, "max_runtime_seconds": 2400,
                "reserve_output_seconds": 180., "reserve_atlas_seconds": 600.},
    "alerce": {"enabled": True, "lookback_days": 120., "cache_hours": 24.,
               "workers": 12, "min_interval_seconds": .5, "max_requests": 1200, "max_lag_days": 1., "max_seconds": 600.},
}


def read_config(path=None):
    """Reject misspelled options instead of silently changing the science cuts."""
    config = json.loads(json.dumps(DEFAULTS))
    supplied = yaml.safe_load(Path(path).read_text()) if path else {}
    if supplied is None:
        supplied = {}
    if not isinstance(supplied, dict) or set(supplied) - set(config):
        raise ValueError("Unknown configuration section")
    for section, values in supplied.items():
        if not isinstance(values, dict) or set(values) - set(config[section]):
            raise ValueError("Unknown option in " + section)
        config[section].update(values)
    if config["selector"]["mode"] != "singular":
        raise ValueError("This prototype implements singular snapshots only")
    if not re.fullmatch(r"[A-Za-z0-9_]+", config["selector"]["name"]):
        raise ValueError("Selector name must contain only letters, numbers and underscores")
    if config["discovery"]["tns_mode"] not in {"all", "reported", "unreported"}:
        raise ValueError("tns_mode must be all, reported or unreported")
    if not set(config["discovery"]["surveys"]) <= set(ENDPOINTS):
        raise ValueError("Only LSST and ZTF are supported discovery brokers")
    integer_options = {"ranking": ["top_n"], "atlas": ["top_n", "max_pending_checks"], "ml": ["max_targets"],
        "discovery": ["max_query_rows", "page_size", "max_history_targets", "max_tns_seeds", "history_batch_size"],
        "tns": ["max_new_objects"], "alerce": ["workers", "max_requests"],
        "runtime": ["hourly_budget", "request_budget"], "cuts": ["min_detections", "min_nights", "min_rise_bins", "min_quadratic_bins"],
        "observing": ["n_exposures"]}
    for section, names in integer_options.items():
        for name in names:
            v = config[section][name]
            if isinstance(v, bool) or not isinstance(v, int) or v < 1:
                raise ValueError(section + "." + name + " must be a positive integer")
    for section in ("cuts", "ranking", "discovery", "context", "atlas", "observing", "runtime", "tns", "ml", "alerce"):
        for name, value in config[section].items():
            if isinstance(value, (int, float)) and not isinstance(value, bool) and not np.isfinite(value):
                raise ValueError(section + "." + name + " must be finite")
    positive = {"cuts": ["nuclear_radius_arcsec", "colour_dt_days", "rise_window_days", "min_rise_span_days",
                        "trend_sigma", "fade_sigma", "rate_sigma", "max_reduced_chi2", "bin_days", "snr_min", "max_current_mag_age_days",
                        "recent_rise_window_days", "min_recent_rise_span_days"],
                "ranking": ["colour_scale_mag", "rise_scale_mag_per_day", "long_rise_min_days"],
                "discovery": ["lookback_days", "pool_days", "crossmatch_radius_arcsec", "counterpart_max_seconds"],
                "atlas": ["lookback_days", "refresh_days", "poll_seconds"], "observing": ["valid_days", "search_radius"],
                "runtime": ["timeout_seconds", "max_runtime_seconds", "history_cache_hours", "reserve_output_seconds", "reserve_atlas_seconds"],
                "tns": ["cache_hours", "min_request_interval_seconds", "max_seconds", "snapshot_max_seconds"],
                "ml": ["cache_hours", "stale_cache_hours", "max_seconds", "shortlist_max_seconds"],
                "alerce": ["lookback_days", "cache_hours", "min_interval_seconds", "max_lag_days", "max_seconds"]}
    for section, names in positive.items():
        for name in names:
            if config[section][name] <= 0:
                raise ValueError(section + "." + name + " must be positive")
    c, r = config["cuts"], config["ranking"]
    if isinstance(c["rate_fit_order"], bool) or c["rate_fit_order"] not in {1, 2}:
        raise ValueError("rate_fit_order must be 1 or 2")
    if c["min_quadratic_bins"] < 4:
        raise ValueError("A quadratic needs at least four bins for a residual check")
    if not c["min_recent_rise_span_days"] <= c["recent_rise_window_days"] <= c["rise_window_days"]:
        raise ValueError("Recent-rise span/window must fit inside the history window")
    if not 0 < c["possible_rise_sigma"] < c["trend_sigma"]:
        raise ValueError("possible_rise_sigma must be positive and below trend_sigma")
    if c["max_rise_rate"] is not None and c["max_rise_rate"] <= 0:
        raise ValueError("max_rise_rate must be null or positive")
    if not -90 <= c["dec_min"] <= c["dec_max"] <= 90:
        raise ValueError("Invalid declination limits")
    if not 0 <= c["quality_min"] <= 1 or c["colour_sigma"] < 0:
        raise ValueError("Invalid quality or colour uncertainty threshold")
    if not c["blue_limits"] or set(c["blue_limits"]) - {"u-g", "g-r", "r-i", "i-z", "z-y"}:
        raise ValueError("Use supported adjacent-band colour names")
    if any(not np.isfinite(x) for x in c["blue_limits"].values()):
        raise ValueError("Colour limits must be finite")
    if (not isinstance(r["blue_preference"], dict) or
            set(r["blue_preference"]) != set(c["blue_limits"]) or
            any(not np.isfinite(value) for value in r["blue_preference"].values())):
        raise ValueError("ranking.blue_preference must define finite limits for each configured colour pair")
    if any(r[n] < 0 for n in ("colour_weight", "rise_weight", "ea_bonus", "ep_bonus", "tde_bonus", "long_rise_bonus")):
        raise ValueError("Ranking weights and bonuses must be nonnegative")
    if not math.isclose(r["colour_weight"] + r["rise_weight"], 1.):
        raise ValueError("Colour and rise weights must sum to one")
    if r["order"] != "blue_rising_first":
        raise ValueError("ranking.order must be blue_rising_first")
    if config["discovery"]["history_batch_size"] > 10:
        raise ValueError("Lasair history batches must contain at most 10 objects")
    if not c["red_limits"] or set(c["red_limits"]) != set(c["blue_limits"]):
        raise ValueError("red_limits and blue_limits must define the same colour pairs")
    if any(not np.isfinite(c["red_limits"][key]) or c["red_limits"][key] <= value for key, value in c["blue_limits"].items()):
        raise ValueError("Each strong-red threshold must be above its blue threshold")
    if config["discovery"]["mag_limit"] < c["mag_limit"]:
        raise ValueError("Discovery magnitude limit must be at least the observing magnitude limit")
    if not 0 <= config["ml"]["contaminant_probability"] <= 1:
        raise ValueError("ML probability threshold must lie between zero and one")
    if not 0 <= config["ml"]["stellar_probability"] <= 1:
        raise ValueError("ML stellar probability threshold must lie between zero and one")
    if not isinstance(config["ml"]["stellar_classes"], list):
        raise ValueError("ML stellar_classes must be a list")
    if not isinstance(config["ml"]["contaminant_classes"], list):
        raise ValueError("ML contaminant_classes must be a list")
    if config["ml"]["stale_cache_hours"] < config["ml"]["cache_hours"]:
        raise ValueError("ML stale-cache retention must cover the fresh-cache interval")
    if not isinstance(config["atlas"]["wait_for_results"], bool):
        raise ValueError("atlas.wait_for_results must be boolean")
    if config["runtime"]["reserve_output_seconds"] + config["runtime"]["reserve_atlas_seconds"] >= config["runtime"]["max_runtime_seconds"]:
        raise ValueError("Runtime must leave time for retrieval before ATLAS/output reserves")
    o = config["observing"]
    if o["fiber_type"] not in {"BOSS", "APOGEE"} or o["ir_brightness"] not in {"B", "I", "F"}:
        raise ValueError("Invalid requested fibre or IR brightness class")
    if not isinstance(o["dark_only"], bool):
        raise ValueError("dark_only must be boolean")
    return config


def atomic_text(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f".{os.getpid()}.tmp")
    temp.write_text(value, encoding="utf-8")
    temp.replace(path)


def json_file(path, value):
    atomic_text(path, json.dumps(value, indent=2, default=str, allow_nan=False))


def resolve_path(value, root):
    expanded = os.path.expandvars(str(value))
    if "$" in expanded:
        raise ValueError("An environment variable in a path is unset: " + str(value))
    path = Path(expanded).expanduser()
    return path if path.is_absolute() else Path(root) / path


def safe_name(value):
    return re.sub(r"^(?:AT|SN)\s*", "", str(value or "").strip(), flags=re.I).lower()


def clean_photometry(data):
    """Prefer good native measurements over copied TNS reports of an exposure."""
    if data.empty:
        return empty_photometry()
    d = data.copy().reset_index(drop=True)
    for col in PHOT_COLUMNS:
        if col not in d:
            d[col] = "" if col in {"reference_id", "measurement_id", "exposure_id", "origin_object_id", "origin_file"} else np.nan
    for col in ("mjd", "flux_ujy", "fluxerr_ujy", "quality"):
        d[col] = pd.to_numeric(d[col], errors="coerce")
    d["quality_bad"] = d.quality_bad.map(truth)
    d = d[np.isfinite(d.mjd)].copy()
    d["_tns"] = d.broker.eq("TNS").astype(int)
    d["_forced"] = (~d.is_alert.map(truth)).astype(int)
    d = d.sort_values(["quality_bad", "_tns", "_forced", "fluxerr_ujy"], kind="stable")
    # Shared native visit IDs eliminate LSST alert/forced copies, not real repeat visits.
    d["_exposure"] = d.exposure_id.fillna("").astype(str)
    d.loc[d._exposure.eq(""), "_exposure"] = d.loc[d._exposure.eq(""), "measurement_id"].fillna("").astype(str)
    missing = d._exposure.eq("")
    d.loc[missing, "_exposure"] = d.loc[missing].apply(lambda x: f"{x.mjd:.9f}|{x.flux_ujy:.8g}", axis=1)
    d = d.drop_duplicates(["object_key", "survey", "band", "reference_id", "_exposure"])
    remove = []
    for idx, row in d[d.broker.eq("TNS")].iterrows():
        native = d[(~d.broker.eq("TNS")) & d.object_key.eq(row.object_key) & d.survey.eq(row.survey)
                   & d.band.eq(row.band) & d.mjd.sub(row.mjd).abs().le(60 / 86400)]
        if len(native) and np.isfinite(row.flux_ujy):
            close = native.flux_ujy.sub(row.flux_ujy).abs().le(np.hypot(native.fluxerr_ujy, row.fluxerr_ujy))
            if close.any():
                remove.append(idx)
    return d.drop(index=remove).drop(columns=["_tns", "_forced", "_exposure"]).reset_index(drop=True)


def nightly_bins(data, config, as_of):
    c = config["cuts"]
    if data.empty:
        return pd.DataFrame()
    d = data[data.mjd.le(as_of) & data.mjd.ge(as_of - c["rise_window_days"])
             & data.photometry_kind.isin(["difference", "host_subtracted"])
             & ~data.quality_bad.map(truth) & np.isfinite(data.flux_ujy)
             & np.isfinite(data.fluxerr_ujy) & data.fluxerr_ujy.gt(0)
             & (data.quality.isna() | data.quality.ge(c["quality_min"]))].copy()
    if d.empty:
        return pd.DataFrame()
    d["fit_series"] = d[["survey", "band", "series_id", "reference_id", "origin_object_id"]].fillna("").astype(str).agg("|".join, axis=1)
    d["night"] = np.floor(d.mjd / c["bin_days"]).astype(int)
    rows = []
    for (_, series, night), group in d.groupby(["object_key", "fit_series", "night"], sort=True):
        w = 1 / group.fluxerr_ujy.to_numpy() ** 2
        f = float(np.average(group.flux_ujy, weights=w))
        err = float(1 / np.sqrt(w.sum()))
        row = group.iloc[0].to_dict()
        row.update(mjd=float(np.average(group.mjd, weights=w)), flux_ujy=f, fluxerr_ujy=err,
                   mag=ujy_to_ab(f), magerr=(2.5 / np.log(10)) * err / f if f > 0 else np.nan,
                   n_raw=len(group), fit_series=series, night=night, snr=f / err)
        rows.append(row)
    return pd.DataFrame(rows)


def temporal_brightness_change(group):
    """Compare disjoint earlier/later halves in flux, not counts around a median.

    Sigma uses the supplied measurement errors; it is not a TDE probability or a
    calibrated false-positive probability for intrinsically variable sources.
    """
    group = group.sort_values("mjd")
    half = len(group) // 2
    parts = []
    for block in (group.iloc[:half], group.iloc[half:]):
        weight = 1 / block.fluxerr_ujy.to_numpy() ** 2
        parts.append((float(np.average(block.flux_ujy, weights=weight)),
                      float(1 / np.sqrt(weight.sum()))))
    change = parts[1][0] - parts[0][0]
    error = float(np.hypot(parts[0][1], parts[1][1]))
    return {"change_ujy": change, "change_err_ujy": error, "brightening_sigma": change / error}


def fit_series_rate(group, cuts):
    """Independent weighted magnitude fit; rate is its interval-average change.

    A quadratic derivative at the endpoint is reported separately. A two-bin
    linear rate has propagated measurement uncertainty but no residual test.
    """
    group = group.sort_values("mjd")
    time = group.mjd.to_numpy(float)
    span = float(time[-1] - time[0])
    degree = 2 if cuts["rate_fit_order"] == 2 and len(group) >= cuts["min_quadratic_bins"] else 1
    x = (time - time[-1]) / span
    design = np.column_stack([x ** k for k in range(degree + 1)])
    error = group.magerr.to_numpy(float)
    weighted = design / error[:, None]
    coef, _, rank, _ = np.linalg.lstsq(weighted, group.mag.to_numpy(float) / error, rcond=None)
    if rank != degree + 1:
        raise ValueError("Rate fit is rank deficient")
    dof = int(len(group) - rank)
    chi2 = float(np.sum(((group.mag - design @ coef) / error) ** 2))
    reduced = chi2 / dof if dof else np.nan
    covariance = np.linalg.inv(weighted.T @ weighted) * (max(1., reduced) if dof else 1.)
    contrast = (np.array([(-1.) ** k for k in range(degree + 1)]) - design[-1]) / span
    rate = float(contrast @ coef)
    rate_err = float(np.sqrt(max(0., contrast @ covariance @ contrast)))
    derivative = np.zeros(degree + 1)
    derivative[1] = -1 / span
    instantaneous = float(derivative @ coef)
    flags = []
    if not dof:
        flags.append("two_bin_rate_no_residual_check")
    if np.isfinite(reduced) and reduced > cuts["max_reduced_chi2"]:
        flags.append("poor_rate_fit")
    if instantaneous <= 0 < rate:
        flags.append("endpoint_derivative_not_brightening")
    return {"rate_model": "quadratic" if degree == 2 else "linear", "rate_fit_order": degree,
            "rate_fit_bins": len(group), "rate_fit_dof": dof, "rate_fit_start_mjd": float(time[0]),
            "rate_fit_end_mjd": float(time[-1]), "rate_fit_span_days": span,
            "rise_rate": rate, "rise_rate_err": rate_err,
            "instantaneous_rise_rate": instantaneous,
            "instantaneous_rise_rate_err": float(np.sqrt(max(0., derivative @ covariance @ derivative))),
            "fit_reduced_chi2": reduced, "fit_flags": flags}


def joint_trend(bins, config, as_of):
    """Conservative temporal screening, independent of the rate-fit model.

    Disjoint early/late flux means and independent adjacent epochs determine
    the trend. A rise followed by a decline is mixed, and stays in the pool.
    Only a recent, consistent decline with no significant rising segment is
    called fading. Different passbands/reference images never form a slope.
    """
    c = config["cuts"]
    missing = dict(trend="insufficient", rise_rate=np.nan, rise_rate_err=np.nan,
                   rise_sigma=np.nan, rise_span_days=0., rise_bins=0, trend_chi2=np.nan,
                   n_fit_series=0, rising_series=0, possible_rising_series=0, fading_series=0, rise_rate_max=np.nan,
                   rise_rate_series="", rise_rate_kind="fitted_interval_average",
                   instantaneous_rise_rate=np.nan, rate_model="", rate_fit_order=0,
                   brightening_sigma=np.nan, fit_flags="", trend_series="[]", rise_rate_max_lower=np.nan)
    if bins.empty:
        return missing
    d = bins[(bins.snr >= c["snr_min"]) & np.isfinite(bins.magerr) & bins.magerr.gt(0)].copy()
    # Old measurements remain in the saved history, but cannot prove a current
    # decline. A non-detection is retained, without assigning it a magnitude.
    latest = bins.sort_values("mjd").groupby("fit_series").tail(1)
    active = latest.loc[latest.snr.ge(c["snr_min"]) & latest.mjd.ge(as_of - c["max_current_mag_age_days"]), "fit_series"]
    d = d[d.fit_series.isin(active)]
    details = []
    for series, g in d.groupby("fit_series", sort=True):
        g = g.sort_values("mjd")
        span = float(g.mjd.max() - g.mjd.min())
        entry = {"fit_series": str(series), "survey": str(g.survey.iloc[0]), "band": str(g.band.iloc[0]),
                 "history_bins": len(g), "history_span_days": span, "trend": "insufficient"}
        recent = g[g.mjd.ge(as_of - c["recent_rise_window_days"])]
        entry["recent_bins"] = len(recent)
        if len(g) < 2 or span < c["min_recent_rise_span_days"]:
            details.append(entry)
            continue
        if len(recent) < 2 or recent.mjd.max() - recent.mjd.min() < c["min_recent_rise_span_days"]:
            entry["trend"] = "insufficient_recent"
            details.append(entry)
            continue
        entry.update(temporal_brightness_change(recent))
        independent = recent.iloc[:-1][recent.iloc[:-1].mjd.le(recent.mjd.iloc[-1] - c["min_recent_rise_span_days"])]
        if independent.empty:
            details.append(entry)
            continue
        previous = independent.iloc[-1]
        last = recent.iloc[-1]
        pair_sigma = float((last.flux_ujy - previous.flux_ujy) /
                           np.hypot(previous.fluxerr_ujy, last.fluxerr_ujy))
        changes = []
        for i in range(1, len(recent)):
            earlier = recent.iloc[:i][recent.iloc[:i].mjd.le(recent.mjd.iloc[i] - c["min_recent_rise_span_days"])]
            if len(earlier):
                before, after = earlier.iloc[-1], recent.iloc[i]
                changes.append(float((after.flux_ujy - before.flux_ujy) /
                                     np.hypot(after.fluxerr_ujy, before.fluxerr_ujy)))
        entry["latest_pair_sigma"] = pair_sigma
        signal = entry["brightening_sigma"]
        up = signal > c["trend_sigma"] or any(x > c["trend_sigma"] for x in changes)
        down = signal < -c["fade_sigma"] or any(x < -c["fade_sigma"] for x in changes)
        entry["trend"] = ("mixed" if up and down else "rising" if up else
                          "fading" if signal < -c["fade_sigma"] and pair_sigma < -c["trend_sigma"] else
                          "uncertain" if down else
                          "possible_rise" if signal > c["possible_rise_sigma"] and pair_sigma > 0 else "flat")
        try:
            entry.update(fit_series_rate(recent, c))
        except (ValueError, np.linalg.LinAlgError):
            entry["fit_flags"] = ["rate_fit_unavailable"]
        if abs(pair_sigma) <= c["trend_sigma"]:
            entry.setdefault("fit_flags", []).append("latest_pair_change_not_significant")
        details.append(entry)
    rising = [e for e in details if e["trend"] == "rising"]
    possible = [e for e in details if e["trend"] == "possible_rise"]
    mixed = [e for e in details if e["trend"] == "mixed"]
    fading = [e for e in details if e["trend"] == "fading"]
    fitted = [e for e in details if "rise_rate" in e]
    assessed = [e for e in details if e["trend"] not in {"insufficient", "insufficient_recent"}]
    # One fading band does not veto a rising, mixed, flat or uncertain band.
    uncertain = [e for e in details if e["trend"] == "uncertain"]
    state = ("mixed" if mixed or ((rising or possible) and (fading or uncertain)) else "rising" if rising else
             "possible_rise" if possible else
             "fading" if assessed and all(e["trend"] == "fading" for e in assessed) else
             "uncertain" if fading or any(e["trend"] == "uncertain" for e in assessed) else
             "flat" if assessed else "insufficient")
    # Report one well-supported series explicitly, rather than averaging
    # physically different passband slopes. All per-series rates remain saved.
    choices = [e for e in rising + possible + mixed if "rise_rate" in e] or fitted
    chosen = sorted(choices, key=lambda e: (-e["rate_fit_bins"], -e["rate_fit_span_days"],
                                          e["rise_rate_err"], e["fit_series"]))[0] if choices else None
    result = {**missing, "trend": state, "rise_bins": sum(e["history_bins"] for e in details),
              "rise_span_days": max((e["history_span_days"] for e in details), default=0.),
              "n_fit_series": len(fitted), "rising_series": len(rising), "fading_series": len(fading),
              "possible_rising_series": len(possible),
              "mixed_series": len(mixed), "uncertain_series": len(uncertain)}
    if chosen:
        result.update({k: chosen[k] for k in ("rise_rate", "rise_rate_err", "instantaneous_rise_rate", "rate_model", "rate_fit_order")})
        result.update(trend_chi2=chosen["fit_reduced_chi2"], rise_rate_series=chosen["fit_series"],
                      brightening_sigma=chosen["brightening_sigma"],
                      rise_sigma=chosen["rise_rate"] / chosen["rise_rate_err"] if chosen["rise_rate_err"] > 0 else np.nan,
                      rise_rate_max=max(e["rise_rate"] for e in choices),
                      rise_rate_max_lower=max((e["rise_rate"] - c["rate_sigma"] * e["rise_rate_err"]
                                               for e in choices if e["rise_rate"] > 0 and np.isfinite(e["rise_rate_err"])), default=np.nan),
                      fit_flags="; ".join(sorted({flag for e in choices for flag in e["fit_flags"]})))
    serializable = [{k: (None if isinstance(v, float) and not np.isfinite(v) else v) for k, v in e.items()} for e in details]
    result["trend_series"] = json.dumps(serializable, sort_keys=True, allow_nan=False)
    return result


def measure_colours(bins, config, as_of):
    """Latest near-time pair per survey; never equate ZTF and Rubin passbands."""
    c = config["cuts"]
    if bins.empty:
        return []
    d = bins[(bins.snr >= c["snr_min"]) & np.isfinite(bins.mag)].copy()
    rows = []
    for survey, group in d.groupby("survey", sort=True):
        for pair, limit in c["blue_limits"].items():
            left, right = pair.split("-")
            a, b = group[group.band.eq(left)], group[group.band.eq(right)]
            possibilities = []
            for x in a.itertuples():
                near = b[b.mjd.sub(x.mjd).abs().le(c["colour_dt_days"])]
                if near.empty:
                    continue
                y = near.loc[near.mjd.sub(x.mjd).abs().idxmin()]
                possibilities.append(dict(survey=survey, pair=pair, colour=float(x.mag - y.mag),
                    error=float(np.hypot(x.magerr, y.magerr)), mjd=float((x.mjd + y.mjd) / 2),
                    dt=float(abs(x.mjd - y.mjd)), limit=float(limit)))
            if possibilities:
                rows.append(max(possibilities, key=lambda x: (x["mjd"], -x["dt"])))
    return rows


def long_rise_evidence(bins, config, as_of):
    """Soft evidence of extended brightening, not a continuous-rise claim.

    Both the early and late portions of a >15-day observed baseline must
    brighten in measured flux. First-detection age alone earns no bonus.
    """
    result = {"long_rise_supported": False, "rise_baseline_days": 0., "long_rise_series": ""}
    if bins.empty:
        return result
    cuts = config["cuts"]
    good = bins[bins.snr.ge(cuts["snr_min"]) & np.isfinite(bins.fluxerr_ujy) & bins.fluxerr_ujy.gt(0)]
    for series, data in good.groupby("fit_series"):
        data = data.sort_values("mjd")
        if len(data) < 4 or data.mjd.iloc[-1] < as_of - cuts["max_current_mag_age_days"]:
            continue
        span = float(data.mjd.iloc[-1] - data.mjd.iloc[0])
        if span <= config["ranking"]["long_rise_min_days"]:
            continue
        early, late = data.iloc[:len(data)//2], data.iloc[len(data)//2:]
        if any(block.mjd.max() - block.mjd.min() < cuts["min_recent_rise_span_days"] for block in (early, late)):
            continue
        if all(temporal_brightness_change(block)["brightening_sigma"] > cuts["trend_sigma"] for block in (early, late)):
            if span > result["rise_baseline_days"]:
                result.update(long_rise_supported=True, rise_baseline_days=span, long_rise_series=str(series))
    return result


def canonicalize(candidates, radius):
    """Merge only unambiguous, mutually close sky positions, independently of IDs."""
    if candidates.empty:
        return candidates.copy(), {}
    d = candidates.copy().drop_duplicates("object_key", keep="last").reset_index(drop=True)
    for col in ("tns_name", "tns_type", "tns_prefix", "sherlock", "host_type"):
        if col not in d:
            d[col] = ""
        d[col] = d[col].fillna("").astype(str)
    coords = SkyCoord(d.ra.to_numpy(float) * u.deg, d.dec.to_numpy(float) * u.deg)
    a, b, _, _ = search_around_sky(coords, coords, radius * u.arcsec)
    parent = list(range(len(d)))
    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, j in zip(a, b):
        parent[root(int(j))] = root(int(i))
    components = defaultdict(list)
    for i in range(len(d)):
        components[root(i)].append(i)
    rows, mapping = [], {}
    for indices in components.values():
        group = d.iloc[indices]
        names = {safe_name(n) for n in group.tns_name if n and n.lower() != "nan"}
        native = group[~group.survey.eq("TNS")]
        repeated_survey = native.survey.duplicated().any()
        mutually_close = all(coords[i].separation(coords[j]).arcsec <= radius + 1e-7 for i in indices for j in indices)
        prior_ambiguity = group.get("identity_ambiguous", pd.Series(False, index=group.index)).map(truth).any()
        ambiguous = len(names) > 1 or repeated_survey or not mutually_close or prior_ambiguity
        subgroups = [[i] for i in indices] if ambiguous else [indices]
        for subset in subgroups:
            g = d.iloc[subset]
            # Prefer a native position to a rounded TNS coordinate.
            preferred = g.assign(_tns=g.survey.eq("TNS")).sort_values(["_tns", "object_key"], kind="stable").iloc[0]
            row = preferred.drop(labels=["_tns"], errors="ignore").to_dict()
            own_names = sorted({safe_name(x) for x in g.tns_name if x})
            row["tns_name"] = own_names[0] if len(own_names) == 1 else ""
            key = "TNS:" + row["tns_name"] if row["tns_name"] else str(preferred.object_key)
            if ambiguous:
                key = str(preferred.object_key)
            row.update(object_key=key, identity_ambiguous=bool(ambiguous),
                native_keys=";".join(sorted(g.object_key.astype(str))),
                surveys=";".join(sorted(set(g.survey))))
            for col in ("tns_type", "tns_prefix", "sherlock", "host_type"):
                row[col] = ";".join(sorted({str(x) for x in g[col] if str(x)}))
            offsets = pd.to_numeric(g.get("sep_arcsec", pd.Series(dtype=float)), errors="coerce")
            row["sep_arcsec"] = float(offsets.min()) if offsets.notna().any() else np.nan
            if "last_mjd" in g:
                row["last_mjd"] = float(pd.to_numeric(g.last_mjd, errors="coerce").max())
            rows.append(row)
            for original in g.object_key:
                mapping[str(original)] = key
    result = pd.DataFrame(rows).reset_index(drop=True)
    # A shared external name must never join separate sky positions indirectly.
    duplicate = result.object_key.duplicated(keep=False)
    for i in result.index[duplicate]:
        native_keys = result.loc[i, "native_keys"].split(";")
        unique_key = native_keys[0]
        result.loc[i, "object_key"] = unique_key
        result.loc[i, "identity_ambiguous"] = True
        for original in native_keys:
            mapping[original] = unique_key
    return result, mapping


def label_tokens(value):
    return {x.strip().upper() for x in str(value or "").split(";") if x.strip() and x.lower() != "nan"}


def context_reasons(row, config):
    c, d = config["cuts"], config["discovery"]
    reasons = []
    if truth(row.get("identity_ambiguous")):
        reasons.append("ambiguous sky match")
    sep = number(row.get("sep_arcsec"))
    if not np.isfinite(sep) or not 0 <= sep < c["nuclear_radius_arcsec"]:
        reasons.append("nuclear offset missing or outside cut")
    classes = label_tokens(row.get("sherlock"))
    if c["sherlock_classes"] and not classes.intersection(c["sherlock_classes"]):
        reasons.append("Sherlock class outside allow-list")
    prefixes, types = label_tokens(row.get("tns_prefix")), label_tokens(row.get("tns_type"))
    agn = any(any(word in t for word in ("AGN", "QSO", "QUASAR", "BLAZAR", "BL LAC", "BLLAC")) for t in classes | types | label_tokens(row.get("host_type")))
    if not c["include_agn"] and (agn or truth(row.get("agn_match"))):
        reasons.append("known AGN context")
    if "VS" in classes or "CV" in classes:
        reasons.append("stellar context")
    known_stellar = {"CV", "CVNOVA", "NOVA", "DWARFNOVA", "CATACLYSMICVARIABLE", "YSO", "VS",
                     "VARIABLESTAR", "VARSTAR", "STAR", "LBV", "IMPOSTORSN", "SNIMPOSTOR", "MDWARF"}
    if {re.sub(r"[^A-Z0-9]", "", value) for value in types}.intersection(known_stellar):
        reasons.append("known stellar/non-TDE TNS classification")
    if prefixes.intersection(c["excluded_tns_prefixes"]):
        reasons.append("excluded TNS prefix")
    if c["exclude_confirmed_sne"] and any(t == "SN" or t.startswith("SN ") or t.startswith("SN-") for t in types):
        reasons.append("spectroscopically classified SN")
    named = bool(str(row.get("tns_name", "") or "").strip())
    if (d["tns_mode"] == "reported" and not named) or (d["tns_mode"] == "unreported" and named):
        reasons.append("TNS membership cut")
    return reasons


def nearest_catalogue(candidates, path, radius):
    if not path or not Path(path).exists():
        return pd.Series(False, index=candidates.index), pd.Series("not_checked", index=candidates.index)
    cat = pd.read_csv(path)
    if cat.empty:
        return pd.Series(False, index=candidates.index), pd.Series("no_catalogue_entries", index=candidates.index)
    if not {"ra", "dec"} <= set(cat):
        raise ValueError("A positional catalogue needs ra and dec columns")
    if candidates.empty:
        return pd.Series(dtype=bool), pd.Series(dtype=str)
    native = SkyCoord(cat.ra.to_numpy(float) * u.deg, cat.dec.to_numpy(float) * u.deg)
    target = SkyCoord(candidates.ra.to_numpy(float) * u.deg, candidates.dec.to_numpy(float) * u.deg)
    _, sep, _ = target.match_to_catalog_sky(native)
    mask = pd.Series(sep.arcsec <= radius, index=candidates.index)
    return mask, mask.map({True: "positional_match", False: "no_match_in_supplied_catalogue"})


def add_context(candidates, config, root):
    d = candidates.copy()
    for name, option in (("ea", "ea_file"), ("agn", "agn_file"), ("known_tde", "known_tde_file")):
        path = config["context"][option]
        if path:
            path = resolve_path(path, root)
        radius = config["context"]["known_tde_radius_arcsec"] if name == "known_tde" else config["context"]["ea_radius_arcsec"]
        d[name + "_match"], d[name + "_status"] = nearest_catalogue(d, path, radius)
    tns_tde = d.get("tns_type", pd.Series("", index=d.index)).fillna("").astype(str).str.contains(r"\bTDE\b|tidal disruption", case=False, regex=True)
    d.loc[tns_tde, "known_tde_match"] = True
    d.loc[tns_tde, "known_tde_status"] = "TNS_reported_TDE_type"
    d["ep_match"] = False
    d["ep_status"] = "no_notice_data"
    path = config["context"]["ep_file"]
    if path and resolve_path(path, root).exists() and resolve_path(path, root).stat().st_size:
        notices, issues = load_ep_json(resolve_path(path, root))
        if len(issues):
            LOG.warning("EP input has %s skipped/unsupported notices", len(issues))
        matched = match_ep(d, notices, config["context"]["ep_max_dt_days"])
        d["ep_match"] = d.object_key.isin(matched.object_key) if len(matched) else False
        d["ep_status"] = np.where(d.ep_match, "possible_positional_time_association", "no_match_in_supplied_notices")
    return d


def ml_classifier_family(record):
    model = str(record.get("classifier_name", record.get("classifier", "")))
    return re.sub(r"(_rubin_beta)_20\d{6}$", r"\1", model.casefold().replace("(beta)", "").strip())


def selected_ml_records(records, config):
    """Check every available full classifier's latest version per source.

    Keep all raw probabilities in the audit. Conditional taxonomy branches and
    superseded model versions do not independently veto or boost a target.
    """
    grouped = defaultdict(list)
    for record in records:
        if not isinstance(record, dict):
            continue
        family = ml_classifier_family(record)
        if family.endswith(("_top", "_transient", "_stochastic", "_periodic")):
            continue
        # Dated Rubin stamp releases and beta/stable BHRF releases are versions
        # of their own family. ATAT, BHRF and stamp classifiers remain separate.
        source = str(record.get("native_key") or record.get("survey") or "unspecified")
        grouped[(source, family)].append(record)
    chosen = []
    for group in grouped.values():
        def version(record):
            numbers = tuple(int(n) for n in re.findall(r"\d+", str(record.get("classifier_version", ""))))
            model = str(record.get("classifier_name", record.get("classifier", "")))
            stable = "beta" not in (model + str(record.get("classifier_version", ""))).casefold()
            return numbers, stable
        newest = max(version(record) for record in group)
        chosen.extend(record for record in group if version(record) == newest)
    return chosen


def ml_assessment(target, config):
    """Keep ML AGN, SN, NT and absent predictions in both survey streams."""
    payload = target.get("ml_probabilities", "[]")
    try:
        records = json.loads(payload) if isinstance(payload, str) else payload
    except (ValueError, TypeError):
        records = []
    records = records if isinstance(records, list) else []
    normalise = lambda value: re.sub(r"[^A-Z0-9]", "", str(value).upper())
    contaminants = {normalise(x) for x in config["ml"]["contaminant_classes"]}
    stellar = {normalise(x) for x in config["ml"]["stellar_classes"]}
    rejected, usable, tde = [], [], []
    for record in selected_ml_records(records, config):
        if not isinstance(record, dict):
            continue
        label = str(record.get("class_name", record.get("class", "")))
        probability = number(record.get("probability"))
        # A probability without a named model/class is not actionable evidence.
        classifier = record.get("classifier_name", record.get("classifier", ""))
        if not label or not classifier or not 0 <= probability <= 1:
            continue
        usable.append(record)
        name = normalise(label)
        protected = name in {"AGN", "NT", "UNKNOWN", "UNCLASSIFIED"} or name.startswith("SN") or name.startswith("SLSN")
        threshold = config["ml"]["stellar_probability"] if name in stellar else config["ml"]["contaminant_probability"]
        if not protected and name in contaminants | stellar and probability > threshold:
            rejected.append(f"{label}={probability:.3f} >{threshold:.3f} ({classifier}, {record.get('classifier_version', 'version unavailable')})")
        if name in {"TDE", "TIDALDISRUPTIONEVENT"} and not truth(record.get("cache_stale")):
            tde.append(probability)
    return {"ml_veto": bool(rejected), "ml_veto_detail": "; ".join(rejected),
            "ml_status": ("available_stale" if any(truth(r.get("cache_stale")) for r in usable)
                          else "available" if usable else str(target.get("ml_status") or "unavailable")),
            "ml_tde_probability": max(tde) if tde else np.nan,
            "ml_tde_class_available": bool(tde), "ml_record_count": len(usable),
            "ml_used_classifiers": json.dumps(sorted({str(r.get("classifier_name", r.get("classifier", ""))) + ":" + str(r.get("classifier_version", "")) for r in usable}))}


def normalise_ml_records(payload, inherited=None):
    """Unwrap documented probability records without mixing classifier models."""
    inherited = inherited or {}
    if isinstance(payload, list):
        return [row for item in payload for row in normalise_ml_records(item, inherited)]
    if not isinstance(payload, dict):
        return []
    context = dict(inherited)
    for key in ("classifier_name", "classifier_version", "classifier", "version"):
        if key in payload:
            context[key] = payload[key]
    classifier = context.get("classifier_name", context.get("classifier", ""))
    version = context.get("classifier_version", context.get("version", ""))
    if isinstance(classifier, dict):
        version = classifier.get("version", version)
        classifier = classifier.get("name", "")
    label = payload.get("class_name", payload.get("class", ""))
    if isinstance(label, dict):
        label = label.get("name", "")
    probability = number(payload.get("probability"))
    if classifier and label and 0 <= probability <= 1:
        return [{"classifier_name": str(classifier), "classifier_version": str(version),
                 "class_name": str(label), "probability": float(probability)}]
    for key in ("probabilities", "items", "data", "results"):
        if isinstance(payload.get(key), (list, dict)):
            return normalise_ml_records(payload[key], context)
    return []


def ml_cache_age_hours(saved, path, field="fetched_utc"):
    age = max(0., (time.time() - path.stat().st_mtime) / 3600.)
    try:
        stamp = datetime.fromisoformat(str(saved.get(field, "")).replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        age = max(age, (time.time() - stamp.timestamp()) / 3600.)
    except (TypeError, ValueError):
        pass
    return age


def load_cached_ml(candidates, runtime):
    """Apply available cache evidence before any ranking or stage deadline.

    A lookup not attempted during this run must not hide an already available
    stellar classification. This performs file reads only, never HTTP calls.
    Carried predictions remain intact; unavailable classifications stay allowed.
    """
    result = candidates.copy()
    if not runtime.config["ml"]["enabled"] or result.empty:
        return result
    if "ml_status" not in result:
        result["ml_status"] = "not_requested"
    if "ml_probabilities" not in result:
        result["ml_probabilities"] = "[]"
    if "ml_lookup_attempted" not in result:
        result["ml_lookup_attempted"] = False
    if "ml_lookup_completed" not in result:
        result["ml_lookup_completed"] = False
    directory = runtime.cache / "ml"
    files = {path.name: path for path in directory.glob("*.json")} if directory.is_dir() else {}
    loaded = 0
    for index, target in result.iterrows():
        existing = target.get("ml_probabilities", "[]")
        try:
            existing = json.loads(existing) if isinstance(existing, str) else existing
        except (ValueError, TypeError):
            existing = []
        if isinstance(existing, list) and existing:
            if str(target.get("ml_status", "")) in {"", "nan", "not_requested", "deferred", "deferred_time_budget"}:
                result.loc[index, "ml_status"] = "available"
            continue
        records, statuses, completed = [], [], []
        native = str(target.get("native_keys") or target.object_key).split(";")
        for key in native:
            survey, _, oid = key.partition(":")
            if survey not in {"LSST", "ZTF"} or not re.fullmatch(r"[A-Za-z0-9_]+", oid):
                continue
            path = files.get(hashlib.sha256(key.encode()).hexdigest() + ".json")
            if path is None:
                continue
            try:
                saved = json.loads(path.read_text())
                age = ml_cache_age_hours(saved, path)
                historical = not saved.get("probabilities") and bool(saved.get("last_known_probabilities"))
                evidence_age = ml_cache_age_hours(saved, path, "last_known_fetched_utc") if historical else age
                if evidence_age >= runtime.config["ml"]["stale_cache_hours"]:
                    continue
                state = saved.get("status", "")
                if state not in {"available", "no_classifications", "no_supported_probabilities"}:
                    continue
                raw = normalise_ml_records(saved.get("probabilities") or saved.get("last_known_probabilities", []))
                stale = historical or age >= runtime.config["ml"]["cache_hours"]
                records.extend({**record, "provider": "ALeRCE", "survey": survey, "native_key": key,
                                "object_key": str(target.object_key),
                                "fetched_utc": record.get("fetched_utc") or (saved.get("last_known_fetched_utc", "") if historical else saved.get("fetched_utc", "")),
                                "cache_stale": stale or truth(record.get("cache_stale")),
                                "cache_age_hours": max(evidence_age, number(record.get("cache_age_hours"), 0.))}
                               for record in raw)
                statuses.append("available_stale" if stale and raw else "expired_empty" if stale else state)
                completed.append(age < runtime.config["ml"]["cache_hours"])
            except (OSError, ValueError, KeyError, TypeError):
                continue
        if statuses:
            result.loc[index, "ml_probabilities"] = json.dumps(records, sort_keys=True)
            result.loc[index, "ml_status"] = ("available_stale" if records and any(r.get("cache_stale") for r in records)
                                              else "available" if records else ";".join(sorted(set(statuses))))
            result.loc[index, "ml_lookup_attempted"] = bool(completed) and all(completed)
            result.loc[index, "ml_lookup_completed"] = bool(completed) and all(completed)
            loaded += 1
    if loaded:
        runtime.events.append({"stage": "ML cache", "targets_loaded": loaded, "new_http_calls": 0})
        LOG.info("ML cache: loaded classifications/status for %s targets before ranking; no HTTP requests", loaded)
    return result


def fetch_ml(candidates, review, runtime, requested_keys=None, deadline=None):
    """Paced, concurrent public probability lookups with explicit missing states."""
    result = candidates.copy()
    if "ml_lookup_attempted" not in result:
        result["ml_lookup_attempted"] = False
    if "ml_lookup_completed" not in result:
        result["ml_lookup_completed"] = False
    m = runtime.config["ml"]
    if not m["enabled"]:
        result["ml_status"], result["ml_probabilities"] = "disabled", "[]"
        return result, pd.DataFrame(), pd.DataFrame()
    directory = runtime.cache / "ml"
    directory.mkdir(parents=True, exist_ok=True)
    keys = set(requested_keys) if requested_keys is not None else set(ranked_provisional(review).head(m["max_targets"]).object_key)
    jobs = []
    for index, target in result.iterrows():
        if target.object_key not in keys:
            if not str(target.get("ml_status", "")) or str(target.get("ml_status")) == "nan":
                result.loc[index, "ml_status"] = "not_requested"
            if not isinstance(target.get("ml_probabilities"), str) or not target.get("ml_probabilities"):
                result.loc[index, "ml_probabilities"] = "[]"
            continue
        native = str(target.get("native_keys") or target.object_key).split(";")
        for key in native:
            survey, _, oid = key.partition(":")
            if survey in {"LSST", "ZTF"} and re.fullmatch(r"[A-Za-z0-9_]+", oid):
                jobs.append((index, str(target.object_key), key, survey, oid))
    lock, blocked = threading.Lock(), set()
    pacing = {"next": time.monotonic()}
    deadline = deadline if deadline is not None else runtime.started + runtime.config["runtime"]["max_runtime_seconds"] - 30.
    def obtain(job):
        index, canonical, key, survey, oid = job
        path = directory / (hashlib.sha256(key.encode()).hexdigest() + ".json")
        cached, probabilities, state, fetched = False, [], "unavailable", ""
        attempted, prior, prior_fetched, prior_age = False, [], "", 0.
        try:
            carried = result.loc[index].get("ml_probabilities", "[]")
            try:
                carried = json.loads(carried) if isinstance(carried, str) else carried
            except (TypeError, ValueError):
                carried = []
            prior = [r for r in carried if isinstance(r, dict) and r.get("native_key", key) == key] if isinstance(carried, list) else []
            saved = {}
            if path.exists():
                try:
                    saved = json.loads(path.read_text())
                except (ValueError, OSError):
                    saved = {}
                historical = not saved.get("probabilities") and bool(saved.get("last_known_probabilities"))
                prior_age = ml_cache_age_hours(saved, path, "last_known_fetched_utc" if historical else "fetched_utc")
                if prior_age < m["stale_cache_hours"]:
                    prior = normalise_ml_records(saved.get("probabilities") or saved.get("last_known_probabilities", [])) or prior
                    prior_fetched = saved.get("last_known_fetched_utc", "") if historical else saved.get("fetched_utc", "")
            if saved.get("status") in {"available", "no_classifications", "no_supported_probabilities"} and ml_cache_age_hours(saved, path) < m["cache_hours"]:
                probabilities, state, cached = saved["probabilities"], saved["status"], True
                fetched = saved.get("fetched_utc", "")
            else:
                runtime.check_time()
                if time.monotonic() >= deadline:
                    raise BudgetExceeded("ML stage time allowance exhausted")
                with lock:
                    if survey in blocked:
                        raise BudgetExceeded("ML provider deferred after rate limit")
                    delay = max(0., pacing["next"] - time.monotonic())
                    pacing["next"] = max(pacing["next"], time.monotonic()) + runtime.config["alerce"]["min_interval_seconds"]
                if delay:
                    time.sleep(delay)
                if time.monotonic() >= deadline:
                    raise BudgetExceeded("ML stage time allowance exhausted")
                if survey == "ZTF":
                    url = "https://api.alerce.online/ztf/v1/objects/" + quote(oid, safe="") + "/probabilities"
                    parameters = None
                else:
                    url = "https://api-lsst.alerce.online/probability_api/probability"
                    parameters = {"survey_id": "lsst", "oid": oid}
                timeout = min(10., runtime.request_timeout(deadline))
                attempted = True
                response = requests.get(url, params=parameters, timeout=timeout, allow_redirects=False)
                fetched = datetime.now(timezone.utc).isoformat()
                if response.status_code == 429:
                    with lock:
                        blocked.add(survey)
                    state = "deferred"
                elif response.status_code in {204, 404}:
                    state = "no_classifications"
                elif response.status_code != 200:
                    state = "unavailable"
                else:
                    probabilities = normalise_ml_records(response.json())
                    state = "available" if probabilities else "no_supported_probabilities"
                if probabilities and prior:
                    present = {ml_classifier_family(r) for r in probabilities}
                    probabilities.extend({**r, "cache_stale": True, "fetched_utc": r.get("fetched_utc") or prior_fetched,
                                          "cache_age_hours": prior_age}
                                         for r in prior if ml_classifier_family(r) not in present)
                if state in {"available", "no_classifications", "no_supported_probabilities"}:
                    json_file(path, {"status": state, "probabilities": probabilities, "fetched_utc": fetched, "native_key": key,
                                    "last_known_probabilities": probabilities or prior,
                                    "last_known_fetched_utc": fetched if probabilities else prior_fetched})
        except BudgetExceeded:
            state = "deferred_time_budget"
        except (requests.RequestException, ValueError, OSError, KeyError):
            state = "unavailable"
        refresh_state = state
        stale = bool(prior and not probabilities)
        if stale:
            probabilities, fetched, state = prior, prior_fetched, "available_stale"
        labelled = [{**record, "provider": "ALeRCE", "survey": survey, "native_key": key,
                     "object_key": canonical, "fetched_utc": record.get("fetched_utc") or fetched,
                     "cache_stale": stale or truth(record.get("cache_stale")),
                     "cache_age_hours": max(prior_age if stale else 0., number(record.get("cache_age_hours"), 0.))} for record in probabilities]
        has_stale_evidence = any(truth(r.get("cache_stale")) for r in labelled)
        if has_stale_evidence:
            state = "available_stale"
        status = {"object_key": canonical, "native_key": key, "provider": "ALeRCE", "status": state, "cached": cached,
                  "lookup_attempted": attempted or cached, "refresh_status": refresh_state, "stale_evidence": has_stale_evidence,
                  "lookup_completed": cached or refresh_state in {"available", "no_classifications", "no_supported_probabilities"}}
        return index, labelled, status
    grouped, states, records, statuses = defaultdict(list), defaultdict(list), [], []
    with ThreadPoolExecutor(max_workers=runtime.config["alerce"]["workers"]) as executor:
        for index, probabilities, status in executor.map(obtain, jobs):
            grouped[index].extend(probabilities)
            states[index].append(status["status"])
            records.extend(probabilities)
            statuses.append(status)
    for index, target in result.iterrows():
        if target.object_key not in keys:
            continue
        probabilities = grouped[index]
        result.loc[index, "ml_probabilities"] = json.dumps(probabilities, sort_keys=True)
        result.loc[index, "ml_status"] = ("available_stale" if any(r.get("cache_stale") for r in probabilities) else "available" if probabilities else
            "deferred_time_budget" if states[index] and all(s in {"deferred", "deferred_time_budget"} for s in states[index]) else
            ";".join(sorted(set(states[index]))) or "unavailable")
        own = [row for row in statuses if row["object_key"] == target.object_key]
        result.loc[index, "ml_lookup_attempted"] = bool(own) and all(row["lookup_attempted"] for row in own)
        result.loc[index, "ml_lookup_completed"] = bool(own) and all(row["lookup_completed"] for row in own)
        result.loc[index, "ml_refresh_status"] = ";".join(sorted({row["refresh_status"] for row in own})) if own else "no_native_counterpart"
        if not own:
            result.loc[index, "ml_status"] = "no_native_counterpart"
    runtime.events.append({"stage": "ML", "targets_requested": len(keys), "native_lookups": len(statuses),
                           "probability_records": len(records), "missing_policy": "keep with flag"})
    runtime.ml_status_rows.extend(statuses)
    return result, pd.DataFrame(records), pd.DataFrame(statuses)


def check_all_candidate_ml(candidates, runtime, as_of):
    """Check all eligible recent candidates before history work or ranking.

    Fresh cached results count as checks. Provider failures and deferred
    requests remain distinct from a successful lookup with no classifier.
    """
    result = load_cached_ml(candidates, runtime)
    eligible = [row["object_key"] for row in result.to_dict("records")
                if not context_reasons(row, runtime.config)
                and (not np.isfinite(number(row.get("last_mjd"))) or
                     number(row.get("last_mjd")) >= as_of - runtime.config["discovery"]["pool_days"])]
    if not runtime.config["ml"]["enabled"] or not eligible:
        return result
    deadline = min(time.monotonic() + runtime.config["ml"]["max_seconds"], runtime.enrichment_deadline())
    LOG.info("ML screening: checking all %s eligible candidates before light-curve retrieval", len(eligible))
    result, _, statuses = fetch_ml(result, pd.DataFrame(), runtime, requested_keys=eligible, deadline=deadline)
    checked = result.object_key.isin(eligible) & result.get("ml_lookup_completed", pd.Series(False, index=result.index)).map(truth)
    attempted = int((result.object_key.isin(eligible) & result.get("ml_lookup_attempted", pd.Series(False, index=result.index)).map(truth)).sum())
    count = int(checked.sum())
    pending = len(eligible) - count
    runtime.events.append({"stage": "ML cohort coverage", "eligible_candidates": len(eligible),
                           "checked_candidates": count, "pending_candidates": pending,
                           "attempted_candidates": attempted, "native_lookups": len(statuses)})
    LOG.info("ML coverage: %s/%s lookups attempted; %s completed; %s incomplete", attempted, len(eligible), count, pending)
    if pending:
        runtime.issue("ML coverage", f"{pending}/{len(eligible)} eligible candidates have incomplete lookup attempts; see ml_status.csv")
    return result


def screen_shortlist_ml(candidates, photometry, histories, runtime, as_of):
    """Attempt ML for every final candidate and requested ATLAS target.

    After a contaminant is removed, examine its replacement. Unavailable ML
    is kept; a lookup never attempted is labelled pending, not unavailable.
    """
    config = runtime.config
    candidates = load_cached_ml(candidates, runtime)
    attempted, probability_rows, status_rows = set(), [], []
    for row in candidates.to_dict("records"):
        if (truth(row.get("ml_lookup_completed")) or
                str(row.get("ml_status", "")) not in {"", "nan", "not_requested", "deferred", "deferred_time_budget", "available_stale", "expired_empty"}):
            attempted.add(row["object_key"])
    calls = 0
    feature_cache = {}
    review, top, bins, colours = evaluate(candidates, photometry, config, as_of, histories, _feature_cache=feature_cache)
    # Photometric fitting must not consume the entire ML request allowance
    # before even one classifier lookup can begin.
    deadline = min(time.monotonic() + config["ml"]["shortlist_max_seconds"], runtime.enrichment_deadline())
    while True:
        if not config["ml"]["enabled"]:
            break
        ordered = ranked_provisional(review)
        eligible = ordered[ordered.brightness_eligible].head(config["ranking"]["top_n"])
        atlas = ordered.head(config["atlas"]["top_n"]) if config["atlas"]["enabled"] else ordered.iloc[:0]
        needed = list(dict.fromkeys(list(eligible.object_key) + list(atlas.object_key)))
        pending = [key for key in needed if key not in attempted]
        if not pending:
            break
        if time.monotonic() >= deadline:
            runtime.issue("ML coverage", "ML time allowance exhausted; unchecked objects remain pending")
            break
        try:
            runtime.check_time()
        except BudgetExceeded:
            runtime.issue("ML coverage", "Run deadline reached; unchecked shortlist entries remain pending")
            break
        allowance = config["ml"]["max_targets"] - calls
        if allowance <= 0:
            runtime.issue("ML coverage", "Shortlist ML budget exhausted; unchecked objects remain pending")
            break
        pending = pending[:allowance]
        candidates, probabilities, statuses = fetch_ml(candidates, review, runtime, requested_keys=pending, deadline=deadline)
        attempted.update(pending)
        calls += len(pending)
        probability_rows.append(probabilities)
        status_rows.append(statuses)
        review, top, bins, colours = evaluate(candidates, photometry, config, as_of, histories, _feature_cache=feature_cache)
    return (candidates, review, top, bins, colours,
            pd.concat(probability_rows, ignore_index=True) if probability_rows else None,
            pd.concat(status_rows, ignore_index=True) if status_rows else None)


def latest_brightness(data, target, config, as_of):
    """Newest calibrated detection, never a historical minimum magnitude.

    A broker summary is saved as a hint but cannot establish the final 21-mag
    cut: its band/epoch may be ambiguous. New non-detections supersede the old
    detection in their own measurement series.
    """
    c = config["cuts"]
    good = data[data.mjd.le(as_of) & data.photometry_kind.isin(["difference", "host_subtracted"])
                & ~data.quality_bad.map(truth) & np.isfinite(data.flux_ujy)
                & np.isfinite(data.fluxerr_ujy) & data.fluxerr_ujy.gt(0)
                & (data.quality.isna() | data.quality.ge(c["quality_min"]))].copy() if len(data) else data
    latest = None
    if len(good):
        series = ["survey", "band", "series_id", "reference_id", "origin_object_id"]
        visits = good.sort_values("mjd").groupby(series, dropna=False).tail(1)
        detections = visits[visits.flux_ujy.div(visits.fluxerr_ujy).ge(c["snr_min"])]
        if len(detections):
            latest = detections.sort_values(["mjd", "survey", "band"], kind="stable").iloc[-1]
    magnitude = ujy_to_ab(latest.flux_ujy) if latest is not None else np.nan
    epoch = float(latest.mjd) if latest is not None else np.nan
    age = float(as_of - epoch)
    confirmed = bool(np.isfinite(magnitude) and age <= config["discovery"]["pool_days"])
    state = ("current_detection" if confirmed and age <= c["max_current_mag_age_days"] else
             "older_detection_needs_refresh" if confirmed else "stale_detection" if latest is not None else
             "no_usable_detection" if len(good) else "broker_summary_unverified")
    return {"latest_mag": float(magnitude), "latest_mjd": epoch, "latest_mag_age_days": age,
            "latest_band": str(latest.band) if latest is not None else "",
            "latest_survey": str(latest.survey) if latest is not None else "",
            "brightness_state": state, "brightness_confirmed": confirmed,
            "broker_summary_mag": number(target.get("summary_mag")),
            "broker_last_mjd": number(target.get("last_mjd"))}


def ranked_provisional(review):
    if review.empty:
        return review.copy()
    return review[review.selected].sort_values(
        ["ranking_tier", "combined_score", "colour_margin", "rise_score", "latest_mjd", "object_key"],
        ascending=[True, False, False, False, False, True], kind="stable", na_position="last")


def colour_evidence(colours, config, as_of):
    """A colour consistent with blue is not necessarily measured blue.

    Positive blue evidence uses the measured value. Prefer a reliable g-r;
    use r-i or i-z if it is missing/too uncertain. Slightly red measurements
    stay as lower-priority candidates; a strongly red primary colour vetoes.
    The ranking blue_preference is separate from the red-veto significance
    test, so adjusting priority never changes scientific pool membership.
    """
    cuts = config["cuts"]
    recent = [x for x in colours if as_of - x["mjd"] <= cuts["max_current_mag_age_days"]]
    evidence = recent or colours
    reliable = [x for x in evidence if x["error"] <= cuts["max_colour_error"]]
    # Prefer reliable g-r. Use redder pairs when g-r is unavailable or too
    # uncertain; do not cherry-pick whichever pair happens to look bluest.
    best = None
    for pair in ("g-r", "u-g", "r-i", "i-z", "z-y"):
        available = [x for x in reliable if x["pair"] == pair]
        if available:
            best = min(available, key=lambda x: (x["error"], -x["mjd"]))
            break
    if best is None and evidence:
        best = min(evidence, key=lambda x: (x["error"], -x["mjd"]))
    # Ranking preferences are independent of the inclusive red-veto rules.
    # Tightening a blue preference must never reject an additional candidate.
    priority_limit = config["ranking"]["blue_preference"][best["pair"]] if best else np.nan
    blue = bool(best and best["error"] <= cuts["max_colour_error"] and best["colour"] <= priority_limit)
    reject = bool(best and best in recent and best["colour"] > cuts["red_limits"][best["pair"]]
                  and best["colour"] - cuts["colour_sigma"] * best["error"] > best["limit"])
    margin = float(priority_limit - best["colour"]) if best else np.nan
    state = ("red" if reject else "measured_blue" if blue and recent else
             "measured_blue_older" if blue else "uncertain" if evidence else "missing")
    return {"colour_state": state, "colour_rejected": reject, "measured_blue": bool(blue),
            "colour_margin": margin, "rank_colour_pair": best["pair"] if best else "",
            "rank_colour_survey": best["survey"] if best else "",
            "rank_colour_value": best["colour"] if best else np.nan,
            "rank_colour_error": best["error"] if best else np.nan,
            "rank_colour_limit": priority_limit,
            "rank_colour_age_days": as_of - best["mjd"] if best else np.nan,
            "colour_age_days": as_of - max((x["mjd"] for x in colours), default=np.nan)}


def observing_top(review, config):
    pool = ranked_provisional(review)
    if pool.empty:
        return pool
    result = pool[pool.observing_eligible].head(config["ranking"]["top_n"]).copy()
    result["provisional_rank"] = result["rank"]
    result["rank"] = np.arange(1, len(result) + 1)
    return result


def evaluate(candidates, photometry, config, as_of, history_status=None, _feature_cache=None):
    """Inclusive scientific shortlist, followed by a separate brightness gate.

    The internal cache is scoped to one ML screening call, whose photometry
    is immutable. It avoids refitting all light curves after ML-only changes.
    New data, configuration or cutoff always invalidate these cached features.
    """
    cache = _feature_cache if _feature_cache is not None else {}
    signature = (id(photometry), float(as_of), json.dumps(config, sort_keys=True, default=str))
    if cache.get("signature") != signature:
        cache.clear()
        cache.update(signature=signature, photometry=photometry, bins=nightly_bins(photometry, config, as_of), features={})
    bins = cache["bins"]
    c, r = config["cuts"], config["ranking"]
    rows, colour_rows = [], []
    histories = {}
    if history_status is not None and len(history_status):
        histories = {str(key): set(group.status.astype(str)) for key, group in history_status.groupby("object_key")}
    available = set(photometry.object_key.astype(str)) if len(photometry) else set()
    bin_groups = {str(key): group for key, group in bins.groupby("object_key", sort=False)} if len(bins) else {}
    raw_groups = {str(key): group for key, group in photometry.groupby("object_key", sort=False)} if len(photometry) else {}
    empty_bins = bins.iloc[:0]
    empty_raw = photometry.iloc[:0]
    for target in candidates.to_dict("records"):
        key = target["object_key"]
        local = bin_groups.get(str(key), empty_bins)
        raw = raw_groups.get(str(key), empty_raw)
        if key not in cache["features"]:
            cache["features"][key] = dict(trend=joint_trend(local, config, as_of),
                duration=long_rise_evidence(local, config, as_of), colours=measure_colours(local, config, as_of),
                brightness=latest_brightness(raw, target, config, as_of))
        feature = cache["features"][key]
        trend, duration, colours = dict(feature["trend"]), feature["duration"], feature["colours"]
        colour_rows.extend({"object_key": key, **colour} for colour in colours)
        context = context_reasons(target, config)
        activity = max(number(target.get("last_mjd"), -np.inf),
                       number(feature["brightness"].get("latest_mjd"), -np.inf))
        if np.isfinite(activity) and activity < as_of - config["discovery"]["pool_days"]:
            context.append("no activity within configured discovery window")
        reasons = list(context)
        ml = ml_assessment(target, config)
        if ml["ml_veto"]:
            reasons.append("ML contaminant: " + ml["ml_veto_detail"])
        statuses = histories.get(str(key), set())
        history_state = ("partial_history" if key in available and statuses.intersection({"failed", "deferred", "cached_stale"}) else
                         "history_available" if key in available else "history_failed" if "failed" in statuses else
                         "history_deferred" if "deferred" in statuses else "history_empty" if statuses else "not_processed")
        unassessed = history_state in {"not_processed", "history_failed", "history_deferred", "history_empty"}
        if unassessed:
            trend["trend"] = "not_assessed"
        positive = local[local.snr.ge(c["snr_min"])] if len(local) else local
        nights = int(np.floor(positive.mjd).nunique()) if len(positive) else 0
        detections = int(positive.n_raw.sum()) if len(positive) else 0
        epochs = int(positive[["survey", "band", "fit_series", "night"]].drop_duplicates().shape[0]) if len(positive) else 0
        if trend["trend"] == "fading":
            reasons.append("convincingly fading in recent independent epochs")
        if c["max_rise_rate"] is not None and trend["rise_rate_max_lower"] > c["max_rise_rate"]:
            reasons.append("rise faster than configured maximum")
        colour = colour_evidence(colours, config, as_of)
        if colour["colour_rejected"]:
            reasons.append("confidently red primary colour")
        flags = [x for x in trend["fit_flags"].split("; ") if x]
        if not colours:
            flags.append("colour_missing_kept")
        elif colour["colour_age_days"] > c["max_current_mag_age_days"]:
            flags.append("colour_measurements_not_current")
        if colour["colour_state"] == "uncertain":
            flags.append("colour_uncertain_kept_not_called_blue")
        if unassessed:
            flags.append("history_" + history_state + "_kept")
        if trend["trend"] not in {"rising", "fading"}:
            flags.append("trend_" + trend["trend"] + "_kept")
        if not np.isfinite(trend["rise_rate"]):
            flags.append("rise_rate_missing_kept")
        if history_state == "partial_history":
            flags.append("partial_history")
        if ml["ml_record_count"] == 0:
            flags.append("ML_lookup_pending_kept" if ml["ml_status"] in {"not_requested", "deferred", "deferred_time_budget"} else "ML_unavailable_kept")
        if ml["ml_status"] == "available_stale":
            flags.append("last_known_ML_evidence_used_refresh_needed")
        classification_conflict = "known_TDE_with_ML_contaminant_veto" if truth(target.get("known_tde_match")) and ml["ml_veto"] else ""
        if classification_conflict:
            flags.append(classification_conflict)
        if str(target.get("tns_lookup_status", "")) == "not_checked":
            flags.append("tns_classification_not_rechecked")
        if not c["dec_min"] <= number(target.get("dec")) <= c["dec_max"]:
            reasons.append("declination outside configured programme")
        colour_score = float(1 / (1 + np.exp(np.clip(-colour["colour_margin"] / r["colour_scale_mag"], -50, 50)))) if colours else .5
        # Evidence for brightening supplies priority, rather than preferring
        # an arbitrarily tiny positive fitted slope. A 0.3 mag/day TDE rise
        # need not rank below a 0.03 mag/day rise at the same colour/state.
        rise_score = {"rising": 1., "possible_rise": .75, "mixed": .75}.get(trend["trend"], .5)
        tde_bonus = min(r["tde_bonus"], .01) * ml["ml_tde_probability"] if ml["ml_tde_class_available"] else 0.
        duration_bonus = r["long_rise_bonus"] if duration["long_rise_supported"] else 0.
        # E+A/EP belong to separate selectors. Old settings cannot alter merit.
        bonus = tde_bonus + duration_bonus
        combined_score = float(np.clip(r["colour_weight"] * colour_score + r["rise_weight"] * rise_score + bonus, 0, 1))
        # Blue objects with rising evidence lead. All other assessed objects
        # share the combined-score ordering: a red possible-riser cannot
        # bypass the colour penalty just by occupying a separate tier.
        ranking_tier = (2 if unassessed else 0 if colour["measured_blue"] and
                        trend["trend"] in {"rising", "possible_rise", "mixed"} else 1)
        brightness = feature["brightness"]
        if brightness["brightness_state"] == "older_detection_needs_refresh":
            flags.append("brightness_older_than_recent_window_needs_refresh")
        atlas_points = raw[raw.survey.eq("ATLAS") & raw.mjd.le(as_of)] if len(raw) else raw
        observing_reasons = []
        if not brightness["brightness_confirmed"]:
            observing_reasons.append("current brightness unconfirmed; await new data/ATLAS")
        elif brightness["latest_mag"] > c["mag_limit"] + 1e-8:
            observing_reasons.append("newest detection fainter than observing limit")
        brightness_eligible = not observing_reasons
        rows.append({**target, **trend, **ml, **brightness, **colour, **duration,
            "selected": not reasons, "reasons": "; ".join(reasons),
            "observing_eligible": not reasons and not observing_reasons,
            "brightness_eligible": brightness_eligible,
            "observing_reasons": "; ".join(observing_reasons), "history_state": history_state,
            "review_flags": "; ".join(sorted(set(flags))),
            "assessment_state": "context_rejected" if context else "ml_rejected" if ml["ml_veto"] else
                                "not_assessed" if unassessed else "insufficient_data" if trend["trend"] == "insufficient" else "evaluated",
            "merit": 0., "combined_score": combined_score, "colour_score": float(colour_score),
            "rise_score": float(rise_score), "bonus_score": float(bonus), "ranking_tier": ranking_tier,
            "long_rise_bonus": duration_bonus,
            "rank_state": "pending_history" if unassessed else "measured_features" if colours and trend["trend"] in {"rising", "possible_rise", "mixed"} else "partial_features",
            "classification_conflict": classification_conflict,
            "atlas_points": len(atlas_points), "atlas_latest_mjd": float(atlas_points.mjd.max()) if len(atlas_points) else np.nan,
            "n_nights": nights, "n_detections": detections, "n_epoch_bins": epochs,
            "colours": json.dumps(colours, sort_keys=True), "score_is_tde_probability": False})
    columns = ["object_key", "selected", "observing_eligible", "reasons", "observing_reasons", "merit",
               "latest_mag", "latest_mjd", "ra", "dec", "tns_name"]
    review = pd.DataFrame(rows) if rows else pd.DataFrame(columns=columns)
    review["rank"] = pd.Series(pd.NA, index=review.index, dtype="Int64")
    if review.empty:
        review["selected"] = review["selected"].astype(bool)
        review["observing_eligible"] = review["observing_eligible"].astype(bool)
        return review, review.copy(), bins, pd.DataFrame(colour_rows)
    selected = ranked_provisional(review)
    assessed = selected[selected.rank_state.ne("pending_history")]
    review.loc[assessed.index, "rank"] = np.arange(1, len(assessed) + 1)
    if len(assessed):
        review.loc[assessed.index, "merit"] = (len(assessed) - np.arange(len(assessed))) / len(assessed)
    top = review.loc[selected.head(r["top_n"]).index].copy()
    return review, top, bins, pd.DataFrame(colour_rows)


PHOT_COLUMNS = [
    "object_key", "origin_object_id", "survey", "broker", "band", "mjd", "mjd_native",
    "native_time_scale", "flux_ujy", "fluxerr_ujy", "mag", "magerr", "limmag",
    "is_detection", "is_alert", "quality", "quality_metric", "quality_bad",
    "photometry_kind", "series_id", "measurement_id", "upper_limit_sigma", "origin_file",
    "exposure_id", "reference_id", "rb", "drb", "rb_version", "drb_version", "is_limit_only", "correction_dubious"
]

def empty_photometry():
    return pd.DataFrame(columns=PHOT_COLUMNS)

def ab_to_ujy(mag):
    return np.power(10.0, (23.9 - np.asarray(mag, dtype=float)) / 2.5)

def ujy_to_ab(flux):
    f = np.asarray(flux, dtype=float)
    out = np.full(f.shape, np.nan)
    valid = np.isfinite(f) & (f > 0)
    out[valid] = 23.9 - 2.5 * np.log10(f[valid])
    return out.item() if out.ndim == 0 else out

def utc_mjd(values, scale="utc", fmt="mjd"):
    return np.atleast_1d(Time(values, format=fmt, scale=scale).utc.mjd)

def number(value, default=np.nan):
    try:
        return float(value) if value is not None else default
    except (TypeError, ValueError):
        return default

def truth(value):
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if value is None or pd.isna(value):
        return False
    if isinstance(value,(int,float,np.number)):
        return bool(value==1)
    return str(value).strip().lower() in {"1", "true", "t", "yes", "+"}

def text_id(value):
    """Preserve integer identifiers; reject floats that may already have lost precision."""
    if value is None or pd.isna(value):
        return ""
    if isinstance(value,(float,np.floating)):
        if abs(value)>=2**53:
            raise ValueError("An identifier arrived as an imprecise float; use the original string/integer")
        return str(int(value)) if value.is_integer() else str(value)
    return str(value)

def _row(key, survey, broker, band, time_value, *, scale="utc", fmt="mjd", flux=np.nan,
         err=np.nan, limit=np.nan, is_alert=True, quality=np.nan, quality_metric="missing",
         bad=False, kind="difference", series=None, measurement_id="", origin_id="", origin_file="",
         limit_sigma=5.0, exposure_id="", reference_id="", rb=np.nan, drb=np.nan,
         rb_version="", drb_version="",correction_dubious=False):
    if not np.isfinite(number(time_value)):
        return None
    native_mjd = number(time_value) - (2400000.5 if fmt == "jd" else 0.0)
    if not np.isfinite(limit_sigma) or limit_sigma<=0:
        raise ValueError("upper_limit_sigma must be finite and positive")
    f, e = number(flux), number(err)
    detected = np.isfinite(f) and np.isfinite(e) and e > 0 and f > 0 and f/e >= limit_sigma
    positive_measurement = np.isfinite(f) and f > 0 and np.isfinite(e) and e > 0
    mag = ujy_to_ab(f) if positive_measurement else np.nan
    magerr = (2.5/np.log(10))*e/f if positive_measurement else np.nan
    lim = number(limit)
    if not np.isfinite(lim) and np.isfinite(e) and e > 0:
        lim = ujy_to_ab(limit_sigma*e)
    return dict(
        object_key=str(key), origin_object_id=text_id(origin_id) or str(key).split(":", 1)[-1],
        survey=survey.upper(), broker=broker, band=str(band), mjd=float(utc_mjd(native_mjd, scale)[0]),
        mjd_native=native_mjd, native_time_scale=scale, flux_ujy=f, fluxerr_ujy=e, mag=mag,
        magerr=magerr, limmag=lim, is_detection=detected, is_alert=bool(is_alert),
        quality=number(quality), quality_metric=quality_metric, quality_bad=bool(bad),
        photometry_kind=kind, series_id=series or f"{survey.upper()}:{band}:{kind}",
        measurement_id=text_id(measurement_id), upper_limit_sigma=limit_sigma, origin_file=origin_file,
        exposure_id=text_id(exposure_id),reference_id=text_id(reference_id),rb=number(rb),drb=number(drb),
        rb_version=text_id(rb_version),drb_version=text_id(drb_version),
        is_limit_only=not np.isfinite(f) and np.isfinite(lim),correction_dubious=bool(correction_dubious)
    )

def rows_to_photometry(rows):
    rows = [r for r in rows if r is not None]
    return pd.DataFrame(rows, columns=PHOT_COLUMNS) if rows else empty_photometry()

def parse_lsst(payload, key, broker="Lasair"):
    if not isinstance(payload, dict) or "diaSourcesList" not in payload:
        raise ValueError("Unrecognised LSST light-curve schema: expected diaSourcesList. Raw response was saved; inspect it before changing this adapter.")
    rows = []
    for list_name, is_alert in (("diaSourcesList", True), ("diaForcedSourcesList", False), ("diaForcedSources", False)):
        for p in payload.get(list_name, []) or []:
            band = p.get("band")
            if not isinstance(band,str) or band not in "ugrizy" or len(band) != 1:
                raise ValueError(f"Unknown Rubin band: {band}")
            flags = ["psfFlux_flag", "psfFlux_flag_edge", "psfFlux_flag_noGoodPixels", "pixelFlags_bad", "pixelFlags_saturatedCenter"]
            rows.append(_row(key, "LSST", broker, band, p.get("midpointMjdTai"), scale="tai",
                flux=number(p.get("psfFlux"))/1000, err=number(p.get("psfFluxErr"))/1000,
                is_alert=is_alert, quality=p.get("reliability"), quality_metric="reliability" if p.get("reliability") is not None else "missing",
                bad=any(truth(p.get(f)) for f in flags), measurement_id=p.get("diaSourceId", p.get("diaForcedSourceId", "")),
                exposure_id=p.get("visit",p.get("visitId",""))))
    return rows_to_photometry(rows)

def parse_ztf(payload, key, broker="Lasair", quality_policy="prefer_drb"):
    """Read raw difference photometry; RB/DRB versions are retained for review.

    prefer_drb preserves the conservative previous default. rb or versioned_drb
    are explicit alternatives for archives whose DRB availability is documented.
    No zero score is silently treated as missing.
    """
    if quality_policy not in {"prefer_drb","rb","versioned_drb"}:
        raise ValueError("Unknown ZTF quality policy")
    if isinstance(payload, list):
        points = payload
    elif isinstance(payload, dict):
        if "candidates" in payload:
            points = payload["candidates"]
        elif "detections" in payload:
            points = list(payload.get("detections", [])) + list(payload.get("non_detections", []))
        else:
            raise ValueError("Unrecognised ZTF schema: expected candidates or detections")
    else:
        raise ValueError("Unrecognised ZTF response")
    rows = []
    for p in points or []:
        band = {1:"g", 2:"r", 3:"i"}.get(int(number(p.get("fid"), -1)))
        if band is None:
            raise ValueError("Unknown ZTF filter ID")
        mag, em = number(p.get("magpsf")), number(p.get("sigmapsf"))
        valid_mag = 0 < mag < 90 and 0 < em < 5
        # A negative subtraction must remain negative; log(abs(flux)) is not a detection.
        raw_sign=p.get("isdiffpos")
        sign_known=(raw_sign is not None and str(raw_sign).lower() in {"t","f","true","false","0","1","0.0","1.0","-1","-1.0","+","-"})
        sign = 1 if truth(raw_sign) else -1
        absolute_flux=float(ab_to_ujy(mag)) if valid_mag else np.nan
        f = sign*absolute_flux if valid_mag and sign_known else np.nan
        e = absolute_flux*np.log(10)/2.5*em if valid_mag else np.nan
        drb_present=np.isfinite(number(p.get("drb")))
        rb_present=np.isfinite(number(p.get("rb")))
        if quality_policy=="rb":
            metric="rb" if rb_present else "missing"
        elif quality_policy=="versioned_drb":
            metric="drb" if drb_present and text_id(p.get("drbversion")) else ("rb" if rb_present else "missing")
        else:
            metric="drb" if drb_present else ("rb" if rb_present else "missing")
        t, fmt = (p.get("mjd"), "mjd") if p.get("mjd") is not None else (p.get("jd"), "jd")
        reference = text_id(p.get("rfid")) or "unspecified"
        rows.append(_row(key, "ZTF", broker, band, t, fmt=fmt, flux=f, err=e,
            limit=p.get("diffmaglim"), is_alert=bool(valid_mag), quality=p.get(metric), quality_metric=metric,
            # ALeRCE's dubious flag describes its corrected photometry. It is
            # retained but must not reject the raw difference product used here.
            bad=valid_mag and not sign_known, measurement_id=p.get("candid",p.get("measurement_id","")),
            series=f"ZTF:{band}:difference:ref={reference}", limit_sigma=5.0,
            exposure_id=p.get("pid",""),reference_id=p.get("rfid",""),rb=p.get("rb"),drb=p.get("drb"),
            rb_version=p.get("rbversion",""),drb_version=p.get("drbversion",""),correction_dubious=truth(p.get("dubious",False))))
    return rows_to_photometry(rows)

def parse_atlas_text(text, key, origin_file="ATLAS API"):
    # ATLAS headers often begin ###MJD. Keep the header and remove only its prefix.
    lines = []
    for line in text.splitlines():
        clean = line.lstrip("# ")
        if not clean or (line.lstrip().startswith("#") and not clean.startswith("MJD")):
            continue
        lines.append(clean)
    df = pd.read_csv(io.StringIO("\n".join(lines)), sep=r"\s+", dtype={"F":str})
    required = {"MJD", "uJy", "duJy", "F"}
    if not required.issubset(df):
        raise ValueError(f"ATLAS file needs {sorted(required)}; found {list(df)}")
    rows = []
    for p in df.to_dict("records"):
        band = str(p["F"]).strip()
        if band not in {"c", "o", "w"}:
            raise ValueError(f"Unknown ATLAS filter {band}")
        rows.append(_row(key, "ATLAS", "ATLAS forced", band, p["MJD"], flux=p["uJy"], err=p["duJy"],
            is_alert=False, bad=number(p["duJy"]) <= 0 or number(p.get("chi/N", 1)) > 5,
            measurement_id=p.get("Obs", ""), exposure_id=p.get("Obs",""),origin_file=str(origin_file), series=f"ATLAS:{band}:difference"))
    return rows_to_photometry(rows)

class AccessError(RuntimeError):
    pass

class BudgetExceeded(AccessError):
    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


class AtlasSubmissionRejected(AccessError):
    """The server explicitly rejected a POST; no ATLAS job was created."""
    def __init__(self, message, retry_after=60.):
        super().__init__(message)
        self.retry_after = retry_after


class AtlasTaskFailed(AccessError):
    """ATLAS reported a terminal task error, rather than a pending request."""

def lasair_error_detail(response, token, max_length=2000):
    """Return a bounded server explanation, with this request's token removed.

    Lasair returns useful SQL/validation errors in HTTP 400 JSON bodies. Keep
    these visible without recording the request headers or a raw error page.
    """
    try:
        payload = response.json()
    except ValueError:
        payload = getattr(response, "text", "")
    if isinstance(payload, dict):
        payload = next((payload[k] for k in ("error", "exception", "detail") if k in payload), payload)
    message = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, default=str)
    if token:
        message = message.replace(token, "[token redacted]")
    message = html.unescape(re.sub(r"</?[A-Za-z][A-Za-z0-9]*(?:\s[^<>]*)?/?>", " ", message))
    if token:
        message = message.replace(token, "[token redacted]")
    message = " ".join(message.split())
    if len(message) > max_length:
        # Lasair often puts the actual database exception AFTER a long SQL
        # query; keep both ends so truncation does not hide that exception.
        marker = " ... [truncated] ... "
        first = (max_length - len(marker)) // 2
        message = message[:first] + marker + message[-(max_length - len(marker) - first):]
    return message or "No explanation supplied by the server"

class LasairClient:
    def __init__(self, survey, token=None, cache_dir="cache", max_calls=80, hourly_limit=90, cache_ttl_seconds=1800, timeout=45,
                 wait_on_limit=False, progress=None):
        self.survey = survey.upper()
        if self.survey not in ENDPOINTS:
            raise ValueError("survey must be LSST or ZTF")
        self.token = token or os.getenv(f"LASAIR_{self.survey}_TOKEN")
        if not self.token:
            raise AccessError(f"Set LASAIR_{self.survey}_TOKEN using the hidden-input cell")
        self.base = ENDPOINTS[self.survey]
        self.cache = Path(cache_dir)/self.survey.lower()
        self.cache.mkdir(parents=True, exist_ok=True)
        self.calls = 0
        if max_calls is not None and (not isinstance(max_calls, int) or max_calls < 1):
            raise ValueError("max_calls must be positive or None")
        if not isinstance(hourly_limit, int) or hourly_limit < 1:
            raise ValueError("hourly_limit must be a positive integer")
        self.max_calls, self.hourly_limit = max_calls, hourly_limit
        self.wait_on_limit, self.progress = wait_on_limit, progress
        self.cache_ttl_seconds, self.timeout = cache_ttl_seconds, timeout
        self.session = requests.Session()
        self.audit = []

    def __repr__(self):
        return f"LasairClient(survey={self.survey!r}, calls={self.calls})"

    def _charge(self):
        # A transaction coordinates kernels that share this cache. Failed HTTP
        # calls count too. Other software using the same token remains outside
        # this local ledger, so the configured limit stays conservative.
        now=time.time()
        if self.max_calls is not None and self.calls>=self.max_calls:
            raise BudgetExceeded(f"{self.survey} per-run API budget reached")
        try:
            with sqlite3.connect(self.cache/"request_budget.sqlite3",timeout=10) as con:
                con.execute("BEGIN IMMEDIATE")
                con.execute("CREATE TABLE IF NOT EXISTS requests (called_at REAL NOT NULL)")
                con.execute("CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT)")
                blocked = con.execute("SELECT value FROM metadata WHERE key='retry_until'").fetchone()
                if blocked and float(blocked[0]) > now:
                    raise BudgetExceeded(f"{self.survey} waiting for Lasair's retry time", float(blocked[0])-now)
                if not con.execute("SELECT 1 FROM metadata WHERE key='v01_imported'").fetchone():
                    old=self.cache/"request_times.json"
                    times=json.loads(old.read_text()) if old.exists() else []
                    con.executemany("INSERT INTO requests VALUES(?)",[(float(t),) for t in times if now-float(t)<3600])
                    con.execute("INSERT INTO metadata VALUES('v01_imported','yes')")
                con.execute("DELETE FROM requests WHERE called_at < ?",(now-3600,))
                if con.execute("SELECT COUNT(*) FROM requests").fetchone()[0]>=self.hourly_limit:
                    # If another process used a higher allowance, wait for enough
                    # calls to leave the window, not merely the oldest one.
                    expires = con.execute("SELECT called_at FROM requests ORDER BY called_at DESC LIMIT 1 OFFSET ?", (self.hourly_limit-1,)).fetchone()[0]+3600
                    raise BudgetExceeded(f"{self.survey} local hourly API budget reached", max(1, expires-now+1))
                con.execute("INSERT INTO requests VALUES(?)",(now,))
        except (sqlite3.Error,ValueError,OSError):
            raise AccessError("Cannot update the request budget; inspect the cache before continuing") from None
        self.calls+=1

    def _wait(self, seconds, reason):
        until = time.time()+max(1, seconds)
        next_notice = 0
        while True:
            now = time.time()
            if now >= until:
                return
            if now >= next_notice:
                message = f"{self.survey}: {reason}; resumes in approximately {int(until-now)+1}s. Cached request results are retained."
                (self.progress or print)(message)
                next_notice = now+60
            # Short sleeps keep Jupyter interruption responsive.
            time.sleep(min(30, until-now))

    def _charge_when_ready(self):
        while True:
            try:
                self._charge()
                return
            except BudgetExceeded as exc:
                if not self.wait_on_limit or exc.retry_after is None:
                    raise
                reason = str(exc).removeprefix(self.survey + " ")
                self._wait(exc.retry_after, reason)

    def _record_retry(self, seconds):
        with sqlite3.connect(self.cache/"request_budget.sqlite3", timeout=10) as con:
            con.execute("CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT)")
            old = con.execute("SELECT value FROM metadata WHERE key='retry_until'").fetchone()
            until = max(time.time()+seconds, float(old[0]) if old else 0)
            con.execute("INSERT OR REPLACE INTO metadata VALUES('retry_until',?)", (str(until),))

    def _retry_seconds(self, response):
        value = response.headers.get("Retry-After")
        wait = number(value)
        if not np.isfinite(wait) and value:
            try:
                wait = parsedate_to_datetime(value).timestamp()-time.time()
            except (TypeError, ValueError, OverflowError):
                pass
        if not np.isfinite(wait):
            # DRF may provide the wait in its JSON detail without a header.
            detail = lasair_error_detail(response, self.token)
            match = re.search(r"(?:available in|retry after)\s+([0-9.]+)\s*seconds?", detail, re.I)
            wait = float(match[1]) if match else 3600
        return max(1.0, wait)

    def request(self, method, parameters, refresh=False):
        key = hashlib.sha256(json.dumps([self.base, method, parameters], sort_keys=True).encode()).hexdigest()
        path = self.cache/(key+".json")
        if path.exists() and not refresh and time.time()-path.stat().st_mtime < self.cache_ttl_seconds:
            result = json.loads(path.read_text())
            self.audit.append(dict(method=method, cache_key=key, cached=True, fetched_utc=result["fetched_utc"]))
            return result["payload"]
        attempt, throttles = 0, 0
        while attempt < 3:
            self._charge_when_ready()
            try:
                response = self.session.post(self.base+"/"+method+"/", data=parameters,
                    headers={"Authorization": "Token "+self.token, "Accept":"application/json"}, timeout=self.timeout,allow_redirects=False)
            except requests.RequestException:
                attempt += 1
                if attempt < 3:
                    time.sleep(2**(attempt-1))
                    continue
                raise AccessError(f"{self.survey} network failure; no response body or credentials logged") from None
            if 300<=response.status_code<400:
                raise AccessError(f"{self.survey} redirected the authenticated request; review the endpoint")
            if response.status_code == 429:
                wait = self._retry_seconds(response)
                self._record_retry(wait)
                throttles += 1
                if self.wait_on_limit and throttles <= 10:
                    self._wait(wait, "Lasair asked us to wait")
                    continue
                raise BudgetExceeded(f"{self.survey} Lasair rate limited; retry after approximately {wait:g} seconds", wait)
            if response.status_code >= 500 and attempt < 2:
                attempt += 1
                time.sleep(2**(attempt-1)); continue
            if not response.ok:
                detail = lasair_error_detail(response, self.token)
                raise AccessError(f"{self.survey} {method}: HTTP {response.status_code}; {detail}")
            try:
                payload = response.json()
            except ValueError:
                raise AccessError(f"{self.survey} returned a non-JSON response") from None
            if isinstance(payload, dict) and any(k in payload for k in ("error", "exception")):
                raise AccessError(f"{self.survey} {method}: {lasair_error_detail(response, self.token)}")
            fetched = Time.now().utc.isot+"Z"
            temporary=path.with_suffix(f".{os.getpid()}.tmp")
            temporary.write_text(json.dumps({"fetched_utc":fetched, "parameters":parameters, "payload":payload}, default=str));temporary.replace(path)
            self.audit.append(dict(method=method, cache_key=key, cached=False, fetched_utc=fetched))
            return payload
        raise AccessError("Request did not complete")

    def query_pages(self, selected, tables, conditions, page_size=500, max_rows=2500):
        rows = []
        offset = 0
        truncated = False
        while offset < max_rows:
            size = min(page_size, max_rows-offset)
            try:
                payload = self.request("query", dict(selected=selected, tables=tables, conditions=conditions, limit=size, offset=offset))
            except AccessError as exc:
                if not rows:
                    raise
                return rows, {"rows_returned": len(rows), "possibly_truncated": True,
                              "query_conditions": conditions, "page_error": str(exc)}
            if not isinstance(payload, list):
                raise AccessError("Unexpected Lasair query response; expected a list. No rows interpreted as candidates.")
            if not all(isinstance(p, dict) for p in payload):
                raise AccessError("Query returned non-record data")
            rows.extend(payload)
            if len(payload) < size:
                break
            offset += len(payload)
        else:
            truncated = True  # conservative: exact cap also requires a narrower window to prove completeness
        return rows, {"rows_returned":len(rows), "possibly_truncated":truncated, "query_conditions":conditions}

    def object(self, object_id, refresh=False):
        # lite=False keeps quality flags and the LSST extended alert fields.
        return self.request("object", {"objectId":str(object_id), "lasair_added":"True", "lite":"False"}, refresh=refresh)

    def lightcurve(self, object_id, object_key=None, refresh=False):
        key = object_key or f"{self.survey}:{object_id}"
        payload = self.object(object_id, refresh=refresh)
        data = (parse_lsst if self.survey == "LSST" else parse_ztf)(payload, key)
        data["origin_object_id"] = text_id(object_id)
        return data

    def cone(self, ra, dec, radius=0.7):
        result = self.request("cone", dict(ra=float(ra), dec=float(dec), radius=float(radius), requestType="all"))
        # The current server returns {objects: [...], count: ..., nearest: ...};
        # older responses and the documentation show a bare list.
        if isinstance(result, dict) and isinstance(result.get("objects"), list):
            hits = result["objects"]
            if "count" in result and number(result["count"]) != len(hits):
                raise AccessError(f"{self.survey} cone-search count disagrees with the returned matches")
        elif isinstance(result, list):
            hits = result
        else:
            raise AccessError(f"{self.survey} cone-search schema: expected a list or an objects list; no absence of coverage inferred")
        rows = []
        for hit in hits:
            if not isinstance(hit, dict):
                raise AccessError(f"{self.survey} cone-search match is not an object")
            oid = text_id(hit.get("object", hit.get("objectId", hit.get("diaObjectId"))))
            if not oid:
                raise AccessError(f"{self.survey} cone-search match has no native identifier")
            rows.append({**hit, "object": oid})
        return rows

class AtlasClient:
    base = "https://fallingstar-data.com/forcedphot/"

    def __init__(self, token=None, state_path="cache/atlas_jobs.json", timeout=45):
        self.token = token or os.getenv("ATLAS_TOKEN")
        if not self.token:
            raise AccessError("ATLAS_TOKEN is required; obtain it with hidden login in notebook 00")
        self.state_path = Path(state_path); self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout
        self.session = requests.Session()

    @staticmethod
    def obtain_token(username, password):
        try:
            r = requests.post(AtlasClient.base+"api-token-auth/", data={"username":username, "password":password}, timeout=45, allow_redirects=False)
        except requests.RequestException:
            raise AccessError("ATLAS login network failure") from None
        if not r.ok:
            raise AccessError(f"ATLAS login failed (HTTP {r.status_code})")
        return r.json()["token"]

    def _url(self, url):
        absolute = urljoin(self.base, url)
        if urlparse(absolute).scheme != "https" or urlparse(absolute).netloc != "fallingstar-data.com":
            raise AccessError("Unexpected ATLAS host; token was not sent")
        return absolute

    def _request(self, method, url, data=None):
        try:
            r = self.session.request(method, self._url(url), data=data,
                headers={"Authorization":"Token "+self.token, "Accept":"application/json"}, timeout=self.timeout, allow_redirects=False)
        except requests.RequestException:
            raise AccessError("ATLAS network failure; rerun the status cell later") from None
        if r.status_code == 429:
            value = r.headers.get("Retry-After", "60")
            delay = number(value)
            if not np.isfinite(delay):
                try:
                    delay = parsedate_to_datetime(value).timestamp() - time.time()
                except (TypeError, ValueError, OverflowError):
                    delay = 60.
            raise AtlasSubmissionRejected("ATLAS rate limited; next check deferred by the server interval", max(1., delay))
        if not r.ok:
            raise AccessError(f"ATLAS HTTP {r.status_code}; no automatic job resubmission")
        return r

    def submit(self, key, ra, dec, mjd_min, mjd_max):
        # Deterministic request identity prevents duplicate jobs when a cell is rerun.
        if not (0 <= ra < 360 and -90 <= dec <= 90 and mjd_min < mjd_max):
            raise ValueError("Invalid coordinates or ATLAS MJD interval")
        spec = dict(ra=float(ra), dec=float(dec), mjd_min=float(mjd_min), mjd_max=float(mjd_max))
        request_id = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()
        state = json.loads(self.state_path.read_text()) if self.state_path.exists() else {}
        if request_id in state:
            old = state[request_id]
            if not old.get("task_url"):
                raise AccessError("A previous ATLAS submission has an uncertain outcome. Check your ATLAS queue and add its task URL to the state file before retrying.")
            return {**old,"object_key":str(key)}
        # Record before POST: an interrupted request must not silently submit again.
        state[request_id] = dict(object_key=str(key), request=spec, task_url=None, state="submission_started")
        self.state_path.write_text(json.dumps(state, indent=2))
        try:
            payload = self._request("POST", "queue/", spec).json()
        except AtlasSubmissionRejected:
            state.pop(request_id, None)
            json_file(self.state_path, state)
            raise
        task = payload.get("url")
        if not task:
            raise AccessError("ATLAS returned no task URL; inspect your queue before retrying")
        state[request_id].update(task_url=self._url(task), state="queued")
        self.state_path.write_text(json.dumps(state, indent=2))
        return state[request_id]

    def check_once(self, task_url):
        return self._request("GET", task_url).json()

    def download_if_ready(self, task_url, output_path):
        status = self.check_once(task_url)
        if status.get("error_msg"):
            raise AtlasTaskFailed("ATLAS job reported an error; inspect it in the ATLAS queue")
        if not status.get("finishtimestamp") or not status.get("result_url"):
            return None  # Notebook remains responsive. Re-run this cell later.
        text = self._request("GET", status["result_url"]).text
        path = Path(output_path)
        # Keep distinct raw revisions when the service reprocesses photometry.
        digest = hashlib.sha256(text.encode()).hexdigest()[:16]
        path = path.with_name(path.stem+"_"+digest+path.suffix)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():path.write_bytes(text.encode())
        return path


EP_COLUMNS=["event_id","trigger_mjd","ra","dec","major_deg","minor_deg","pa_deg","containment_probability","systematic_included","schema","source","notice_time"]

MATCH_COLUMNS=["object_key","event_id","separation_arcsec","normalized_ellipse_radius","dt_days","within_region","within_time_window","association_status","containment_probability","systematic_included"]

def normalise_ep_notice(notice, source="local JSON"):
    if str(notice.get("instrument", "WXT")).upper() not in {"WXT","FXT"}:
        raise ValueError("Not an EP WXT/FXT notice")
    schema=str(notice.get("$schema", ""))
    if schema and "einstein_probe" not in schema:
        raise ValueError("Input schema is not an Einstein Probe schema")
    error=notice.get("ra_dec_error")
    if error is None:
        raise ValueError("No ra_dec_error: sky maps and unspecified errors need separate handling")
    values=np.atleast_1d(error).astype(float)
    if len(values) not in {1,2,3} or not np.isfinite(values).all():
        raise ValueError("ra_dec_error must be a radius or [axis1, axis2, PA] in degrees")
    major=values[0];minor=values[1] if len(values)>1 else major;pa=values[2] if len(values)>2 else 0.0
    if min(major,minor)<=0: raise ValueError("EP error axes must be positive")
    if minor>major: major,minor,pa=minor,major,pa+90
    ids=notice.get("id",notice.get("trigger_id"))
    if isinstance(ids,list): ids="|".join(map(str,ids))
    if ids is None or str(ids)=="": raise ValueError("No EP event identifier")
    return dict(event_id=str(ids),trigger_mjd=float(Time(notice["trigger_time"],scale="utc").utc.mjd),
        ra=float(notice["ra"]),dec=float(notice["dec"]),major_deg=float(major),minor_deg=float(minor),pa_deg=float(pa),
        containment_probability=float(notice.get("containment_probability",0.9)),systematic_included=bool(notice.get("systematic_included",False)),
        schema=schema,source=source,notice_time=notice.get("creation_time",notice["trigger_time"]))

def load_ep_json(path):
    path=Path(path);text=path.read_text().strip()
    if not text: return pd.DataFrame(columns=EP_COLUMNS),pd.DataFrame()
    if text.startswith("["):
        notices=json.loads(text)
    else:
        try:
            payload=json.loads(text);notices=[payload]
        except json.JSONDecodeError:
            notices=[json.loads(line) for line in text.splitlines() if line.strip()]
    rows,issues=[],[]
    retracted_ids=set()
    for i,n in enumerate(notices):
        if str(n.get("role","observation")).lower()=="test":
            issues.append(dict(notice_index=i,status="skipped_test_notice"));continue
        if n.get("retraction") is True:
            ids=n.get("id",n.get("trigger_id"))
            if isinstance(ids,list):ids="|".join(map(str,ids))
            if ids is not None:retracted_ids.add(str(ids))
            issues.append(dict(notice_index=i,status="retracted_event_suppressed"));continue
        try:
            rows.append(normalise_ep_notice(n, str(path)))
        except (ValueError,KeyError,TypeError) as exc:
            issues.append(dict(notice_index=i,status="unsupported_notice",detail=str(exc)))
    result=pd.DataFrame(rows,columns=EP_COLUMNS)
    if len(result):
        result=result[~result.event_id.isin(retracted_ids)]
        result=result.sort_values("notice_time").drop_duplicates("event_id",keep="last").reset_index(drop=True)
    return result,pd.DataFrame(issues)

def match_ep(candidates, notices, max_dt_days=30.0, reference_column="last_mjd"):
    rows=[]
    if max_dt_days<=0: raise ValueError("max_dt_days must be positive")
    for p in candidates.to_dict("records"):
        if not np.isfinite(float(p.get(reference_column,np.nan))): continue
        target=SkyCoord(float(p["ra"])*u.deg,float(p["dec"])*u.deg)
        for e in notices.to_dict("records"):
            centre=SkyCoord(e["ra"]*u.deg,e["dec"]*u.deg)
            sep=centre.separation(target)
            pa=centre.position_angle(target).to_value(u.rad)-np.deg2rad(e["pa_deg"])
            along=sep.to_value(u.deg)*np.cos(pa);across=sep.to_value(u.deg)*np.sin(pa)
            rho=np.hypot(along/e["major_deg"],across/e["minor_deg"])
            dt=float(p[reference_column])-e["trigger_mjd"]
            if rho<=1 and abs(dt)<=max_dt_days:
                rows.append(dict(object_key=p["object_key"],event_id=e["event_id"],separation_arcsec=sep.arcsec,
                    normalized_ellipse_radius=rho,dt_days=dt,within_region=True,within_time_window=True,
                    association_status="geometric_temporal_candidate; not_confirmed",containment_probability=e["containment_probability"],
                    systematic_included=e["systematic_included"]))
    return pd.DataFrame(rows,columns=MATCH_COLUMNS)


CANDIDATE_COLUMNS = ["object_key", "object_id", "survey", "ra", "dec", "sherlock", "sep_arcsec", "z", "host_catalogue", "host_type", "n_alerts", "first_mjd", "last_mjd", "summary_mag", "tns_name", "tns_prefix", "tns_type", "tns_lookup_status", "broker_url"]

def empty_candidates():
    return pd.DataFrame(columns=CANDIDATE_COLUMNS)

def build_lasair_query(survey, cfg, end_mjd_utc, extended=False):
    """Apply requested TNS membership before the discovery row cap.

    Broker links only prefilter; final identities are checked by sky position.
    """
    survey = survey.upper()
    end = Time(end_mjd_utc, format="mjd", scale="utc")
    start = Time(end_mjd_utc-cfg.lookback_days, format="mjd", scale="utc")
    def interval(column, first, last):
        return f"{column} >= {first:.12f} AND {column} < {last:.12f}" if cfg.end_exclusive else f"{column} BETWEEN {first:.9f} AND {last:.9f}"
    common = ["sherlock_classifications.classification AS sherlock", "sherlock_classifications.separationArcsec AS sep_arcsec",
        "sherlock_classifications.z AS z", "sherlock_classifications.catalogue_table_name AS host_catalogue",
        "sherlock_classifications.catalogue_object_type AS host_type"]
    if survey == "LSST":
        # DEC is a reserved MariaDB keyword; quote the output alias while
        # keeping the shared candidate-table column named "dec".
        selected = ["objects.diaObjectId AS object_id", "objects.ra AS ra", "objects.decl AS `dec`",
            "objects.nDiaSources AS n_alerts", "objects.firstDiaSourceMjdTai AS first_native",
            "objects.lastDiaSourceMjdTai AS last_native", "objects.tns_name AS tns_name",
            "objects.latest_psfFlux AS latest_flux_njy", "objects.medianR AS median_reliability"] + common
        # Any band's latest measurement can satisfy the brightness limit, if it is recent.
        flux_limit = 10**((31.4-cfg.mag_limit)/2.5)
        bright = " OR ".join(f"(objects.{b}_psfFlux >= {flux_limit:.8f} AND {interval('objects.'+b+'_latestMJD',start.tai.mjd,end.tai.mjd)})" for b in "ugrizy")
        conditions = [interval("objects.lastDiaSourceMjdTai",start.tai.mjd,end.tai.mjd),
            f"objects.nDiaSources >= {cfg.min_detections}", f"({bright})"]
        if cfg.historical_search:
            conditions = [f"objects.lastDiaSourceMjdTai >= {start.tai.mjd:.12f}",
                f"(objects.firstDiaSourceMjdTai IS NULL OR objects.firstDiaSourceMjdTai < {end.tai.mjd:.12f})",
                f"objects.nDiaSources >= {cfg.min_detections}"]
        if cfg.selection_mode == "first_alert":
            conditions += [interval("objects.firstDiaSourceMjdTai",start.tai.mjd,end.tai.mjd)]
        if extended:
            selected += [f"objects.{name} AS {name}" for name in ["BBBRiseRate","BBBTemp","absMag","BBBPeakAbsMag","latestPairColourMag","latestPairColourBands","latestPairColourTemp","penultimatePairColourTemp"]]
            for b in "ugrizy":
                selected += [f"objects.{b}_psfFlux AS {b}_flux_njy", f"objects.{b}_latestMJD AS {b}_mjd_tai"]
        order = "objects.lastDiaSourceMjdTai DESC, objects.diaObjectId ASC"
    elif survey == "ZTF":
        selected = ["objects.objectId AS object_id", "objects.ramean AS ra", "objects.decmean AS `dec`",
            "objects.ncand AS n_alerts", "objects.ncandgp AS n_good_alerts", "objects.jdmin AS first_native",
            "objects.jdmax AS last_native", "objects.gmag AS g_summary_mag", "objects.rmag AS r_summary_mag"] + common
        bright = " OR ".join(f"(objects.{b}mag <= {cfg.mag_limit:.6f} AND {interval('objects.jd'+b+'max',start.utc.jd,end.utc.jd)})" for b in "gr")
        conditions = [interval("objects.jdmax",start.utc.jd,end.utc.jd),
            f"objects.ncand >= {cfg.min_detections}", f"({bright})"]
        if cfg.historical_search:
            conditions = [f"objects.jdmax >= {start.utc.jd:.12f}",
                f"(objects.jdmin IS NULL OR objects.jdmin < {end.utc.jd:.12f})",f"objects.ncand >= {cfg.min_detections}"]
        if cfg.selection_mode == "first_alert":
            conditions += [interval("objects.jdmin",start.utc.jd,end.utc.jd)]
        order = "objects.jdmax DESC, objects.objectId ASC"
    else:
        raise ValueError("survey must be LSST or ZTF")
    conditions += [f"sherlock_classifications.separationArcsec < {cfg.nuclear_radius_arcsec:.8f}",
        "sherlock_classifications.separationArcsec >= 0"]
    if cfg.sherlock_classes is not None:
        classes = ",".join("'"+c+"'" for c in cfg.sherlock_classes)
        conditions.append(f"sherlock_classifications.classification IN ({classes})")
    if cfg.exclude_sherlock_classes:
        classes = ",".join("'"+c+"'" for c in cfg.exclude_sherlock_classes)
        conditions.append(f"(sherlock_classifications.classification IS NULL OR sherlock_classifications.classification NOT IN ({classes}))")
    if not cfg.include_agn:
        conditions.append("(sherlock_classifications.classification IS NULL OR sherlock_classifications.classification <> 'AGN')")
    tables = "objects,sherlock_classifications"
    if getattr(cfg, "tns_mode", "all") == "reported":
        if survey == "LSST":
            conditions.append("objects.tns_name IS NOT NULL AND objects.tns_name <> ''")
        else:
            tables += ",crossmatch_tns"
            selected += ["crossmatch_tns.tns_name AS tns_name", "crossmatch_tns.tns_prefix AS tns_prefix", "crossmatch_tns.type AS tns_type"]
            conditions.append("crossmatch_tns.tns_name IS NOT NULL AND crossmatch_tns.tns_name <> ''")
    return {"selected":"DISTINCT " + ",\n".join(selected), "tables":tables,
        "conditions":"\nAND ".join(conditions)+"\nORDER BY "+order}

def normalise_candidates(rows, survey):
    if not rows:
        return empty_candidates()
    survey = survey.upper()
    out = []
    for p in rows:
        oid = str(p["object_id"])
        if oid.endswith(".0"):
            raise ValueError("Object ID looks converted to float; keep identifiers as strings")
        if survey == "LSST":
            first, last = [float(Time(number(p.get(k)), format="mjd", scale="tai").utc.mjd) if np.isfinite(number(p.get(k))) else np.nan for k in ("first_native", "last_native")]
            flux = number(p.get("latest_flux_njy"))
            summary = 31.4-2.5*np.log10(flux) if flux > 0 else np.nan
            url = f"https://lasair.lsst.ac.uk/objects/{oid}/"
        else:
            first, last = [number(p[k])-2400000.5 for k in ("first_native", "last_native")]
            mags = [number(p.get("g_summary_mag")), number(p.get("r_summary_mag"))]
            summary = min([m for m in mags if 0 < m < 90], default=np.nan)
            url = f"https://lasair-ztf.lsst.ac.uk/objects/{oid}/"
        out.append({**p, "object_key":f"{survey}:{oid}", "object_id":oid, "survey":survey,
            "first_mjd":first, "last_mjd":last, "summary_mag":summary,
            "tns_name":p.get("tns_name") or "", "tns_prefix":p.get("tns_prefix") or "", "tns_type":p.get("tns_type") or "",
            "tns_lookup_status":p.get("tns_lookup_status") or "not_checked", "broker_url":url})
    return pd.DataFrame(out).drop_duplicates("object_key").reset_index(drop=True)

TNS_STAGED_URL="https://www.wis-tns.org/sites/default/files/tns_public_objects/tns_public_objects.csv.zip"

def tns_marker(require_bot=False):
    if require_bot:
        needed=["TNS_BOT_ID","TNS_BOT_NAME","TNS_API_KEY"]
        if not all(os.getenv(k) for k in needed): raise AccessError("TNS bot ID, name and API key are required for object photometry")
        marker=dict(tns_id=int(os.environ["TNS_BOT_ID"]),type="bot",name=os.environ["TNS_BOT_NAME"])
    else:
        name=os.getenv("TNS_USER_NAME","").strip()
        if not name: raise AccessError("Set TNS_USER_NAME to your full name for the public CSV download, or provide a local staged CSV")
        marker=dict(tns_id=0,type="guest",name=name)
    return "tns_marker"+json.dumps(marker,separators=(",",":"))

def read_tns_staged(path):
    path=Path(path)
    if path.suffix==".zip":
        with zipfile.ZipFile(path) as z:
            members=[n for n in z.namelist() if n.lower().endswith(".csv")]
            if len(members)!=1: raise ValueError("TNS ZIP must contain one CSV")
            text=z.read(members[0]).decode("utf-8-sig")
    else: text=path.read_text(encoding="utf-8-sig")
    lines=text.splitlines()
    header=next((i for i,line in enumerate(lines[:3]) if '"name"' in line and '"ra"' in line),None)
    if header is None:
        # Official empty deltas can contain only their date line.
        if len(lines)<=1:
            empty=pd.DataFrame();empty.attrs["staged_timestamp"]=lines[0].strip('"') if lines else "";return empty
        raise ValueError("TNS staged CSV has no recognised header")
    data=pd.read_csv(StringIO("\n".join(lines[header:])),dtype=str).fillna("")
    required={"name","ra","declination","discoverydate","discoverymag"}
    if not required.issubset(data): raise ValueError("TNS CSV lacks "+", ".join(sorted(required-set(data))))
    data.attrs["staged_timestamp"] = lines[0].strip('"') if header else "not supplied"
    return data

def tns_discovery_candidates(data,start_mjd,end_mjd,max_objects=None):
    if data.empty:return pd.DataFrame(),pd.DataFrame([dict(survey="TNS",status="ok",rows_returned=0,possibly_truncated=False)])
    rows=[]
    for p in data.to_dict("records"):
        try:
            epoch=float(Time(str(p["discoverydate"]).strip().replace(" ","T"),scale="utc").mjd)
            ra,dec=p["ra"],p["declination"]
            coord=SkyCoord(str(ra),str(dec),unit=(u.hourangle,u.deg)) if ":" in str(ra) else SkyCoord(float(ra)*u.deg,float(dec)*u.deg)
            mag=float(p["discoverymag"]) if p.get("discoverymag") else np.nan
        except (ValueError,TypeError): continue
        if not start_mjd<=epoch<end_mjd: continue
        name=str(p["name"]).strip();prefix=p.get("name_prefix","")
        rows.append(dict(object_key="TNS:"+name,object_id=name,survey="TNS",tns_name=name,tns_prefix=prefix,
            tns_type=p.get("type",""),tns_lookup_status="matched",ra=coord.ra.deg,dec=coord.dec.deg,
            first_mjd=epoch,last_mjd=epoch,summary_mag=np.nan,n_alerts=np.nan,sep_arcsec=np.nan,sherlock="",
            z=pd.to_numeric(p.get("redshift",""),errors="coerce"),host_catalogue="TNS redshift; host/transient origin requires review",
            discovery_mag=mag,discovery_mjd=epoch,discovery_band=p.get("filter",p.get("discmagfilter","")),
            discovery_survey=p.get("source_group",p.get("reporting_group","")),broker_url="https://www.wis-tns.org/object/"+name,
            data_origin="TNS public discovery report; not a full survey light curve"))
    result=pd.DataFrame(rows)
    if len(result): result=result.sort_values(["discovery_mjd","object_key"],ascending=[False,True],kind="stable")
    status=pd.DataFrame([dict(survey="TNS",status="ok",rows_returned=len(result),possibly_truncated=max_objects is not None and len(result)>max_objects)])
    return result if max_objects is None else result.head(max_objects),status

def _tns_object_data(payload,name,*,unwrapped=False):
    """Accept TNS 2 data and legacy data.reply; never accept an API error as data."""
    if not isinstance(payload,dict):
        raise AccessError("TNS object response is not a JSON object")
    code=payload.get("id_code")
    if code is not None and str(code)!="200":
        message=payload.get("id_message","request rejected")
        message=message if isinstance(message,str) else "request rejected"
        secret=os.getenv("TNS_API_KEY","").strip()
        if secret:message=message.replace(secret,"[redacted]")
        raise AccessError(f"TNS API {code}: {message[:250]}")
    # TNS 2 removed the reply layer. Existing cache files already contain an
    # unwrapped object; neither path may turn a service error into 'no data'.
    data=payload if unwrapped else payload.get("data")
    reply=data.get("reply",data) if isinstance(data,dict) else None
    if not isinstance(reply,dict):
        raise AccessError("TNS returned no object data (expected data or legacy data.reply)")
    actual=reply.get("objname",reply.get("name"))
    if actual is None and not ("objid" in reply and "photometry" in reply):
        raise AccessError("TNS response has no recognised object identity; no photometry imported")
    if actual is not None:
        normalise=lambda value:re.sub(r"^(?:AT|SN)\s*","",str(value).strip(),flags=re.I).lower()
        if normalise(actual)!=normalise(name):
            raise AccessError("TNS returned a different object; no photometry imported")
    photometry=reply.get("photometry",[])
    if photometry is not None and not isinstance(photometry,(list,dict)):
        raise AccessError("TNS object photometry has an unrecognised format")
    if photometry is None:reply={**reply,"photometry":[]}
    return reply

def tns_object(name,cache_dir,refresh=False,cache_hours=24.,min_interval=3.):
    name=re.sub(r"^(AT|SN)\s*","",str(name).strip(),flags=re.I)
    if not re.fullmatch(r"\d{4}[A-Za-z]+",name): raise ValueError("Use an exact TNS name")
    folder=Path(cache_dir);folder.mkdir(parents=True,exist_ok=True);path=folder/(name+".json")
    if path.exists() and not refresh and 0<=time.time()-path.stat().st_mtime<cache_hours*3600:
        try:return _tns_object_data(json.loads(path.read_text()),name,unwrapped=True)
        except (ValueError,AccessError):pass  # Refresh malformed/obsolete cache data.
    header={"User-Agent":tns_marker(require_bot=True)}
    budget_path = folder / "request_pacing.json"
    budget = json.loads(budget_path.read_text()) if budget_path.exists() else {}
    delay = number(budget.get("next_request_at"), 0.) - time.time()
    if delay > 10:
        raise BudgetExceeded("TNS quota reset pending; retained results will be reused", delay)
    if delay > 0:
        time.sleep(delay)
    json_file(budget_path, {"next_request_at": time.time() + min_interval})
    try:
        response=requests.post("https://www.wis-tns.org/api/get/object",headers=header,
            data={"api_key":os.environ["TNS_API_KEY"],"data":json.dumps(dict(objname=name,photometry="1",spectra="0"))},
            timeout=45,allow_redirects=False)
    except requests.RequestException: raise AccessError("TNS object network failure") from None
    reset = number(response.headers.get("Retry-After", response.headers.get("x-rate-limit-reset")))
    if np.isfinite(reset) and reset > 1e9:
        reset = reset - time.time()
    if response.status_code == 429 or number(response.headers.get("x-rate-limit-remaining")) == 0:
        delay = max(min_interval, reset if np.isfinite(reset) else 60.)
        json_file(budget_path, {"next_request_at": time.time() + delay})
    if response.status_code==429:
        raise BudgetExceeded("TNS rate limited; resume later from saved results", delay)
    try:payload=response.json()
    except ValueError:
        raise AccessError(f"TNS object HTTP {response.status_code}: server did not return JSON") from None
    # Some API failures arrive as HTTP 200 with a non-200 id_code.
    if isinstance(payload,dict) and payload.get("id_code") is not None:
        reply=_tns_object_data(payload,name)
    elif not response.ok:raise AccessError(f"TNS object HTTP {response.status_code}")
    else:reply=_tns_object_data(payload,name)
    if not response.ok:raise AccessError(f"TNS object HTTP {response.status_code}")
    json_file(path, reply);return reply


class Runtime:
    def __init__(self, config, cache):
        self.config, self.cache = config, Path(cache)
        self.started = time.monotonic()
        self.issues, self.events = [], []
        self.ml_status_rows = []
        self.stage_deadline = None
        self.stage_name = ""
        self.atlas_retry_until = 0.

    def check_time(self):
        if time.monotonic() - self.started > self.config["runtime"]["max_runtime_seconds"]:
            raise BudgetExceeded("Run time budget exhausted; saved cache can be reused")
        if self.stage_deadline is not None and time.monotonic() >= self.stage_deadline:
            raise BudgetExceeded(self.stage_name + " time allowance exhausted; later stages retain their budgets")

    @contextmanager
    def limit_stage(self, name, seconds):
        old = self.stage_deadline, self.stage_name
        self.stage_deadline = min(time.monotonic() + seconds, self.enrichment_deadline())
        self.stage_name = name
        try:
            yield
        finally:
            self.stage_deadline, self.stage_name = old

    def request_timeout(self, deadline=None):
        limits = [self.started + self.config["runtime"]["max_runtime_seconds"]]
        if deadline is not None:
            limits.append(deadline)
        if self.stage_deadline is not None:
            limits.append(self.stage_deadline)
        remaining = min(limits) - time.monotonic()
        if remaining <= 0:
            raise BudgetExceeded("Network stage deadline reached; cached data retained")
        return max(.1, min(self.config["runtime"]["timeout_seconds"], remaining))

    def enrichment_deadline(self):
        reserve = self.config["runtime"]["reserve_output_seconds"]
        if self.config["atlas"]["enabled"]:
            reserve += self.config["runtime"]["reserve_atlas_seconds"]
        return self.started + self.config["runtime"]["max_runtime_seconds"] - reserve

    def history_deadline(self):
        # The full-cohort ML check already ran before histories. Reserve only
        # the final shortlist retry, not a second full-cohort allowance.
        reserve = (self.config["ml"]["shortlist_max_seconds"] if self.config["ml"]["enabled"] else 0.)
        reserve += self.config["tns"]["max_seconds"] if self.config["tns"]["photometry"] else 0.
        return self.enrichment_deadline() - reserve

    def issue(self, stage, detail):
        text = str(detail)
        for name, value in os.environ.items():
            if any(k in name for k in ("TOKEN", "PASSWORD", "API_KEY", "SECRET")) and len(value) >= 6:
                text = text.replace(value, "[redacted]")
        text = text[:800]
        self.issues.append({"stage": stage, "detail": text})
        LOG.warning("%s: %s", stage, text)


class BoundedLasair(LasairClient):
    def __init__(self, survey, runtime):
        r = runtime.config["runtime"]
        super().__init__(survey, cache_dir=runtime.cache / "lasair", max_calls=r["request_budget"],
            hourly_limit=r["hourly_budget"], cache_ttl_seconds=1800,
            timeout=r["timeout_seconds"], wait_on_limit=False)
        self.runtime = runtime

    def request(self, method, parameters, refresh=False):
        self.runtime.check_time()
        deadline = self.runtime.history_deadline() if method in {"object", "objects"} else self.runtime.enrichment_deadline()
        if time.monotonic() >= deadline:
            raise BudgetExceeded("Lasair stage deferred to preserve ML, ATLAS and output time")
        old_timeout = self.timeout
        self.timeout = self.runtime.request_timeout(deadline)
        try:
            return super().request(method, parameters, refresh=refresh)
        finally:
            self.timeout = old_timeout

    def cached_object(self, object_id, last_mjd=np.nan):
        parameters = {"objectId": str(object_id), "lasair_added": "True", "lite": "False"}
        key = hashlib.sha256(json.dumps([self.base, "object", parameters], sort_keys=True).encode()).hexdigest()
        path = self.cache / (key + ".json")
        if not path.exists():
            return None, False
        try:
            saved = json.loads(path.read_text())
            fetched = float(Time(saved["fetched_utc"].removesuffix("Z"), scale="utc").mjd)
            age = time.time() - path.stat().st_mtime
            fresh = (age < self.runtime.config["runtime"]["history_cache_hours"] * 3600
                     and (not np.isfinite(last_mjd) or last_mjd <= fetched + 1 / 86400))
            self.audit.append(dict(method="object", cache_key=key, cached=True, fetched_utc=saved["fetched_utc"], stale=not fresh))
            return saved["payload"], fresh
        except (ValueError, KeyError, OSError):
            return None, False


def parse_alerce_lsst(payload, key):
    """ALeRCE retains Rubin psfFlux in nJy and mjd in TAI.

    The time mapping was checked against 15 identical native Lasair visits;
    mjd equals midpointMjdTai, so the same TAI-to-UTC conversion is required.
    """
    if not isinstance(payload, dict) or "detections" not in payload:
        raise AccessError("Unrecognised ALeRCE LSST light-curve schema")
    transformed = {"diaSourcesList": [], "diaForcedSourcesList": []}
    for name, destination in (("detections", "diaSourcesList"), ("forced_photometry", "diaForcedSourcesList")):
        for source in payload.get(name, []) or []:
            mapping = source.get("band_map", {"6": "u", "1": "g", "2": "r", "3": "i", "4": "z", "5": "y"})
            band = mapping.get(str(source.get("band")), source.get("band"))
            if band not in list("ugrizy") or source.get("mjd") is None or "psfFlux" not in source or "psfFluxErr" not in source:
                raise AccessError("ALeRCE LSST row lacks documented band/time/difference flux")
            transformed[destination].append({**source, "band": band,
                "midpointMjdTai": source["mjd"],
                "diaSourceId" if name == "detections" else "diaForcedSourceId": source.get("measurement_id", "")})
    return parse_lsst(transformed, key, broker="ALeRCE")


def alerce_histories(native, canonical, aliases, runtime, as_of):
    """Fetch the eligible cohort, not an arbitrary first-60 sample.

    Public ALeRCE requests are paced, cached and bounded by the run deadline.
    Missing/stale objects remain explicit and can fall back to native Lasair.
    """
    options = runtime.config["alerce"]
    if not options["enabled"]:
        return empty_photometry(), pd.DataFrame(), set()
    eligible = {r["object_key"] for r in canonical.to_dict("records")
                if not context_reasons(r, runtime.config) and not ml_assessment(r, runtime.config)["ml_veto"]}
    targets = [r for r in native.to_dict("records") if r["survey"] in ENDPOINTS and aliases[r["object_key"]] in eligible]
    folder = runtime.cache / "alerce_histories"
    folder.mkdir(parents=True, exist_ok=True)
    blocked, guard = set(), threading.Lock()
    pacing = {"next": time.monotonic()}
    records, statuses, complete = [], [], set()
    def obtain(row):
        survey, oid, native_key = row["survey"], str(row["object_id"]), row["object_key"]
        canonical_key = aliases[native_key]
        path = folder / (hashlib.sha256(native_key.encode()).hexdigest() + ".json")
        saved, cached, payload, state = None, False, None, "failed"
        try:
            if path.exists():
                saved = json.loads(path.read_text())
                fetched = utc_cutoff(saved["fetched_utc"])
                fresh = (time.time() - path.stat().st_mtime < options["cache_hours"] * 3600 and
                         (not np.isfinite(number(row.get("last_mjd"))) or number(row.get("last_mjd")) <= fetched + 1 / 86400))
                if fresh:
                    payload, cached = saved["payload"], True
            if payload is None:
                with guard:
                    limited = survey in blocked
                if limited:
                    raise BudgetExceeded("ALeRCE provider deferred after a rate limit")
                runtime.check_time()
                with guard:
                    delay = max(0., pacing["next"] - time.monotonic())
                    pacing["next"] = max(pacing["next"], time.monotonic()) + options["min_interval_seconds"]
                if delay:
                    time.sleep(delay)
                runtime.check_time()
                if survey == "ZTF":
                    url, params = "https://api.alerce.online/ztf/v1/objects/" + quote(oid, safe="") + "/lightcurve", None
                else:
                    url, params = "https://api-lsst.alerce.online/lightcurve_api/lightcurve", {"survey_id": "lsst", "oid": oid}
                response = requests.get(url, params=params, timeout=min(20, runtime.config["runtime"]["timeout_seconds"]), allow_redirects=False)
                if response.status_code == 429:
                    with guard:
                        blocked.add(survey)
                    raise BudgetExceeded("ALeRCE rate limited; remaining objects deferred")
                if response.status_code != 200:
                    raise AccessError(f"ALeRCE light curve HTTP {response.status_code}")
                payload = response.json()
                # Save successful raw data; parsing failures remain diagnosable.
                json_file(path, {"native_key": native_key, "fetched_utc": datetime.now(timezone.utc).isoformat(), "payload": payload})
            state = "cached" if cached else "ok"
        except (requests.RequestException, AccessError, ValueError, OSError, KeyError) as exc:
            if saved is not None:
                payload, state = saved.get("payload"), "cached_stale"
            else:
                return empty_photometry(), {"object_key": canonical_key, "native_key": native_key,
                    "provider": "ALeRCE", "status": "deferred" if isinstance(exc, BudgetExceeded) else "failed",
                    "points": 0, "detail": type(exc).__name__}, False
        try:
            # Keep the raw full history cached, but avoid converting years of
            # measurements that cannot contribute to this run's features.
            if survey == "LSST" and isinstance(payload, dict):
                lower, upper = Time([as_of - options["lookback_days"], as_of], format="mjd", scale="utc").tai.mjd
                payload = {**payload, **{name: [point for point in payload.get(name, []) or []
                    if lower <= number(point.get("mjd")) <= upper] for name in ("detections", "forced_photometry")}}
            elif survey == "ZTF" and isinstance(payload, dict):
                payload = {**payload, **{name: [point for point in payload.get(name, []) or []
                    if as_of - options["lookback_days"] <= number(point.get("mjd"), number(point.get("jd")) - 2400000.5) <= as_of]
                    for name in ("detections", "non_detections")}}
            data = parse_alerce_lsst(payload, canonical_key) if survey == "LSST" else parse_ztf(payload, canonical_key, broker="ALeRCE")
            data["origin_object_id"] = oid
            data = data[data.mjd.between(as_of - options["lookback_days"], as_of)].copy()
            latest = float(data.mjd.max()) if len(data) else np.nan
            lag = number(row.get("last_mjd")) - latest
            is_complete = state != "cached_stale" and len(data) > 0 and (not np.isfinite(lag) or lag <= options["max_lag_days"])
            if np.isfinite(lag) and lag > options["max_lag_days"]:
                state = "cached_stale"
            return data, {"object_key": canonical_key, "native_key": native_key, "provider": "ALeRCE",
                          "status": state if len(data) else "empty", "points": len(data),
                          "latest_mjd": latest, "broker_lag_days": lag, "detail": ""}, is_complete
        except (AccessError, ValueError, TypeError, KeyError):
            return empty_photometry(), {"object_key": canonical_key, "native_key": native_key,
                "provider": "ALeRCE", "status": "schema_failed", "points": 0, "detail": "Unsupported light-curve schema"}, False
    submitted = 0
    iterator = iter(targets)
    pending = {}
    exhausted = False
    deadline = min(time.monotonic() + options["max_seconds"], runtime.history_deadline())
    with ThreadPoolExecutor(max_workers=options["workers"]) as executor:
        while pending or not exhausted:
            while not exhausted and len(pending) < options["workers"]:
                try:
                    runtime.check_time()
                    if time.monotonic() >= deadline:
                        raise BudgetExceeded("History-stage allowance exhausted; reserve time for ML and ATLAS")
                    if submitted >= options["max_requests"]:
                        raise BudgetExceeded("ALeRCE request cap reached")
                    row = next(iterator)
                except (StopIteration, BudgetExceeded):
                    exhausted = True
                    break
                pending[executor.submit(obtain, row)] = row
                submitted += 1
            if not pending:
                break
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                row = pending.pop(future)
                data, status, covered = future.result()
                statuses.append(status)
                if len(data):
                    records.append(data)
                if covered:
                    complete.add(row["object_key"])
            if len(statuses) and len(statuses) % 50 < options["workers"]:
                LOG.info("History retrieval: %s/%s native counterparts checked through ALeRCE", len(statuses), len(targets))
    runtime.events.append({"stage": "ALeRCE histories", "eligible_native_counterparts": len(targets),
        "checked": len(statuses), "covered": len(complete), "rate_limit_surveys": sorted(blocked)})
    LOG.info("History retrieval: %s/%s native counterparts checked; %s covered through ALeRCE", len(statuses), len(targets), len(complete))
    return (clean_photometry(pd.concat(records, ignore_index=True)) if records else empty_photometry(),
            pd.DataFrame(statuses), complete)


def prefetch_ztf_batches(native, aliases, chosen_keys, public_complete, client, runtime):
    """Documented objects endpoint: ten native ZTF objects per request."""
    needed = []
    for row in native.to_dict("records"):
        if row["survey"] != "ZTF" or aliases[row["object_key"]] not in chosen_keys or row["object_key"] in public_complete:
            continue
        _, fresh = client.cached_object(str(row["object_id"]), number(row.get("last_mjd")))
        if not fresh:
            needed.append(str(row["object_id"]))
    size = runtime.config["discovery"]["history_batch_size"]
    for first in range(0, len(needed), size):
        ids = needed[first:first + size]
        try:
            payload = client.request("objects", {"objectIds": ",".join(ids), "lasair_added": "True", "lite": "False"}, refresh=True)
            if not isinstance(payload, list):
                raise AccessError("Unsupported Lasair batch response")
            for item in payload:
                oid = text_id(item.get("objectId")) if isinstance(item, dict) else ""
                if oid not in ids or "candidates" not in item:
                    raise AccessError("Lasair batch contains an unexpected object or schema")
                parameters = {"objectId": oid, "lasair_added": "True", "lite": "False"}
                key = hashlib.sha256(json.dumps([client.base, "object", parameters], sort_keys=True).encode()).hexdigest()
                json_file(client.cache / (key + ".json"), {"fetched_utc": Time.now().utc.isot + "Z", "parameters": parameters, "payload": item})
        except BudgetExceeded as exc:
            runtime.issue("ZTF batch histories", exc)
            return False
        except (AccessError, ValueError, KeyError):
            runtime.issue("ZTF batch histories", "Batch endpoint unavailable; using bounded individual fallback")
            break
    return True


def search_namespace(config):
    c, d = config["cuts"], config["discovery"]
    return SimpleNamespace(lookback_days=d["lookback_days"], mag_limit=d["mag_limit"],
        min_detections=c["min_detections"], nuclear_radius_arcsec=c["nuclear_radius_arcsec"],
        sherlock_classes=c["sherlock_classes"], exclude_sherlock_classes=["VS", "AGN"] if not c["include_agn"] else ["VS"],
        include_agn=c["include_agn"], end_exclusive=True, historical_search=False, selection_mode="latest_alert",
        tns_mode=d["tns_mode"])


def download_tns(runtime, root, as_of):
    """Bridge an available full snapshot with daily deltas, then today's hours."""
    config = runtime.config
    staged = config["discovery"]["tns_staged_file"]
    if staged:
        return read_tns_staged(resolve_path(staged, root))
    folder = runtime.cache / "tns"
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    header = {"User-Agent": tns_marker()}
    parts = []
    def get_zip(url, path, expected_date=None):
        runtime.check_time()
        if path.exists():
            old = read_tns_staged(path)
            label = str(old.attrs.get("staged_timestamp", ""))
            if expected_date and label.startswith(expected_date):
                return old
            if expected_date is None and datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).date() == now.date():
                return old
        try:
            response = requests.get(url, headers=header, timeout=runtime.request_timeout(), allow_redirects=False)
            # Some staged-file endpoints still require the documented bot POST.
            # Credentials stay in the body and are never written to a URL/cache.
            if response.status_code in {401, 403} and all(os.getenv(k) for k in ("TNS_BOT_ID", "TNS_BOT_NAME", "TNS_API_KEY")):
                response = requests.post(url, headers={"User-Agent": tns_marker(require_bot=True)},
                    data={"api_key": os.environ["TNS_API_KEY"]},
                    timeout=runtime.request_timeout(), allow_redirects=False)
        except requests.RequestException:
            raise AccessError("TNS public snapshot network failure") from None
        if response.status_code != 200:
            raise AccessError("TNS snapshot HTTP " + str(response.status_code))
        temporary = path.with_suffix(".tmp.zip")
        temporary.write_bytes(response.content)
        table = read_tns_staged(temporary)
        if expected_date and not str(table.attrs.get("staged_timestamp", "")).startswith(expected_date):
            temporary.unlink(missing_ok=True)
            actual = str(table.attrs.get("staged_timestamp", ""))[:160]
            raise AccessError(f"TNS snapshot {url.rsplit('/', 1)[-1]}: expected {expected_date}, received header {actual!r}")
        temporary.replace(path)
        return table
    date = now.strftime("%Y-%m-%d")
    base = get_zip(TNS_STAGED_URL, folder / "tns_public_objects.csv.zip")
    parts.append(base)
    label = str(base.attrs.get("staged_timestamp", ""))
    try:
        base_day = datetime.fromisoformat(label[:10]).date()
    except ValueError:
        raise AccessError("TNS full snapshot has no recognised date") from None
    gap = (now.date() - base_day).days
    if gap < 0:
        raise AccessError("TNS full snapshot is dated in the future")
    if gap > 14:
        runtime.issue("TNS snapshot", "Full snapshot predates available daily deltas; coverage is incomplete")
    # Full file can lag; daily delta YYYYMMDD bridges each missing entire day.
    # An empty official delta still carries a valid coverage header.
    for days_back in range(min(gap, 14), 0, -1):
        day = now.date() - timedelta(days=days_back)
        try:
            url = TNS_STAGED_URL.replace("tns_public_objects.csv.zip", f"tns_public_objects_{day:%Y%m%d}.csv.zip")
            parts.append(get_zip(url, folder / f"tns_delta_{day:%Y%m%d}.csv.zip", day.isoformat()))
        except (AccessError, ValueError, zipfile.BadZipFile) as exc:
            runtime.issue("TNS daily snapshot", exc)
            if isinstance(exc, BudgetExceeded):
                break
    for hour in range(1, now.hour + 1):
        try:
            url = TNS_STAGED_URL.replace("tns_public_objects.csv.zip", f"tns_public_objects_{hour:02d}.csv.zip")
            parts.append(get_zip(url, folder / f"tns_delta_{now:%Y%m%d}_{hour:02d}.csv.zip", date))
        except (AccessError, ValueError, zipfile.BadZipFile) as exc:
            runtime.issue("TNS hourly snapshot", exc)
            if isinstance(exc, BudgetExceeded):
                break
    nonempty = [p for p in parts if not p.empty]
    data = pd.concat(nonempty, ignore_index=True).drop_duplicates("name", keep="last") if nonempty else pd.DataFrame()
    runtime.events.append({"stage": "tns_snapshot", "rows": len(data), "full_snapshot_label": label,
        "coverage_end_utc": now.replace(minute=0, second=0, microsecond=0).isoformat()})
    return data


def staged_positions(staged):
    if staged.empty:
        return pd.DataFrame(columns=["ra", "dec", "tns_name", "tns_prefix", "tns_type"])
    data = staged.copy()
    ra, dec = pd.to_numeric(data.ra, errors="coerce"), pd.to_numeric(data.declination, errors="coerce")
    sex = data.ra.astype(str).str.contains(":", regex=False)
    if sex.any():
        pos = SkyCoord(data.loc[sex, "ra"].astype(str).tolist(), data.loc[sex, "declination"].astype(str).tolist(), unit=(u.hourangle, u.deg))
        ra.loc[sex], dec.loc[sex] = pos.ra.deg, pos.dec.deg
    data["ra"], data["dec"] = ra, dec
    data["tns_name"] = data.name.map(safe_name)
    data["tns_prefix"] = data.get("name_prefix", "")
    data["tns_type"] = data.get("type", "")
    return data[np.isfinite(data.ra) & np.isfinite(data.dec)].copy()


def attach_tns(candidates, catalogue, radius, runtime):
    d = candidates.copy()
    if d.empty or catalogue.empty:
        return d
    targets = SkyCoord(d.ra.to_numpy(float) * u.deg, d.dec.to_numpy(float) * u.deg)
    cats = SkyCoord(catalogue.ra.to_numpy(float) * u.deg, catalogue.dec.to_numpy(float) * u.deg)
    a, b, _, _ = search_around_sky(targets, cats, radius * u.arcsec)
    matches = defaultdict(list)
    for i, j in zip(a, b):
        matches[int(i)].append(int(j))
    for i, indices in matches.items():
        if len(indices) != 1:
            d.loc[d.index[i], "identity_ambiguous"] = True
            continue
        entry = catalogue.iloc[indices[0]]
        existing = safe_name(d.iloc[i].get("tns_name", ""))
        if existing and existing != entry.tns_name:
            d.loc[d.index[i], "identity_ambiguous"] = True
            separation = targets[i].separation(cats[indices[0]]).arcsec
            runtime.issue("TNS association", f"{d.iloc[i].object_key}: broker name {existing}, positional TNS name {entry.tns_name}, separation {separation:.3f} arcsec; flagged ambiguous")
            continue
        for col in ("tns_name", "tns_prefix", "tns_type"):
            d.loc[d.index[i], col] = str(entry[col] or "")
    return d


def counterpart_query(survey, seeds, config, as_of):
    namespace = search_namespace(config)
    namespace.tns_mode = "all"
    q = build_lasair_query(survey, namespace, as_of)
    ra_col, dec_col = ("objects.ra", "objects.decl") if survey == "LSST" else ("objects.ramean", "objects.decmean")
    radius = config["discovery"]["crossmatch_radius_arcsec"] / 3600
    boxes = []
    for row in seeds.itertuples():
        width = min(180., radius / max(1e-8, np.cos(np.deg2rad(row.dec))))
        left, right = row.ra - width, row.ra + width
        if left < 0:
            ra = f"({ra_col}>={left+360:.10f} OR {ra_col}<={right:.10f})"
        elif right >= 360:
            ra = f"({ra_col}>={left:.10f} OR {ra_col}<={right-360:.10f})"
        else:
            ra = f"{ra_col} BETWEEN {left:.10f} AND {right:.10f}"
        boxes.append(f"({ra} AND {dec_col} BETWEEN {max(-90.,row.dec-radius):.10f} AND {min(90.,row.dec+radius):.10f})")
    q["conditions"] = "(" + " OR ".join(boxes) + ") ORDER BY " + ("objects.diaObjectId" if survey == "LSST" else "objects.objectId")
    return q


def parse_tns_reports(payload, key, config):
    """Retain all reports; admit only documented AB/physical transient flux to fits."""
    raw = payload.get("photometry", [])
    if isinstance(raw, dict):
        raw = list(raw.values())
    rows, reports = [], []
    def label(value):
        return value.get("name", value.get("value", "")) if isinstance(value, dict) else str(value or "")
    for p in raw or []:
        instrument, unit, filt = [label(p.get(k)) for k in ("instrument", "flux_unit", "filters")]
        band = config["tns"]["band_map"].get(filt, filt)
        kind_text = label(p.get("flux_type", p.get("photometry_kind"))).lower().replace("_", " ")
        kind = "difference" if "difference" in kind_text or instrument in config["tns"]["trusted_difference_instruments"] else "host_subtracted" if "host subtracted" in kind_text or "host-subtracted" in kind_text else "unknown"
        survey = "ZTF" if "ztf" in instrument.lower() else "LSST" if "lsst" in instrument.lower() else "TNS_" + re.sub(r"\W+", "_", instrument)
        flux, err = number(p.get("flux")), number(p.get("fluxerr"))
        reason = ""
        if unit.lower() in {"abmag", "ab mag"} and 0 < flux < 90 and err > 0:
            f = float(ab_to_ujy(flux))
            e = float(f * np.log(10) / 2.5 * err)
        elif unit.lower() in {"ujy", "µjy", "njy", "mjy", "jy"} and err > 0:
            factor = {"ujy": 1., "µjy": 1., "njy": .001, "mjy": 1000., "jy": 1e6}[unit.lower()]
            f, e = flux * factor, err * factor
        else:
            f, e, reason = np.nan, np.nan, "unknown units, missing uncertainty or upper limit"
        if kind == "unknown":
            reason = (reason + "; " if reason else "") + "host subtraction not documented"
        if band not in list("ugrizyco"):
            reason = (reason + "; " if reason else "") + "filter mapping unavailable"
        epoch = number(p.get("jd")) - 2400000.5
        if not np.isfinite(epoch):
            try:
                epoch = float(Time(str(p.get("obsdate")).replace(" ", "T"), scale="utc").mjd)
            except (ValueError, TypeError):
                epoch = np.nan
        reports.append(dict(object_key=key, survey=survey, instrument=instrument, band=filt,
            unit=unit, mjd=epoch, flux=flux, fluxerr=err, photometry_kind=kind,
            used_for_features=not reason, exclusion_reason=reason))
        row = _row(key, survey, "TNS", band, epoch, flux=f, err=e, kind=kind,
            series=f"{survey}:{instrument}:{band}:{kind}", origin_id=payload.get("objname", ""),
            measurement_id=str(p.get("id", "")), bad=bool(reason))
        if row is not None:
            rows.append(row)
    return rows_to_photometry(rows), reports


def fair_history_seeds(pre, config, runtime):
    """Round-robin surveys; previously unattempted objects get their turn."""
    path = runtime.cache / "history_progress.json"
    progress = json.loads(path.read_text()) if path.exists() else {}
    eligible = pre[pre.apply(lambda x: x.survey == "TNS" or not context_reasons(x.to_dict(), config), axis=1)].copy()
    eligible["_last_attempt"] = eligible.object_key.map(lambda key: number(progress.get(str(key), {}).get("last_attempt"), 0.))
    eligible = eligible.sort_values(["_last_attempt", "last_mjd", "object_key"], ascending=[True, False, True], kind="stable")
    groups = [g.index.tolist() for _, g in eligible.groupby("survey", sort=True)]
    order = [g[i] for i in range(max((len(g) for g in groups), default=0)) for g in groups if i < len(g)]
    chosen = eligible.loc[order].head(config["discovery"]["max_history_targets"]).drop(columns="_last_attempt")
    if len(eligible) > len(chosen):
        runtime.issue("history coverage", f"History fetch cap {len(chosen)} of {len(eligible)} eligible seeds; unfetched candidates stay provisional")
    return chosen, progress


def live_data(config, root, runtime, as_of):
    clients, seeds, queries = {}, [], {}
    discovery = config["discovery"]
    for survey in discovery["surveys"]:
        try:
            clients[survey] = BoundedLasair(survey, runtime)
            q = build_lasair_query(survey, search_namespace(config), as_of)
            queries[survey] = q
            rows, status = clients[survey].query_pages(**q, page_size=discovery["page_size"], max_rows=discovery["max_query_rows"])
            seeds.append(normalise_candidates(rows, survey))
            runtime.events.append({"stage": "discovery", "survey": survey, **status})
            LOG.info("%s discovery returned %s candidates", survey, len(rows))
            if status["possibly_truncated"]:
                runtime.issue(survey + " discovery", status.get("page_error", "Query row cap reached"))
        except (AccessError, ValueError) as exc:
            runtime.issue(survey + " discovery", exc)
    json_file(runtime.cache / "last_queries.json", queries)
    pool = runtime.cache / "candidate_pool.csv"
    if pool.exists():
        previous = pd.read_csv(pool, dtype={"object_key": str, "object_id": str, "tns_name": str}).fillna("")
        keep = pd.to_numeric(previous.last_mjd, errors="coerce").ge(as_of - discovery["pool_days"])
        seeds.insert(0, previous[keep])
    catalogue = pd.DataFrame()
    try:
        with runtime.limit_stage("TNS snapshot", config["tns"]["snapshot_max_seconds"]):
            staged = download_tns(runtime, root, as_of)
        catalogue = staged_positions(staged)
        if discovery["tns_seeds"] and len(staged):
            dates = pd.to_datetime(staged.discoverydate, format="mixed", utc=True, errors="coerce")
            mjd = dates.astype("int64") / 86400e9 + 40587.
            recent = staged[mjd.ge(as_of - discovery["lookback_days"]) & mjd.lt(as_of)]
            extra, _ = tns_discovery_candidates(recent, as_of - discovery["lookback_days"], as_of)
            if len(extra):
                extra = extra[~extra.tns_prefix.str.upper().isin(config["cuts"]["excluded_tns_prefixes"])
                              & (extra.discovery_mag.isna() | extra.discovery_mag.le(discovery["mag_limit"]))]
                if len(extra) > discovery["max_tns_seeds"]:
                    runtime.issue("TNS discovery", "Seed cap reached; additional TNS objects may be absent from this sample")
                seeds.append(extra.head(discovery["max_tns_seeds"]))
    except (AccessError, ValueError, OSError, zipfile.BadZipFile) as exc:
        runtime.issue("TNS discovery", exc)
    parts = [s for s in seeds if len(s)]
    if not parts:
        return empty_candidates(), empty_photometry(), pd.DataFrame(), pd.DataFrame()
    original = pd.concat(parts, ignore_index=True).fillna("").drop_duplicates("object_key", keep="last")
    for column in ("ra", "dec", "last_mjd", "summary_mag", "sep_arcsec"):
        original[column] = pd.to_numeric(original[column], errors="coerce")
    original = original[original.ra.ge(0) & original.ra.lt(360) & original.dec.between(-90, 90)].reset_index(drop=True)
    original = attach_tns(original, catalogue, discovery["crossmatch_radius_arcsec"], runtime)
    original = original.sort_values(["last_mjd", "object_key"], ascending=[False, True], kind="stable")
    atomic_text(pool, original.to_csv(index=False))
    pre = original.copy()
    pre["identity_ambiguous"] = pre.get("identity_ambiguous", False)
    search_seeds, progress = fair_history_seeds(pre, config, runtime)
    all_candidates = [original]
    with runtime.limit_stage("Counterpart searches", discovery["counterpart_max_seconds"]):
        for survey, client in clients.items():
            needed = search_seeds[search_seeds.survey.ne(survey)]
            for first in range(0, len(needed), 20):
                group = needed.iloc[first:first + 20]
                try:
                    runtime.check_time()
                    q = counterpart_query(survey, group, config, as_of)
                    rows, status = client.query_pages(**q, page_size=500, max_rows=2000)
                    matches = normalise_candidates(rows, survey)
                    if status["possibly_truncated"]:
                        runtime.issue(survey + " counterparts", status.get("page_error", "Counterpart query truncated"))
                    if len(matches):
                        sky = SkyCoord(group.ra.to_numpy(float) * u.deg, group.dec.to_numpy(float) * u.deg)
                        native = SkyCoord(matches.ra.to_numpy(float) * u.deg, matches.dec.to_numpy(float) * u.deg)
                        _, sep, _ = native.match_to_catalog_sky(sky)
                        all_candidates.append(matches[sep.arcsec <= discovery["crossmatch_radius_arcsec"]])
                except (AccessError, ValueError) as exc:
                    runtime.issue(survey + " counterparts", exc)
                    break
    native_candidates = pd.concat(all_candidates, ignore_index=True).fillna("").drop_duplicates("object_key", keep="last")
    native_candidates = attach_tns(native_candidates, catalogue, discovery["crossmatch_radius_arcsec"], runtime)
    canonical, aliases = canonicalize(native_candidates, discovery["crossmatch_radius_arcsec"])
    canonical = add_context(canonical, config, root)
    canonical["ml_status"], canonical["ml_probabilities"] = "not_requested", "[]"
    canonical = check_all_candidate_ml(canonical, runtime, as_of)
    chosen_keys = {aliases[str(k)] for k in search_seeds.object_key if str(k) in aliases}
    chosen_keys -= {row["object_key"] for row in canonical.to_dict("records") if ml_assessment(row, config)["ml_veto"]}
    histories, status, reports, blocked = [], [], [], set()
    public_data, public_status, public_complete = alerce_histories(native_candidates, canonical, aliases, runtime, as_of)
    if len(public_data):
        histories.append(public_data)
    if len(public_status):
        status.extend(public_status.to_dict("records"))
    if "ZTF" in clients and not prefetch_ztf_batches(native_candidates, aliases, chosen_keys, public_complete, clients["ZTF"], runtime):
        blocked.add("ZTF")
    now = time.time()
    for key in search_seeds.object_key:
        progress[str(key)] = {**progress.get(str(key), {}), "last_attempt": now}
    for row in native_candidates.to_dict("records"):
        canonical_key = aliases[row["object_key"]]
        survey = row["survey"]
        if survey == "TNS" or survey not in clients:
            continue
        client = clients[survey]
        cached, fresh = client.cached_object(str(row["object_id"]), number(row.get("last_mjd")))
        selected = canonical_key in chosen_keys
        if row["object_key"] in public_complete and cached is None:
            continue
        if not selected and cached is None:
            continue
        payload, state = cached, "cached" if fresh else "cached_stale" if cached is not None else "deferred"
        if selected and not fresh and survey not in blocked and row["object_key"] not in public_complete:
            try:
                payload = client.object(str(row["object_id"]), refresh=True)
                state = "ok"
                source_epoch = number(row.get("last_mjd"))
                progress[row["object_key"]] = {"last_attempt": now, "last_success": time.time(),
                                               "source_last_mjd": float(source_epoch) if np.isfinite(source_epoch) else None}
            except (AccessError, ValueError, TypeError) as exc:
                if isinstance(exc, BudgetExceeded):
                    blocked.add(survey)
                    runtime.issue(survey + " history retrieval", str(exc) + "; remaining objects deferred, cached histories retained")
                else:
                    runtime.issue("history " + row["object_key"], exc)
                state = "cached_stale" if cached is not None else "deferred" if isinstance(exc, BudgetExceeded) else "failed"
        try:
            data = empty_photometry()
            if payload is not None:
                actual = payload.get("diaObjectId", payload.get("objectId")) if isinstance(payload, dict) else None
                if actual is not None and text_id(actual) != str(row["object_id"]):
                    raise AccessError("Object API returned a different native identifier")
                data = (parse_lsst if survey == "LSST" else parse_ztf)(payload, canonical_key)
                data["origin_object_id"] = str(row["object_id"])
                histories.append(data)
            status.append({"object_key": canonical_key, "native_key": row["object_key"], "status": state, "points": len(data)})
        except (AccessError, ValueError, TypeError) as exc:
            runtime.issue("history " + row["object_key"], exc)
            status.append({"object_key": canonical_key, "native_key": row["object_key"], "status": "failed", "points": 0})
    json_file(runtime.cache / "history_progress.json", progress)
    if config["tns"]["photometry"]:
        native_data = clean_photometry(pd.concat(histories, ignore_index=True)) if histories else empty_photometry()
        # ML must have a turn before optional TNS enrichment can spend the
        # remaining budget. Unknown/deferred ML never blocks target export.
        if config["ml"]["enabled"]:
            canonical, preliminary, _, _, _, _, _ = screen_shortlist_ml(canonical, native_data, pd.DataFrame(status), runtime, as_of)
        else:
            preliminary, _, _, _ = evaluate(canonical, native_data, config, as_of, pd.DataFrame(status))
        tns_priority = set(ranked_provisional(preliminary).head(config["tns"]["max_new_objects"]).object_key)
        tns_blocked = False
        tns_deadline = min(time.monotonic() + config["tns"]["max_seconds"], runtime.enrichment_deadline())
        tns_cache = runtime.cache / "tns_objects"
        for idx, row in canonical.iterrows():
            name = row.get("tns_name", "")
            if not name or not re.fullmatch(r"\d{4}[A-Za-z]+", str(name)):
                continue
            saved_path = tns_cache / (str(name) + ".json")
            selected = row.object_key in tns_priority
            payload, tns_state = None, "cached"
            if saved_path.exists():
                try:
                    payload = _tns_object_data(json.loads(saved_path.read_text()), name, unwrapped=True)
                    if time.time() - saved_path.stat().st_mtime >= config["tns"]["cache_hours"] * 3600:
                        tns_state = "cached_stale"
                except (ValueError, AccessError, OSError):
                    payload = None
            if selected and not tns_blocked and (payload is None or tns_state == "cached_stale"):
                try:
                    if time.monotonic() >= tns_deadline:
                        raise BudgetExceeded("TNS enrichment deferred to preserve output time; cached photometry retained")
                    runtime.check_time()
                    payload = tns_object(name, tns_cache, cache_hours=config["tns"]["cache_hours"],
                                         min_interval=config["tns"]["min_request_interval_seconds"])
                    tns_state = "ok"
                except (AccessError, ValueError, KeyError) as exc:
                    runtime.issue("TNS photometry", exc)
                    if isinstance(exc, BudgetExceeded) or "required" in str(exc):
                        tns_blocked = True
                    tns_state = "cached_stale" if payload is not None else "deferred" if tns_blocked else "failed"
            if payload is None:
                status.append({"object_key": row.object_key, "native_key": "TNS:" + name,
                               "provider": "TNS", "status": (tns_state if tns_state != "cached" else "deferred") if selected else "not_requested", "points": 0})
                continue
            try:
                pos = SkyCoord(float(payload["radeg"]) * u.deg, float(payload["decdeg"]) * u.deg)
                target = SkyCoord(float(row.ra) * u.deg, float(row.dec) * u.deg)
                if pos.separation(target).arcsec > discovery["crossmatch_radius_arcsec"]:
                    raise AccessError("TNS object coordinates disagree with accepted position")
                typ = payload.get("object_type", "")
                typ = typ.get("name", "") if isinstance(typ, dict) else str(typ)
                for column, value in (("tns_type", typ), ("tns_prefix", str(payload.get("name_prefix", "")))):
                    canonical.loc[idx, column] = ";".join(sorted({str(v) for v in (row.get(column, ""), value) if v}))
                data, raw_reports = parse_tns_reports(payload, row.object_key, config)
                histories.append(data)
                reports.extend(raw_reports)
                status.append({"object_key": row.object_key, "native_key": "TNS:" + name, "provider": "TNS", "status": tns_state, "points": len(data)})
            except (AccessError, ValueError, KeyError) as exc:
                runtime.issue("TNS photometry", exc)
    canonical = add_context(canonical, config, root)
    data = clean_photometry(pd.concat(histories, ignore_index=True)) if histories else empty_photometry()
    eligible = canonical[canonical.apply(lambda row: not context_reasons(row.to_dict(), config), axis=1)] if len(canonical) else canonical
    covered = set(data.object_key) if len(data) else set()
    missing = len(eligible[~eligible.object_key.isin(covered)])
    LOG.info("History coverage: %s/%s eligible objects have retrieved photometry; %s remain pending", len(eligible) - missing, len(eligible), missing)
    if missing:
        runtime.issue("history coverage", f"{missing} eligible objects have no retrieved photometry; pending, not rejected")
    for survey, client in clients.items():
        runtime.events.append({"stage": "api_usage", "survey": survey, "new_http_calls": client.calls,
                               "cache_hits": sum(x.get("cached", False) for x in client.audit)})
    return canonical, data, pd.DataFrame(status), pd.DataFrame(reports)


def atlas_histories(candidates, top, runtime, as_of, submit=False, collect=True):
    """Collect ready jobs once, or submit the provisional top N without waiting."""
    a = runtime.config["atlas"]
    path = runtime.cache / "atlas_jobs.json"
    state = json.loads(path.read_text()) if path.exists() else {}
    client = AtlasClient(state_path=path, timeout=runtime.config["runtime"]["timeout_seconds"]) if os.getenv("ATLAS_TOKEN") else None
    rows, histories = [], []
    submit_deadline = runtime.started + runtime.config["runtime"]["max_runtime_seconds"] - runtime.config["runtime"]["reserve_output_seconds"]
    deferred = 0
    def same_position(job, target):
        p = job.get("request", {})
        try:
            old = SkyCoord(float(p["ra"]) * u.deg, float(p["dec"]) * u.deg)
            new = SkyCoord(float(target["ra"]) * u.deg, float(target["dec"]) * u.deg)
            return old.separation(new).arcsec <= runtime.config["discovery"]["crossmatch_radius_arcsec"]
        except (KeyError, ValueError, TypeError):
            return False
    for target in top.head(a["top_n"]).to_dict("records") if submit else []:
        relevant = [j for j in state.values() if same_position(j, target)]
        uncertain = [j for j in relevant if not j.get("task_url")]
        recent = [j for j in relevant if number(j.get("request", {}).get("mjd_max"), -np.inf) >= as_of - a["refresh_days"]]
        pending = [j for j in relevant if j.get("task_url") and not j.get("result_path") and j.get("state") != "failed"]
        if uncertain:
            rows.append(dict(object_key=target["object_key"], state="submission_outcome_uncertain", detail="Inspect existing ATLAS queue before retrying"))
            continue
        if recent or pending:
            saved = max(pending or recent, key=lambda j: number(j.get("request", {}).get("mjd_max"), -np.inf))
            rows.append(dict(object_key=target["object_key"], state="reusing_existing_request",
                             detail="Reused pending/recent request; no new POST", task_url=saved.get("task_url", ""),
                             request_mjd_max=saved.get("request", {}).get("mjd_max", "")))
            continue
        if client is None:
            rows.append(dict(object_key=target["object_key"], state="not_configured", detail="ATLAS_TOKEN is absent"))
            continue
        try:
            if time.monotonic() >= submit_deadline:
                raise BudgetExceeded("No ATLAS submission attempted: time reserved for output")
            runtime.check_time()
            client.timeout = max(.1, min(runtime.config["runtime"]["timeout_seconds"], submit_deadline-time.monotonic()))
            job = client.submit(target["object_key"], float(target["ra"]), float(target["dec"]),
                                float(math.floor(as_of - a["lookback_days"])), float(as_of)) or {}
            rows.append(dict(object_key=target["object_key"], state="queued", detail="ATLAS accepted request; collect when ready",
                             task_url=job.get("task_url", ""), request_mjd_max=float(as_of)))
            state = json.loads(path.read_text())
        except BudgetExceeded:
            deferred += 1
            rows.append(dict(object_key=target["object_key"], state="deferred_time_budget",
                             detail="No POST sent: selector time budget reserved for output"))
        except AtlasSubmissionRejected as exc:
            runtime.atlas_retry_until = max(runtime.atlas_retry_until, time.monotonic() + exc.retry_after)
            rows.append(dict(object_key=target["object_key"], state="rate_limited", detail=str(exc)))
            break
        except (AccessError, ValueError) as exc:
            rows.append(dict(object_key=target["object_key"], state="submission_failed_or_uncertain", detail=str(exc)))
            # The client writes state before POST; never retry an uncertain submission.
            state = json.loads(path.read_text()) if path.exists() else state
    checks = 0
    for request_id, job in sorted(state.items(), key=lambda item: number(item[1].get("last_checked_at"), 0.)) if collect else []:
        match = next((t for t in candidates.to_dict("records") if same_position(job, t)), None)
        if match is None:
            continue
        result = job.get("result_path")
        if result and not Path(result).exists():
            result = None
            job.pop("result_path", None)
        try:
            if not result and job.get("task_url") and client and checks < a["max_pending_checks"]:
                if time.monotonic() >= submit_deadline:
                    raise BudgetExceeded("ATLAS collection deferred to preserve output time")
                runtime.check_time()
                client.timeout = max(.1, min(runtime.config["runtime"]["timeout_seconds"], submit_deadline-time.monotonic()))
                checks += 1
                job["last_checked_at"] = time.time()
                result = client.download_if_ready(job["task_url"], runtime.cache / "atlas_raw" / (request_id + ".txt"))
                if result:
                    job["result_path"], job["state"] = str(result), "complete"
                else:
                    rows.append(dict(object_key=match["object_key"], state="pending", detail="Checked once"))
            if result and Path(result).exists():
                data = parse_atlas_text(Path(result).read_text(), match["object_key"], str(result))
                histories.append(data)
                rows.append(dict(object_key=match["object_key"], state="collected", detail=f"{len(data)} ATLAS measurements"))
        except BudgetExceeded as exc:
            rows.append(dict(object_key=match["object_key"], state="collection_deferred_time_budget", detail=str(exc), task_url=job.get("task_url", "")))
        except (AccessError, ValueError, OSError) as exc:
            if isinstance(exc, AtlasTaskFailed):
                job["state"] = "failed"
            if isinstance(exc, AtlasSubmissionRejected):
                runtime.atlas_retry_until = max(runtime.atlas_retry_until, time.monotonic() + exc.retry_after)
            rows.append(dict(object_key=match["object_key"], state="collection_failed", detail=str(exc)))
            if isinstance(exc, AtlasSubmissionRejected):
                break
    if state:
        json_file(path, state)
    if deferred:
        runtime.issue("ATLAS submissions", f"{deferred} requests deferred before POST because the time allowance was exhausted")
    if submit:
        counts = dict(pd.Series([row["state"] for row in rows], dtype=str).value_counts())
        LOG.info("ATLAS submission outcomes: %s; task URLs are in atlas_status.csv", counts)
        runtime.events.append({"stage": "ATLAS submissions", "accepted": int(counts.get("queued", 0)),
                               "reused": int(counts.get("reusing_existing_request", 0)), "deferred_before_post": deferred})
    columns = ["object_key", "state", "detail", "task_url", "request_mjd_max"]
    return pd.concat(histories, ignore_index=True) if histories else empty_photometry(), pd.DataFrame(rows, columns=columns)


def wait_for_atlas(candidates, submitted, photometry, runtime, as_of):
    """Poll only this run's accepted/reused top-ten tasks, within one deadline.

    Return completed measurements even if other tasks remain queued. No POST
    is sent here, and all waiting is charged to the original run's budget.
    """
    a = runtime.config["atlas"]
    if (not a["wait_for_results"] or not os.getenv("ATLAS_TOKEN") or submitted.empty
            or "task_url" not in submitted):
        return photometry, pd.DataFrame(), False
    watched = set(submitted.loc[submitted.state.isin(["queued", "reusing_existing_request"]), "task_url"].dropna().astype(str)) - {""}
    if not watched:
        return photometry, pd.DataFrame(), False
    target_keys = set(submitted.loc[submitted.task_url.isin(watched), "object_key"])
    cohort = candidates[candidates.object_key.isin(target_keys)]
    path = runtime.cache / "atlas_jobs.json"
    deadline = runtime.started + runtime.config["runtime"]["max_runtime_seconds"] - runtime.config["runtime"]["reserve_output_seconds"]
    started = time.monotonic()
    status_tables, changed, rounds = [], False, 0
    def tasks():
        if not path.exists():
            return {}
        state = json.loads(path.read_text())
        return {j["task_url"]: j for j in state.values() if j.get("task_url") in watched}
    def pending(state):
        return (watched - set(state)) | {url for url, j in state.items()
            if not (j.get("result_path") and Path(j["result_path"]).exists()) and j.get("state") != "failed"}
    state = tasks()
    outstanding = pending(state)
    LOG.info("ATLAS wait: watching %s top-ten requests; %s still pending; output time is reserved", len(watched), len(outstanding))
    while outstanding and time.monotonic() < deadline:
        if time.monotonic() < runtime.atlas_retry_until:
            pause = min(60., runtime.atlas_retry_until - time.monotonic(), deadline - time.monotonic())
            if pause > 0:
                time.sleep(pause)
            continue
        extra, status = atlas_histories(cohort, pd.DataFrame(), runtime, as_of, submit=False, collect=True)
        status_tables.append(status)
        rounds += 1
        if len(extra):
            photometry = clean_photometry(pd.concat([photometry, extra], ignore_index=True))
            changed = True
        state = tasks()
        outstanding = pending(state)
        LOG.info("ATLAS wait: %s/%s requests collected; %s pending", sum(bool(j.get("result_path")) for j in state.values()), len(watched), len(outstanding))
        if outstanding:
            pause = min(a["poll_seconds"], 60., max(0., deadline - time.monotonic()))
            if pause > 0:
                time.sleep(pause)
    outcome = "deadline" if outstanding else "finished"
    runtime.events.append({"stage": "ATLAS wait", "outcome": outcome, "requests_watched": len(watched),
        "requests_collected": sum(bool(j.get("result_path")) for j in state.values()),
        "requests_pending": len(outstanding), "poll_rounds": rounds,
        "elapsed_seconds": max(0., time.monotonic() - started)})
    if outstanding:
        LOG.warning("ATLAS wait budget ended with %s tasks pending; reranking with available data and writing output", len(outstanding))
    return photometry, pd.concat(status_tables, ignore_index=True) if status_tables else pd.DataFrame(), changed


REQUIRED_TARGET_COLUMNS = ["sel_objid", "ra", "dec", "merit", "cadence", "n_exposures", "dark_only",
                           "opt_brightness", "ir_brightness", "fiber_type", "observe_from", "observe_until"]


def validate_targets(targets):
    issues = []
    if set(REQUIRED_TARGET_COLUMNS) - set(targets):
        return ["Required target columns are missing"]
    if targets.empty:
        return []
    ids = targets.sel_objid.fillna("").astype(str)
    if not ids.str.len().between(1, 32).all() or ids.duplicated().any():
        issues.append("sel_objid must be unique and 1 to 32 characters long")
    for name, low, high, right in (("ra", 0, 360, False), ("dec", -90, 90, True), ("merit", 0, 1, True)):
        v = pd.to_numeric(targets[name], errors="coerce")
        if not (np.isfinite(v) & v.ge(low) & (v.le(high) if right else v.lt(high))).all():
            issues.append("Invalid " + name)
    for name in ("opt_brightness", "ir_brightness"):
        if not targets[name].isin(["B", "I", "F"]).all():
            issues.append("Invalid " + name)
    if not targets.fiber_type.isin(["BOSS", "APOGEE"]).all():
        issues.append("Invalid fiber_type")
    if not targets.dark_only.map(lambda v: isinstance(v, (bool, np.bool_))).all():
        issues.append("dark_only must be boolean")
    n = pd.to_numeric(targets.n_exposures, errors="coerce")
    if not (np.isfinite(n) & n.ge(1) & n.eq(np.floor(n))).all():
        issues.append("n_exposures must be a positive integer")
    if targets.cadence.fillna("").astype(str).eq("").any():
        issues.append("cadence must be supplied")
    f, t = pd.to_numeric(targets.observe_from, errors="coerce"), pd.to_numeric(targets.observe_until, errors="coerce")
    if not (np.isfinite(f) & np.isfinite(t) & t.gt(f)).all():
        issues.append("Invalid MJD observation window")
    return issues


def target_table(top, bins, config, observing_mjd):
    o = config["observing"]
    targets = pd.DataFrame(index=top.index)
    def identifier(row):
        name = str(row.get("tns_name") or row["object_key"])
        return name if len(name) <= 32 else "sara_" + hashlib.sha256(name.encode()).hexdigest()[:24]
    targets["sel_objid"] = top.apply(identifier, axis=1) if len(top) else pd.Series(dtype=str)
    for name in ("ra", "dec", "merit"):
        targets[name] = top[name].astype(float)
    for name in ("cadence", "n_exposures", "dark_only", "ir_brightness", "fiber_type", "search_radius"):
        targets[name] = o[name]
    targets["opt_brightness"] = top.latest_mag.map(lambda m: "B" if m < 13 else "I" if m < 16 else "F")
    targets["observe_from"] = float(observing_mjd)
    targets["observe_until"] = float(observing_mjd + o["valid_days"])
    bandpasses = {}
    if len(bins) and len(top):
        good = bins[bins.object_key.isin(top.object_key) & bins.snr.ge(config["cuts"]["snr_min"])]
        for (survey, band), group in good.groupby(["survey", "band"], sort=True):
            slug = re.sub(r"[^a-z0-9]+", "_", str(survey).lower() + "_" + str(band).lower()).strip("_")
            latest = group.sort_values("mjd").drop_duplicates("object_key", keep="last").set_index("object_key")
            for prefix, name in (("sel_mag_", "mag"), ("sel_mag_err_", "magerr"), ("sel_mag_mjd_", "mjd")):
                targets[prefix + slug] = top.object_key.map(latest[name])
            bandpasses[slug] = {"system": "AB", "mag_type": "psf_difference_or_host_subtracted",
                "err_metric": "1sigma", "survey": str(survey), "band": str(band),
                "measurement": "inverse-variance transient-flux time bin", "bin_days": config["cuts"]["bin_days"]}
    return targets.reindex(columns=REQUIRED_TARGET_COLUMNS + [x for x in targets if x not in REQUIRED_TARGET_COLUMNS]), bandpasses


def export_run(folder, review, top, bins, photometry, colours, reports, history_status, atlas_status,
               config, runtime, started, mode, as_of, publish=False, ml_probabilities=None, ml_status=None,
               pre_atlas=None, provisional_output=False):
    as_of = float(as_of)
    name = config["selector"]["name"]
    stamp = folder.name
    stem = name + "_" + stamp
    observed = float(Time(datetime.now(timezone.utc)).mjd)
    observing = observing_top(review, config)
    review = review.copy()
    review["observing_rank"] = review.object_key.map(observing.set_index("object_key")["rank"])
    provisional = ranked_provisional(review)
    targets, bandpasses = target_table(observing, bins, config, as_of if mode == "replay" else observed)
    # Include carried probabilities as well as lookups made during this run.
    # A refresh may perform no new ML requests for an already checked candidate.
    probabilities = []
    for row in review.to_dict("records"):
        payload = row.get("ml_probabilities", "[]")
        try:
            records = json.loads(payload) if isinstance(payload, str) else payload
        except (ValueError, TypeError):
            records = []
        if isinstance(records, list):
            probabilities.extend({**record, "object_key": row["object_key"]} for record in records if isinstance(record, dict))
    carried_probabilities = pd.DataFrame(probabilities)
    ml_probabilities = pd.concat([carried_probabilities, ml_probabilities], ignore_index=True).drop_duplicates() if ml_probabilities is not None else carried_probabilities
    if runtime.ml_status_rows:
        ml_status = pd.concat([pd.DataFrame(runtime.ml_status_rows), ml_status], ignore_index=True).drop_duplicates() if ml_status is not None else pd.DataFrame(runtime.ml_status_rows)
    if ml_status is None:
        ml_status = review[[c for c in ("object_key", "ml_status", "ml_lookup_attempted", "ml_refresh_status", "ml_veto", "ml_veto_detail") if c in review]].copy()
    paths = {}
    empty_columns = {
        "tns_reports": ["object_key", "survey", "instrument", "band", "unit", "mjd", "flux", "fluxerr", "photometry_kind", "used_for_features", "exclusion_reason"],
        "history_status": ["object_key", "native_key", "status", "points"],
        "colour_measurements": ["object_key", "survey", "pair", "colour", "error", "mjd", "dt", "limit"],
        "nightly_bins": PHOT_COLUMNS + ["fit_series", "night", "n_raw", "snr"],
        "ml_probabilities": ["object_key", "native_key", "provider", "classifier_name", "classifier_version", "class_name", "probability"],
        "ml_status": ["object_key", "native_key", "provider", "status", "cached"],
    }
    series_rows = []
    for row in review.to_dict("records"):
        for series in json.loads(row.get("trend_series", "[]")):
            series_rows.append({"object_key": row["object_key"], **series})
    series_table = pd.DataFrame(series_rows) if series_rows else pd.DataFrame(columns=["object_key", "fit_series", "trend"])
    for label, table in (("ranked_candidates", observing), ("pre_atlas_ranked_candidates", pre_atlas if pre_atlas is not None else top),
                         ("provisional_candidates", provisional), ("observing_candidates", observing),
                         ("atlas_enriched_candidates", provisional[provisional.atlas_points.gt(0)] if "atlas_points" in provisional else provisional.iloc[:0]),
                         ("candidate_audit", review), ("combined_photometry", photometry),
                         ("classification_conflicts", review[review.classification_conflict.ne("")] if "classification_conflict" in review else review.iloc[:0]),
                         ("nightly_bins", bins), ("colour_measurements", colours), ("tns_reports", reports),
                         ("history_status", history_status), ("atlas_status", atlas_status),
                         ("trend_series", series_table), ("ml_probabilities", ml_probabilities), ("ml_status", ml_status),
                         (stem + "_targets", targets)):
        path = folder / (label + ".csv")
        if table.empty and not len(table.columns):
            table = pd.DataFrame(columns=empty_columns.get(label, []))
        atomic_text(path, table.to_csv(index=False, float_format="%.9f"))
        paths[label] = path.name
    schema_issues = validate_targets(targets)
    publication_issues = []
    if provisional_output:
        publication_issues.append("Provisional snapshot while waiting for ATLAS; not a Collector result")
    selector = config["selector"]
    if mode != "live":
        publication_issues.append("Offline replay of saved observations; not a current live run" if mode == "replay" else "Synthetic demo run")
    if any(event.get("stage") in {"ATLAS_refresh", "saved_run_recovery"} for event in runtime.events):
        publication_issues.append("Saved-input recovery/refresh reused earlier discovery and TNS classifications")
    real_repo = bool(re.fullmatch(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?", selector["repo"]))
    if not real_repo:
        publication_issues.append("Real GitHub repository URL has not been configured")
    if not config["observing"]["ir_policy_confirmed"]:
        publication_issues.append("IR brightness F is a prototype setting; confirm the BOSS policy")
    current_cutoff = not (observed - as_of > config["cuts"]["max_current_mag_age_days"] or as_of > observed + 60 / 86400)
    if not current_cutoff:
        publication_issues.append("Search cutoff is too old or in the future for a current collector run")
    if runtime.issues:
        publication_issues.append("Incomplete input coverage; see source_issues")
    publication_issues.extend(schema_issues)
    if not len(top) and len(review) and "selected" in review and review.selected.any():
        publication_issues.append("Unexpected empty shortlist")
    # Tom's Collector convention applies to valid current live runs, including
    # development/testing. Readiness issues remain explicit, and --publish
    # retains its stricter all-checks-passed requirement.
    publication_checks_passed = mode == "live" and not publication_issues
    meta = {"selector_run": {"selector": name, "repo": selector["repo"], "tag": selector["tag"],
        "time_started": started.astimezone(ZoneInfo("America/Denver")).isoformat(timespec="seconds"),
        "time_datafile": datetime.now(ZoneInfo("America/Denver")).isoformat(timespec="seconds"),
        "chpc_username": selector["chpc_username"], "mode": "singular", "datafile": stem + "_targets.csv",
        "cmd": shlex.join([sys.executable] + sys.argv), "logfile": "run.log"},
        "bandpasses": bandpasses,
        "prototype": {"execution_mode": mode, "merit_is_probability": False,
            "search_end_mjd_utc": as_of, "top_n_requested": config["ranking"]["top_n"],
            "targets_returned": len(observing), "provisional_candidates": len(provisional), "source_issues": runtime.issues,
            "publication_issues": publication_issues,
            "publication_checks_passed": publication_checks_passed,
            "atlas_note": "Top-ten jobs checked until ready or the run deadline; final ranking uses available results",
            "ranking": config["ranking"], "cuts": config["cuts"],
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}}
    live_metadata = mode == "live" and real_repo and current_cutoff and not schema_issues and not provisional_output
    suffix = "_meta.yaml" if live_metadata and (not publish or publication_checks_passed) else "_draft.yaml"
    meta_path = folder / (stem + suffix)
    # Publish marker is written last, after the complete CSV and diagnostics.
    atomic_text(meta_path, yaml.safe_dump(meta, sort_keys=False, allow_unicode=True))
    summary = {"candidate_records": len(review), "selected": int(review.selected.sum()) if len(review) else 0,
               "provisional_candidates": len(provisional), "ranked_preview": len(top), "observing_targets": len(observing),
               "assessed_ranked_candidates": int(review["rank"].notna().sum()) if len(review) else 0,
               "pending_histories": int(review.rank_state.eq("pending_history").sum()) if len(review) and "rank_state" in review else 0,
               "atlas_results_incorporated": bool(review.atlas_points.gt(0).any()) if len(review) and "atlas_points" in review else False,
               "rejection_counts": {str(k): int(v) for k, v in review.loc[~review.selected, "reasons"].value_counts().items()} if len(review) else {},
               "brightness_counts": {str(k): int(v) for k, v in provisional.observing_reasons.value_counts().items()} if len(provisional) else {},
               "trend_counts": {str(k): int(v) for k, v in review.trend.value_counts().items()} if "trend" in review else {},
               "assessment_counts": {str(k): int(v) for k, v in review.assessment_state.value_counts().items()} if "assessment_state" in review else {}}
    ml_flags = observing.get("ml_lookup_completed", pd.Series(False, index=observing.index)).map(truth)
    summary["final_ml_checked"] = int(ml_flags.sum())
    summary["final_ml_pending"] = int((~ml_flags).sum()) if config["ml"]["enabled"] else 0
    summary["final_ml_status_counts"] = {str(k): int(v) for k, v in observing.ml_status.value_counts().items()} if "ml_status" in observing else {}
    validation = {"mode": mode, "targets": len(observing), "selection_summary": summary, "target_schema_issues": schema_issues,
                  "source_issues": runtime.issues, "publication_issues": publication_issues,
                  "publication_checks_passed": publication_checks_passed,
                  "collector_marker_written": suffix == "_meta.yaml", "metadata": meta_path.name,
                  "paths": paths, "events": runtime.events}
    json_file(folder / "validation.json", validation)
    atomic_text(folder / "config_used.yaml", yaml.safe_dump(config, sort_keys=False))
    return validation


def demo_data(config, as_of):
    """Synthetic candidates only: exercise top-30, merging, exclusions and ranking."""
    rng = np.random.default_rng(721)
    seeds, rows = [], []
    for i in range(40):
        key = f"TNS:demo_{i:03d}"
        seeds.append(dict(object_key=key, object_id=f"demo_{i:03d}", survey="LSST", ra=20. + i,
            dec=30., tns_name=f"demo_{i:03d}", tns_prefix="AT", tns_type="", sherlock="NT",
            sep_arcsec=.2 if i != 39 else 1.5, first_mjd=as_of - 20, last_mjd=as_of - .2,
            summary_mag=19., native_keys=f"LSST:demo_{i};ZTF:demo_{i}", identity_ambiguous=False,
            ea_match=False, ea_status="not_checked", ep_match=False, ep_status="no_notice_data"))
        rate = .012 + i * .002
        if i == 36:
            rate = -.12
        if i == 37:
            rate = .50
        for survey in ("LSST", "ZTF"):
            for band in ("g", "r"):
                for age in (12., 9., 6., 3., 1., .2):
                    t = as_of - age + (0.03 if band == "r" else 0.)
                    colour = .9 if i == 38 else -.15
                    mag = 18.8 + rate * (as_of - t) + (0.2 if survey == "ZTF" else 0.) + (-colour if band == "r" else 0.)
                    mag += rng.normal(0, .004)
                    f = float(ab_to_ujy(mag))
                    rows.append(_row(key, survey, "synthetic", band, t, flux=f,
                        err=f * np.log(10) / 2.5 * .025, quality=.99,
                        measurement_id=f"{i}:{survey}:{band}:{age}", origin_id=f"demo_{i}",
                        series=f"{survey}:{band}:difference"))
    return pd.DataFrame(seeds), rows_to_photometry(rows), pd.DataFrame(), pd.DataFrame()


@contextmanager
def run_lock(cache):
    cache.mkdir(parents=True, exist_ok=True)
    with (cache / "selector.lock").open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise AccessError("Another selector run is using this cache") from None
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def replay_inputs(folder, cutoff=None):
    """Read saved real observations without brokers, credentials or ATLAS jobs."""
    folder = Path(folder).expanduser().resolve()
    validation = {}
    if (folder / "validation.json").exists():
        validation = json.loads((folder / "validation.json").read_text())
    else:
        validation["source_issues"] = [{"stage": "replay input coverage", "detail": "Original validation.json was not supplied; original source coverage is unverified"}]
    if cutoff is None:
        metadata_name = validation.get("metadata", "")
        if not metadata_name or Path(metadata_name).name != metadata_name:
            raise ValueError("Replay needs the original validation/metadata files or an explicit --as-of UTC cutoff")
        metadata = yaml.safe_load((folder / metadata_name).read_text())
        cutoff = number(metadata.get("prototype", {}).get("search_end_mjd_utc"))
    if not np.isfinite(cutoff):
        raise ValueError("Replay cutoff is missing or invalid; supply --as-of")
    candidates = pd.read_csv(folder / "candidate_audit.csv", dtype=str, keep_default_na=False)
    photometry = pd.read_csv(folder / "combined_photometry.csv", dtype=str, keep_default_na=False)
    if "object_key" not in candidates or not set(PHOT_COLUMNS).issubset(photometry):
        raise ValueError("Replay needs the original candidate_audit.csv and combined_photometry.csv")
    for name in ("ea_match", "ep_match", "agn_match", "identity_ambiguous"):
        if name in candidates:
            candidates[name] = candidates[name].map(truth)
    for name in ("ra", "dec", "sep_arcsec", "last_mjd", "first_mjd", "summary_mag"):
        if name in candidates:
            candidates[name] = pd.to_numeric(candidates[name], errors="coerce")
    for name in ("mjd", "mjd_native", "flux_ujy", "fluxerr_ujy", "mag", "magerr", "limmag", "quality"):
        photometry[name] = pd.to_numeric(photometry[name], errors="coerce")
    def optional_csv(name):
        path = folder / name
        return pd.read_csv(path, dtype=str, keep_default_na=False) if path.exists() and path.stat().st_size else pd.DataFrame()
    return candidates, clean_photometry(photometry), optional_csv("history_status.csv"), optional_csv("tns_reports.csv"), float(cutoff), validation


def utc_cutoff(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return float(Time(parsed.astimezone(timezone.utc)).mjd)


def create_run_folder(output, started):
    """Second-resolution Utah run ID; a rare collision gets a simple counter."""
    stamp = started.astimezone(ZoneInfo("America/Denver")).strftime("%Y%m%dT%H%M%S%z")
    output = Path(output)
    for counter in range(1, 1001):
        folder = output / (stamp if counter == 1 else f"{stamp}_{counter}")
        try:
            folder.mkdir(parents=True, exist_ok=False)
            return folder
        except FileExistsError:
            continue
    raise ValueError("Too many selector runs share the same second")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["demo", "live", "replay"], default="live")
    parser.add_argument("--replay-run", help="Saved run directory for --mode replay; original UTC cutoff is reused")
    parser.add_argument("--refresh-run", help="Reuse saved discovery, collect ready ATLAS results and rerank; ML may be checked for replacements")
    parser.add_argument("--recover-run", help="Recover a saved run at its original cutoff: reuse histories, check ML and request/reuse top-10 ATLAS jobs")
    parser.add_argument("--config", default=str(Path(__file__).with_name("config.yaml")))
    parser.add_argument("--env-file", default=os.getenv("TDE_ENV_FILE", "~/TDE_private/credentials.env"))
    parser.add_argument("--output-root")
    parser.add_argument("--cache-dir")
    parser.add_argument("--as-of", help="UTC cutoff in ISO format; default is now")
    parser.add_argument("--no-atlas", action="store_true")
    parser.add_argument("--no-atlas-wait", action="store_true", help="Queue ATLAS without polling; default live runs wait within the run budget")
    parser.add_argument("--review", action="store_true", help="Generate an offline interactive light-curve page and PDF after export")
    parser.add_argument("--open-review", action="store_true", help="Generate the review and open it in this computer's browser")
    parser.add_argument("--publish", action="store_true", help="Require all publication checks to pass (strict mode)")
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parent
    started = datetime.now(timezone.utc)
    folder = None
    try:
        if args.review or args.open_review:
            from review_candidates import check_dependencies, create_review
            check_dependencies()
        config = read_config(args.config)
        replay = None
        refreshed = None
        explicit_cutoff = utc_cutoff(args.as_of) if args.as_of else None
        if args.mode == "replay":
            if not args.replay_run:
                raise ValueError("--mode replay requires --replay-run")
            replay = replay_inputs(args.replay_run, explicit_cutoff)
        if args.recover_run:
            if args.mode != "live" or args.replay_run or args.refresh_run:
                raise ValueError("--recover-run requires live mode without replay/refresh")
            refreshed = replay_inputs(args.recover_run, explicit_cutoff)
        if args.refresh_run:
            if args.mode != "live" or args.replay_run:
                raise ValueError("--refresh-run requires live mode, without --replay-run")
            refreshed = replay_inputs(args.refresh_run, explicit_cutoff if explicit_cutoff is not None else float(Time(started).mjd))
        if args.mode == "live":
            env_path = Path(args.env_file).expanduser()
            if env_path.exists():
                load_dotenv(env_path, override=False)
        if args.no_atlas:
            config["atlas"]["enabled"] = False
        if args.no_atlas_wait:
            config["atlas"]["wait_for_results"] = False
        output = resolve_path(args.output_root or config["runtime"]["output_root"], root)
        cache = resolve_path(args.cache_dir or config["runtime"]["cache_dir"], root)
        folder = create_run_folder(output, started)
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S%z",
            handlers=[logging.StreamHandler(), logging.FileHandler(folder / "run.log")], force=True)
        as_of = replay[4] if replay else refreshed[4] if args.recover_run else explicit_cutoff if explicit_cutoff is not None else float(Time(started).mjd)
        runtime = Runtime(config, cache)
        with run_lock(cache):
            if replay:
                candidates, photometry, histories, reports, _, previous = replay
                runtime.issues.extend(previous.get("source_issues", []))
                runtime.events.append({"stage": "offline_replay", "source_run": str(Path(args.replay_run).resolve()),
                                       "as_of_mjd_utc": as_of, "new_http_calls": 0})
            elif args.mode == "demo":
                candidates, photometry, histories, reports = demo_data(config, as_of)
            elif refreshed:
                candidates, photometry, histories, reports, _, previous = refreshed
                runtime.issues.extend(previous.get("source_issues", []))
                source_run = args.recover_run or args.refresh_run
                runtime.events.append({"stage": "saved_run_recovery" if args.recover_run else "ATLAS_refresh", "source_run": str(Path(source_run).resolve()),
                                       "new_lasair_calls": 0, "new_tns_calls": 0})
                candidates = check_all_candidate_ml(candidates, runtime, as_of)
            else:
                candidates, photometry, histories, reports = live_data(config, root, runtime, as_of)
            pre_atlas_photometry = photometry
            atlas = pd.DataFrame(columns=["object_key", "state", "detail"])
            if replay:
                saved_atlas_path = Path(args.replay_run) / "atlas_status.csv"
                if saved_atlas_path.is_file() and saved_atlas_path.stat().st_size:
                    try:
                        atlas = pd.read_csv(saved_atlas_path, dtype=str, keep_default_na=False)
                    except pd.errors.EmptyDataError:
                        pass
            if args.mode == "live" and config["atlas"]["enabled"]:
                extra, atlas = atlas_histories(candidates, pd.DataFrame(), runtime, as_of, submit=False)
                if len(extra):
                    photometry = clean_photometry(pd.concat([photometry, extra], ignore_index=True))
            ml_probabilities = ml_status = None
            if args.mode == "live" and config["ml"]["enabled"]:
                candidates, review, top, bins, colours, ml_probabilities, ml_status = screen_shortlist_ml(
                    candidates, photometry, histories, runtime, as_of)
            else:
                review, top, bins, colours = evaluate(candidates, photometry, config, as_of, histories)
            # Queue the updated shortlist before the optional baseline refit.
            # Recomputing diagnostics must not consume the ATLAS allowance.
            if args.mode == "live" and config["atlas"]["enabled"] and (not refreshed or args.recover_run):
                atlas_pool = ranked_provisional(review)
                _, submitted = atlas_histories(candidates, atlas_pool, runtime, as_of, submit=True, collect=False)
                atlas = pd.concat([atlas, submitted], ignore_index=True)
                if (config["atlas"]["wait_for_results"] and "task_url" in submitted
                        and submitted.task_url.fillna("").ne("").any() and os.getenv("ATLAS_TOKEN")):
                    provisional_dir = folder / "provisional"
                    provisional_dir.mkdir()
                    export_run(provisional_dir, review, top, bins, photometry, colours, reports, histories,
                        atlas, config, runtime, started, args.mode, as_of,
                        ml_probabilities=ml_probabilities, ml_status=ml_status, pre_atlas=top,
                        provisional_output=True)
                    LOG.info("Provisional snapshot saved at %s; final Collector metadata will follow ATLAS waiting", provisional_dir)
                    try:
                        updated, polled, changed = wait_for_atlas(candidates, submitted, photometry, runtime, as_of)
                        photometry = updated
                        atlas = pd.concat([atlas, polled], ignore_index=True)
                        if changed:
                            candidates, review, top, bins, colours, ml_probabilities, ml_status = screen_shortlist_ml(
                                candidates, photometry, histories, runtime, as_of)
                    except (AccessError, ValueError, OSError) as exc:
                        runtime.issue("ATLAS wait", str(exc))
            if photometry is pre_atlas_photometry:
                baseline, pre_atlas = review, top.copy()
            else:
                baseline, pre_atlas, _, _ = evaluate(candidates, pre_atlas_photometry, config, as_of, histories)
            baseline_ranks = baseline.set_index("object_key")["rank"]
            if refreshed:
                baseline_ranks = candidates.set_index("object_key")["rank"].map(number) if "rank" in candidates else baseline_ranks
                source_run = args.recover_run or args.refresh_run
                if (Path(source_run) / "pre_atlas_ranked_candidates.csv").exists():
                    pre_atlas = pd.read_csv(Path(source_run) / "pre_atlas_ranked_candidates.csv", dtype=str, keep_default_na=False)
            review["pre_atlas_rank"] = review.object_key.map(baseline_ranks)
            review["post_atlas_rank"] = review["rank"]
            state_map = atlas.groupby("object_key").state.agg(lambda values: "; ".join(dict.fromkeys(values))) if len(atlas) else pd.Series(dtype=str)
            review["atlas_state"] = review.object_key.map(state_map).fillna("not_requested")
            top = ranked_provisional(review).head(config["ranking"]["top_n"]).copy()
            result = export_run(folder, review, top, bins, photometry, colours, reports, histories,
                                atlas, config, runtime, started, args.mode, as_of, publish=args.publish,
                                ml_probabilities=ml_probabilities, ml_status=ml_status, pre_atlas=pre_atlas)
        LOG.info("%s run: %s provisional candidates; %s observing targets (latest magnitude <= %s); outputs: %s",
                 args.mode, result["selection_summary"]["provisional_candidates"], result["targets"], config["cuts"]["mag_limit"], folder)
        LOG.info("Assessment counts: %s", result["selection_summary"]["assessment_counts"])
        LOG.info("Final exported targets: %s; ML rejections: %s (rejected, not retained)",
                 result["targets"], result["selection_summary"]["assessment_counts"].get("ml_rejected", 0))
        if args.mode == "demo":
            LOG.info("All demo targets are synthetic. No network requests or ATLAS jobs were made.")
        elif args.mode == "replay":
            LOG.info("Replayed saved observations at the original cutoff. No network requests or ATLAS jobs were made.")
        elif args.recover_run:
            LOG.info("Recovered saved observations at their original cutoff; no discovery or TNS requests. ML checked within budget; top ATLAS requests reused/submitted without waiting.")
        elif refreshed:
            LOG.info("Refreshed ATLAS and reranked saved candidates; no new discovery, TNS requests or ATLAS submissions. ML lookups may check replacements.")
        if runtime.issues:
            LOG.warning("Input coverage incomplete: %s issues; see validation.json", len(runtime.issues))
        if args.review or args.open_review:
            try:
                review_dir, review_summary = create_review(folder)
                LOG.info("Light-curve review: %s candidates; %s with saved ATLAS bins; %s",
                         review_summary["candidate_count"], review_summary["candidates_with_atlas_bins"], review_dir / "index.html")
                if args.open_review:
                    import webbrowser
                    webbrowser.open((review_dir / "index.html").as_uri())
            except Exception as exc:
                # Selection was already saved. Optional rendering cannot erase
                # the target export or falsely label the science run empty.
                LOG.error("Targets saved, but light-curve review failed (%s). Run review_candidates.py separately.", type(exc).__name__)
                return 4
        if args.publish and not result["collector_marker_written"]:
            LOG.error("Collector publication requested but checks are incomplete; draft files were saved")
            return 2
        return 3 if runtime.issues else 0
    except (AccessError, ValueError, OSError, KeyError) as exc:
        # Avoid tracebacks containing authenticated URLs or responses.
        message = str(exc)
        for key, value in os.environ.items():
            if any(k in key for k in ("TOKEN", "PASSWORD", "SECRET", "API_KEY")) and len(value) >= 6:
                message = message.replace(value, "[redacted]")
        LOG.error("Selector stopped: %s", message)
        if folder:
            json_file(folder / "failure.json", {"error": message, "collector_marker_written": False})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
