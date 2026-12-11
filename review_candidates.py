#!/usr/bin/env python3
"""Offline light-curve review of a completed selector run; makes no API calls."""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime
import html
import json
from pathlib import Path
import textwrap
import webbrowser

import numpy as np
import pandas as pd
import yaml

COLORS = {"u": "#8e44ad", "g": "#008564", "r": "#c13d59", "i": "#3c5488",
          "z": "#9b6a27", "y": "#606c38", "c": "#2b8cbe", "o": "#e08214", "w": "#555555"}
SYMBOLS = {"LSST": ("circle", "o"), "ZTF": ("triangle-up", "^"), "ATLAS": ("square", "s")}


def check_dependencies():
    """Fail before a new live query if optional plotting packages are missing."""
    try:
        import matplotlib
        import plotly
    except ImportError as exc:
        raise ValueError("Install plotting packages first: uv pip install --python .venv/bin/python -r requirements-review.txt") from exc
    return matplotlib, plotly


def number(value, default=np.nan):
    try:
        result = float(value)
        return result if np.isfinite(result) else default
    except (ValueError, TypeError):
        return default


def label(row, key, default="unavailable"):
    value = row.get(key, "")
    return str(value) if value is not None and str(value).strip().lower() not in {"", "nan", "none"} else default


def measurement(row, value, error=None, unit=""):
    x = number(row.get(value))
    if not np.isfinite(x):
        return "unavailable"
    e = number(row.get(error)) if error else np.nan
    return f"{x:.3f}" + (f" +/- {e:.3f}" if np.isfinite(e) else "") + (f" {unit}" if unit else "")


def optional_csv(path):
    try:
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    except (FileNotFoundError, pd.errors.EmptyDataError):
        return pd.DataFrame()


def metadata(run, validation):
    name = validation.get("metadata", "")
    if not name or Path(name).name != name:
        raise ValueError("The complete run folder, including its validation.json and metadata YAML, is needed")
    return yaml.safe_load((run / name).read_text())


def latest_run(parent):
    """Use actual run start times, not download times or directory order."""
    parent = Path(parent).expanduser().resolve()
    candidates = []
    for path in parent.glob("*/validation.json"):
        try:
            validation = json.loads(path.read_text())
            meta = metadata(path.parent, validation)
            started = datetime.fromisoformat(meta["selector_run"]["time_started"])
            if all((path.parent / name).is_file() for name in
                   ("combined_photometry.csv", "config_used.yaml", "observing_candidates.csv")):
                candidates.append((started.timestamp(), path.parent.name, path.parent))
        except (ValueError, KeyError, TypeError, OSError, yaml.YAMLError):
            continue
    if not candidates:
        raise ValueError(f"No complete selector run found in {parent}")
    return max(candidates)[2]


def load_review(run_dir):
    """Rebin all saved compatible history without altering saved selection."""
    import selector
    run = Path(run_dir).expanduser().resolve()
    validation = json.loads((run / "validation.json").read_text())
    meta = metadata(run, validation)
    asof = number(meta.get("prototype", {}).get("search_end_mjd_utc"))
    if not np.isfinite(asof):
        raise ValueError("Original observation cutoff is missing from the run metadata")
    # Older versions had a 30-row ranked preview but fewer observing targets.
    # Always use the actual observing list rather than that historical preview.
    path = run / "observing_candidates.csv"
    if not path.is_file():
        raise ValueError("observing_candidates.csv is needed; download the complete run directory")
    targets = optional_csv(path)
    if len(targets) != int(validation["targets"]):
        raise ValueError("Observing CSV row count disagrees with validation.json")
    if len(targets):
        if "object_key" not in targets or not targets.object_key.is_unique:
            raise ValueError("Observing targets must have unique object_key values")
        targets["rank"] = pd.to_numeric(targets["rank"], errors="raise")
        targets = targets.sort_values("rank", kind="stable").reset_index(drop=True)
    config = selector.read_config(run / "config_used.yaml")
    raw = optional_csv(run / "combined_photometry.csv")
    if len(raw):
        raw = raw[raw.object_key.isin(set(targets.object_key))].copy() if len(targets) else raw.iloc[:0]
    data = selector.clean_photometry(raw)
    display_config = deepcopy(config)
    if len(data):
        earliest = pd.to_numeric(data.mjd, errors="coerce").min()
        display_config["cuts"]["rise_window_days"] = max(config["cuts"]["rise_window_days"], asof - earliest + 1.)
    # Uses the selector's own flux binning, quality, calibration and dedup rules.
    bins = selector.nightly_bins(data, display_config, asof)
    atlas = optional_csv(run / "atlas_status.csv")
    summaries, curves = [], []
    for record in targets.to_dict("records"):
        key = record["object_key"]
        group = bins[bins.object_key.eq(key)].copy() if len(bins) else pd.DataFrame()
        history = data[data.object_key.eq(key) & data.mjd.le(asof)] if len(data) else data
        atlas_rows = history[history.survey.eq("ATLAS")] if len(history) else history
        atlas_bins = group[group.survey.eq("ATLAS")] if len(group) else group
        states = atlas[atlas.object_key.eq(key)].state.tolist() if len(atlas) else []
        state = "; ".join(dict.fromkeys(states)) or "no saved request status"
        detections = int(atlas_bins.snr.ge(config["cuts"]["snr_min"]).sum()) if len(atlas_bins) else 0
        atlas_text = f"{len(atlas_rows)} saved ATLAS measurements; {len(atlas_bins)} plotted bins ({detections} detections). {state}"
        row = {**record, "display_name": label(record, "tns_name", key),
               "atlas_saved_measurements": len(atlas_rows), "atlas_plotted_bins": len(atlas_bins),
               "atlas_detection_bins": detections, "saved_atlas_status": state,
               "plotted_bins": len(group), "atlas_text": atlas_text,
               "colour_text": label(record, "rank_colour_pair", "colour") + " " + measurement(record, "rank_colour_value", "rank_colour_error"),
               "rise_text": measurement(record, "rise_rate", "rise_rate_err", "mag/day"),
               "latest_text": measurement(record, "latest_mag") + " " + label(record, "latest_band", "") + " / " + label(record, "latest_survey", ""),
               "source_cutoff_mjd_utc": asof, "source_execution_mode": validation.get("mode", "unknown")}
        summaries.append(row)
        curves.append(group)
    return {"run": run, "targets": targets, "summaries": summaries, "curves": curves,
            "config": config, "validation": validation, "asof": asof,
            "cutoff_utc": selector.Time(asof, format="mjd", scale="utc").isot + "Z"}


def series_groups(data):
    if data.empty:
        return []
    return [(str(key), group.sort_values("mjd")) for key, group in data.groupby("fit_series", sort=True)]


def series_style(group, index):
    survey, band = str(group.survey.iloc[0]), str(group.band.iloc[0])
    symbol, marker = SYMBOLS.get(survey, ("diamond", "D"))
    # Different native references/origins stay as separate traces, without lines.
    name = f"{survey} {band} [{index + 1}]"
    return name, COLORS.get(band, "#555555"), symbol, marker


def visible_ranges(data, extent, snr_min):
    """Old outbursts must not flatten the vertical scale of the recent view."""
    import selector
    visible = data[data.mjd.between(*extent)] if len(data) else data
    if visible.empty:
        return [22., 17.], [-1., 1.]
    good = visible[visible.snr.ge(snr_min) & np.isfinite(visible.mag)]
    faint = visible[~visible.index.isin(good.index)]
    magnitudes = list(good.mag-good.magerr) + list(good.mag+good.magerr)
    magnitudes += [selector.ujy_to_ab(snr_min*e) for e in faint.fluxerr_ujy]
    if magnitudes:
        lo, hi = min(magnitudes), max(magnitudes)
        pad = max(.15, (hi-lo)*.08)
        magnitude_range = [hi+pad, lo-pad]
    else:
        magnitude_range = [22., 17.]
    lo = min(0., float((visible.flux_ujy-visible.fluxerr_ujy).min()))
    hi = max(0., float((visible.flux_ujy+visible.fluxerr_ujy).max()))
    pad = max(.1, (hi-lo)*.08)
    return magnitude_range, [lo-pad, hi+pad]


def plotly_figure(data, row, review):
    import selector
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    asof, config = review["asof"], review["config"]
    snr_min = config["cuts"]["snr_min"]
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=.08,
                        row_heights=[.67, .33])
    for index, (series, group) in enumerate(series_groups(data)):
        name, color, symbol, _ = series_style(group, index)
        positive = group[group.snr.ge(snr_min) & np.isfinite(group.mag)]
        limits = group[~group.index.isin(positive.index)]
        common = dict(mode="markers", name=name, legendgroup=series,
                      marker=dict(color=color, size=7, symbol=symbol))
        if len(positive):
            fig.add_trace(go.Scatter(x=positive.mjd.tolist(), y=positive.mag.tolist(),
                error_y=dict(type="data", array=positive.magerr.tolist(), color=color, thickness=1),
                hovertemplate=f"{html.escape(name)}<br>MJD %{{x:.5f}}<br>AB mag %{{y:.3f}}<extra></extra>", **common), row=1, col=1)
        if len(limits):
            fig.add_trace(go.Scatter(x=limits.mjd.tolist(), y=[selector.ujy_to_ab(snr_min * e) for e in limits.fluxerr_ujy],
                mode="markers", name=f"{name} {snr_min:g}-sigma limits", legendgroup=series,
                showlegend=not len(positive), marker=dict(color=color, size=7, symbol="triangle-down-open"),
                hovertemplate=f"{html.escape(name)}<br>MJD %{{x:.5f}}<br>{snr_min:g}-sigma limiting AB mag %{{y:.3f}}<extra></extra>"), row=1, col=1)
        fig.add_trace(go.Scatter(x=group.mjd.tolist(), y=group.flux_ujy.tolist(),
            error_y=dict(type="data", array=group.fluxerr_ujy.tolist(), color=color, thickness=1),
            showlegend=False,
            hovertemplate=f"{html.escape(name)}<br>MJD %{{x:.5f}}<br>Flux %{{y:.3f}} uJy<extra></extra>", **common), row=2, col=1)
    recent = config["cuts"]["recent_rise_window_days"]
    for panel in (1, 2):
        fig.add_vrect(x0=asof-recent, x1=asof, fillcolor="#e5e7eb", opacity=.55,
                      line_width=0, layer="below", row=panel, col=1)
    fig.add_hline(y=0, line_width=1, line_color="#94a3b8", row=2, col=1)
    earliest = float(data.mjd.min()) if len(data) else asof-30
    ranges = [("120 days", [max(earliest-.5, asof-120), asof+.5]),
              ("30 days", [asof-30, asof+.3]), ("6 days", [asof-recent, asof+.15]),
              ("Full saved history", [min(earliest-.5, asof-30), asof+.5])]
    buttons = []
    for title, extent in ranges:
        mag_range, flux_range = visible_ranges(data, extent, snr_min)
        buttons.append(dict(label=title, method="relayout", args=[{"xaxis.range": extent, "xaxis2.range": extent,
            "yaxis.range": mag_range, "yaxis.autorange": False, "yaxis2.range": flux_range, "yaxis2.autorange": False}]))
    fig.update_layout(height=650, margin=dict(l=64, r=24, t=50, b=45), template="plotly_white",
        hovermode="closest", legend=dict(orientation="h", y=-.13, groupclick="togglegroup"),
        updatemenus=[dict(type="buttons", direction="right", x=0, y=1.10, buttons=buttons)],
        uirevision=str(row["object_key"]), font=dict(family="Arial, sans-serif", size=12))
    fig.update_xaxes(range=ranges[0][1])
    fig.update_xaxes(title_text="MJD (UTC)", row=2, col=1)
    mag_range, flux_range = visible_ranges(data, ranges[0][1], snr_min)
    fig.update_yaxes(title_text="AB transient magnitude", range=mag_range, autorange=False, row=1, col=1)
    fig.update_yaxes(title_text="Flux (uJy)", range=flux_range, autorange=False, row=2, col=1)
    if data.empty:
        fig.add_annotation(text="No saved compatible photometry for this target", x=.5, y=.75,
                           xref="paper", yref="paper", showarrow=False)
    return fig


HTML = r'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>TDE candidate review</title><style>
*{box-sizing:border-box}body{margin:0;background:#f4f6f8;color:#172638;font:15px/1.45 system-ui,sans-serif}
main{max-width:1400px;margin:auto;padding:24px}h1{margin:0 0 8px;font-size:27px}h2{margin:0;font-size:23px}
.muted{color:#556579}.card{background:white;border:1px solid #dce3ea;border-radius:12px;padding:20px;margin-top:18px}
.bar{display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap}button,input{font:inherit;border:1px solid #c8d2dd;border-radius:7px;padding:8px 12px;background:#fff;color:#172638}
button{cursor:pointer}button:hover{background:#eaf1f7}button:disabled{opacity:.4;cursor:default}.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(225px,1fr));gap:12px;margin:16px 0}.fact{padding:12px;background:#f4f7fa;border-radius:7px}.fact b{display:block;margin-bottom:4px;font-size:12px;text-transform:uppercase;color:#556579}
#plot{min-height:650px}.scroll{overflow:auto;max-height:410px}table{border-collapse:collapse;width:100%;font-size:13px}th,td{text-align:left;padding:9px 12px;border-bottom:1px solid #e4e9ee;white-space:nowrap}th{position:sticky;top:0;background:#f0f4f8}tr.active td{background:#e5effb}td button{border:0;padding:0;color:#175696;text-decoration:underline}a{color:#175696}.note{font-size:13px}.badge{background:#eaf0f7;padding:5px 9px;border-radius:8px}#empty{padding:28px;color:#556579}.flags{overflow-wrap:anywhere}
</style><script>__PLOTLY__</script></head><body><main>
<h1>TDE candidate light curves</h1><div class="muted">__HEADER__</div>
<section class="card"><div class="bar"><b>Ranked observing list</b><input id="search" type="search" placeholder="Find a TNS name" aria-label="Find a TNS name"></div>
<div class="scroll"><table><thead><tr><th>Rank</th><th>TNS name</th><th>Recent trend</th><th>Latest mag</th><th>Colour</th><th>ATLAS bins</th><th>Saved ML status</th></tr></thead><tbody>__ROWS__</tbody></table></div></section>
<section class="card" id="candidate"><div class="bar"><h2 id="name"></h2><div><button id="prev">Previous</button> <span id="position" class="badge"></span> <button id="next">Next</button></div></div>
<div class="facts"><div class="fact"><b>Recent trend / fitted rate</b><span id="trend"></span></div><div class="fact"><b>Primary colour</b><span id="colour"></span></div><div class="fact"><b>Latest usable magnitude</b><span id="latest"></span></div><div class="fact"><b>Saved ATLAS data / request status</b><span id="atlas"></span></div></div>
<div id="plot"></div><p class="muted note flags" id="flags"></p><p><a id="tns" target="_blank" rel="noopener">Open TNS</a> &nbsp; <a id="broker" target="_blank" rel="noopener">Open broker</a></p></section>
<section class="card note"><b>Reading the plots</b><p>__HELP__</p><p class="muted">This page reads saved observations only. It makes no photometry or ATLAS requests. Use the time-window buttons and click legend entries to hide/show a survey/filter series. Each native reference/origin is separate. The full saved history is available even when the initial view shows 120 days.</p><p><a href="light_curves.pdf">Download the PDF</a> · <a href="review_summary.csv">Open the review CSV</a></p></section>
</main><script type="application/json" id="review-data">__DATA__</script><script>
const records=JSON.parse(document.getElementById('review-data').textContent);let current=0;
const txt=(id,value)=>document.getElementById(id).textContent=value;
function show(index){if(!records.length){document.getElementById('candidate').innerHTML='<div id="empty">No observing targets were exported in this run. Inspect candidate_audit.csv and validation.json.</div>';return;}
current=Math.max(0,Math.min(records.length-1,index));const r=records[current];txt('name',r.title);txt('position',`${current+1} / ${records.length}`);txt('trend',r.trend);txt('colour',r.colour);txt('latest',r.latest);txt('atlas',r.atlas);txt('flags',r.flags);
document.getElementById('prev').disabled=current===0;document.getElementById('next').disabled=current===records.length-1;
const tns=document.getElementById('tns');tns.href=r.tns_url;const broker=document.getElementById('broker');broker.hidden=!r.broker_url;if(r.broker_url)broker.href=r.broker_url;
document.querySelectorAll('tbody tr').forEach(tr=>tr.classList.toggle('active',Number(tr.dataset.index)===current));
Plotly.react('plot',r.figure.data,r.figure.layout,{responsive:true,displaylogo:false,scrollZoom:true});}
document.querySelectorAll('[data-select]').forEach(b=>b.addEventListener('click',()=>show(Number(b.dataset.select))));
document.getElementById('prev').addEventListener('click',()=>show(current-1));document.getElementById('next').addEventListener('click',()=>show(current+1));
document.getElementById('search').addEventListener('input',event=>document.querySelectorAll('tbody tr').forEach(tr=>tr.hidden=!tr.dataset.name.includes(event.target.value.toLowerCase())));
document.addEventListener('keydown',e=>{if(e.target.tagName==='INPUT')return;if(e.key==='ArrowRight')show(current+1);if(e.key==='ArrowLeft')show(current-1);});show(0);
</script></body></html>'''


def write_html(review, destination):
    from plotly.offline import get_plotlyjs
    from urllib.parse import quote, urlparse
    records, rows = [], []
    config = review["config"]
    for index, (row, data) in enumerate(zip(review["summaries"], review["curves"])):
        age = number(row.get("rank_colour_age_days"))
        age_text = f" ({age:.1f} days before cutoff)" if np.isfinite(age) else ""
        broker = label(row, "broker_url", "")
        if urlparse(broker).scheme not in {"http", "https"}:
            broker = ""
        records.append({"title": f"{int(float(row['rank']))}. {row['display_name']}",
            "trend": label(row, "trend") + " | " + row["rise_text"],
            "colour": row["colour_text"] + age_text,
            "latest": row["latest_text"], "atlas": row["atlas_text"],
            "flags": "Saved ML: " + label(row, "ml_status") + ". Review flags: " + label(row, "review_flags", "none"),
            "tns_url": "https://www.wis-tns.org/object/" + quote(row["display_name"], safe=""),
            "broker_url": broker, "figure": json.loads(plotly_figure(data, row, review).to_json())})
        cells = [row["rank"], f'<button data-select="{index}">{html.escape(row["display_name"])}</button>',
                 label(row, "trend"), measurement(row, "latest_mag"), row["colour_text"], row["atlas_plotted_bins"], label(row, "ml_status")]
        rows.append(f'<tr data-index="{index}" data-name="{html.escape(row["display_name"].lower(), quote=True)}">' +
                    "".join(f"<td>{x if i==1 else html.escape(str(x))}</td>" for i, x in enumerate(cells)) + "</tr>")
    warnings = len(review["validation"].get("source_issues", []))
    header = f"{len(records)} observing targets | Data cutoff {review['cutoff_utc']} | Source mode: {review['validation'].get('mode', 'unknown')} | Input coverage warnings: {warnings} | Run {review['run'].name}"
    help_text = (f"{config['cuts']['bin_days']:g}-day flux bins of quality-checked difference/host-subtracted photometry. "
                 f"Magnitude detections require S/N >= {config['cuts']['snr_min']:g}; open downward triangles are "
                 f"{config['cuts']['snr_min']:g}-sigma limits. The flux panel preserves negative and low-S/N measurements. "
                 f"Grey shading marks the last {config['cuts']['recent_rise_window_days']:g} days used for recent-trend assessment. "
                 "Saved rates, colours and ML states above are the selector's original decisions, not newly fitted classifications. "
                 "Pending ATLAS jobs contribute no invented photometry. Other/unverified TNS photometry stays in the source CSV.")
    payload = json.dumps(records, ensure_ascii=True, allow_nan=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    content = HTML.replace("__PLOTLY__", get_plotlyjs()).replace("__HEADER__", html.escape(header)).replace("__ROWS__", "".join(rows))
    content = content.replace("__HELP__", html.escape(help_text)).replace("__DATA__", payload)
    destination.write_text(content, encoding="utf-8")


def write_pdf(review, destination):
    import selector
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    asof, config = review["asof"], review["config"]
    snr_min = config["cuts"]["snr_min"]
    with PdfPages(destination) as pdf:
        if not review["summaries"]:
            fig = plt.figure(figsize=(8.3, 11.7))
            fig.text(.1, .85, "No observing targets in this saved run", fontsize=17)
            fig.text(.1, .78, "Inspect candidate_audit.csv and validation.json.", fontsize=11)
            pdf.savefig(fig); plt.close(fig)
        for row, data in zip(review["summaries"], review["curves"]):
            fig, axes = plt.subplots(3, 1, figsize=(8.3, 11.7), gridspec_kw={"height_ratios": [1.2, 1.4, .8]})
            fig.subplots_adjust(left=.12, right=.97, top=.78, bottom=.11, hspace=.39)
            fig.suptitle(f"{int(float(row['rank']))}. {row['display_name']}", x=.12, y=.965, ha="left", fontsize=19, fontweight="bold")
            info = [f"Trend: {label(row,'trend')} | Rate: {row['rise_text']}",
                    f"Colour: {row['colour_text']} | Latest: {row['latest_text']}", row["atlas_text"],
                    f"Saved ML: {label(row,'ml_status')} | Cutoff: {review['cutoff_utc']}"]
            fig.text(.12, .925, "\n".join(textwrap.fill(line, 104) for line in info), va="top", fontsize=8.2, linespacing=1.5)
            any_detection = False
            for index, (_, group) in enumerate(series_groups(data)):
                name, color, _, marker = series_style(group, index)
                positive = group[group.snr.ge(snr_min) & np.isfinite(group.mag)]
                limits = group[~group.index.isin(positive.index)]
                any_detection = any_detection or bool(len(positive))
                for panel, ax in enumerate(axes[:2]):
                    positive_view = positive if panel == 0 else positive[positive.mjd.ge(asof-30)]
                    limit_view = limits if panel == 0 else limits[limits.mjd.ge(asof-30)]
                    if len(positive_view):
                        ax.errorbar(positive_view.mjd, positive_view.mag, yerr=positive_view.magerr, fmt=marker, color=color,
                                    ms=3.5, elinewidth=.7, alpha=.85, capsize=0, label=name)
                    if len(limit_view):
                        ax.scatter(limit_view.mjd, [selector.ujy_to_ab(snr_min*e) for e in limit_view.fluxerr_ujy],
                                   marker="v", facecolors="none", edgecolors=color, s=17, alpha=.55,
                                   label=name + " limits" if not len(positive) else None)
                recent_group = group[group.mjd.ge(asof-30)]
                axes[2].errorbar(recent_group.mjd, recent_group.flux_ujy, yerr=recent_group.fluxerr_ujy, fmt=marker, color=color,
                                 ms=3, elinewidth=.6, alpha=.8, capsize=0)
            earliest = float(data.mjd.min()) if len(data) else asof-30
            axes[0].set_xlim(min(earliest-.5, asof-30), asof+.5)
            for ax in axes[1:]:
                ax.set_xlim(asof-30, asof+.3)
            for ax in axes:
                ax.axvspan(asof-config["cuts"]["recent_rise_window_days"], asof, color="#e5e7eb", zorder=0)
                ax.grid(alpha=.18); ax.tick_params(labelsize=8); ax.set_xlabel("MJD (UTC)", fontsize=9)
                ax.ticklabel_format(axis="x", style="plain", useOffset=False)
                ax.spines[["top", "right"]].set_visible(False)
            for ax, title in zip(axes[:2], ["Full saved history", "Recent 30 days"]):
                ax.invert_yaxis(); ax.set_ylabel("AB transient magnitude", fontsize=9)
                ax.set_title(title, fontsize=10, loc="left")
                if data.empty or not any_detection:
                    ax.text(.5, .5, "No usable detections; limits shown when available", transform=ax.transAxes, ha="center", fontsize=9)
            if len(data):
                axes[0].legend(loc="best", fontsize=6.5, ncol=3, framealpha=.85)
            axes[2].axhline(0, color="#94a3b8", lw=.8)
            axes[2].set_ylabel("Flux (uJy)", fontsize=9)
            axes[2].set_title("Recent signed flux, including nondetections", fontsize=10, loc="left")
            footer = (f"{config['cuts']['bin_days']:g}-day flux bins. Open triangles: {snr_min:g}-sigma limits. "
                      "Grey region: recent trend window. Filters and native references remain separate. "
                      f"Source mode: {review['validation'].get('mode','unknown')}. No new API requests.")
            fig.text(.12, .055, textwrap.fill(footer, 112), fontsize=7.5, color="#526072", va="top")
            pdf.savefig(fig); plt.close(fig)


def create_review(run_dir, output_dir=None):
    check_dependencies()
    review = load_review(run_dir)
    output = Path(output_dir).expanduser().resolve() if output_dir else review["run"] / "review"
    if output == review["run"]:
        raise ValueError("Use a review subdirectory, not the source run directory itself")
    output.mkdir(parents=True, exist_ok=True)
    write_html(review, output / "index.html")
    write_pdf(review, output / "light_curves.pdf")
    columns = ["rank", "display_name", "object_key", "trend", "latest_mag", "latest_band", "latest_survey",
               "rank_colour_pair", "rank_colour_value", "rank_colour_error", "rank_colour_age_days",
               "rise_rate", "rise_rate_err", "rise_rate_series", "ml_status", "ml_tde_probability",
               "atlas_saved_measurements", "atlas_plotted_bins", "atlas_detection_bins", "saved_atlas_status",
               "plotted_bins", "source_cutoff_mjd_utc", "source_execution_mode", "review_flags"]
    table = pd.DataFrame(review["summaries"], columns=columns)
    table.to_csv(output / "review_summary.csv", index=False, encoding="utf-8-sig")
    manifest = {"source_run": str(review["run"]), "source_mode": review["validation"].get("mode"),
                "source_cutoff_mjd_utc": review["asof"], "source_cutoff_utc": review["cutoff_utc"],
                "candidate_count": len(table), "candidates_with_atlas_bins": int(table.atlas_plotted_bins.gt(0).sum()),
                "new_http_calls": 0, "new_atlas_jobs": 0,
                "source_issue_count": len(review["validation"].get("source_issues", [])),
                "source_files_modified": False, "files": ["index.html", "light_curves.pdf", "review_summary.csv"]}
    (output / "review_summary.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return output, manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--run-dir", help="Complete saved run directory")
    source.add_argument("--latest", help="Choose the most recently started complete run within this directory")
    parser.add_argument("--output-dir", help="Default: RUN/review")
    parser.add_argument("--open", action="store_true", help="Open the interactive page in your local browser")
    args = parser.parse_args(argv)
    try:
        run = latest_run(args.latest) if args.latest else Path(args.run_dir)
        output, summary = create_review(run, args.output_dir)
        print(f"Reviewed {summary['candidate_count']} observing targets; {summary['candidates_with_atlas_bins']} with saved ATLAS bins.")
        print(f"Interactive light curves: {output / 'index.html'}")
        print(f"PDF: {output / 'light_curves.pdf'}")
        print("Saved-data review only: no API requests or ATLAS submissions.")
        if args.open:
            webbrowser.open((output / "index.html").as_uri())
        return 0
    except (ValueError, OSError, KeyError, yaml.YAMLError) as exc:
        print(f"Review stopped: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
