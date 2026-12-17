#!/usr/bin/env python3
"""
Poster / slide version of a quick BF check (quick_bf_check_v1.py output), for lab meetings.

Same data as quick_bf_summary.png, without the stimulus-setting text and QC panel, with
large fonts and a 16:9 layout:
    A  mean image with ROIs filled by BF (white = no reliable BF)
    B  BF histogram (bars colored like the map; dashed line = median BF)
    C  normalized tuning curves of the BF-eligible cells, sorted by BF
    D  example tuning curves (4 cells from different parts of the BF range; filled = q < 0.05)

Nothing is recomputed: it reads quick_bf_cells.csv / quick_bf_summary.json from the quick-BF
folder and stat.npy / ops.npy from the single-session Suite2p run that the quick check used.
After the full concatenated run + split, that run lives in <session>/suite2p_quickcheck/
(used automatically when present), because the split overwrites <session>/suite2p/.

Usage
-----
python quick_bf_poster.py imag044 20261120 000
python quick_bf_poster.py imag044 20261120 000 --no-clip-note --examples 3641 8094 14736 21971

Output (next to the quick-BF figures): <quick_bf_check>/<session>/poster/
    quick_bf_poster.png (300 dpi), quick_bf_poster.pdf, quick_bf_poster.svg (editable text)
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from jaratoolbox import settings

OCTAVE_TICKS_KHZ = [2, 4, 8, 16, 32]
FREQ_CMAP = "viridis"            # same BF colormap as bf_level_tonotopy.py / quick_bf_summary.png
plt.rcParams.update({"svg.fonttype": "none", "pdf.fonttype": 42, "font.size": 14})


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("subject"); ap.add_argument("date"); ap.add_argument("session")
    ap.add_argument("--plane", type=int, default=0)
    ap.add_argument("--qbf-dir", type=Path, help="quick-BF output folder (default: TEMP_OUTPUT_PATH/evan/<subj>/<date>/quick_bf_check/<session>)")
    ap.add_argument("--suite2p-dir", type=Path, help="single-session suite2p plane folder used by the quick check")
    ap.add_argument("--examples", type=float, nargs="*", help="BFs (Hz) for the example cells (default: 4 spread over the BF range)")
    ap.add_argument("--no-clip-note", action="store_true", help="don't hatch/footnote tones that clipped in this session")
    ap.add_argument("--title", help="override the headline")
    return ap.parse_args()


def session_info(subject, date, session):
    p = Path(settings.INFO2P_PATH) / f"{subject}_info2p.py"
    spec = importlib.util.spec_from_file_location(f"{subject}_info2p", p); m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    hits = [s for s in m.sessions if s["date"] == date and s["session"] == session]
    return hits[0] if hits else {}


def find_suite2p(args):
    if args.suite2p_dir:
        return args.suite2p_dir
    base = Path(settings.TWOPHOTON_PATH) / f"{args.subject}_processed" / args.date / args.session
    for name in ("suite2p_quickcheck", "suite2p"):
        d = base / name / f"plane{args.plane}"
        if (d / "stat.npy").exists():
            return d
    raise FileNotFoundError(f"No single-session suite2p output under {base}")


def octave_axis(ax, labeled=True):
    ax.set_xticks(np.log2(OCTAVE_TICKS_KHZ))
    ax.set_xticklabels([str(k) for k in OCTAVE_TICKS_KHZ] if labeled else [])


def style(ax):
    ax.spines[["top", "right"]].set_visible(False); ax.spines[["left", "bottom"]].set_linewidth(1.4)
    ax.tick_params(width=1.4, length=6, labelsize=15)


def pick_examples(e, freqs, wanted):
    """Strongest cell (response at BF) at each requested BF; default = 4 BFs spread over the range,
    each needing >= 3 cells so an example isn't a lone outlier."""
    counts = e["_bfj"].value_counts()
    if not wanted:
        ok = np.array([f for j, f in enumerate(freqs) if counts.get(j, 0) >= 3 and 0 < j < len(freqs) - 1])
        if len(ok) == 0:
            ok = freqs[sorted(counts.index)]
        idx = np.unique(np.linspace(0, len(ok) - 1, min(4, len(ok))).round().astype(int))
        wanted = ok[idx]
    out = []
    for w in wanted:
        j = int(np.argmin(np.abs(np.log2(freqs) - np.log2(w))))
        g = e[e["_bfj"] == j]
        if len(g):
            out.append(g.sort_values("response_at_bf", ascending=False).iloc[0])
    return out


def main():
    args = parse_args()
    qdir = args.qbf_dir or Path(settings.TEMP_OUTPUT_PATH) / "evan" / args.subject / args.date / "quick_bf_check" / args.session
    df = pd.read_csv(qdir / "quick_bf_cells.csv")
    summ = json.loads((qdir / "quick_bf_summary.json").read_text())
    s2p = find_suite2p(args)
    stat = np.load(s2p / "stat.npy", allow_pickle=True)
    ops = np.load(s2p / "ops.npy", allow_pickle=True).item()
    if df.suite2p_roi_index.max() >= len(stat):
        raise ValueError(f"{s2p} has {len(stat)} ROIs but the quick-BF table refers to ROI {df.suite2p_roi_index.max()}: "
                         "not the run the quick check used (pass --suite2p-dir)")
    info = session_info(args.subject, args.date, args.session)

    rcols = [c for c in df.columns if c.startswith("response_") and c.endswith("_Hz")]
    freqs = np.array([float(c.split("_")[1]) for c in rcols]); o = np.argsort(freqs); freqs = freqs[o]; rcols = [rcols[i] for i in o]
    qcols = [f"q_{f:.0f}_Hz" for f in freqs]
    x = np.log2(freqs / 1000); step = np.min(np.diff(x))
    e = df[df.bf_eligible.astype(bool)].copy()
    # stored BFs are the exact tested frequencies (e.g. 3641.0...), column names are rounded: match by nearest
    e["_bfj"] = [int(np.argmin(np.abs(np.log2(freqs) - np.log2(f)))) for f in e.best_frequency_hz]
    med = summ["median_bf_hz"]; n_all, n_resp, n_bf = summ["n_cells"], summ["n_responsive"], summ["n_bf_eligible"]
    clipped = [] if args.no_clip_note else [float(f) for f in summ.get("clipped_frequencies_this_session_hz", [])]
    cmap = plt.get_cmap(FREQ_CMAP); norm = matplotlib.colors.Normalize(x[0], x[-1])

    fig = plt.figure(figsize=(16, 9))
    gs = fig.add_gridspec(2, 3, width_ratios=[1.15, 1, 1], height_ratios=[1, 1.05],
                          left=.03, right=.985, top=.85, bottom=.13, wspace=.32, hspace=.55)

    # A: ROI map
    ax = fig.add_subplot(gs[:, 0])
    img = np.asarray(ops["meanImg"], float); lo, hi = np.nanpercentile(img, [1, 99.5])
    ax.imshow(img, cmap="gray", vmin=lo, vmax=hi)
    over = np.zeros(img.shape + (4,))
    for _, r in df.iterrows():
        st = stat[int(r.suite2p_roi_index)]; yp = np.asarray(st["ypix"], int); xp = np.asarray(st["xpix"], int)
        if bool(r.bf_eligible):
            over[yp, xp] = cmap(norm(np.log2(r.best_frequency_hz / 1000))); over[yp, xp, 3] = .92
        else:
            over[yp, xp] = (1, 1, 1, .35)
    ax.imshow(over); ax.set_xticks([]); ax.set_yticks([])
    for s in ax.spines.values(): s.set_visible(False)
    ax.set_title("A   ROIs colored by best frequency", fontsize=18, loc="left", pad=10)
    cax = ax.inset_axes([.08, -.075, .84, .035])
    cb = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmap), cax=cax, orientation="horizontal")
    cb.set_ticks(np.log2(OCTAVE_TICKS_KHZ)); cb.set_ticklabels([str(k) for k in OCTAVE_TICKS_KHZ])
    cb.ax.tick_params(labelsize=14, width=1.2); cb.set_label("Best frequency (kHz)   ·   white = no reliable BF", fontsize=14)
    cb.outline.set_linewidth(1)

    # B: histogram
    ax = fig.add_subplot(gs[0, 1:])
    counts = np.bincount(e["_bfj"], minlength=len(freqs))
    for xi, c, f in zip(x, counts, freqs):
        clip = any(np.isclose(f, cf) for cf in clipped)
        ax.bar(xi, c, width=.84 * step, color=cmap(norm(xi)), hatch="///" if clip else None,
               edgecolor="white" if clip else "none", linewidth=0)
    ax.axvline(np.log2(med / 1000), color="black", lw=2.2, ls="--")
    ax.set_ylim(0, counts.max() * 1.2)
    ax.text(np.log2(med / 1000) + .06, counts.max() * 1.17, f"median {med/1000:.2f} kHz", fontsize=15, va="top",
            bbox=dict(facecolor="white", edgecolor="none", pad=1.5))
    ax.set_xlim(x[0] - step, x[-1] + step)
    ax.set_xticks(x, minor=True); ax.tick_params(which="minor", length=3, width=1)
    octave_axis(ax); style(ax)
    ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(nbins=4, integer=True))
    ax.set_xlabel("Best frequency (kHz)", fontsize=16); ax.set_ylabel("Cells", fontsize=16)
    ax.set_title(f"B   Best-frequency distribution (n = {n_bf} cells)", fontsize=18, loc="left", pad=10)

    # C: normalized tuning heat map
    ax = fig.add_subplot(gs[1, 1])
    es = e.sort_values(["_bfj", "response_at_bf"], ascending=[True, False])
    cur = es[rcols].to_numpy(float); cur = cur / np.nanmax(np.abs(cur), axis=1, keepdims=True)
    im = ax.imshow(cur, aspect="auto", cmap="coolwarm", vmin=-1, vmax=1, interpolation="nearest",
                   extent=[x[0] - step / 2, x[-1] + step / 2, len(cur), 0])
    octave_axis(ax); style(ax); ax.set_yticks([0, len(cur)]); ax.set_yticklabels(["1", str(len(cur))])
    ax.set_xlabel("Tone frequency (kHz)", fontsize=16); ax.set_ylabel("Cells, sorted by BF", fontsize=16, labelpad=-10)
    ax.set_title("C   Tuning curves", fontsize=18, loc="left", pad=10)
    cb = fig.colorbar(im, ax=ax, fraction=.06, pad=.03, ticks=[-1, 0, 1])
    cb.ax.tick_params(labelsize=13); cb.set_label("Normalized ΔF/F", fontsize=14); cb.outline.set_linewidth(1)

    # D: example tuning curves (2 x 2)
    sub = gs[1, 2].subgridspec(2, 2, hspace=.55, wspace=.4)
    ex = pick_examples(e, freqs, args.examples)
    axs = [fig.add_subplot(sub[i // 2, i % 2]) for i in range(4)]
    for k, a_ in enumerate(axs):
        if k >= len(ex):
            a_.axis("off"); continue
        r = ex[k]; y = r[rcols].to_numpy(float); sig = r[qcols].to_numpy(float) < .05
        col = cmap(norm(np.log2(r.best_frequency_hz / 1000)))
        a_.axhline(0, color="0.75", lw=1, ls=":")
        a_.plot(x, y, color=col, lw=2.2, zorder=2)
        a_.scatter(x[sig], y[sig], s=42, color=col, edgecolor="white", linewidth=1.2, zorder=3)
        a_.scatter(x[~sig], y[~sig], s=30, facecolor="white", edgecolor=col, linewidth=1.4, zorder=3)
        a_.set_xlim(x[0] - step, x[-1] + step); octave_axis(a_, labeled=k >= 2); style(a_); a_.tick_params(labelsize=12)
        a_.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(nbins=3))
        a_.set_title(f"BF {r.best_frequency_hz/1000:.3g} kHz", fontsize=14, pad=4)
        if k >= 2: a_.set_xlabel("kHz", fontsize=13)
        if k % 2 == 0: a_.set_ylabel("ΔF/F", fontsize=13)
    fig.text(axs[0].get_position().x0 - .02, gs[1, 1].get_position(fig).y1 + .05, "D   Example cells", fontsize=18, va="bottom")

    area = info.get("brainArea", ""); depth = info.get("depth")
    head = args.title or (f"{args.subject}  ·  {area.replace('_', ' ')}" + (f", {depth:.0f} µm" if depth else "")
                          + f"  ·  pure tones at {summ['level_db']:g} dB SPL")
    fig.text(.03, .955, head, fontsize=24, weight="bold", va="center")
    fig.text(.03, .91, f"{n_all} cells  ·  {n_resp} responsive ({100*n_resp/n_all:.0f}%)  ·  {n_bf} with a reliable BF  ·  "
             f"median BF {med/1000:.2f} kHz", fontsize=17, va="center", color="0.25")
    foot = f"{args.date} session {args.session}.  Response = mean ΔF/F 0–1 s minus −1–0 s; responsive = sign-flip test, BH-FDR q < 0.05.\n" \
           f"BF = frequency of the largest response (cells with a significant excitatory response there)."
    if clipped:
        foot += f" Hatched: {', '.join(f'{f/1000:.3g}' for f in clipped)} kHz tone clipped in this session."
    fig.text(.03, .015, foot, fontsize=11, color="0.4", va="bottom", linespacing=1.4)

    out = qdir / "poster"; out.mkdir(exist_ok=True)
    for ext, kw in (("png", {"dpi": 300}), ("pdf", {}), ("svg", {})):
        fig.savefig(out / f"quick_bf_poster.{ext}", **kw)
    plt.close(fig)
    print(f"Saved {out}/quick_bf_poster.(png|pdf|svg)  [suite2p: {s2p}]")


if __name__ == "__main__":
    main()
