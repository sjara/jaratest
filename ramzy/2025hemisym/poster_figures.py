"""
poster_figures.py
Generates the four main figures of the 2025hemisym study for the poster (one page each, final visualization styles only).
This script is self-contained (it does not import prototype_figures.py): everything the figures need is defined here, in the
order data -> statistics -> plotting helpers -> graphics / saving -> the four figures -> main().
Output: <figures dir>/<study>/paper_prototypes/poster/figureN_poster.{pdf,svg} (+ figure_statistics.csv).

Layout notes:
  Figure 1: the laser OFF / ON rasters of each example cell are stacked (OFF on top of ON).
  Figure 2: example cells A/B/C stacked on the left; panel D (square scatter) on the right with the same height as A-C.
  Figure 4: laid out for a 33 x 16 inch poster panel.
  Text, line widths and markers have poster sizes in every figure (see POSTER_TEXT_PT, LINE_SCALE, MARKER_SCALE).
  Setup cartoons (SVG) are inserted into the saved files as vector graphics (see show_graphic / save_poster_figure).
"""

import os
import re
import shutil
import subprocess
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib
import matplotlib.gridspec as gridspec
import matplotlib.ticker
import scipy.stats as stats

from jaratoolbox import settings
from jaratoolbox import celldatabase
from jaratoolbox import extraplots
from jaratoolbox import colorpalette as cp
from jaratoolbox import ephyscore
from jaratoolbox import spikesanalysis
from jaratoolbox import behavioranalysis

import studyparams
import studyutils
import figparams  # also sets the matplotlib font / SVG text settings

pd.set_option('mode.chained_assignment', None)  # fix chained assignment warning


# ==========================================
# SETTINGS
# ==========================================
sessionType = 'optoTuningAMtone'
eventKey = 'Evoked'  # time window of the tone responses
metricAnnotation = 'FanoFactor'  # frequency-selectivity metric
USE_SYMLOG_SCALE = True  # symlog axes for the selectivity scatters
RECALCULATE_LASER_FITS = False  # True to recompute the laser linear fits even if already in the database or cache
LASER_FIT_METHODS = ['ols']
LASER_FIT_CACHE_DIR = os.path.join(settings.DATABASE_PATH, studyparams.STUDY_NAME, 'laserfit_cache')

# Selection criteria of the cells shown in the figures (see get_selected_cells for the options)
FIG1_SELECTION_METRICS = ['responsive', 'steady']
DEFAULT_SELECTION_METRICS = ['responsive', 'linFitSig', 'steady']  # figures 2-4

# Group labels follow [inactivated hemisphere]->[recorded hemisphere] (LR: inactivate left, record right)
HEMI_LABEL = {'LR': 'L->R', 'RL': 'R->L'}
HEMI_COLORS = {'R->L': '#7570b3', #cp.TangoPalette['SkyBlue1'], 
               'L->R': '#1b989e' #cp.TangoPalette['Plum1']
               }

# Poster text sizes (pt), applied to every figure by apply_poster_style after the panels are drawn. Lines and markers are drawn
# at LINE_SCALE / MARKER_SCALE times the sizes used in the plotting code (raster dots, scatter points, error bars, ...).
POSTER_TEXT_PT = dict(tick=28, label=32, title=36, annot=26, note=22, sig=32)  # sig: the 'n.s.' / asterisk labels (sig_text)
SIG_STAR_SCALE = 1.6  # asterisks are drawn this much larger than the 'n.s.' text
LINE_SCALE = 2.0
MARKER_SCALE = 2.5
# Line widths and markers are also scaled with the size of the figure: a figure of REF_FIG_SIZE_IN (geometric mean of its width and
# height, inches) gets LINE_SCALE / MARKER_SCALE as they are, a larger one proportionally more (and a smaller one less), raised to
# the power SIZE_ADJUST (0 = no adjustment, 1 = proportional). The text sizes are not adjusted. See size_factor.
REF_FIG_SIZE_IN = 18
# Extra padding (points) between the axes and their tick labels, and between the tick labels and the axis label, added on top of matplotlib's
# defaults in every figure (see apply_poster_style).
TICK_LABEL_PAD_PT = 2.5
STAR_DROP_EM = 0.3  # how far (in font sizes) the significance asterisks are lowered, to sit at the height of the 'n.s.' text
# The (equal-aspect) selectivity scatter plots are scaled with the width of their own axes instead of the size of the figure: their
# lines and markers are SCATTER_REF_WIDTH_IN-wide-axes times LINE_SCALE / MARKER_SCALE, and proportionally more for wider axes.
# The reference is the width of the scatter in Figure 3 (so that one keeps its look).
SCATTER_REF_WIDTH_IN = 5.93  # the text of the scatter panels is scaled with their width in the same way
AXIS_LABEL_PAD_PT = 8
SIZE_ADJUST = 1.0
LETTER_SIZE = 40  # panel letters (pt)
FIG1_SIZE = (22, 16)  # inches
EXAMPLES_SCATTER_SIZE = (16, 14)  # Figures 2 and 3 (same layout, see examples_and_scatter_layout)
FIG3_ALT_SIZE = (26, 26)  # figure3_poster_alt
FIG4_SIZE = (25, 25)  # inches (width, height) of the poster panel; the rows of the master grid scale with the height 

fontSizeLabels = figparams.fontSizeLabels
fontSizeTicks = figparams.fontSizeTicks
fontSizePanel = figparams.fontSizePanel

SCATTER_TICKS = [0, 0.5, 1, 2, 5, 10, 20, 50]  # tick positions of the symlog scatter plots (those within the axis range are used)
SLOPE_BOX_ASPECT = 1.5  # height / width of the session-mean slopegraph axes
MOUSE_PALETTE = ["#1b989e" , "#e729ce",  '#7570b3', "#84a61e", "#29a337", '#d95f02', '#e6ab02', '#a6761d', '#666666']
MIN_CELLS_PER_SESSION = 5  # sessions with fewer neurons are left out of the session-mean slopegraphs
SESSION_MEAN_ALPHA = 0.6  # transparency of the per-session lines (so the overall mean stands out)

# Output
GRAPHICS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'graphics')
SETUP_GRAPHIC = {'LR_fig1': 'laser_fast_ephys_LR.svg', 'RL_fig1': 'laser_fast_ephys_RL.svg',
                 'LR_fig3': 'tempo_ephys_LR.svg', 'RL_fig3': 'tempo_ephys_RL.svg',
                 'LR_fig4': 'laser_tempo_ephys_LR.svg', 'RL_fig4': 'laser_tempo_ephys_RL.svg'}  # inactivated -> recorded hemisphere
HISTOLOGY_GRAPHIC = 'histology_example.png'
EXTENSIONS = ['.pdf', '.svg']
SAVE_PANEL_SVGS = True  # also save every lettered panel as its own SVG, in OUT_DIR/panels (see save_panel_svgs)
# Size (width, height in inches) of the saved SVG of each individual panel; the key is the figure number and panel letter.
# None keeps the panel as it is in the full figure (the size of each saved panel is printed, to help choose). Only the panel
# SVGs are affected, not the full figures. The panel is re-laid out at the given aspect ratio (square scatter plots and images stay
# square / undistorted and are centered). A size smaller than the panel in the full figure scales the whole panel down uniformly
# (text, lines and markers included), so it keeps the full figure's look; a larger size keeps the poster text sizes.
# PANEL_SVG_SIZE = {
#     '1A': None, '1B': None, '1C': (6,6), '1D': (6,6), '1E': (6,6.5), '1F': (6,6.5), '1G': None,
#     '2A': None, '2B': None, '2C': None, '2D': None,
#     '3A': None, '3B': None,
#     '3A_alt': None, '3B_alt': None, '3C_alt': None, '3D_alt': None, '3E_alt': None,  # figure3_poster_alt
#     '4A': (8,6), '4B': (8,8), '4C': (10,8), '4D': None, '4E': None,
# }

PANEL_SVG_SIZE =    {
    '1A': None, '1B': None, '1C': None, '1D': None, '1E': None, '1F': None, '1G': None,
    '2A': None, '2B': None, '2C': None, '2D': None,
    '3A': None, '3B': None, '3C': None, '3D': None,
    '3A_alt': None, '3B_alt': None, '3C_alt': None, '3D_alt': None, '3E_alt': None,  # figure3_poster_alt
    '4A': None, '4B': None, '4C': None, '4D': None, '4E': None,
}

# Panels also saved in a version that matches the scatter plots of Figure 4B: the scatter is laid out exactly as wide as those, with
# the same text sizes, axis lines, tick marks, markers and data lines: OUT_DIR/panels/<name>_<letter>_match4B.svg. The look of 4B
# is measured in main (MATCH_4B: scatter width, spine width, tick length and width).
MATCH_4B_PANELS = ('2D', '3D')
MATCH_4B = None
DIFF_DENSITY_MAX_WIDTH_IN = 1  # width (inches) of the widest bootstrap distribution in a figure (see size_bootstrap_densities)
DIFF_DENSITY_GAP_IN = 0.08  # gap (inches) between a median marker and its bootstrap distribution
# Alternative layout of Figures 2 and 3 (figure2_poster_arrows, figure3_poster_arrows; see plot_examples_with_arrows): the scatter
# in the middle, matching the scatter plots of Figure 4B (MATCH_4B), the example tuning curves around it (two on one side, one on
# the other, placed to keep the arrows short) and an arrow from each example to its (highlighted) neuron in the scatter.
MAKE_ARROW_FIGURES = True
# Width (inches, including FIGURE_PAD_INCHES) of the saved arrow figures: each is laid out as before and then scaled down uniformly
# (text, markers, spacing) by POSTER_SHRINK = ARROW_FIG_WIDTH_IN / (width of the wider of the two), with its lines kept at their
# full width. The same scaling is applied to panel 4B (the rest of Figure 4 is unchanged) and to the match4B panels, so their
# scatters keep matching. None: no scaling.
ARROW_FIG_WIDTH_IN = 16
ARROW_TUNING_WIDTH_IN = 5.2  # width (inches, before the scaling) of the tuning-curve plots of the arrow figures
POSTER_SHRINK = None  # set in main
# ARROW_COLORS = ["#48B14D"]*3  # one per example (its arrow and its highlighted dot)
ARROW_COLORS = ['k']*3
TRANSPARENT_BACKGROUND = True  # transparent figure and axes backgrounds in every saved file (False: white)
FIGURE_PAD_INCHES = 0.4  # whitespace kept around the content of every saved figure (except figure 4, saved at exact size)
OUT_DIR = os.path.join(settings.FIGURES_DATA_PATH, studyparams.STUDY_NAME, 'paper_prototypes', 'poster')

# Example cells of Figure 1C/D: C has a large effect in the spontaneous period and a smaller one in the evoked period; D the
# reverse. Candidates need suppression (MI < 0, MI = (on - off) / (on + off)) of at least EXAMPLE_MIN_MI and a rate drop
# (laser off - on) of at least EXAMPLE_MIN_RATE_DROP spk/s, and are ranked by (-target MI) - |other MI|. C also requires a
# significant spontaneous laser effect. If nobody qualifies, the requirements are dropped in turn (significance, then thresholds).
EXAMPLE_MIN_MI = {'spont': 0.3, 'evoked': 0.2}
EXAMPLE_MIN_RATE_DROP = 3.0
# Figure 2 example neurons: None = chosen automatically (select_tuning_change_examples); a cell number (as printed, the row of the
# pooled database) uses that neuron instead. It must be among Figure 2's selected cells.
FIG2_EXAMPLE_CELLS = {'loss': None, 'widening': None, 'sharpening': None}


# ==========================================
# STATISTICS: every comparison drawn in the figures goes through the stat_* helpers, which run the test, record it (with
# effect size) in figureStats, and return the p-value for annotating the plot.
# ==========================================
figureStats = []

def format_sig(pval):
    """Conventional asterisk notation for annotating figures: * p<0.05, ** p<0.01, *** p<0.001, n.s. otherwise."""
    if pval is None or np.isnan(pval):
        return 'n.a.'
    return '***' if pval < 1e-3 else '**' if pval < 1e-2 else '*' if pval < 0.05 else 'n.s.'

def sig_text(ax, x, y, pval, size=None, **kw):
    """
    Annotate a significance label (stars or n.s.) at (x, y); stars are drawn larger than the 'n.s.' text. On the poster the size
    set here is replaced by apply_poster_style: POSTER_TEXT_PT['sig'] for 'n.s.' and SIG_STAR_SCALE times that for asterisks.
    """
    label = format_sig(pval)
    base = size or (fontSizeTicks+6)
    kw.setdefault('ha', 'center')
    isStar = label.startswith('*')
    if isStar:
        kw['va'] = 'baseline'  # the asterisk glyph sits high in its text box; see apply_poster_style, which lowers it
    t = ax.text(x, y, label, fontsize=base + 4 if isStar else base - 1, **kw)
    t._isStar = isStar
    t._isSig = True
    return t

def format_pval(pval, prefix="p = "):
    """
    Formats p-values:
    - Exponential notation if pval < 1e-3 (0.001)
    - Standard decimal notation if pval >= 1e-3
    """
    if np.isnan(pval):
        return f"{prefix}N/A"
    if pval < 1e-3:
        return f"{prefix}{pval:.3e}"
    else:
        return f"{prefix}{pval:.3f}"

def reset_figure_stats():
    figureStats.clear()

def _record_stat(figure, panel, comparison, test, n, pval, statistic=np.nan, effect=np.nan,
                 effectName='', medianDiff=np.nan, alternative='two-sided'):
    figureStats.append({'figure': figure, 'panel': panel, 'comparison': comparison, 'test': test,
                        'alternative': alternative, 'n': n, 'statistic': statistic, 'p': pval,
                        'effect': effect, 'effectName': effectName, 'medianDiff': medianDiff})
    return pval

def stat_paired(figure, panel, comparison, a, b, alternative='two-sided', testLabel='Wilcoxon signed-rank'):
    """Paired Wilcoxon signed-rank test of a vs b (NaN pairs dropped). Effect: rank-biserial r."""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    valid = np.isfinite(a) & np.isfinite(b)
    d = a[valid] - b[valid]
    pval = statistic = effect = np.nan
    if len(d) > 0 and np.any(d != 0):
        try:
            statistic, pval = stats.wilcoxon(a[valid], b[valid], alternative=alternative)
        except ValueError:
            pass
        nz = d[d != 0]
        ranks = stats.rankdata(np.abs(nz))
        effect = (ranks[nz > 0].sum() - ranks[nz < 0].sum()) / ranks.sum()
    return _record_stat(figure, panel, comparison, testLabel, len(d), pval, statistic, effect,
                        'rank-biserial r', np.median(d) if len(d) else np.nan, alternative)

def stat_vs_zero(figure, panel, comparison, x, alternative='two-sided'):
    """Wilcoxon signed-rank test of x against 0."""
    x = np.asarray(x, dtype=float)
    return stat_paired(figure, panel, comparison, x, np.zeros_like(x), alternative, 'Wilcoxon signed-rank (vs 0)')

def stat_two_groups(figure, panel, comparison, x, y, alternative='two-sided'):
    """Mann-Whitney U test of x vs y. Effect: rank-biserial r = 2U/(n1*n2) - 1 (positive: x > y)."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    x, y = x[np.isfinite(x)], y[np.isfinite(y)]
    pval = statistic = effect = np.nan
    if len(x) > 0 and len(y) > 0:
        statistic, pval = stats.mannwhitneyu(x, y, alternative=alternative)
        effect = 2 * statistic / (len(x) * len(y)) - 1
    return _record_stat(figure, panel, comparison, 'Mann-Whitney U', f'{len(x)}/{len(y)}', pval, statistic, effect,
                        'rank-biserial r', np.median(x) - np.median(y) if len(x) and len(y) else np.nan, alternative)

def stat_binomial(figure, panel, comparison, k, n):
    """Two-sided binomial (sign) test of k successes out of n against p = 0.5. Effect: proportion k/n."""
    pval = stats.binomtest(int(k), int(n), 0.5).pvalue if n > 0 else np.nan
    return _record_stat(figure, panel, comparison, 'Binomial (p=0.5)', int(n), pval, int(k),
                        k / n if n > 0 else np.nan, 'proportion')

def figure_stats_table():
    """DataFrame of all recorded comparisons, with Holm-corrected p-values within each figure."""
    df = pd.DataFrame(figureStats)
    if df.empty:
        return df
    df['pHolm'] = np.nan
    for figure, group in df.groupby('figure'):
        pvals = group['p'].dropna().sort_values()
        m = len(pvals)
        if m == 0:
            continue
        holm = np.minimum(1, np.maximum.accumulate([(m - i) * p for i, p in enumerate(pvals.values)]))
        df.loc[pvals.index, 'pHolm'] = holm
    return df

def save_figure_stats(output_dir, filename='figure_statistics.csv'):
    """Write the statistics table for all figures to CSV and print it."""
    df = figure_stats_table()
    if df.empty:
        print("No statistics recorded.")
        return df
    df.to_csv(os.path.join(output_dir, filename), index=False)
    with pd.option_context('display.max_rows', None, 'display.max_colwidth', 60, 'display.width', 250):
        print(f"\n--- Figure statistics (Holm correction within each figure) ---")
        print(df[['figure', 'panel', 'comparison', 'test', 'n', 'p', 'pHolm', 'effect', 'medianDiff']]
              .to_string(index=False, float_format=lambda v: f'{v:.3g}'))
    return df


# ==========================================
# DATA: loading the cell databases and selecting the cells shown in the figures
# ==========================================
def load_implant_data(implant):
    """
    Loads and processes the cell database of one implant group ('LR' or 'RL'): keeps the recording sessions and probe depths
    listed in studyparams, adds the cell depths, the laser modulation index (laser on vs off) of the selectivity metric at each
    AM rate, and the linear fits of laser-on vs laser-off tuning (computed once, then cached).
    """
    dbPath = os.path.join(settings.DATABASE_PATH, studyparams.STUDY_NAME)
    celldbEachSubj = []

    subjEachImplant = studyparams.SUBJECTS_EACH_IMPLANT[implant]
    probeDepthEachSubj = studyparams.PDEPTH_EACH_SUBJECT
    if 'sham' in sessionType.lower():
        sessionDatesEachSubj = studyparams.SHAM_DATES_EACH_SUBJECT
    else:
        sessionDatesEachSubj = studyparams.SESSION_DATES_EACH_SUBJECT

    for subject in subjEachImplant:
        if subject not in sessionDatesEachSubj:
            continue

        if 'sham' in sessionType.lower():
            dbFilenameThisSubject = os.path.join(dbPath, f'celldb_{subject}_sham_freqtuning.h5')
        else:
            dbFilenameThisSubject = os.path.join(dbPath, f'celldb_{subject}_laser_freqtuning.h5')

        if not os.path.exists(dbFilenameThisSubject):
            altFilename = os.path.join(dbPath, f'celldb_{subject}_laser_freqtuning.h5') if 'sham' in sessionType.lower() else os.path.join(dbPath, f'celldb_{subject}_sham_freqtuning.h5')
            if os.path.exists(altFilename):
                dbFilenameThisSubject = altFilename
            else:
                print(f"Warning: DB for {subject} not found at {dbFilenameThisSubject}")
                continue

        celldbThisSubj = celldatabase.load_hdf(dbFilenameThisSubject)
        # Filter matching standard criteria
        celldbThisSubj = celldbThisSubj[
            (celldbThisSubj['date'].apply(lambda x: x in sessionDatesEachSubj[subject])) &
            (celldbThisSubj['pdepth'].apply(lambda x: x in probeDepthEachSubj[subject])) &
            (celldbThisSubj['sessionType'].apply(lambda x: sessionType in x))
        ]
        celldbEachSubj.append(celldbThisSubj)

    if len(celldbEachSubj) == 0:
        return pd.DataFrame()

    celldbThisImplant = pd.concat(celldbEachSubj, ignore_index=True)
    celldbThisImplant['implant'] = implant
    celldbThisImplant['cellDepth'] = studyutils.get_cell_depths(celldbThisImplant)

    # Modulation index (laser on vs off) of the selectivity metric, for each AM rate
    for mod in studyparams.SESSION_MODRATES[sessionType]:
        thisMetricoff = celldbThisImplant[f'{mod}Hz_offTone' + metricAnnotation + eventKey]
        thisMetricon = celldbThisImplant[f'{mod}Hz_onTone' + metricAnnotation + eventKey]
        celldbThisImplant[f'{mod}Hz_ToneLaserModulation' + eventKey] = studyutils.modulation_index(thisMetricoff, thisMetricon)

    # Linear fit of laser-on vs laser-off tuning curves (gain: slope vs 1, offset: intercept vs 0)
    laserFitColumns = {}
    for fitMethod in LASER_FIT_METHODS:
        if not RECALCULATE_LASER_FITS and studyutils.laser_fit_columns_exist(celldbThisImplant, sessionType,
                                                                             method=fitMethod):
            print(f'{fitMethod} laser fits already in database for {implant}. Skipping calculation.')
            continue
        laserFitColumns.update(studyutils.compute_laser_linear_modulation_cached(
            celldbThisImplant, sessionType, LASER_FIT_CACHE_DIR, f'{implant}_{sessionType}',
            method=fitMethod, recalculate=RECALCULATE_LASER_FITS))
    for colName, colValues in laserFitColumns.items():
        celldbThisImplant[colName] = colValues

    return celldbThisImplant


def get_selected_cells(celldb, metrics):
    """
    Boolean array of the cells that meet all the criteria in `metrics` (a list of names):
      'responsive'       tone responsive in every condition
      'steady'           baseline firing rate unchanged between laser off and on
      'linFitSig'        laser-on vs laser-off linear fit with a significant gain or offset change
      'highFiring'       best-frequency or baseline rate above studyparams.FR_THRESHOLD in every condition
      'selective'        frequency selective
      'tuningCorrelated' laser-on and laser-off tuning curves correlated
      'RScell', 'FScell' regular / fast spiking (spike shape)
    """
    if celldb.empty:
        return np.array([], dtype=bool)

    def highFiring():
        ok = np.ones(len(celldb), dtype=bool)
        for reagent in studyparams.REAGENTS[sessionType]:
            ok &= ((celldb[reagent + 'ToneFiringRateBestFreq' + eventKey] >= studyparams.FR_THRESHOLD)
                   | (celldb[reagent + 'ToneBaselineFiringRate'] >= studyparams.FR_THRESHOLD))
        return ok

    criteria = {
        'responsive': lambda: studyutils.find_tone_responsive_cells(celldb, eventKey, frThreshold=studyparams.FR_THRESHOLD,
                                                                    allreagents=True, sessionType=sessionType),
        'steady': lambda: studyutils.find_steady_cells(celldb, ['BaselineFiringRate'], studyparams.MAX_CHANGE_FACTOR,
                                                       sessionType=sessionType),
        'linFitSig': lambda: studyutils.find_laser_linfit_sig_cells(celldb, eventKey, kinds=('Gain', 'Offset')),
        'highFiring': highFiring,
        'selective': lambda: studyutils.find_freq_selective(celldb, minR2=studyparams.MIN_PVAL, sessionType=sessionType),
        'tuningCorrelated': lambda: studyutils.find_tuning_correlated_cells(celldb, eventKey, sessionType=sessionType),
        'RScell': lambda: studyutils.find_RS_cells(celldb),
        'FScell': lambda: studyutils.find_FS_cells(celldb),
    }
    selected = np.ones(len(celldb), dtype=bool)
    for metric in metrics:
        if metric in criteria:
            selected &= criteria[metric]()
        else:
            print(f'Metric {metric} is not in the selection criteria')
    return selected


_stimFreqCache = {}
_trialInfoCache = {}


def panel_letter(axes, letter):
    """
    Register the letter of a panel. axes: an Axes or a list of Axes that make up the panel. The letters are placed by
    place_poster_letters at the top-left corner of each panel's full extent (axes, titles, labels), so they never overlap
    anything and always sit at the same position relative to their panel.
    """
    axes = list(axes) if isinstance(axes, (list, tuple)) else [axes]
    axes = [ax for ax in axes if ax is not None]
    if axes:
        fig = axes[0].figure
        if not hasattr(fig, '_panelLetters'):
            fig._panelLetters = []
        fig._panelLetters.append((axes, letter))


def annotate_bracket(ax, x1, x2, y, pval, height):
    """Draw a significance bracket between x1 and x2 at height y."""
    ax.plot([x1, x1, x2, x2], [y - height, y, y, y - height], 'k-', lw=1.6)
    sig_text(ax, (x1 + x2) / 2, y + height * 0.3, pval, va='bottom')


def bootstrap_median_ci(x, nBoot=5000, seed=0, method = 'lunneborg'):
    """Median of x with its bootstrap 95% CI (Lunneborg). Returns (median, lo, hi, bootstrap medians)."""
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    med = np.median(x)
    if len(x) == 0:
        return np.nan, np.nan, np.nan, np.array([])
    rng = np.random.default_rng(seed)
    boot = np.median(x[rng.integers(0, len(x), (nBoot, len(x)))], axis=1)

    if method == 'lunneborg':
        # apply Lunneborg's method
        lo = med - (np.percentile(boot, 97.5) - med)
        hi = med + (med - np.percentile(boot, 2.5))
    else:
        # apply percentile method
        lo = np.percentile(boot, 2.5)
        hi = np.percentile(boot, 97.5)

    return med, lo, hi, boot


def draw_difference_axis(ax, diffsEach, colors, labels, diffLabel, positions=None):
    """
    Effect-size panel (estimation plot) drawn into ax: for each set of differences, the median with its bootstrap 95% CI and
    the bootstrap distribution of the median.
    """
    positions = list(range(len(diffsEach))) if positions is None else list(positions)
    for indd, (d, c) in zip(positions, zip(diffsEach, colors)):
        med, lo, hi, boot = bootstrap_median_ci(d)
        if not np.isfinite(med):
            continue
        if len(boot) > 2 and np.std(boot) > 0:
            grid = np.linspace(boot.min(), boot.max(), 200)
            dens = stats.gaussian_kde(boot)(grid)  # probability density (per unit of the y axis)
            poly = ax.fill_betweenx(grid, indd + 0.08, indd + 0.08 + dens / dens.max() * 0.35, color=c, alpha=0.4, lw=0)
            if not hasattr(ax, '_bootDensities'):  # sized on the page by size_bootstrap_densities, once the layout is final
                ax._bootDensities = []
            ax._bootDensities.append((poly, indd, grid, dens))
        ax.errorbar(indd, med, yerr=[[med - lo], [hi - med]], fmt='o', color='k', mfc=c, ms=5, lw=2, capsize=0, zorder=5)
    ax.axhline(0, color='r', ls='--', lw=1.2, zorder=0)
    ax.set_xlim(min(positions) - 0.4, max(positions) + 0.6)
    ax.set_xticks(positions)
    ax.set_xticklabels(labels, fontsize=fontSizeTicks - 3)
    ax.tick_params(labelsize=fontSizeTicks - 3)
    ax.set_ylabel(diffLabel, fontsize=fontSizeLabels - 4)
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)


def size_bootstrap_densities(fig):
    """
    Give the bootstrap distributions of the effect-size panels (draw_difference_axis) the same scale on the page in every panel of
    the figure: each is drawn with the same area (in square inches; widths in inches, starting DIFF_DENSITY_GAP_IN to the right of
    its median), and the area is chosen so that the widest one is DIFF_DENSITY_MAX_WIDTH_IN wide. Called by apply_poster_style.
    """
    items = []
    for ax in fig.axes:
        if not getattr(ax, '_bootDensities', None):
            continue
        frame = ax.get_window_extent()
        xUnitsPerIn = np.diff(ax.get_xlim())[0] / (frame.width / fig.dpi)
        yUnitsPerIn = np.diff(ax.get_ylim())[0] / (frame.height / fig.dpi)
        for poly, pos, grid, dens in ax._bootDensities:
            items.append((poly, pos, grid, dens * yUnitsPerIn, xUnitsPerIn))  # density per inch of the page
    if not items:
        return
    scale = DIFF_DENSITY_MAX_WIDTH_IN / max(d.max() for _, _, _, d, _ in items)  # area (in^2) of every distribution
    for poly, pos, grid, densPerIn, xUnitsPerIn in items:
        x0 = pos + DIFF_DENSITY_GAP_IN * xUnitsPerIn
        x1 = x0 + densPerIn * scale * xUnitsPerIn
        poly.set_verts([np.column_stack([np.r_[np.full(len(grid), x0), x1[::-1]], np.r_[grid, grid[::-1]]])])


def mouse_color(subject):
    """Fixed color for each mouse (same in every figure)."""
    subjects = sorted({subj for group in studyparams.SUBJECTS_EACH_IMPLANT.values() for subj in group})
    return MOUSE_PALETTE[subjects.index(subject) % len(MOUSE_PALETTE)] if subject in subjects else '0.3'


def get_session_info(df):
    """(subject, session id) of each neuron in df; a session is one recording day of one mouse."""
    subj = df['subject'].astype(str).values
    return subj, np.char.add(np.char.add(subj, '_'), df['date'].astype(str).values.astype(str))


def mask_session_info(sessInfo, mask):
    return None if sessInfo is None else (sessInfo[0][mask], sessInfo[1][mask])


def draw_session_slopes(ax, a, b, sessInfo, xpos=(0.25, 0.75)):
    """
    Slopegraph of per-session means (one line per recording session, colored by mouse), with the overall mean over all the cells
    (not over the sessions, which have different numbers of cells) as the bold line. Individual neurons are not drawn. Error bars
    are SD/sqrt(n) (sample SD): across a session's neurons for each session mean, and across all the cells for the overall mean.
    Returns a y range (lo, hi) covering the error bars and zero with padding of 40% of that span on each side (None if
    no session has enough neurons).
    """
    subj, sid = sessInfo
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    xpos = np.asarray(xpos, dtype=float)
    sessions = []
    for thisSid in np.unique(sid):
        inSession = (sid == thisSid) & np.isfinite(a) & np.isfinite(b)
        n = int(inSession.sum())
        if n >= MIN_CELLS_PER_SESSION:
            sessions.append((subj[inSession][0], np.array([a[inSession].mean(), b[inSession].mean()]),
                             np.array([a[inSession].std(ddof=1), b[inSession].std(ddof=1)]) / np.sqrt(n)))
    if not sessions:
        return None
    offsets = np.linspace(-0.05, 0.05, len(sessions)) if len(sessions) > 1 else np.zeros(1)  # keep error bars apart
    for off, (subject, means, sems) in zip(offsets, sessions):
        ax.errorbar(xpos + off, means, yerr=sems, fmt='-o', color=mouse_color(subject), lw=1.8, ms=5,
                    capsize=2.5, elinewidth=1.2, zorder=6, alpha=SESSION_MEAN_ALPHA)
    both = np.isfinite(a) & np.isfinite(b)  # the overall mean and SEM are over all the cells
    allMeans = np.array([a[both].mean(), b[both].mean()])
    allSems = np.array([a[both].std(ddof=1), b[both].std(ddof=1)]) / np.sqrt(both.sum()) if both.sum() > 1 else np.zeros(2)
    ax.errorbar(xpos, allMeans, yerr=allSems, fmt='-o', color='k', lw=2, ms=4, capsize=5,
                elinewidth=2, capthick=2, zorder=8)
    lo = min(min((means - sems).min() for _, means, sems in sessions), 0)
    hi = max(max((means + sems).max() for _, means, sems in sessions), 0)
    pad = 0.1 * (hi - lo)
    return lo - pad, hi + pad


class _RainbowHandle:
    """Legend handle standing for the per-session lines (one color per mouse)."""


def _rainbow_handler():
    """Legend handler drawing _RainbowHandle as a slightly transparent line made of rainbow-colored segments."""
    from matplotlib.legend_handler import HandlerBase
    from matplotlib.lines import Line2D

    class Handler(HandlerBase):
        def create_artists(self, legend, orig_handle, xdescent, ydescent, width, height, fontsize, trans):
            colors = MOUSE_PALETTE[:5]
            w = width / len(colors)
            return [Line2D([xdescent + i * w, xdescent + (i + 1) * w], [ydescent + height / 2] * 2, color=c, lw=4,
                           alpha=1, solid_capstyle='butt', transform=trans)
                    for i, c in enumerate(colors)]
    return Handler()


def add_session_legend(ax, anchor=(0.5, -0.4)):
    """
    Legend telling the overall (all cells) line from the per-session lines of a session-mean slopegraph, in one row centered at
    `anchor` (axes coordinates; below the axes, so it never covers data).
    """
    from matplotlib.lines import Line2D
    ax.legend([Line2D([], [], color='k', lw=4), _RainbowHandle()], ['all cells', 'per-session'], loc='upper center',
              bbox_to_anchor=anchor, ncol=2, frameon=False, fontsize=fontSizeTicks, handlelength=2.2,
              handler_map={_RainbowHandle: _rainbow_handler()}, columnspacing=1.2, borderaxespad=0)


def session_note_text(sessInfos):
    """One color per mouse, how many mice and sessions (no mouse names)."""
    subj = np.concatenate([si[0] for si in sessInfos if si is not None and len(si[0]) > 0] + [np.array([], dtype=str)])
    sid = np.concatenate([si[1] for si in sessInfos if si is not None and len(si[1]) > 0] + [np.array([], dtype=str)])
    sessions = [t for t in np.unique(sid) if np.sum(sid == t) >= MIN_CELLS_PER_SESSION]
    mice = {subj[sid == t][0] for t in sessions}
    return f'One color per mouse\nN = {len(mice)} mice, {len(sessions)} sessions'


def add_session_note(ax, sessInfos, x=0.5, y=-0.2):
    """Short note under a slopegraph: one color per mouse, how many mice and sessions (no mouse names)."""
    ax.text(x, y, session_note_text(sessInfos), transform=ax.transAxes, ha='center', va='top', fontsize=fontSizeTicks - 3,
            color='0.25')


def plot_session_slopegraph(ax, a, b, labels, pval, valueLabel, sessInfo, zeroLine=True):
    """
    Slopegraph of paired values a, b (one pair per neuron) drawn from the per-session means (see draw_session_slopes), with
    the significance bracket of the paired test (pval, computed by the caller) above it. sessInfo: see get_session_info.
    """
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    both = np.isfinite(a) & np.isfinite(b)
    a, b = a[both], b[both]
    yLim = draw_session_slopes(ax, a, b, mask_session_info(sessInfo, both))
    if yLim is not None:
        ax.set_ylim(yLim)
    ax.set_xticks([0.25, 0.75])
    ax.set_xticklabels(labels, fontsize=fontSizeTicks - 3)
    ax.set_xlim(0, 1)
    ax.set_ylabel(valueLabel + '\n(mean $\\pm$ SEM)', fontsize=fontSizeLabels - 3)
    if zeroLine:
        ax.axhline(0, color='r', ls='--', lw=1.2, zorder=0)
    yLo, yHi = ax.get_ylim()  # bracket between the two conditions, above the data
    rng = yHi - yLo
    ax.set_ylim(yLo, yHi + 0.15 * rng)
    annotate_bracket(ax, 0.25, 0.75, yHi + 0.03 * rng, pval, 0.02 * rng)
    extraplots.boxoff(ax)


def plot_paired_imi(ax, groups, modRates=(4, 64)):
    """
    Session-mean slopegraph of the laser modulation index (MI) at the two AM rates for one group of cells (a list with one
    (label, cells DataFrame) tuple), plus the statistics: MI against 0 at each AM rate and a paired Wilcoxon test of the two
    rates (its bracket is drawn by the caller once the shared y range is known: ax._pairedBracket).
    Returns pairedEachGroup (dict): label -> array (2, nCells) of MI for the neurons valid at both rates.
    """
    nMod = len(modRates)
    pairedEachGroup = {}
    for indg, (label, df) in enumerate(groups):
        vals = np.array([df[f'{mod}Hz_ToneLaserModulation{eventKey}'].values.astype(float) for mod in modRates]) \
            if len(df) else np.empty((nMod, 0))
        keep = np.all(np.isfinite(vals), axis=0)
        vals = vals[:, keep]
        sess = mask_session_info(get_session_info(df), keep) if len(df) else None
        pairedEachGroup[label] = vals
        xpos = indg + np.array([0.25, 0.75])  # the two AM rates; one unit-wide slot per group
        if sess is not None and vals.shape[1] > 0:
            yLim = draw_session_slopes(ax, vals[0], vals[1], sess, xpos=xpos)
            if yLim is not None:
                cur = ax.get_ylim()  # the y axis is shared between hemispheres, so keep the union of the ranges
                ax.set_ylim(min(cur[0], yLim[0]), max(cur[1], yLim[1]))
        if vals.shape[1] > 0:
            for i, mod in enumerate(modRates):
                stat_vs_zero('Fig4', 'C', f'{label} {mod} Hz: MI vs 0', vals[i])
            pval = stat_paired('Fig4', 'C', f'{label}: MI {modRates[0]} Hz vs {modRates[-1]} Hz', vals[0], vals[-1])
            ax._pairedBracket = (xpos[0], xpos[-1], pval)
            print(f"  Fig4 {label}: median MI " + ", ".join(f"{mod}Hz={np.median(vals[i]):.3f}" for i, mod in enumerate(modRates)) +
                  f" (n = {vals.shape[1]} units), paired Wilcoxon {format_pval(pval)}")
    ax.axhline(0, color='r', ls='--', lw=1.2, zorder=0)
    ax.set_xticks(0.25 + 0.5 * np.arange(nMod))
    ax.set_xticklabels(['Slow' if mod == min(modRates) else 'Fast' for mod in modRates], fontsize=fontSizeTicks - 3)
    ax.set_xlim(0, len(groups))
    ax.set_ylabel('MI (a.u.)\n(mean $\\pm$ SEM)', fontsize=fontSizeLabels - 3)
    extraplots.boxoff(ax)
    return pairedEachGroup


def get_stim_frequencies(dbRow=None):
    """Tone frequencies (Hz) of the tuning session, read from one cell's behavior data (cached); log-spaced fallback."""
    if 'freqs' not in _stimFreqCache:
        freqs = None
        if dbRow is not None:
            try:
                _, bdata = ephyscore.Cell(dbRow).load(sessionType)
                freqs = np.unique(bdata['currentFreq'])
            except Exception:
                freqs = None
        if freqs is None or len(freqs) != studyparams.N_FREQ:
            freqs = np.logspace(np.log10(2000), np.log10(40000), studyparams.N_FREQ)
        _stimFreqCache['freqs'] = freqs
    return _stimFreqCache['freqs']


def get_tuning_sem(dbRow, key):
    """
    Standard error of the firing rate at each frequency (SigmaEachFreq / sqrt(trials per frequency)) for one
    condition of one cell, key like '64Hz_off' / '64Hz_on'. Trial counts come from the behavior file (cached per cell);
    all NaN if it can't be loaded.
    """
    sigma = np.asarray(dbRow[f'{key}ToneSigmaEachFreq{eventKey}'], dtype=float)
    cell = ephyscore.Cell(dbRow)
    cacheKey = (str(cell), sessionType)
    if cacheKey not in _trialInfoCache:
        try:
            bdata = cell.load_behavior_by_index(cell.get_session_inds(sessionType)[-1])
            _trialInfoCache[cacheKey] = (np.asarray(bdata['currentMod']), np.asarray(bdata['currentFreq']),
                                         np.asarray(bdata['laserTrial']))
        except Exception:
            _trialInfoCache[cacheKey] = None
    info = _trialInfoCache[cacheKey]
    if info is None:
        return np.full_like(sigma, np.nan)
    modEachTrial, freqEachTrial, laserEachTrial = info
    mod, laser = int(key.split('Hz')[0]), int(key.endswith('_on'))
    nTrials = np.array([np.sum((modEachTrial == mod) & (freqEachTrial == f) & (laserEachTrial == laser))
                        for f in np.unique(freqEachTrial)])
    if len(nTrials) != len(sigma):
        return np.full_like(sigma, np.nan)
    return sigma / np.sqrt(np.maximum(nTrials, 1))


def plot_tuning_curves(ax, dbRow, conditions, title='', ylabel=True):
    """
    Frequency tuning curves (no raster) for one cell.
    conditions: list of (key, label) with key like '64Hz_off' / '64Hz_on' (colors from figparams).
    """
    freqsKHz = get_stim_frequencies(dbRow) / 1000.0
    for key, label in conditions:
        fr = np.asarray(dbRow[f'{key}ToneFiringRateEachFreq{eventKey}'], dtype=float)
        style = 'o-'  # the colors already tell the conditions apart: solid lines for both
        ax.errorbar(freqsKHz, fr, yerr=get_tuning_sem(dbRow, key), fmt=style, color=figparams.colors[sessionType][key],
                    lw=2, ms=4, capsize=2, elinewidth=1, label=label)
    ax.set_xscale('log')
    ax.set_xticks([2, 4, 8, 16, 32])
    ax.get_xaxis().set_major_formatter(plt.ScalarFormatter())
    ax.minorticks_off()
    ax.set_xlabel('Frequency (kHz)', fontsize=fontSizeLabels - 2)
    if ylabel:
        ax.set_ylabel('Firing rate (spk/s)', fontsize=fontSizeLabels - 2)
    ax.set_title(title, fontsize=fontSizeLabels - 3)
    # legend in its own strip above the curves (and the asterisks), so it never covers data
    yLo, yHi = ax.get_ylim()
    ax.set_ylim(yLo, yHi + 0.45 * (yHi - yLo))
    ax.legend(frameon=False, fontsize=fontSizeTicks - 3, loc='upper left', ncol=2, handlelength=1.6,
              borderaxespad=0.2, labelspacing=0.3)
    extraplots.boxoff(ax)


def draw_tuning_example(fig, subSpec, dbRow, keyA, keyB, labelA, labelB, title, showYLabel=True):
    """
    Tuning curves (+- SEM) of one example cell in conditions A and B (keys like '64Hz_off'), drawn in the gridspec slot subSpec.
    Returns the list of axes (the first one carries the panel letter).
    """
    ax = fig.add_subplot(subSpec)
    plot_tuning_curves(ax, dbRow, [(keyA, labelA), (keyB, labelB)], title, ylabel=showYLabel)
    return [ax]


def select_tuning_change_examples(cells_df, mod=64):
    """
    Pick one example neuron for each kind of tuning change caused by silencing (positions within cells_df):
      'loss'       : largest drop in selectivity (laser on vs off)
      'widening'   : tuning peak preserved, but responses on the shoulders of the peak increase
      'sharpening' : tuning peak preserved, but responses on the shoulders of the peak decrease
    For widening/sharpening the laser-off curve must have a single dominant peak (not at the edge of the frequency range)
    that stands out from its shoulders, the laser-on peak must stay within 1 bin and >= 85% of the off amplitude, and
    the change in the mean shoulder response (2-4 bins from the peak) is ranked by its z-score (difference / SEM).
    Sharpening also requires the off-curve shoulders to be >= 40% of the peak (so there is something to sharpen).
    Each neuron is used at most once. Missing categories are None.
    """
    siOff = cells_df[f'{mod}Hz_offTone{metricAnnotation}{eventKey}'].values.astype(float)
    siOn = cells_df[f'{mod}Hz_onTone{metricAnnotation}{eventKey}'].values.astype(float)
    with np.errstate(divide='ignore', invalid='ignore'):
        mi = (siOff - siOn) / (siOff + siOn)  # >0: selectivity lost, <0: selectivity gained

    smooth = lambda x: np.convolve(np.pad(x, 1, mode='edge'), [0.25, 0.5, 0.25], mode='valid')
    zShoulder = np.full(len(cells_df), np.nan)
    widenOk = np.zeros(len(cells_df), dtype=bool)
    sharpenOk = np.zeros(len(cells_df), dtype=bool)
    for i in range(len(cells_df)):
        dbRow = cells_df.iloc[i]
        off = np.asarray(dbRow[f'{mod}Hz_offToneFiringRateEachFreq{eventKey}'], dtype=float)
        on = np.asarray(dbRow[f'{mod}Hz_onToneFiringRateEachFreq{eventKey}'], dtype=float)
        semOff, semOn = get_tuning_sem(dbRow, f'{mod}Hz_off'), get_tuning_sem(dbRow, f'{mod}Hz_on')
        if not (np.all(np.isfinite(off)) and np.all(np.isfinite(on)) and np.all(np.isfinite(semOff))
                and np.all(np.isfinite(semOn))):
            continue
        best = int(np.argmax(smooth(off)))
        dist = np.abs(np.arange(len(off)) - best)
        peak, shoulder, far = dist <= 1, (dist >= 2) & (dist <= 4), dist >= 5
        if not (2 <= best <= len(off) - 3) or off[peak].mean() <= 0:
            continue
        peakOff, peakOn = off[peak].mean(), on[peak].mean()
        shoulderOff, shoulderOn = off[shoulder].mean(), on[shoulder].mean()
        seShoulder = np.sqrt(np.sum(semOff[shoulder]**2) + np.sum(semOn[shoulder]**2)) / shoulder.sum()
        seProminence = np.sqrt(np.sum(semOff[peak]**2) / peak.sum()**2 + np.sum(semOff[shoulder]**2) / shoulder.sum()**2)
        if seShoulder == 0 or seProminence == 0:
            continue
        peakKept = (peakOn / peakOff >= 0.85) and abs(int(np.argmax(smooth(on))) - best) <= 1
        singlePeak = far.any() and off[far].max() < 0.8 * peakOff
        prominence = (peakOff - shoulderOff) / seProminence
        zShoulder[i] = (shoulderOn - shoulderOff) / seShoulder
        widenOk[i] = peakKept and singlePeak and prominence >= 3 and zShoulder[i] > 0
        sharpenOk[i] = (peakKept and singlePeak and prominence >= 2 and shoulderOff >= 0.4 * peakOff
                        and zShoulder[i] < 0)
    used = set()
    chosen = {}

    def pick(score, mask=None):
        score = np.where(np.isfinite(score), score, -np.inf)
        if mask is not None and np.any(mask & (score > -np.inf)):
            score = np.where(mask, score, -np.inf)
        elif mask is not None:
            return None  # no neuron meets the criteria
        for i in np.argsort(-score):
            if score[i] == -np.inf:
                return None
            if i not in used:
                used.add(i)
                return int(i)
        return None
    chosen['loss'] = pick(mi)
    chosen['widening'] = pick(zShoulder, widenOk)
    chosen['sharpening'] = pick(-zShoulder, sharpenOk)
    return chosen


def plot_example_cell_rasters_only(axRasterOff, axRasterOn, dbRow, mod, timeRange=(-0.5, 1.0), sortByFreq=True):
    """
    Plots the Laser OFF and Laser ON rasters of one cell into the two axes (no PSTHs or tuning curves).
    sortByFreq=True: trials grouped by tone frequency, the frequencies in alternating dark / light shades of the color of the
    AM rate and laser condition (figparams), y axis in kHz. sortByFreq=False: trials in the order they were run (y axis = trial number, no color band),
    so the reader looks at the spontaneous period instead of the frequency tuning.
    The sound (and, on the laser ON raster, laser) bars are drawn above the axes frame, outside of it.
    """
    oneCell = ephyscore.Cell(dbRow)
    ephysData, bdata = oneCell.load(sessionType)
    stimEachTrial = bdata['currentFreq']
    possibleStim = np.unique(stimEachTrial)

    modEachTrial = bdata['currentMod']
    trialInds = np.nonzero(modEachTrial == mod)

    spikeTimes = ephysData['spikeTimes']
    eventOnsetTimes = ephysData['events']['stimOn'][trialInds]
    stimEachTrial = bdata['currentFreq'][trialInds]
    laserEachTrial = bdata['laserTrial'][trialInds]
    possibleLaser = np.unique(laserEachTrial)
    nStim = len(possibleStim)
    stimDuration = bdata['stimDur'][-1]

    if len(stimEachTrial) == len(eventOnsetTimes) - 1:
        eventOnsetTimes = eventOnsetTimes[:len(stimEachTrial)]

    timeRange = list(timeRange)
    (spikeTimesFromEventOnset, trialIndexForEachSpike, indexLimitsEachTrial) = \
        spikesanalysis.eventlocked_spiketimes(spikeTimes, eventOnsetTimes, timeRange)

    trialsEachCond = behavioranalysis.find_trials_each_combination(stimEachTrial, possibleStim, laserEachTrial, possibleLaser)

    possibleStimInKHz = possibleStim / 1000.0
    rasterLabels = [''] * nStim
    rasterLabels[-1] = int(possibleStimInKHz[-1])
    for i in range(3, 16, 4):
        rasterLabels[i] = int(np.ceil(possibleStimInKHz[i]))
    rasterLabels[0] = int(possibleStimInKHz[0])

    # frequencies in alternating dark / light shades of the AM-rate color (as in figure_sessions_comparison), per laser condition
    def freqColors(laser):
        key = f"{mod}Hz_{'on' if laser else 'off'}"
        return [figparams.colors[sessionType][key], figparams.colorsLight[sessionType][key]] * nStim
    laserColor = figparams.colors[sessionType]['off']
    xTicks = np.arange(np.ceil(timeRange[0] / 0.5) * 0.5, timeRange[1] + 1e-9, 0.5)

    cell_idx = dbRow.name if hasattr(dbRow, 'name') else 0
    subject = dbRow.subject if 'subject' in dbRow else ''

    def draw(ax, laser, titleText, withLaserBar):
        plt.sca(ax)
        if sortByFreq:
            trials, kw = trialsEachCond[:, :, laser], dict(labels=rasterLabels, colorEachCond=freqColors(laser))
        else:
            trials, kw = (laserEachTrial == laser)[:, None], dict(labels=None, colorEachCond=['k'], fillWidth=0)
        pRaster, _, _ = extraplots.raster_plot(spikeTimesFromEventOnset, indexLimitsEachTrial, timeRange, trials,
                                               rasterized=False, **kw)
        plt.setp(pRaster, ms=0.8)
        ax.set_ylabel('Freq (kHz)' if sortByFreq else 'Trial', fontsize=fontSizeLabels)
        ax.set_xlim(timeRange)
        ax.set_xticks(xTicks)
        ax.set_xlabel('Time (s)', fontsize=fontSizeLabels)
        # Sound and laser bars above the frame (x in data units). Their thickness and distances are in points (not axes
        # fractions), so they keep the same size, gap to the frame and gap to each other whatever the size of the axes. The
        # poster style multiplies line widths by LINE_SCALE, so the offsets here do too.
        from matplotlib.transforms import ScaledTranslation
        barW, gap, barGap = 6, 3, 0  # bar thickness, gap to the frame, gap between the two bars (points, before LINE_SCALE)
        def barTransform(offsetPt):
            return ax.get_xaxis_transform() + ScaledTranslation(0, offsetPt * LINE_SCALE * size_factor(ax.figure) / 72, ax.figure.dpi_scale_trans)
        ax.plot([0, stimDuration], [1, 1], lw=barW, color=figparams.colorStim, clip_on=False, solid_capstyle='butt',
                transform=barTransform(gap + barW / 2))
        topPt = gap + barW
        if withLaserBar:
            ax.plot([-0.25, stimDuration], [1, 1], lw=barW, color=laserColor, clip_on=False, solid_capstyle='butt',
                    transform=barTransform(topPt + barGap + barW / 2))
            topPt += barGap + barW
        # ax.set_title(f'{titleText}\nCell #{cell_idx:04d} ({subject})', fontsize=fontSizeLabels - 2,
        #              pad=topPt * LINE_SCALE * size_factor(ax.figure) + 14)  # the title sits just above the bars
        ax.set_title(f'{titleText}', fontsize=fontSizeLabels - 2,
                             pad=topPt * LINE_SCALE * size_factor(ax.figure) + 14)  # the title sits just above the bars
    # draw(axRasterOff, 0, 'Laster OFF', False)
    draw(axRasterOff, 0, f'{'Evoked' if sortByFreq else 'Spontaneous'}-modulated', False)
    if axRasterOn is not None and trialsEachCond.shape[2] > 1:
        draw(axRasterOn, 1, 'Laser ON', True)
    

def draw_rotated_difference_histogram(ax, off_data, on_data, max_val,nbins=25,color='steelblue'):
    valid = ~np.isnan(off_data) & ~np.isnan(on_data)
    off_val = np.array(off_data[valid])
    on_val = np.array(on_data[valid])
    if len(off_val) == 0:
        return
        
    # Transform data points to visual coordinates (symlog or linear)
    if USE_SYMLOG_SCALE:
        def symlog(v):
            return np.sign(v) * np.log10(1.0 + np.abs(v))
        X = symlog(off_val)
        Y = symlog(on_val)
        L = symlog(max_val)
    else:
        X = np.array(off_val)
        Y = np.array(on_val)
        L = float(max_val)
        
    diff = X - Y
    
    # Inset axes overlaying the parent axes exactly
    ax_inset = ax.inset_axes([0, 0, 1, 1])
    ax_inset.patch.set_alpha(0.0)  # Transparent
    ax_inset.axis('off')
    ax_inset.set_xlim([0, L])
    ax_inset.set_ylim([0, L])
    
    # Compute symmetric bins around 0 spanning exactly [-0.25*L, 0.25*L]
    limit = 0.25 * L
    bins = np.linspace(-limit, limit, nbins+1)  # 20 bins
    counts, bin_edges = np.histogram(diff, bins=bins)
    
    # Normalize heights to percentage of total cells, where 15% corresponds to 0.15 * L
    percentages = (counts / len(diff)) * 100
    heights = (percentages / 15.0) * (0.15 * L)
    
    # Baseline u0 is placed at 0.75 * L
    u0 = 0.85 * L
    
    for i in range(len(counts)):
        h = heights[i]
        if h <= 0:
            continue
        d_left = bin_edges[i]
        d_right = bin_edges[i+1]
        
        # Rotated bar vertices in the visual space (X, Y)
        x1 = u0 + d_left / np.sqrt(2)
        y1 = u0 - d_left / np.sqrt(2)
        
        x2 = x1 + h / np.sqrt(2)
        y2 = y1 + h / np.sqrt(2)
        
        x3 = u0 + d_right / np.sqrt(2) + h / np.sqrt(2)
        y3 = u0 - d_right / np.sqrt(2) + h / np.sqrt(2)
        
        x4 = u0 + d_right / np.sqrt(2)
        y4 = u0 - d_right / np.sqrt(2)
        
        ax_inset.fill([x1, x2, x3, x4], [y1, y2, y3, y4], color=color, alpha=0.65, 
                            edgecolor='k', lw=0.5, zorder=-20, clip_on=False)


def draw_effect_scatter(ax, x, y, xlabel, ylabel, title, statFigure, statPanel, statName, alternative='two-sided', max_val=None,
                        titlePad=14, countLabels=None, color='steelblue', countsYOffset=0.0):
    """
    The effect scatter plots (laser off vs on, slow vs fast AM): symlog scatter of y against x, identity line, mean marker, rotated
    histogram of the differences, and the paired Wilcoxon test of x vs y (recorded under statFigure / statPanel / statName).
    countLabels: (label for y > x, label for y < x, statistics name); the numbers of neurons above / below the diagonal are written
    in the lower right corner (raised by countsYOffset, in axes fraction) and compared with a binomial (sign) test.
    This is the only place where these scatters are drawn, so that they always look the same; the callers only give the data, the
    labels and the title. max_val: upper limit of both axes (default: from the data). Returns the p-value.
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    ax.scatter(x, y, color='gray', s=8, alpha=0.4)
    if max_val is None:
        raw = np.nanmax([np.nanmax(x), np.nanmax(y)]) if len(x) > 0 else 10
        max_val = 1.35 * (raw if np.isfinite(raw) else 10.0)
    ax.plot([0, max_val], [0, max_val], 'k--', lw=1.6)
    ax.plot(np.nanmean(x), np.nanmean(y), '+', color="#e7298a", ms=12, mew=3, zorder=20)  # population mean
    ax.set_xlabel(xlabel, fontsize=fontSizeLabels)
    ax.set_ylabel(ylabel, fontsize=fontSizeLabels)
    if USE_SYMLOG_SCALE:
        ax.set_yscale('symlog')
        ax.set_xscale('symlog')
    ax.set_xlim([0, max_val])
    ax.set_ylim([0, max_val])
    if USE_SYMLOG_SCALE:  # ticks at plain numbers (not powers of 10), more of them than the default
        ticks = [t for t in SCATTER_TICKS if t <= max_val]
        for axis in (ax.xaxis, ax.yaxis):
            axis.set_major_locator(matplotlib.ticker.FixedLocator(ticks))
            axis.set_major_formatter(matplotlib.ticker.FixedFormatter([f'{t:g}' for t in ticks]))
            axis.set_minor_locator(matplotlib.ticker.NullLocator())
    ax.set_aspect('equal', adjustable='box')
    ax._isScatterPanel = True  # see apply_poster_style (SCATTER_REF_WIDTH_IN)
    ax.set_title(title, fontsize=fontSizeLabels, pad=titlePad)
    draw_rotated_difference_histogram(ax, x, y, max_val,color=color)
    extraplots.boxoff(ax)
    pval = stat_paired(statFigure, statPanel, statName, x, y, alternative=alternative)
    ax.text(0.05, 0.9, format_pval(pval), transform=ax.transAxes, fontsize=fontSizeTicks - 1)
    if countLabels is not None:
        aboveLabel, belowLabel, countStatName = countLabels
        nAbove, nBelow = int(np.sum(y > x)), int(np.sum(y < x))
        stat_binomial(statFigure, statPanel, countStatName, nAbove, nAbove + nBelow)
        ax.text(0.95, 0.05 + countsYOffset, f'{aboveLabel}: {nAbove}\n{belowLabel}: {nBelow}', transform=ax.transAxes,
                ha='right', va='bottom',
                fontsize=fontSizeTicks - 2)
    return pval


def plot_si_off_vs_on(ax, si_off, si_on, title, statFigure, statPanel, statName, alternative='two-sided', max_val=None,
                      shortLabels=True, color='steelblue'):
    """
    Selectivity (metricAnnotation) with vs without silencing: draw_effect_scatter of laser on against laser off, with the numbers of
    neurons whose tuning is sharpened (selectivity up) and widened (selectivity down) by the laser.
    """
    return draw_effect_scatter(ax, si_off, si_on, f'SI{r'$_\text{off}$'} (a.u.)' + ('' if shortLabels else f' ({metricAnnotation})'),
                               f'SI{r'$_\text{on}$'} (a.u.)' + ('' if shortLabels else f' ({metricAnnotation})'), title, statFigure, statPanel,
                               statName, alternative, max_val, color=color,
                               countLabels=('Sharpened', 'Flattened', f'{statName}: number of cells sharpened vs widened'))


def plot_si_slow_vs_fast(ax, cells_df, label='', max_val=None, statFigure='Fig3', titleLabel=None, 
                         statPanel='B', groupLabel=None, color='steelblue'):
    """
    Laser-off selectivity (metricAnnotation) at slow (4 Hz) vs fast (64 Hz) AM: draw_effect_scatter of fast against slow.
    label: used in the statistics table; titleLabel: used in the title instead ('' for none); groupLabel: if given, a second
    title line naming the group of cells.
    """
    shown = label if titleLabel is None else titleLabel
    if groupLabel:
        title = f'Selectivity, laser off\n{groupLabel}\n(n = {len(cells_df)} units)'
    else:
        title = f'Frequency Selectivity\nFast vs Slow AM'
    return draw_effect_scatter(ax, cells_df['4Hz_offTone' + metricAnnotation + eventKey],
                               cells_df['64Hz_offTone' + metricAnnotation + eventKey], f'SI{r'$_\text{slow}$'} (a.u.)',
                               f'SI{r'$_\text{fast}$'} (a.u.)', title, statFigure, statPanel,
                               f'{label}: selectivity ({metricAnnotation}) Fast vs Slow AM', max_val=max_val, titlePad=34, color=color,
                               countLabels=('Fast', 'Slow',
                                            f'{label}: number of cells more selective for fast vs slow AM'),
                               countsYOffset=0.125)  # above the slow-preferring neurons in the lower right (e.g. Figure 3's example)


def am_rate_modulation_index(cells_df):
    """Per-neuron (SI64 - SI4)/(SI64 + SI4) using the laser-off selectivity (metricAnnotation)."""
    si_slow = cells_df['4Hz_offTone' + metricAnnotation + eventKey].values.astype(float)
    si_fast = cells_df['64Hz_offTone' + metricAnnotation + eventKey].values.astype(float)
    mi = studyutils.modulation_index(si_fast, si_slow)
    return mi[np.isfinite(mi)]



# ==========================================
# GRAPHICS, SAVING AND PANEL LETTERS
# ==========================================
def show_graphic(ax, fileName, title=None):
    """
    Put a graphic from the graphics directory into the panel of ax (no axes), with an optional title. SVG graphics are not
    drawn by matplotlib: the panel is only reserved, and save_poster_figure inserts the SVG (as vector graphics, scaled to fit
    the panel, at its top) into the saved files afterwards. PNG / JPG are drawn directly (also at the top).
    """
    ax.axis('off')
    if title:
        ax.set_title(title, fontsize=fontSizeLabels - 2, pad=20)  # room between the title and the graphic
    if fileName.lower().endswith('.svg'):
        if not hasattr(ax.figure, '_svgGraphics'):
            ax.figure._svgGraphics = []
        ax.figure._svgGraphics.append((ax, fileName))
    else:
        ax.imshow(plt.imread(os.path.join(GRAPHICS_DIR, fileName)))
        ax.set_anchor('N')  # at the top of the panel (under the title)


def _svg_length(value):
    """Length of an SVG width / height attribute in user units (px)."""
    import re
    m = re.match(r'\s*([-+]?[\d.]+(?:e[-+]?\d+)?)\s*([a-z%]*)', value, re.I)
    scale = {'': 1.0, 'px': 1.0, 'pt': 96 / 72, 'mm': 96 / 25.4, 'cm': 96 / 2.54, 'in': 96.0, 'pc': 16.0}
    return float(m.group(1)) * scale.get(m.group(2).lower(), 1.0)


def nested_svg(fileName, x, y, width, height, prefix):
    """
    The SVG file as a nested <svg> element placed at (x, y) with the given size (user units of the parent), scaled to fit
    (aspect ratio kept, centered). Ids, class names and the references to them are prefixed so that several graphics, and the
    figure itself, can share one document without clashes (CSS classes and ids are global to the document).
    """
    import re
    text = open(os.path.join(GRAPHICS_DIR, fileName), encoding='utf-8').read()
    text = re.sub(r'<\?xml.*?\?>|<!DOCTYPE.*?>|<!--.*?-->', '', text, flags=re.S)
    text = re.sub(r'<sodipodi:namedview.*?(/>|</sodipodi:namedview>)|<metadata.*?</metadata>', '', text, flags=re.S)
    for id_ in sorted(set(re.findall(r'\bid="([^"]+)"', text)), key=len, reverse=True):
        text = text.replace(f'id="{id_}"', f'id="{prefix}{id_}"').replace(f'url(#{id_})', f'url(#{prefix}{id_})')
        text = text.replace(f'href="#{id_}"', f'href="#{prefix}{id_}"')
    classes = set()
    for attr in re.findall(r'\bclass="([^"]*)"', text):
        classes.update(attr.split())
    for cls in sorted(classes, key=len, reverse=True):
        text = re.sub(r'(?<![\w-])\.' + re.escape(cls) + r'(?![\w-])', '.' + prefix + cls, text)  # CSS selectors
    text = re.sub(r'\bclass="([^"]*)"', lambda m: 'class="' + ' '.join(prefix + c for c in m.group(1).split()) + '"', text)
    root = re.search(r'<svg\b[^>]*>', text)
    attrs = dict(re.findall(r'([\w:-]+)="([^"]*)"', root.group(0)))
    viewBox = attrs.get('viewBox') or f"0 0 {_svg_length(attrs['width'])} {_svg_length(attrs['height'])}"
    keep = ' '.join(f'{k}="{v}"' for k, v in attrs.items() if k.startswith('xmlns'))
    tag = (f'<svg {keep} x="{x:.3f}" y="{y:.3f}" width="{width:.3f}" height="{height:.3f}" viewBox="{viewBox}" '
           f'preserveAspectRatio="xMidYMin meet">')  # centered horizontally, at the top of the box (under the title)
    return text[:root.start()] + tag + text[root.end():]


def insert_svg_graphics(svgPath, fig, bbox, graphics=None):
    """
    Insert the figure's SVG graphics (see show_graphic; or only `graphics`, a list of (axes, file name)) into the matplotlib
    SVG file written for the page area bbox (inches). Each graphic goes into the box of its reserved axes.
    """
    W, H = fig.get_size_inches()
    text = open(svgPath, encoding='utf-8').read()
    inserts = []
    for indg, (ax, fileName) in enumerate(fig._svgGraphics if graphics is None else graphics):
        pos = ax.get_position()
        x0, x1, y1, y0 = pos.x0 * W, pos.x1 * W, pos.y1 * H, pos.y0 * H  # inches from the lower left of the figure
        inserts.append(nested_svg(fileName, (x0 - bbox.x0) * 72, (bbox.y1 - y1) * 72, (x1 - x0) * 72, (y1 - y0) * 72,
                                  f'g{indg}_'))
    cut = text.rindex('</svg>')
    open(svgPath, 'w', encoding='utf-8').write(text[:cut] + '\n'.join(inserts) + '\n' + text[cut:])


def thicken_lines(roots, factor):
    """
    Multiply the stroke widths (lines, marker edges, patch and collection edges, axis lines, tick marks, hatches) of every artist
    under roots (figures or axes) by factor. Used before saving a figure / panel that is then scaled down by 1 / factor, so that its
    lines keep their full width. Returns a function that undoes it.
    """
    from matplotlib.axes import Axes
    from matplotlib.collections import Collection
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    objs = [o for r in roots for o in r.findobj()]
    undo, seen = [], set()
    tickLines = set()
    for ax in [o for o in objs if isinstance(o, Axes)]:  # tick marks: through tick_params, which also applies to new ticks
        if id(ax) in seen:
            continue
        seen.add(id(ax))
        for name, axis in (('x', ax.xaxis), ('y', ax.yaxis)):
            for which, ticks in (('major', axis.get_major_ticks()), ('minor', axis.get_minor_ticks())):
                tickLines.update(id(ln) for tk in ticks for ln in (tk.tick1line, tk.tick2line))
                if ticks:
                    w = ticks[0].tick1line.get_markeredgewidth()
                    ax.tick_params(axis=name, which=which, width=w * factor)
                    undo.append(lambda ax=ax, name=name, which=which, w=w: ax.tick_params(axis=name, which=which, width=w))
    for o in objs:
        if id(o) in seen or id(o) in tickLines:
            continue
        seen.add(id(o))
        if isinstance(o, Line2D):
            lw, mew = o.get_linewidth(), o.get_markeredgewidth()
            o.set_linewidth(lw * factor)
            o.set_markeredgewidth(mew * factor)
            undo.append(lambda o=o, lw=lw, mew=mew: (o.set_linewidth(lw), o.set_markeredgewidth(mew)))
        elif isinstance(o, Patch):
            lw = o.get_linewidth()
            o.set_linewidth(lw * factor)
            undo.append(lambda o=o, lw=lw: o.set_linewidth(lw))
            if o.get_hatch() and hasattr(o, 'set_hatch_linewidth'):
                hlw = o.get_hatch_linewidth()
                o.set_hatch_linewidth(hlw * factor)
                undo.append(lambda o=o, hlw=hlw: o.set_hatch_linewidth(hlw))
        elif isinstance(o, Collection):
            lws = np.array(o.get_linewidths(), dtype=float)
            o.set_linewidths(lws * factor)
            undo.append(lambda o=o, lws=lws: o.set_linewidths(lws))

    def restore():
        for u in reversed(undo):
            u()
    return restore


def scale_svg_page(svgPath, scale):
    """Scale a saved SVG uniformly: its page size (width / height) changes, the drawing keeps its coordinates (viewBox)."""
    text = open(svgPath, encoding='utf-8').read()
    root = re.search(r'<svg\b[^>]*>', text)
    tag = re.sub(r'\b(width|height)="([^"]*)"', lambda m: f'{m.group(1)}="{_svg_length(m.group(2)) * 72 / 96 * scale:.3f}pt"',
                 root.group(0))
    open(svgPath, 'w', encoding='utf-8').write(text[:root.start()] + tag + text[root.end():])


def scale_svg_groups(svgPath, gids, anchor, scale):
    """
    Scale the SVG groups with the given ids (artists given these gids) by scale around anchor (x, y in SVG user units), leaving the
    rest of the drawing as it is.
    """
    text = open(svgPath, encoding='utf-8').read()
    tf = f'translate({anchor[0]:.3f} {anchor[1]:.3f}) scale({scale:.6f}) translate({-anchor[0]:.3f} {-anchor[1]:.3f})'
    for gid in gids:
        m = re.search(r'<g\b[^>]*\bid="' + re.escape(gid) + r'"[^>]*>', text)
        if m is None:
            continue
        tag = m.group(0)
        if 'transform="' in tag:
            tag = tag.replace('transform="', f'transform="{tf} ', 1)
        else:
            tag = tag[:-1] + f' transform="{tf}">'
        text = text[:m.start()] + tag + text[m.end():]
    open(svgPath, 'w', encoding='utf-8').write(text)


def save_poster_figure(fig, name, exactSize=False):
    """
    Save fig in every format of EXTENSIONS. exactSize: keep the figure's own size (no cropping to the content). The SVG
    graphics (show_graphic) are inserted into the saved SVG as vector graphics; the PDF / PNG versions of a figure with
    SVG graphics are converted from that SVG with rsvg-convert.
    Scaling, with the lines kept at their full width (they are thickened by 1 / scale before saving, see thicken_lines):
      fig._outputScale: the whole saved figure is scaled down uniformly by this factor (the arrow figures);
      fig._scaledPanel: dict(axes, k, gids): only that panel (its artists carry the gids) is scaled by k, around the top-left
      corner of its extent, the rest of the figure is unchanged (panel 4B).
    """
    from matplotlib.transforms import Bbox
    os.makedirs(OUT_DIR, exist_ok=True)
    W, H = fig.get_size_inches()
    renderer = fig._get_renderer()
    if exactSize:
        bbox = Bbox([[0, 0], [W, H]])
    else:  # the same crop as bbox_inches='tight', computed once so that every format (and the graphics) use it
        bbox = fig.get_tightbbox(renderer).padded(FIGURE_PAD_INCHES)
    graphics = getattr(fig, '_svgGraphics', [])
    scale = getattr(fig, '_outputScale', None) or 1.0
    scaledPanel = getattr(fig, '_scaledPanel', None)
    viaSvg = bool(graphics) or scale != 1 or scaledPanel is not None  # the other formats are converted from the SVG
    if viaSvg and shutil.which('rsvg-convert') is None:
        print(f"  Warning: rsvg-convert not found (brew install librsvg); {name} PDF / PNG are saved without the graphics / scaling.")
    restoreLines = None
    if scale != 1:
        restoreLines = thicken_lines([fig], 1 / scale)
    elif scaledPanel is not None:
        fig.draw_without_rendering()
        panelBox = Bbox.union(panel_boxes(scaledPanel['axes'], renderer)).transformed(fig.dpi_scale_trans.inverted())
        restoreLines = thicken_lines(scaledPanel['axes'], 1 / scaledPanel['k'])
    svgPath = os.path.join(OUT_DIR, name + '.svg')
    try:
        if viaSvg:
            fig.savefig(svgPath, bbox_inches=bbox, transparent=TRANSPARENT_BACKGROUND)
            if graphics:
                insert_svg_graphics(svgPath, fig, bbox)
            if scaledPanel is not None:  # around the top-left corner of the panel (SVG units: points from the top left of the page)
                anchor = ((panelBox.x0 - bbox.x0) * 72, (bbox.y1 - panelBox.y1) * 72)
                scale_svg_groups(svgPath, scaledPanel['gids'], anchor, scaledPanel['k'])
            if scale != 1:
                scale_svg_page(svgPath, scale)
        for ext in EXTENSIONS:
            path = os.path.join(OUT_DIR, name + ext)
            if ext == '.svg' and viaSvg:
                continue  # written above
            if ext in ('.pdf', '.png') and viaSvg and shutil.which('rsvg-convert') is not None:
                args = ['rsvg-convert', '-f', ext[1:], '-o', path, svgPath] + (['-d', '200', '-p', '200'] if ext == '.png' else [])
                subprocess.run(args, check=True)
                continue
            fig.savefig(path, bbox_inches=bbox, transparent=TRANSPARENT_BACKGROUND)
    finally:
        if restoreLines is not None:
            restoreLines()
    if scale != 1:
        print(f"  {name}: scaled {scale:.3f}x (lines kept at full width): {bbox.width * scale:.2f} x {bbox.height * scale:.2f} in")
    if SAVE_PANEL_SVGS:
        save_panel_svgs(fig, name)
    plt.close(fig)


def save_panel_svgs(fig, name):
    """
    Save every lettered panel of the figure (registered with panel_letter) as its own SVG, OUT_DIR/panels/<name>_<letter>.svg,
    without the letter: the page is cropped to the panel (axes, titles and labels, with a small margin), all other panels
    are hidden, and the panel's SVG graphics (setup cartoons) are inserted as vector graphics. The page size of each panel can be
    set in PANEL_SVG_SIZE (see there); the figure itself is restored afterwards.
    """
    from matplotlib.transforms import Bbox
    panels = getattr(fig, '_panels', [])
    if not panels:
        return
    outDir = os.path.join(OUT_DIR, 'panels')
    os.makedirs(outDir, exist_ok=True)
    number = re.search(r'figure(\d+)', name).group(1)
    renderer = fig._get_renderer()
    inv = fig.dpi_scale_trans.inverted()
    graphics = getattr(fig, '_svgGraphics', [])
    hideable = list(fig.axes) + list(fig.texts) + list(fig.artists)  # other panels, panel letters, figure-level text and arrows
    suffix = re.sub(r'^figure\d+_poster', '', name)  # e.g. '_alt', '_arrows'
    for axes, letter in panels:
        boxes = panel_boxes(axes, renderer)
        if not boxes:
            continue
        bbox = Bbox.union(boxes).transformed(inv).padded(0.15)  # inches
        naturalBbox = bbox
        size = PANEL_SVG_SIZE.get(number + letter + suffix)
        print(f"  Panel {number}{letter}{suffix}: {bbox.width:.2f} x {bbox.height:.2f} in" + (f" -> {size[0]} x {size[1]} in" if size else ''))
        wasVisible = [(artist, artist.get_visible()) for artist in hideable]
        for artist in hideable:
            if artist not in axes and not any(ax in axes for ax in getattr(artist, '_belongsTo', [])):
                artist.set_visible(False)
        restore, shrink = None, 1.0
        if size:
            # A page smaller than the panel in the full figure: the panel is laid out (at the requested aspect ratio) on a page as
            # large as it is in the figure, and the saved SVG is then scaled down uniformly to the requested size, so it keeps the
            # look of the full figure (text, lines and markers smaller by the same factor, printed). A larger page: laid out at it.
            shrink = max(1.0, bbox.width / size[0], bbox.height / size[1])
            restore = resize_panel(fig, axes, bbox, (size[0] * shrink, size[1] * shrink))
            if restore is None:
                print(f"    Warning: {size[0]} x {size[1]} in did not work for this panel; saved at its size in the full figure.")
                size, shrink = None, 1.0
            elif shrink > 1:
                print(f"    Scaled down {1 / shrink:.2f}x (text, lines and markers too) to fit {size[0]} x {size[1]} in.")
        # scaling of the whole figure (fig._outputScale) or of this panel (fig._scaledPanel), lines at full width (save_poster_figure)
        panelScale = getattr(fig, '_outputScale', None) or 1.0
        scaledPanel = getattr(fig, '_scaledPanel', None)
        if scaledPanel is not None and scaledPanel['letter'] == letter:
            panelScale = scaledPanel['k']
        restoreLines = thicken_lines([fig], 1 / panelScale) if panelScale != 1 else None  # (the other panels are hidden)
        try:
            if size:
                bbox = Bbox([[0, 0], [size[0] * shrink, size[1] * shrink]])
            svgPath = os.path.join(outDir, f'{name}_{letter}.svg')
            fig.savefig(svgPath, bbox_inches=bbox, transparent=TRANSPARENT_BACKGROUND)
            panelGraphics = [(ax, fileName) for ax, fileName in graphics if ax in axes]
            if panelGraphics:
                insert_svg_graphics(svgPath, fig, bbox, panelGraphics)
            # the drawing keeps its coordinates (viewBox); only the page size changes
            pageScale = (1 / shrink if size and shrink > 1 else 1.0) * panelScale
            if pageScale != 1:
                scale_svg_page(svgPath, pageScale)
        finally:
            if restoreLines is not None:
                restoreLines()
            if restore is not None:
                restore()
            for artist, visible in wasVisible:
                artist.set_visible(visible)
        if number + letter in MATCH_4B_PANELS and MATCH_4B and not suffix:
            save_panel_matching_4b(fig, axes, naturalBbox, hideable, os.path.join(outDir, f'{name}_{letter}_match4B.svg'),
                                   f'{number}{letter}')


def save_panel_matching_4b(fig, axes, bbox, hideable, svgPath, label):
    """
    Save the panel (page bbox in inches, as in the full figure) re-laid out to match the scatter plots of Figure 4B (MATCH_4B): its
    scatter as wide as theirs, with their axis lines and tick marks, and its markers and data lines scaled by the change of width
    (as the scatter panels are, see rescale_scatter_panels). The text keeps its poster size, which is the same in every figure.
    The figure is restored afterwards. See MATCH_4B_PANELS.
    """
    from matplotlib.transforms import Bbox
    scatter = [ax for ax in axes if getattr(ax, '_isScatterPanel', False)]
    if not scatter:
        return
    renderer = fig._get_renderer()
    inv = fig.dpi_scale_trans.inverted()
    frame = scatter[0].get_window_extent(renderer).transformed(inv)
    r = MATCH_4B['width'] / frame.width  # change of width of the scatter
    # temporary changes, undone at the end
    undo = []
    for ax in axes:
        for a in [ax] + list(ax.child_axes):
            for ln in a.lines:
                undo.append((ln, 'lines', (ln.get_linewidth(), ln.get_markersize(), ln.get_markeredgewidth())))
                ln.set_linewidth(ln.get_linewidth() * r)
                ln.set_markersize(ln.get_markersize() * r)
                ln.set_markeredgewidth(ln.get_markeredgewidth() * r)
            for coll in a.collections:
                undo.append((coll, 'coll', (np.array(coll.get_sizes()) if hasattr(coll, 'get_sizes') else None,
                                            np.array(coll.get_linewidths()))))
                if hasattr(coll, 'set_sizes'):
                    coll.set_sizes(np.asarray(coll.get_sizes(), dtype=float) * r ** 2)
                coll.set_linewidths(np.asarray(coll.get_linewidths(), dtype=float) * r)
            for patch in a.patches:
                undo.append((patch, 'patch', patch.get_linewidth()))
                patch.set_linewidth(patch.get_linewidth() * r)
        for sp in ax.spines.values():
            undo.append((sp, 'patch', sp.get_linewidth()))
            sp.set_linewidth(MATCH_4B['spine'])
        if ax.axison and ax.xaxis.get_major_ticks():
            t = ax.xaxis.get_major_ticks()[0].tick1line
            undo.append((ax, 'ticks', (t.get_markersize(), t.get_markeredgewidth())))
            ax.tick_params(axis='both', which='major', length=MATCH_4B['tickLength'], width=MATCH_4B['tickWidth'])
    # page: the margins around the scatter (tick labels, axis labels, title) plus a scatter of the target width
    margins = (frame.x0 - bbox.x0, frame.y0 - bbox.y0, bbox.x1 - frame.x1, bbox.y1 - frame.y1)
    page = (MATCH_4B['width'] + margins[0] + margins[2], MATCH_4B['width'] * frame.height / frame.width + margins[1] + margins[3])
    wasVisible = [(artist, artist.get_visible()) for artist in hideable]
    for artist in hideable:
        if artist not in axes and not any(ax in axes for ax in getattr(artist, '_belongsTo', [])):
            artist.set_visible(False)
    restore = None
    try:
        # the margins depend on the layout (e.g. the rotated histogram sticks out of the axes by a fraction of their size), so the
        # page is adjusted until the scatter has the target width
        for _ in range(8):
            restore = resize_panel(fig, axes, bbox, page, quiet=True)
            if restore is None:
                print(f"    {label} match4B: could not be laid out; not saved.")
                return
            w = scatter[0].get_window_extent(fig._get_renderer()).width / fig.dpi
            if abs(w - MATCH_4B['width']) < 0.01:
                break
            restore()
            restore = None
            grow = MATCH_4B['width'] - w
            page = (page[0] + grow, page[1] + grow * frame.height / frame.width)
        if restore is None:
            restore = resize_panel(fig, axes, bbox, page, quiet=True)
        # 4B is scaled down by POSTER_SHRINK in Figure 4 (lines at full width), and so is this panel, to keep matching it
        k = POSTER_SHRINK or 1.0
        restoreLines = thicken_lines([fig], 1 / k) if k != 1 else None
        try:
            fig.savefig(svgPath, bbox_inches=Bbox([[0, 0], list(page)]), transparent=TRANSPARENT_BACKGROUND)
        finally:
            if restoreLines is not None:
                restoreLines()
        if k != 1:
            scale_svg_page(svgPath, k)
        newWidth = scatter[0].get_window_extent(fig._get_renderer()).width / fig.dpi * k
        print(f"    {label} match4B: scatter {newWidth:.2f} in wide (4B: {MATCH_4B['width'] * k:.2f} in), page "
              f"{page[0] * k:.2f} x {page[1] * k:.2f} in")
    finally:
        if restore is not None:
            restore()
        for artist, visible in wasVisible:
            artist.set_visible(visible)
        for obj, kind, val in reversed(undo):
            if kind == 'lines':
                obj.set_linewidth(val[0]); obj.set_markersize(val[1]); obj.set_markeredgewidth(val[2])
            elif kind == 'coll':
                if val[0] is not None:
                    obj.set_sizes(val[0])
                obj.set_linewidths(val[1])
            elif kind == 'patch':
                obj.set_linewidth(val)
            elif kind == 'ticks':
                obj.tick_params(axis='both', which='major', length=val[0], width=val[1])


def resize_panel(fig, axes, bbox, size, quiet=False):
    """
    Re-lay out one panel for a page of `size` (width, height inches): the figure is resized to that page, and the panel's axes are
    moved so that the margins around them (tick labels, axis labels, titles; measured in the full figure, bbox = the panel's
    extent in inches) keep their size while the plot area is stretched to the rest of the page. Axes with box aspects are
    released; equal-aspect axes (square scatters) and images keep their shape and are centered. Returns a function that restores
    the figure.
    """
    from matplotlib.transforms import Bbox
    W0, H0 = fig.get_size_inches()
    renderer = fig._get_renderer()
    inv = fig.dpi_scale_trans.inverted()
    frames = [ax.get_window_extent(renderer).transformed(inv) for ax in axes]  # inches, with aspects applied
    x0, y0 = min(f.x0 for f in frames), min(f.y0 for f in frames)
    x1, y1 = max(f.x1 for f in frames), max(f.y1 for f in frames)
    margins = [x0 - bbox.x0, y0 - bbox.y0, bbox.x1 - x1, bbox.y1 - y1]  # left, bottom, right, top (inches)
    saved = [(ax, ax.get_position(original=True).frozen(), ax.get_aspect(), ax.get_box_aspect(), ax.get_anchor())
             for ax in axes]
    for ax, frame in zip(axes, frames):
        if ax.get_aspect() != 'equal' and not ax.images:
            ax.set_aspect('auto')
            ax.set_box_aspect(None)
    fig.set_size_inches(size[0], size[1])

    def layout(mL, mB, mR, mT):
        newW, newH = size[0] - mL - mR, size[1] - mB - mT
        for ax, frame in zip(axes, frames):
            fx0 = mL + (frame.x0 - x0) / (x1 - x0) * newW
            fx1 = mL + (frame.x1 - x0) / (x1 - x0) * newW
            fy0 = mB + (frame.y0 - y0) / (y1 - y0) * newH
            fy1 = mB + (frame.y1 - y0) / (y1 - y0) * newH
            ax.set_position([fx0 / size[0], fy0 / size[1], (fx1 - fx0) / size[0], (fy1 - fy0) / size[1]])
        return newW, newH

    def measure():  # actual margins around the plot area in the new layout (tick labels may have changed)
        position_shared_ylabels(fig)
        r = fig._get_renderer()
        tight = Bbox.union(panel_boxes(axes, r)).transformed(fig.dpi_scale_trans.inverted())
        fr = Bbox.union([ax.get_window_extent(r) for ax in axes]).transformed(fig.dpi_scale_trans.inverted())
        pad = 0.15
        return [fr.x0 - tight.x0 + pad, fr.y0 - tight.y0 + pad, tight.x1 - fr.x1 + pad, tight.y1 - fr.y1 + pad]

    def failed(m):
        if not quiet:
            print(f"    Warning: {size[0]} x {size[1]} in leaves no room for the plot (the labels need {m[0] + m[2]:.2f} x {m[1] + m[3]:.2f} in).")
        fig.set_size_inches(W0, H0)
        for ax, pos, aspect, boxAspect, anchor in saved:
            ax.set_aspect(aspect)
            ax.set_box_aspect(boxAspect)
            ax.set_position(pos)
        position_shared_ylabels(fig)
        return None

    for _ in range(4):  # the label sizes depend on the layout: repeat until the margins settle
        if size[0] - sum(margins[0::2]) <= 0.2 or size[1] - sum(margins[1::2]) <= 0.2:
            return failed(margins)
        newW, newH = layout(*margins)
        actual = measure()
        if max(abs(a - b) for a, b in zip(actual, margins)) < 0.02:
            break
        margins = actual
    if min(newW, newH) < 0.8 and not quiet:
        print(f"    Note: the plot area is only {newW:.2f} x {newH:.2f} in (the labels need {margins[0] + margins[2]:.2f} x {margins[1] + margins[3]:.2f} in of the page).")

    def restore():
        fig.set_size_inches(W0, H0)
        for ax, pos, aspect, boxAspect, anchor in saved:
            ax.set_aspect(aspect)
            ax.set_box_aspect(boxAspect)
            ax.set_position(pos)
        position_shared_ylabels(fig)
    return restore


def add_shared_ylabel(fig, axes, text):
    """
    One y-label shared by a group of axes (like fig.supylabel): placed to the left of the group's tick labels and centered on
    the group, by position_shared_ylabels (called after the text sizes are set, and after a panel is re-laid out).
    """
    label = fig.text(0, 0, text, rotation=90, ha='right', va='center', fontsize=fontSizeLabels+6)
    label._belongsTo = list(axes)
    label._sharedAxis = 'y'
    if not hasattr(fig, '_sharedYLabels'):
        fig._sharedYLabels = []
    fig._sharedYLabels.append(label)
    position_shared_ylabels(fig)
    return label


def add_shared_xlabel(fig, axes, text):
    """
    One x-label shared by a group of axes (like fig.supxlabel): placed below the group's tick labels and centered on the group
    (see add_shared_ylabel; both kinds are kept in fig._sharedYLabels and positioned by position_shared_ylabels).
    """
    label = fig.text(0, 0, text, ha='center', va='top', fontsize=fontSizeLabels+6)
    label._belongsTo = list(axes)
    label._sharedAxis = 'x'
    if not hasattr(fig, '_sharedYLabels'):
        fig._sharedYLabels = []
    fig._sharedYLabels.append(label)
    position_shared_ylabels(fig)
    return label


def position_shared_ylabels(fig):
    """
    Put every shared y-label (see add_shared_ylabel) next to its axes' tick labels, centered vertically on the group, and every
    shared x-label (add_shared_xlabel) below their tick labels, centered horizontally.
    """
    from matplotlib.transforms import Bbox
    labels = getattr(fig, '_sharedYLabels', [])
    if not labels:
        return
    W, H = fig.get_size_inches()
    renderer = fig._get_renderer()
    inv = fig.dpi_scale_trans.inverted()
    for label in labels:
        axes = label._belongsTo
        if not all(ax.get_visible() for ax in axes):
            continue
        tight = Bbox.union([ax.get_tightbbox(renderer) for ax in axes]).transformed(inv)
        frame = Bbox.union([ax.get_window_extent(renderer) for ax in axes]).transformed(inv)
        label.set_transform(fig.transFigure)
        if getattr(label, '_sharedAxis', 'y') == 'x':
            # below the tick labels of the bottom row (the tight box would also include the histograms sticking out at the top)
            tickBoxes = [t.get_window_extent(renderer) for ax in axes for t in ax.get_xticklabels() if t.get_text()]
            bottom = Bbox.union(tickBoxes).transformed(inv).y0 if tickBoxes else frame.y0
            label.set_position(((frame.x0 + frame.x1) / 2 / W, (bottom - 0.12) / H))
        else:
            label.set_position(((tight.x0 - 0.12) / W, (frame.y0 + frame.y1) / 2 / H))


def panel_boxes(axes, renderer):
    """Display-coordinate boxes (axes, their tick labels / titles, and the shared y-labels of the group) of a panel."""
    boxes = [bb for ax in axes for bb in (ax.get_tightbbox(renderer), ax.get_window_extent(renderer))
             if bb is not None and bb.width > 0 and bb.height > 0]
    for label in getattr(axes[0].figure, '_sharedYLabels', []):
        if any(ax in axes for ax in label._belongsTo) and label.get_visible():
            boxes.append(label.get_window_extent(renderer))
    return boxes


def place_poster_letters(fig, size=None):
    """
    Place the panel letters (registered with panel_letter) consistently: each letter sits at the top-left corner of its
    panel's full extent (axes, titles, labels), then letters whose panels share a row get the same height (the highest)
    and letters whose panels share a column the same left edge (the leftmost), so the letters line up across the figure.
    """
    from matplotlib.transforms import Bbox, ScaledTranslation
    size = LETTER_SIZE if size is None else size
    rowTol = colTol = 1.5  # inches
    fig._panels = list(getattr(fig, '_panelLetters', []))  # kept for save_panel_svgs
    fig.draw_without_rendering()
    renderer = fig._get_renderer()
    inv = fig.dpi_scale_trans.inverted()
    items = []  # [x (in), y (in), letter]
    for axes, letter in getattr(fig, '_panelLetters', []):
        boxes = panel_boxes(axes, renderer)
        if boxes:
            bb = Bbox.union(boxes).transformed(inv)
            items.append([bb.x0, bb.y1, letter])
    for key, sign in ((1, -1), (0, 1)):  # rows (y, highest wins), then columns (x, leftmost wins)
        ref = None
        for item in sorted(items, key=lambda it: sign * it[key]):
            if ref is None or abs(item[key] - ref) > (rowTol if key == 1 else colTol):
                ref = item[key]
            item[key] = ref
    W, H = fig.get_size_inches()
    for x, y, letter in items:
        fig.text(x / W, y / H, letter, ha='left', va='bottom', fontsize=size, fontweight='bold', transform=fig.transFigure +
                 ScaledTranslation(0, 2 / 72, fig.dpi_scale_trans))
    fig._panelLetters = []


def pick_fig1_example(target, cells_df, spont_mi, evoked_mi, is_sig, rateDrop):
    """Position (within cells_df) of the Figure 1C ('spont') or 1D ('evoked') example neuron, or None."""
    if len(cells_df) == 0:
        return None
    miTarget, miOther = (spont_mi, evoked_mi) if target == 'spont' else (evoked_mi, spont_mi)
    score = np.where(np.isfinite(miTarget) & np.isfinite(miOther) & (miTarget < 0), -miTarget - np.abs(miOther), -np.inf)
    strong = (-miTarget >= EXAMPLE_MIN_MI[target]) & (rateDrop >= EXAMPLE_MIN_RATE_DROP)
    sigOk = is_sig if target == 'spont' else np.ones(len(cells_df), dtype=bool)
    for mask in (strong & sigOk, strong, np.ones(len(cells_df), dtype=bool)):
        if np.any(mask & (score > -np.inf)):
            return int(np.argmax(np.where(mask, score, -np.inf)))
    return None


# ==========================================
# FIGURE 1: spontaneous and evoked activity
# ==========================================
def plot_figure1(celldb, selected, fig2Selected):
    """
    A: setup (L->R configuration). B: histology. C, D: example neurons (spontaneous / evoked effect), laser OFF raster
    above the laser ON raster. E, F: distributions of the modulation index. G: spontaneous vs evoked effect (per-session means).
    fig2Selected: the cell selection of Figure 2, whose loss-of-tuning example neuron is also the example in D.
    """
    figLabel = 'Fig1 (pooled)'
    fig = plt.figure(figsize=FIG1_SIZE, dpi=500)
    gs = gridspec.GridSpec(2, 6, hspace=0.6, wspace=0.9, height_ratios=[1.4, 0.8])
    gs.update(top=0.92, right=0.96)
    # fig.suptitle('64 Hz AM, intact vs inactivated', fontsize=fontSizeLabels + 2)

    selected_indices = np.nonzero(selected)[0]
    cells_df = celldb.iloc[selected_indices]
    n_total = len(cells_df)
    is_sig = (cells_df['64Hz_onToneLaserPval'] < 0.05).values
    base_off, base_on = cells_df['64Hz_offToneLaserFiringRate'], cells_df['64Hz_onToneLaserFiringRate']
    ev_off = cells_df['64Hz_offToneAvgEvokedFiringRate' + eventKey]
    ev_on = cells_df['64Hz_onToneAvgEvokedFiringRate' + eventKey]
    spont_mi = np.asarray(studyutils.modulation_index(base_off, base_on), dtype=float)
    evoked_mi = np.asarray(studyutils.modulation_index(ev_off, ev_on), dtype=float)

    # Panel A: setup graphic (L->R configuration; the hemispheres are pooled); panel B: histology
    subGs = gs[0,0:2].subgridspec(2,1,hspace=0.6)
    axA = fig.add_subplot(subGs[0])
    show_graphic(axA, SETUP_GRAPHIC['LR_fig1'], f'(n = {n_total} units)')
    panel_letter(axA, 'A')
    axB = fig.add_subplot(subGs[1])
    show_graphic(axB, HISTOLOGY_GRAPHIC, 'Example histology')
    panel_letter(axB, 'B')
    rastGs = gs[0,2:6].subgridspec(1, 2, wspace=0.5)  # room between C and D for D's shared y-label
    # Panels C & D: example neurons, rasters stacked (laser OFF above laser ON)
    for indp, (letter, target, name) in enumerate([('C', 'spont', 'Spontaneous'), ('D', 'evoked', 'Evoked')]):
        subGs = rastGs[indp].subgridspec(2, 1, hspace=0.4)
        axOff, axOn = fig.add_subplot(subGs[0]), fig.add_subplot(subGs[1])
        rateDrop = ((base_off - base_on) if target == 'spont' else (ev_off - ev_on)).values.astype(float)
        best = pick_fig1_example(target, cells_df, spont_mi, evoked_mi, is_sig, rateDrop)
        exRow = exIdx = None
        if best is not None:
            exRow, exIdx = cells_df.iloc[best], selected_indices[best]
        if target == 'evoked' and fig2Selected is not None:  # D: the same neuron as Figure 2A
            idx2 = np.nonzero(fig2Selected)[0]
            pos2 = select_tuning_change_examples(celldb.iloc[idx2]).get('loss') if len(idx2) > 0 else None
            if pos2 is not None:
                exRow, exIdx = celldb.iloc[idx2[pos2]], idx2[pos2]
        if exRow is not None:
            print(f"  Fig1{letter} example ({name}): cell #{exIdx:04d} ({exRow.subject})")
            plot_example_cell_rasters_only(axOff, axOn, exRow, 64, timeRange=(-0.5, 1.0), sortByFreq=(target != 'spont'))
        else:
            axOff.text(0.5, 0.5, 'No selective cell found', ha='center', va='center')

        axOn.set_title('')
        axOff.set_xlabel('')
        if exRow is not None:  # one y-label for the two rasters
            add_shared_ylabel(fig, [axOff, axOn], axOff.get_ylabel())
            axOff.set_ylabel('')
            axOn.set_ylabel('')
        panel_letter([axOff, axOn], letter)

    # ghostCD = fig.add_subplot(rastGs[:],frameon=False)
    # ghostCD.set_xticks([])
    # ghostCD.set_yticks([])
    # ghostCD.set_title('Example Cell Rasters', fontsize=fontSizePanel)

    # Panels E & F: distributions of the modulation index (colored by laser significance), test against 0
    axE = fig.add_subplot(gs[1, 0:2])
    axF = fig.add_subplot(gs[1, 2:4])
    axG = fig.add_subplot(gs[1, 4:6])
    axG.set_box_aspect(SLOPE_BOX_ASPECT)
    bins = np.linspace(-1, 1, 51)
    colorSig, colorNS = cp.TangoPalette['SkyBlue1'], '0.7'
    weights = [np.ones(np.sum(~is_sig)) / n_total * 100, np.ones(np.sum(is_sig)) / n_total * 100]
    for ax, mi, name in [(axE, spont_mi, 'Spontaneous'), (axF, evoked_mi, 'Evoked')]:
        pZero = stat_vs_zero(figLabel, 'E' if name == 'Spontaneous' else 'F', f'{name} modulation index vs 0', mi)
        ok = np.isfinite(mi)
        ax.hist([mi[~is_sig & ok], mi[is_sig & ok]], bins=bins, weights=[weights[0][ok[~is_sig]], weights[1][ok[is_sig]]],
                color=[colorNS, colorSig], edgecolor='k', stacked=True, label=['n.s.', 'sig'])

        ax.axvline(0, 0, 0.84,  color='k', linestyle='--', lw=3)
        ax.set_xlim([-0.8, 0.8])
        ax.set_xticks([-0.5, 0, 0.5])
        ax.set_ylim([0,1.2*ax.get_ylim()[1]])
        ax.set_xlabel(f'MI (a.u.)', fontsize=fontSizeLabels)
        ax.set_ylabel('Neurons (%)', fontsize=fontSizeLabels)
        ax.tick_params(labelsize=fontSizeTicks)
        ax.set_title(f'{name}', fontsize=fontSizeLabels, pad=10)
        yTop = ax.get_ylim()[1]
        ax.set_ylim(top=1.15 * yTop)  # room for the legend and the p-value above the bars
        ax.legend(fontsize=fontSizeTicks - 1, frameon=False, ncol=2, loc='upper left')
        ax.text(0.04, 0.72, f'p = {pZero:.1e}', transform=ax.transAxes, ha='left', va='top', fontsize=fontSizeTicks)
        extraplots.boxoff(ax)

    # Panel G: spontaneous vs evoked effect, per-session means (estimation-plot slopegraph)
    pPair = stat_paired(figLabel, 'G', 'Modulation index: spontaneous vs evoked', spont_mi, evoked_mi)
    both = np.isfinite(spont_mi) & np.isfinite(evoked_mi)
    plot_session_slopegraph(axG, spont_mi, evoked_mi, ['Spont.', 'Evoked'], pPair, 'MI (a.u.)',
                            get_session_info(cells_df))
    axG.set_title(session_note_text([get_session_info(cells_df)]), fontsize=fontSizeLabels - 3, 
                  pad=18, color='0.25')  # the session note as title
    panel_letter(axE, 'E')
    panel_letter(axF, 'F')
    panel_letter(axG, 'G')
    add_session_legend(axG, anchor=(0.5, -0.2))

    

    apply_poster_style(fig)
    place_poster_letters(fig)
    return fig


# ==========================================
# FIGURE 2: frequency tuning
# ==========================================
def examples_and_scatter_layout():
    """
    The layout shared by Figures 2 and 3 (EXAMPLES_SCATTER_SIZE): three example tuning curves stacked on the left (A-C) and a
    square scatter on the right (D), as tall as A-C together. The figure uses one text size in every panel (_uniformText).
    Returns (fig, list of the three example slots, the scatter slot).
    """
    fig = plt.figure(figsize=EXAMPLES_SCATTER_SIZE, dpi=500)
    fig._uniformText = True
    gs = gridspec.GridSpec(1, 2, wspace=0.12, width_ratios=[0.4, 1])
    gs.update(top=0.88, bottom=0.08, left=0.075, right=0.98)
    subGsEx = gs[0, 0].subgridspec(3, 1, hspace=1.0)  # A-C stacked
    return fig, [subGsEx[i] for i in range(3)], gs[0, 1]


def plot_figure2(celldb, selected):
    """
    A-C: example neurons (loss, widening and sharpening of tuning), stacked on the left. D: selectivity with vs without
    silencing, a square scatter on the right, as tall as A-C together.
    """
    figLabel = 'Fig2 (pooled)'
    fig, slotsEx, slotD = examples_and_scatter_layout()

    selected_indices = np.nonzero(selected)[0]
    cells_df = celldb.iloc[selected_indices]
    chosen = select_tuning_change_examples(cells_df) if len(cells_df) > 0 else {}
    for kind, cell in FIG2_EXAMPLE_CELLS.items():  # manual choices
        if cell is not None:
            if cell not in selected_indices:
                raise ValueError(f'FIG2_EXAMPLE_CELLS[{kind!r}] = {cell} is not among the cells selected for Figure 2.')
            chosen[kind] = int(np.nonzero(selected_indices == cell)[0][0])
    for indp, (kind, letter, desc) in enumerate([('loss', 'A', 'Loss of tuning'), ('widening', 'B', 'Flattening of tuning'),
                                                 ('sharpening', 'C', 'Sharpening of tuning')]):
        pos = chosen.get(kind)
        if pos is None:
            ax = fig.add_subplot(slotsEx[indp])
            ax.text(0.5, 0.5, f'No example found\n({desc.lower()})', ha='center', va='center')
            ax.axis('off')
            axsEx = [ax]
        else:
            dbRow = cells_df.iloc[pos]
            ffOff = float(dbRow['64Hz_offTone' + metricAnnotation + eventKey])
            ffOn = float(dbRow['64Hz_onTone' + metricAnnotation + eventKey])
            axsEx = draw_tuning_example(fig, slotsEx[indp], dbRow, '64Hz_off', '64Hz_on',
                                        f'SI{r"$_\text{off}$"} = {ffOff:.1f}', f'SI{r"$_\text{on}$"} = {ffOn:.1f}',
                                        desc)
            axsEx[0].set_ylabel('Rate (spk/s)')  # short, so that the label fits the height of the panel
            print(f"  Fig2{letter} example ({desc}): cell #{selected_indices[pos]:04d} ({dbRow.subject})")
        panel_letter(axsEx, letter)

    axD = fig.add_subplot(slotD)  # square (equal axes): as tall as A-C together, since its cell is wider than tall
    si_off = cells_df['64Hz_offTone' + metricAnnotation + eventKey].values.astype(float)
    si_on = cells_df['64Hz_onTone' + metricAnnotation + eventKey].values.astype(float)
    plot_si_off_vs_on(axD, si_off, si_on,
                      f'Frequency Selectivity\n Laser On vs Off',
                      figLabel, 'D', f'Selectivity ({metricAnnotation}), 64 Hz: laser off vs on')
    axD.title.set_y(1.03)
    panel_letter(axD, 'D')

    apply_poster_style(fig)
    place_poster_letters(fig)
    return fig


# ==========================================
# FIGURE 3: frequency tuning depends on AM rate (laser off)
# ==========================================
def select_am_rate_examples(df):
    """
    Example neurons for the AM-rate figure, among the cells df (positions within df), using the AM-rate modulation index
    (fast - slow) / (fast + slow) of the laser-off selectivity: 'fast' the most fast-AM selective neuron, 'slow' the most slow-AM
    selective one (both preferring neurons whose tuning peak, at the rate they prefer, is inside the tested frequencies) and
    'similar' a neuron tuned about equally to both: tuning peaks inside the range and within one frequency step of each other at
    the two rates, a peak rate of at least 5 spk/s at both, ranked by the correlation of its two tuning curves minus 2 |index|.
    Missing categories are None.
    """
    mi = studyutils.modulation_index(df['4Hz_offTone' + metricAnnotation + eventKey].values.astype(float),
                                     df['64Hz_offTone' + metricAnnotation + eventKey].values.astype(float))
    mi = np.where(np.isfinite(mi), mi, np.nan)
    curves = {rate: [np.asarray(v, dtype=float) for v in df[f'{rate}Hz_offToneFiringRateEachFreq{eventKey}']] for rate in (4, 64)}
    peak = {rate: np.array([int(np.argmax(c)) for c in curves[rate]]) for rate in (4, 64)}
    inside = {rate: (peak[rate] >= 2) & (peak[rate] <= studyparams.N_FREQ - 3) for rate in (4, 64)}
    miFast, miSlow = np.where(inside[64], mi, np.nan), np.where(inside[4], mi, np.nan)
    chosen = {'fast': None, 'slow': None, 'similar': None}
    if not np.any(np.isfinite(mi)):
        return chosen
    chosen['fast'] = int(np.nanargmax(miFast if np.any(np.isfinite(miFast)) else mi))
    chosen['slow'] = int(np.nanargmin(miSlow if np.any(np.isfinite(miSlow)) else mi))
    score = np.full(len(df), -np.inf)
    for i in range(len(df)):
        c4, c64 = curves[4][i], curves[64][i]
        if not (inside[4][i] and inside[64][i] and abs(peak[4][i] - peak[64][i]) <= 1 and np.isfinite(mi[i])):
            continue
        if min(c4.max(), c64.max()) < 5 or i in (chosen['fast'], chosen['slow']):
            continue
        score[i] = np.corrcoef(c4, c64)[0, 1] - 2 * abs(mi[i])
    if np.any(np.isfinite(score)):
        chosen['similar'] = int(np.argmax(score))
    return chosen


AM_EXAMPLES = [('fast', 'Fast-AM selective'), ('slow', 'Slow-AM selective'), ('similar', 'Similar tuning')]


def draw_fig3_examples(fig, slots, df, idx, figLabel='Fig3'):
    """
    Example tuning curves (slow vs fast AM, laser off; see select_am_rate_examples), one per slot of `slots` (three gridspec slots).
    idx: the positions of df's cells in the database, for the printed cell numbers. Returns the list of axes of each example.
    """
    chosen = select_am_rate_examples(df) if len(df) > 0 else {}
    axesEach = []
    for slot, (kind, desc) in zip(slots, AM_EXAMPLES):
        pos = chosen.get(kind)
        if pos is None:
            ax = fig.add_subplot(slot)
            ax.text(0.5, 0.5, f'No example found\n({desc.lower()})', ha='center', va='center')
            ax.axis('off')
            axesEach.append([ax])
            continue
        dbRow = df.iloc[pos]
        siSlow = float(dbRow['4Hz_offTone' + metricAnnotation + eventKey])
        siFast = float(dbRow['64Hz_offTone' + metricAnnotation + eventKey])
        axs = draw_tuning_example(fig, slot, dbRow, '4Hz_off', '64Hz_off', f'SI{r"$_\text{slow}$"} = {siSlow:.1f}',
                                  f'SI{r"$_\text{fast}$"} = {siFast:.1f}', desc)
        axs[0].set_ylabel('Rate (spk/s)')  # short, so that the label fits the height of the panel
        print(f"  {figLabel} example ({desc}): cell #{idx[pos]:04d} ({dbRow.subject})")
        axesEach.append(axs)
    return axesEach


def plot_figure3(celldb, selected):
    """
    The same layout as Figure 2 (examples_and_scatter_layout). A-C: example neurons most selective for fast AM, most selective for
    slow AM, and tuned about equally to both (laser off). D: selectivity for slow vs fast AM (laser off) of the selected cells
    (hemispheres pooled; Figure 1's cell selection, see main).
    """
    statFigure = 'Fig3 (pooled)'
    df = celldb.iloc[np.nonzero(selected)[0]]
    idx = np.nonzero(selected)[0]
    fig, slotsEx, slotD = examples_and_scatter_layout()
    for axs, letter in zip(draw_fig3_examples(fig, slotsEx, df, idx, 'Fig3'), 'ABC'):
        panel_letter(axs, letter)

    # D: selectivity for slow vs fast AM across all selected neurons
    maxSI = np.nanmax(df[[f'{m}Hz_offTone' + metricAnnotation + eventKey for m in (4, 64)]].values.astype(float))
    sharedMax = 1.35 * maxSI if np.isfinite(maxSI) and maxSI > 0 else 30.0
    axD = fig.add_subplot(slotD)
    plot_si_slow_vs_fast(axD, df, 'pooled (both ACs)', max_val=sharedMax, statFigure=statFigure, statPanel='D', titleLabel='')
    axD.title.set_y(1.03)
    panel_letter(axD, 'D')

    # AM-rate modulation index against 0 (reported in the statistics table)
    stat_vs_zero(statFigure, 'D', 'pooled: AM-rate modulation index vs 0', am_rate_modulation_index(df))

    apply_poster_style(fig)
    place_poster_letters(fig)
    return fig


def plot_figure3_alt(celldb_pooled, selected_pooled, celldb_LR, selected_LR, unaffected_LR, celldb_RL, selected_RL, unaffected_RL):
    """
    Alternative Figure 3, with the hemispheres separate. A: example neurons most selective for fast AM, for slow AM, and tuned about equally to both (from the pooled
    cells, `selected_pooled`; the two examples stacked on the left). Scatters of selectivity for slow vs fast AM (laser off), R->L
    in the first column and L->R in the second: B, C for the cells significantly affected by contralateral silencing (the
    selected cells), D, E for the cells that pass all the selection criteria except linFitSig and are not significantly affected.
    """
    statFigure = 'Fig3 alt'
    groups = [('RL', celldb_RL, selected_RL, unaffected_RL), ('LR', celldb_LR, selected_LR, unaffected_LR)]  # left-recorded first
    dfPooled = celldb_pooled.iloc[np.nonzero(selected_pooled)[0]]
    fig = plt.figure(figsize=FIG3_ALT_SIZE, dpi=500)
    fig._uniformText = True  # one text size in every panel (as in figures 1-3)
    gs = gridspec.GridSpec(3, 3, hspace=0.75, wspace=0.35, height_ratios=[0.5, 1, 1], width_ratios=[0.8, 1, 1])
    gs.update(top=0.95, right=0.98)
    axSetup = fig.add_subplot(gs[0, :])  # setup graphic: left blank (added by hand); this row has no panel letter
    axSetup.axis('off')

    subGsA = gs[1:, 0].subgridspec(3, 1, hspace=1.0)  # the three examples stacked
    examplesA = draw_fig3_examples(fig, [subGsA[i] for i in range(3)], dfPooled, np.nonzero(selected_pooled)[0], 'Fig3 alt')
    panel_letter([ax for axs in examplesA for ax in axs], 'A')

    dfs = {(kind, g): cdb.iloc[np.nonzero(sel)[0]] for g, cdb, aff, un in groups
           for kind, sel in (('affected', aff), ('unaffected', un))}
    siCols = [f'{m}Hz_offTone' + metricAnnotation + eventKey for m in (4, 64)]
    maxSI = np.nanmax(np.concatenate([d[siCols].values.astype(float).ravel() for d in dfs.values() if len(d) > 0]))
    sharedMax = 1.35 * maxSI if np.isfinite(maxSI) and maxSI > 0 else 30.0  # the same axis range in all four scatters
    letters = iter('BCDE')
    for indk, (kind, kindLabel) in enumerate([('affected', 'silencing-affected'), ('unaffected', 'silencing-unaffected')]):
        for indg, (g, _, _, _) in enumerate(groups):
            letter = next(letters)
            df = dfs[(kind, g)]
            ax = fig.add_subplot(gs[1 + indk, 1 + indg])
            if len(df) > 0:
                plot_si_slow_vs_fast(ax, df, f'{HEMI_LABEL[g]}, {kind} cells', max_val=sharedMax, statFigure=statFigure,
                                     statPanel=letter, groupLabel=f'{HEMI_LABEL[g]}, {kindLabel} cells')
                stat_vs_zero(statFigure, letter, f'{HEMI_LABEL[g]}, {kind} cells: AM-rate modulation index vs 0',
                             am_rate_modulation_index(df))
            panel_letter(ax, letter)

    apply_poster_style(fig)
    place_poster_letters(fig)
    return fig


# ==========================================
# FIGURES 2 AND 3, ALTERNATIVE LAYOUT: examples around the scatter, with arrows to their neurons
# ==========================================
def fig2_examples(celldb, selected):
    """Figure 2's example neurons: list of dicts (letter, desc, row, keyA, keyB, labelA, labelB, x, y, tag) for the arrow layout."""
    selected_indices = np.nonzero(selected)[0]
    cells_df = celldb.iloc[selected_indices]
    chosen = select_tuning_change_examples(cells_df) if len(cells_df) > 0 else {}
    for kind, cell in FIG2_EXAMPLE_CELLS.items():
        if cell is not None and cell in selected_indices:
            chosen[kind] = int(np.nonzero(selected_indices == cell)[0][0])
    examples = []
    for kind, letter, desc in [('loss', 'A', 'Loss of tuning'), ('widening', 'B', 'Flattening of tuning'),
                               ('sharpening', 'C', 'Sharpening of tuning')]:
        pos = chosen.get(kind)
        if pos is None:
            continue
        r = cells_df.iloc[pos]
        x, y = float(r['64Hz_offTone' + metricAnnotation + eventKey]), float(r['64Hz_onTone' + metricAnnotation + eventKey])
        examples.append(dict(letter=letter, desc=desc, row=r, keyA='64Hz_off', keyB='64Hz_on',
                             labelA=f'SI{r"$_\text{off}$"} = {x:.1f}', labelB=f'SI{r"$_\text{on}$"} = {y:.1f}', x=x, y=y,
                             tag=f'cell #{selected_indices[pos]:04d} ({r.subject})'))
    return examples, cells_df


def fig3_examples(celldb, selected):
    """Figure 3's example neurons (see fig2_examples)."""
    idx = np.nonzero(selected)[0]
    df = celldb.iloc[idx]
    chosen = select_am_rate_examples(df) if len(df) > 0 else {}
    examples = []
    for (kind, desc), letter in zip(AM_EXAMPLES, 'ABC'):
        pos = chosen.get(kind)
        if pos is None:
            continue
        r = df.iloc[pos]
        x, y = float(r['4Hz_offTone' + metricAnnotation + eventKey]), float(r['64Hz_offTone' + metricAnnotation + eventKey])
        examples.append(dict(letter=letter, desc=desc, row=r, keyA='4Hz_off', keyB='64Hz_off',
                             labelA=f'SI{r"$_\text{slow}$"} = {x:.1f}', labelB=f'SI{r"$_\text{fast}$"} = {y:.1f}', x=x, y=y,
                             tag=f'cell #{idx[pos]:04d} ({r.subject})'))
    return examples, df


def plot_examples_with_arrows(examples, drawScatter, figLabel, arrowColors=ARROW_COLORS):
    """
    Alternative layout of Figures 2 and 3. The scatter (drawScatter(ax) draws it) in the middle, as wide as the scatter plots of
    Figure 4B and with their axis lines (MATCH_4B); the example tuning curves (examples: see fig2_examples) drawn as in Figures 2
    and 3, in four slots around it (two on each side, one left empty), assigned so that the total length of the arrows is the
    smallest; an arrow from each example to its neuron, which is highlighted in the scatter. Geometry in inches below. The upper
    left slot is always left empty (room for text or diagrams on the poster).
    """
    from itertools import permutations
    S = MATCH_4B['width'] if MATCH_4B else 6.12  # scatter width = height
    wT, gapL, gapR = ARROW_TUNING_WIDTH_IN, 2.2, 2.2  # tuning-curve plot width; gaps between the columns (labels, arrows)
    gapRows = 1.9  # between the two tuning curves of a side (title and x labels)
    hT = (S - gapRows) / 2  # tuning-curve plot height
    L, R, T, B = 1.7, 0.5, 1.7, 1.3  # margins (the saved figure is cropped to its content anyway)
    W, H = L + wT + gapL + S + gapR + wT + R, T + S + B
    fig = plt.figure(figsize=(W, H), dpi=500)
    fig._uniformText = True
    fig._sizeFactor = (np.sqrt(EXAMPLES_SCATTER_SIZE[0] * EXAMPLES_SCATTER_SIZE[1]) / REF_FIG_SIZE_IN) ** SIZE_ADJUST  # as Figs 2/3

    def slot_box(slot):
        """Position (x0, y0, w, h, in inches) of a slot: (row, column), column 1 the scatter (both rows)."""
        x0 = [L, L + wT + gapL, L + wT + gapL + S + gapR][slot[1]]
        if slot[1] == 1:
            return x0, B, S, S
        return x0, B + (hT + gapRows if slot[0] == 0 else 0), wT, hT

    def spec(slot):
        x0, y0, w, h = slot_box(slot)
        return gridspec.GridSpec(1, 1, left=x0 / W, right=(x0 + w) / W, bottom=y0 / H, top=(y0 + h) / H)[0]

    axS = fig.add_subplot(spec((0, 1)))
    drawScatter(axS)
    axS.title.set_y(1.03)
    fig.canvas.draw()
    dots = [axS.transData.transform((ex['x'], ex['y'])) for ex in examples]  # display coordinates

    slots = [(1, 0), (0, 2), (1, 2)]  # (row, column); the upper left slot (0, 0) is kept empty
    def anchor(slot):  # the inner edge (towards the scatter) of a slot, display coordinates
        x0, y0, w, h = slot_box(slot)
        return fig.dpi_scale_trans.transform((x0 + w if slot[1] == 0 else x0, y0 + h / 2))
    best = min(permutations(slots, len(examples)),
               key=lambda perm: sum(np.hypot(*(anchor(sl) - d)) for sl, d in zip(perm, dots)))

    placed = []
    for ex, slot, color in zip(examples, best, arrowColors):
        ax = draw_tuning_example(fig, spec(slot), ex['row'], ex['keyA'], ex['keyB'], ex['labelA'], ex['labelB'], ex['desc'])[0]
        ax.set_ylabel('Rate (spk/s)')
        print(f"  {figLabel} {ex['letter']} ({ex['desc']}): {ex['tag']}")
        panel_letter(ax, ex['letter'])
        axS.scatter([ex['x']], [ex['y']], s=22, facecolor=color, edgecolor='k', linewidth=0.6, zorder=30)
        placed.append((ex, slot, color, ax))
    panel_letter(axS, 'D')

    apply_poster_style(fig)
    if MATCH_4B:  # the scatter's axis lines and tick marks as in Figure 4B
        for sp in axS.spines.values():
            sp.set_linewidth(MATCH_4B['spine'])
        axS.tick_params(axis='both', which='major', length=MATCH_4B['tickLength'], width=MATCH_4B['tickWidth'])

    def draw_arrows():
        """Drawn later (fig._drawArrows), once the scale of the saved figure (fig._outputScale) is known."""
        # arrows (after the layout is final): from the side of each tuning curve that faces the scatter, outside its labels, to its
        # neuron in the scatter
        renderer = fig._get_renderer()
        obstacles = arrow_obstacles(fig, [axS] + [ax for _, _, _, ax in placed])
        for ex, slot, color, ax in placed:
            frame = ax.get_window_extent(renderer)
            gap = 0.12 * fig.dpi  # 0.12 in clear of the panel
            x = frame.x1 + gap if slot[1] == 0 else ax.get_tightbbox(renderer).x0 - gap
            target = axS.transData.transform((ex['x'], ex['y']))
            # start at the panel's nearest corner (of the whole panel, including its title and axis labels): top if the neuron is
            # above the panel, bottom if below, else the middle
            panel = ax.get_tightbbox(renderer)
            y = panel.y1 if target[1] > panel.y1 else panel.y0 if target[1] < panel.y0 else (panel.y0 + panel.y1) / 2
            draw_broken_arrow(fig, np.array([x, y]), target, obstacles, color, keepBox=axS.get_window_extent(renderer))
    fig._drawArrows = draw_arrows
    # place_poster_letters(fig)
    return fig


ARROW_DASHES = (4, 2.5)  # dash and gap lengths of the arrows (in line widths)
ARROW_BREAK_PAD_IN = 0.05  # space (inches) left between an arrow and the labels it passes through
ARROW_KEEP_TAIL_IN = 0.3  # length (inches) of shaft before the head that is only broken by the text itself, not its padding


def arrow_obstacles(fig, axesList):
    """
    Display-coordinate boxes the arrows must not be drawn over: the tick labels, axis labels, titles and other text of the given
    axes, and the shared axis labels, all padded by ARROW_BREAK_PAD_IN. (The arrows may cross the axis lines.)
    """
    fig.draw_without_rendering()  # the labels are only moved to their final positions when the figure is drawn
    renderer = fig._get_renderer()
    pad = ARROW_BREAK_PAD_IN * fig.dpi
    boxes = []
    for ax in axesList:
        texts = ax.get_xticklabels() + ax.get_yticklabels() + [ax.xaxis.label, ax.yaxis.label, ax.title] + list(ax.texts)
        boxes += [t.get_window_extent(renderer) for t in texts if t.get_visible() and t.get_text()]
    for label in getattr(fig, '_sharedYLabels', []):
        boxes.append(label.get_window_extent(renderer))
    return [bb.padded(pad) for bb in boxes]


def draw_broken_arrow(fig, start, end, obstacles, color, keepBox=None):
    """
    Dashed arrow from start to end (display coordinates), interrupted where it passes over an obstacle box (arrow_obstacles), except
    inside keepBox (e.g. the target axes frame), with a solid head at the end. Drawn as figure-level artists.
    """
    from matplotlib.lines import Line2D
    from matplotlib.patches import FancyArrowPatch
    lw = 2.5 * LINE_SCALE * size_factor(fig)
    # the saved figure is scaled by fig._outputScale with its lines kept at full width (see save_poster_figure), so the dashes and
    # the head, which go with the line width, are drawn 1 / scale larger here
    lineGrow = 1 / getattr(fig, '_outputScale', 1.0)
    headLen = 0.12 * fig.dpi * LINE_SCALE * size_factor(fig) / 2 * lineGrow  # arrowhead length (display units)
    d = end - start
    length = np.hypot(*d)
    end = end - d / length * 0.08 * fig.dpi  # stop just short of the dot
    d = end - start

    def slab_clip(bb):
        """The part (t0, t1) of the line (t in [0, 1]) inside box bb (empty if t0 >= t1)."""
        t0, t1 = 0.0, 1.0
        for p, dp, lo, hi in ((start[0], d[0], bb.x0, bb.x1), (start[1], d[1], bb.y0, bb.y1)):
            if abs(dp) < 1e-12:
                if not lo <= p <= hi:
                    return 1.0, 0.0
                continue
            a, b = (lo - p) / dp, (hi - p) / dp
            t0, t1 = max(t0, min(a, b)), min(t1, max(a, b))
        return t0, t1

    # never hide the part inside keepBox (the target axes frame), so the shaft always reaches the head
    tKeep = 1.0
    if keepBox is not None:
        k0, k1 = slab_clip(keepBox)
        if k0 < k1:
            tKeep = k0
    # ... and keep a short shaft before the head, where only the text itself (not its padding) breaks the line
    tTail = max(0.0, 1 - ARROW_KEEP_TAIL_IN * fig.dpi / np.hypot(*d))
    pad = ARROW_BREAK_PAD_IN * fig.dpi
    # parts of the line inside each obstacle box
    hidden = []
    for bb in obstacles:
        t0, t1 = slab_clip(bb)
        if min(t1, tTail, tKeep) > t0:  # padded box, before the tail
            hidden.append((t0, min(t1, tTail, tKeep)))
        t0, t1 = slab_clip(bb.padded(-pad))
        t0, t1 = max(t0, tTail), min(t1, tKeep)
        if t0 < t1:  # the text itself, in the tail
            hidden.append((t0, t1))
    visible, t = [], 0.0
    for h0, h1 in sorted(hidden):
        if h0 > t:
            visible.append((t, h0))
        t = max(t, h1)
    if t < 1:
        visible.append((t, 1.0))
    toFig = fig.transFigure.inverted().transform
    tHead = max(0.0, 1 - headLen / np.hypot(*d))
    # one fixed dash pattern along the whole shaft, laid out back from the head (so a dash always meets it); a dash running into a
    # hidden part is cut off there (slivers shorter than a quarter dash are dropped, except at the head)
    on, off = (np.array(ARROW_DASHES) * lw * lineGrow * fig.dpi / 72 / np.hypot(*d))  # dash and gap lengths in t units
    dashEnd = tHead
    while dashEnd > 0:
        for v0, v1 in visible:
            t0, t1 = max(dashEnd - on, v0, 0.0), min(dashEnd, v1, tHead)
            if t1 - t0 >= on / 4 or (dashEnd == tHead and t1 == tHead and t1 > t0):
                p0, p1 = toFig(start + t0 * d), toFig(start + t1 * d)
                fig.add_artist(Line2D([p0[0], p1[0]], [p0[1], p1[1]], transform=fig.transFigure, color=color, lw=lw,
                                      solid_capstyle='butt', zorder=40))
        dashEnd -= on + off
    if visible and visible[-1][1] >= 1:  # the head, unless the end itself is hidden
        fig.add_artist(FancyArrowPatch(toFig(start + tHead * d), toFig(end), transform=fig.transFigure, arrowstyle='-|>',
                                       color=color, lw=lw, mutation_scale=12 * LINE_SCALE * size_factor(fig) * lineGrow,
                                       shrinkA=0, shrinkB=0, zorder=40))


def plot_figure2_arrows(celldb, selected):
    """Figure 2 in the arrow layout (plot_examples_with_arrows); its statistics are those of Figure 2, so they are not recorded again."""
    examples, cells_df = fig2_examples(celldb, selected)
    nStats = len(figureStats)
    def drawScatter(ax):
        plot_si_off_vs_on(ax, cells_df['64Hz_offTone' + metricAnnotation + eventKey].values.astype(float),
                          cells_df['64Hz_onTone' + metricAnnotation + eventKey].values.astype(float),
                          'Frequency Selectivity\n Laser On vs Off', 'Fig2 arrows', 'D', 'selectivity laser off vs on')
    fig = plot_examples_with_arrows(examples, drawScatter, 'Fig2 arrows')#,arrowColors=[cp.TangoPalette[f'Plum1']for i in range(1,4)])
    del figureStats[nStats:]
    return fig


def plot_figure3_arrows(celldb, selected):
    """Figure 3 in the arrow layout (plot_examples_with_arrows); its statistics are not recorded again."""
    examples, df = fig3_examples(celldb, selected)
    nStats = len(figureStats)
    maxSI = np.nanmax(df[[f'{m}Hz_offTone' + metricAnnotation + eventKey for m in (4, 64)]].values.astype(float))
    sharedMax = 1.35 * maxSI if np.isfinite(maxSI) and maxSI > 0 else 30.0
    def drawScatter(ax):
        plot_si_slow_vs_fast(ax, df, 'pooled (both ACs)', max_val=sharedMax, statFigure='Fig3 arrows', statPanel='D', titleLabel='')
    fig = plot_examples_with_arrows(examples, drawScatter, 'Fig3 arrows')#, arrowColors=[cp.TangoPalette[f'Plum1']for i in range(1,4)])
    del figureStats[nStats:]
    return fig


# ==========================================
# METHODS: example of the laser-on vs laser-off linear fit
# ==========================================
LINFIT_FIG_WIDTH_IN = 4  # width (inches) of the saved figure, after the poster scaling (POSTER_SHRINK) it shares with Figures 2/3
LINFIT_EXAMPLE = 'Flattening of tuning'  # the Figure 2 example neuron that is shown


def plot_linear_fit_example(celldb, selected):
    """
    Methods figure: laser-on vs laser-off firing rate at each frequency (fast AM, +- SEM) of one Figure 2 example neuron
    (LINFIT_EXAMPLE), with the linear fit used to select the neurons (OLS, studyutils.fit_laser_linear_model, as in the database)
    and the 95% confidence band of the fitted line, the identity line (no laser effect), and the fitted slope and intercept with
    their 95% CIs. Drawn at the sizes of Figures 2/3 and saved scaled down with them (fig._outputScale = POSTER_SHRINK), so its text
    and lines match theirs; the plot is sized so that the saved figure is about LINFIT_FIG_WIDTH_IN wide.
    """
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    examples, _ = fig2_examples(celldb, selected)
    ex = next((e for e in examples if e['desc'] == LINFIT_EXAMPLE), None)
    if ex is None:
        print(f"  Linear-fit example: no '{LINFIT_EXAMPLE}' neuron; not made.")
        return None
    dbRow = ex['row']
    frOff = np.asarray(dbRow[f"{ex['keyA']}ToneFiringRateEachFreq{eventKey}"], dtype=float)
    frOn = np.asarray(dbRow[f"{ex['keyB']}ToneFiringRateEachFreq{eventKey}"], dtype=float)
    fit = studyutils.fit_laser_linear_model(frOff, frOn, method='ols')
    ok = np.isfinite(frOff) & np.isfinite(frOn)
    x, y = frOff[ok], frOn[ok]
    n = len(x)

    scale = POSTER_SHRINK or 1.0
    fig = plt.figure(figsize=(12, 12), dpi=500)  # the saved figure is cropped to its content
    fig._uniformText = True
    fig._sizeFactor = (np.sqrt(EXAMPLES_SCATTER_SIZE[0] * EXAMPLES_SCATTER_SIZE[1]) / REF_FIG_SIZE_IN) ** SIZE_ADJUST  # as Figs 2/3
    fig._outputScale = scale
    side = 4.0  # plot size (inches, before the scaling); adjusted below
    ax = fig.add_axes([2 / 12, 2 / 12, side / 12, side / 12])
    colorOn = figparams.colors[sessionType][ex['keyB']]

    lim = np.array([0, 1.1 * max(np.nanmax(frOff), np.nanmax(frOn))])
    xx = np.linspace(lim[0], lim[1], 200)
    # 95% confidence band of the fitted line (t-based, for the mean laser-on rate at each laser-off rate)
    resid = y - (fit['Slope'] * x + fit['Intercept'])
    s = np.sqrt(np.sum(resid ** 2) / (n - 2))
    band = stats.t.ppf(0.975, n - 2) * s * np.sqrt(1 / n + (xx - x.mean()) ** 2 / np.sum((x - x.mean()) ** 2))
    yFit = fit['Slope'] * xx + fit['Intercept']
    ax.fill_between(xx, yFit - band, yFit + band, color=colorOn, alpha=0.25, lw=0, zorder=1)
    ax.plot(lim, lim, '--', color='k', lw=1, zorder=2)
    ax.plot(xx, yFit, '-', color=colorOn, lw=1.5, zorder=3)
    ax.errorbar(frOff, frOn, xerr=get_tuning_sem(dbRow, ex['keyA']), yerr=get_tuning_sem(dbRow, ex['keyB']), fmt='o',
                color='0.35', ms=4, elinewidth=0.8, capsize=0, zorder=4)
    ax.set_xlim(lim)
    ax.set_ylim(lim)
    ax.set_aspect('equal', adjustable='box')
    ax.set_xlabel('Laser off (spk/s)')
    ax.set_ylabel('Laser on (spk/s)')
    ax.xaxis.set_major_locator(matplotlib.ticker.MaxNLocator(4, integer=True))
    ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(4, integer=True))
    ax.set_title('Example Linear Fit',pad=0.1)
    # the fitted values (95% CI) above the plot, under the title (moved up to make room, below)
    fitText = ax.text(0.5, 1.01, f"slope = {fit['Slope']:.2f} [{fit['SlopeCIlow']:.2f}, {fit['SlopeCIhigh']:.2f}]\n"
                                 f"intercept = {fit['Intercept']:.1f} [{fit['InterceptCIlow']:.1f}, {fit['InterceptCIhigh']:.1f}] spk/s",
                      transform=ax.transAxes, ha='center', va='bottom')
    ax.legend([Line2D([], [], color=colorOn, lw=1.5), Patch(color=colorOn, alpha=0.25, lw=0), Line2D([], [], color='k', ls='--', lw=1)],
              ['linear fit', '95% CI', 'y = x'], loc='lower right', frameon=False, handlelength=2)
    extraplots.boxoff(ax)
    print(f"  Linear-fit example ({ex['desc']}): {ex['tag']}; slope {fit['Slope']:.3f} [{fit['SlopeCIlow']:.3f}, "
          f"{fit['SlopeCIhigh']:.3f}], intercept {fit['Intercept']:.3f} [{fit['InterceptCIlow']:.3f}, {fit['InterceptCIhigh']:.3f}]")

    apply_poster_style(fig)
    fig.draw_without_rendering()
    textHeight = fitText.get_window_extent(fig._get_renderer()).height / fig.dpi * 72  # points
    ax.set_title(ex['desc'], pad=textHeight + 0.03 * side * 72 + 8, fontsize=ax.title.get_fontsize())
    # the plot size that makes the saved figure (cropped to the content, then scaled) LINFIT_FIG_WIDTH_IN wide
    for _ in range(6):
        fig.draw_without_rendering()
        w = fig.get_tightbbox(fig._get_renderer()).padded(FIGURE_PAD_INCHES).width * scale
        if abs(w - LINFIT_FIG_WIDTH_IN) < 0.01:
            break
        side += (LINFIT_FIG_WIDTH_IN - w) / scale
        ax.set_position([2 / 12, 2 / 12, side / 12, side / 12])
    return fig


# ==========================================
# FIGURE 4: contrahemispheric modulation differs between hemispheres (33 x 16 inch poster panel)
# ==========================================


def size_factor(fig):
    """Adjustment of the line and marker scales for the size of this figure (see REF_FIG_SIZE_IN, SIZE_ADJUST)."""
    if getattr(fig, '_sizeFactor', None) is not None:  # set by figures that copy the look of another figure size
        return fig._sizeFactor
    W, H = fig.get_size_inches()
    return (np.sqrt(W * H) / REF_FIG_SIZE_IN) ** SIZE_ADJUST


def rescale_scatter_panels(fig):
    """
    Re-scale the data of the scatter panels (axes flagged _isScatterPanel: scatter points, identity line, mean marker, rotated
    histogram) from the figure-size scaling already applied to the width-of-the-axes scaling (see SCATTER_REF_WIDTH_IN). The axes
    themselves (spines, tick marks) are left as they are, so they match the other panels of the figure. Called by
    apply_poster_style, after its scaling.
    """
    for ax in fig.axes:
        if not getattr(ax, '_isScatterPanel', False):
            continue
        widthScale = ax.get_window_extent().width / fig.dpi / SCATTER_REF_WIDTH_IN
        if not getattr(fig, '_uniformText', False):  # (figures with _uniformText: the same text size in every panel)
            ax._posterTextScale = widthScale  # the panel's text is scaled the same way (see apply_poster_style)
        m = widthScale / size_factor(fig)
        axesGroup = [ax] + list(ax.child_axes)  # the inset with the rotated histogram
        for a in axesGroup:
            for ln in a.lines:
                ln.set_linewidth(ln.get_linewidth() * m)
                ln.set_markersize(ln.get_markersize() * m)
                ln.set_markeredgewidth(ln.get_markeredgewidth() * m)
            for coll in a.collections:
                if hasattr(coll, 'set_sizes'):
                    coll.set_sizes(np.asarray(coll.get_sizes(), dtype=float) * m ** 2)
                coll.set_linewidths(np.asarray(coll.get_linewidths(), dtype=float) * m)
            for patch in a.patches:
                patch.set_linewidth(patch.get_linewidth() * m)


def apply_poster_style(fig):
    """
    Give the drawn figure its poster sizes: text by role (POSTER_TEXT_PT: tick labels, axis labels, titles, annotations such
    as p-values and legends, session notes), and line widths, tick marks, markers, scatter points and error bars
    LINE_SCALE / MARKER_SCALE (times size_factor of the figure) times their current size. Call after all panels are drawn and before the panel letters are placed.
    """
    from matplotlib.collections import LineCollection, PathCollection
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    lineScale, markerScale = LINE_SCALE * size_factor(fig), MARKER_SCALE * size_factor(fig)
    fig.canvas.draw()  # creates the tick labels and ticks so that they are scaled as well
    tickLines = {id(t) for ax in fig.axes for axis in (ax.xaxis, ax.yaxis) for t in axis.get_ticklines(minor=True) + axis.get_ticklines()}
    for ax in fig.axes:  # tick marks: set through tick_params, which also applies to ticks that are created later
        if ax.axison:
            ax.tick_params(axis='both', which='major', length=matplotlib.rcParams['xtick.major.size'] * (1+lineScale),
                           width=matplotlib.rcParams['xtick.major.width'] * (1+lineScale))
    for ln in fig.findobj(Line2D):
        if id(ln) in tickLines:
            continue
        ln.set_linewidth(ln.get_linewidth() * lineScale)
        ln.set_markersize(ln.get_markersize() * markerScale)
        ln.set_markeredgewidth(ln.get_markeredgewidth() * lineScale)
    for patch in fig.findobj(Patch):  # spines, bars, histogram bars, legend handles
        patch.set_linewidth(patch.get_linewidth() * lineScale)
    for ax in fig.axes:  # axis lines as thick as the tick marks
        if ax.axison:
            for sp in ax.spines.values():
                sp.set_linewidth(matplotlib.rcParams['xtick.major.width'] * (1+lineScale))
    for coll in fig.findobj(PathCollection):  # scatter points
        coll.set_sizes(np.asarray(coll.get_sizes(), dtype=float) * markerScale ** 2)
        coll.set_linewidths(np.asarray(coll.get_linewidths(), dtype=float) * lineScale)
    for coll in fig.findobj(LineCollection):  # error-bar stems
        coll.set_linewidths(np.asarray(coll.get_linewidths(), dtype=float) * lineScale)
    rescale_scatter_panels(fig)
    size_bootstrap_densities(fig)
    pt = POSTER_TEXT_PT
    for ax in fig.axes:
        k = getattr(ax, '_posterTextScale', 1.0)  # scatter panels: text scaled with the width of the axes, like their markers
        for t in ax.get_xticklabels(which='both') + ax.get_yticklabels(which='both'):
            t.set_fontsize(pt['tick'] * k)
        for t in (ax.xaxis.label, ax.yaxis.label):
            t.set_fontsize(pt['label'] * k)
        ax.tick_params(axis='both', which='major', pad=ax.xaxis.get_major_ticks()[0].get_pad() + TICK_LABEL_PAD_PT) \
            if ax.get_visible() and ax.axison and ax.xaxis.get_major_ticks() else None
        ax.xaxis.labelpad += AXIS_LABEL_PAD_PT
        ax.yaxis.labelpad += AXIS_LABEL_PAD_PT
        for t in (ax.title, ax._left_title, ax._right_title):
            t.set_fontsize((pt['note'] if t.get_text().startswith('One color') else pt['title']) * k)
        for t in ax.texts:
            text = t.get_text()
            if getattr(t, '_isSig', False):  # significance labels (sig_text)
                size = pt['sig'] * (SIG_STAR_SCALE if getattr(t, '_isStar', False) else 1)
            else:
                size = pt['title'] if getattr(t, '_posterTitle', False) else \
                    pt['note'] if text.startswith('One color') else pt['annot']
            t.set_fontsize(size * k)
            if getattr(t, '_isStar', False):  # lower the asterisk so that it sits as close above the bracket as the 'n.s.' text
                from matplotlib.transforms import ScaledTranslation
                t.set_transform(t.get_transform() + ScaledTranslation(0, -STAR_DROP_EM * t.get_fontsize() / 72, fig.dpi_scale_trans))
        if ax.get_legend() is not None:
            for t in ax.get_legend().get_texts():
                t.set_fontsize(pt['annot'] * k)
    for label in getattr(fig, '_sharedYLabels', []):
        label.set_fontsize(pt['label'])
    position_shared_ylabels(fig)


GROUP_LABEL_Y = -0.2  # height (axes fraction, below the tick labels) of the group labels under the axes in Figure 4C-E


def add_group_label(ax, x, text, transform=None):
    """A group label under the axes (below the tick labels), at the poster title size; x in data units unless transform is given."""
    t = ax.text(x, GROUP_LABEL_Y, text, transform=transform if transform is not None else ax.get_xaxis_transform(),
                ha='center', va='top', fontsize=fontSizeLabels - 3)
    t._posterTitle = True
    return t


def plot_figure4(celldb_LR, selected_LR, celldb_RL, selected_RL, scaleB=None):
    """
    Figure 4 (poster panel FIG4_SIZE). Rows 1-2 of the page (R->L, L->R): A at the left (setup graphics of the two groups, stacked) and, to its
    right, B (selectivity with / without silencing; one scatter per hemisphere and AM rate, in a 2 x 2 grid). Row 3, side by side:
    C (MI for slow vs fast AM, per-session means), D (MI of the two hemispheres at each AM rate; estimation plot) and E (fast -
    slow MI, paired; estimation plot).
    scaleB: panel B is saved scaled down by this factor (around its top-left corner; lines at full width, see
    save_poster_figure), the rest of the figure unchanged.
    """
    fig = plt.figure(figsize=FIG4_SIZE, dpi=500)
    fig._uniformText = True  # one text size in every panel (as in figures 1-3)
    # Rows 1-2: A and B (in the top row of the master grid); row 3: C, D and E. The width ratios are those of C, D, E.
    gs = gridspec.GridSpec(2, 3, hspace=0.3, wspace=0.68, height_ratios=[16.2, 4.2], width_ratios=[10.5, 8.5, 4.0])
    gs.update(top=0.91, bottom=0.077, left=0.12, right=0.923)  # left: room for C's y-label
    # fig.suptitle('Laser modulation of frequency tuning: slow vs fast AM, R->L vs L->R', fontsize=fontSizeLabels + 2)

    groups = [('RL', celldb_RL, selected_RL), ('LR', celldb_LR, selected_LR)]  # left-recorded first
    dfEachGroup = {g: cdb.iloc[np.nonzero(sel)[0]] for g, cdb, sel in groups}
    hemiColors = [HEMI_COLORS[HEMI_LABEL[g]] for g, _, _ in groups]

    # Top row: A, B 
    subGsTop = gs[0, :].subgridspec(1, 2, wspace=0.2, width_ratios=[1, 4])
    subGsA = subGsTop[0, 0].subgridspec(2, 1, hspace=0.12)
    axesA = []
    for row, group in enumerate(['RL', 'LR']):  # panel A: the setup of the two groups, one above the other
        axesA.append(fig.add_subplot(subGsA[row]))
        show_graphic(axesA[-1], SETUP_GRAPHIC[group+'_fig4'], f'{HEMI_LABEL[group]}\n(n = {len(dfEachGroup[group])} units)')
    panel_letter(axesA, 'A')


    # Panel B: selectivity with / without silencing; rows: hemisphere, columns: AM rate (equal axes, so squares)
    gsB = subGsTop[0, 1].subgridspec(2, 2, wspace=0.06, hspace=0.06)
    # the same x / y range in all four scatters, so they can be compared
    siAll = np.concatenate([dfEachGroup[g][f'{m}Hz_{c}Tone' + metricAnnotation + eventKey].values.astype(float)
                            for g, _, _ in groups for m in (4, 64) for c in ('off', 'on')])
    maxSI = np.nanmax(siAll) if np.any(np.isfinite(siAll)) else np.nan
    sharedMaxB = 1.35 * maxSI if np.isfinite(maxSI) and maxSI > 0 else None
    axesB = []
    for indg, (g, _, _) in enumerate(groups):
        df = dfEachGroup[g]
        for indm, mod in enumerate((4, 64)):
            ax = fig.add_subplot(gsB[indg, indm])
            axesB.append(ax)
            if len(df) == 0:
                ax.axis('off')
                continue
            # silencing reduces selectivity, so the one-sided test checks off > on
            plot_si_off_vs_on(ax, df[f'{mod}Hz_offTone' + metricAnnotation + eventKey],
                              df[f'{mod}Hz_onTone' + metricAnnotation + eventKey],
                              'Slow AM' if mod == 4 else 'Fast AM', 'Fig4', 'B',
                              f'{HEMI_LABEL[g]} {mod} Hz: selectivity ({metricAnnotation}) laser off vs on',
                              alternative='greater', shortLabels=True, max_val=sharedMaxB,color=HEMI_COLORS[HEMI_LABEL[g]])
            if indm == 1:
                ax.set_yticklabels([])
            if indg == 0:
                ax.set_xticklabels([])
            else:
                ax.set_title('')
    # one x-label and one y-label for the four scatters
    labelledB = [ax for ax in axesB if ax.axison]
    if labelledB:
        xLabelB, yLabelB = labelledB[0].get_xlabel(), labelledB[0].get_ylabel()
        for ax in labelledB:
            ax.set_xlabel('')
            ax.set_ylabel('')
        sharedLabelsB = [add_shared_xlabel(fig, labelledB, xLabelB), add_shared_ylabel(fig, labelledB, yLabelB)]
    else:
        sharedLabelsB = []
    panel_letter(axesB, 'B')
    if scaleB and scaleB != 1:  # the SVG groups of panel B (its axes, with their insets, and its shared labels)
        gids = []
        for i, artist in enumerate(axesB + sharedLabelsB):
            artist.set_gid(f'panel4B_{i}')
            gids.append(f'panel4B_{i}')
        fig._scaledPanel = dict(letter='B', axes=axesB, k=scaleB, gids=gids)

    # Panel C: MI for slow vs fast AM, one session-mean slopegraph per hemisphere (shared y axis)
    subGsC = gs[1, 0].subgridspec(1, 2, wspace=0.28)
    pairedEachGroup, axC = {}, []
    for indg, (g, _, _) in enumerate(groups):
        ax = fig.add_subplot(subGsC[0, indg], sharey=axC[0] if axC else None)
        axC.append(ax)
        pairedEachGroup.update(plot_paired_imi(ax, [(HEMI_LABEL[g], dfEachGroup[g])]))
        ax.set_title(session_note_text([get_session_info(dfEachGroup[g])]), fontsize=fontSizeLabels - 12, 
                     pad=18, color = '0.25')  # note above
        add_group_label(ax, 0.5, HEMI_LABEL[g], transform=ax.transAxes)  # group title below
        if indg > 0:
            ax.set_ylabel('')
            ax.tick_params(labelleft=False)
    brackets = [(ax_, ax_._pairedBracket) for ax_ in axC if hasattr(ax_, '_pairedBracket')]
    if brackets:  # the y axis is shared between hemispheres: add headroom once, then bracket each slopegraph
        yLoC, yHiC = axC[0].get_ylim()
        rngC = yHiC - yLoC
        axC[0].set_ylim(yLoC, yHiC + 0.15 * rngC)
        for ax_, (x1, x2, pvalC) in brackets:
            annotate_bracket(ax_, x1, x2, yHiC + 0.03 * rngC, pvalC, 0.02 * rngC)
    add_session_legend(axC[0], anchor=(1.05, -0.35))  # one legend for both slopegraphs, centered between them
    panel_letter(axC, 'C')

    # Panels D & E: estimation plots. D: all four groups on the same axes, a bracket for each R->L vs L->R comparison;
    # E: the paired AM-rate effect (fast - slow MI, per neuron) of the two hemispheres on the same axes
    axD = fig.add_subplot(gs[1, 1])
    valuesD, positionsD, colorsD, labelsD, compsD = [], [], [], [], []
    for indm, mod in enumerate((4, 64)):
        imiEach = [dfEachGroup[g][f'{mod}Hz_ToneLaserModulation{eventKey}'].values.astype(float) for g, _, _ in groups]
        pval = stat_two_groups('Fig4', 'D', f'MI {mod} Hz: {HEMI_LABEL["RL"]} vs {HEMI_LABEL["LR"]}',
                               imiEach[0], imiEach[1], alternative='greater' if mod == 64 else 'less')
        for indg, (g, _, _) in enumerate(groups):
            valuesD.append(imiEach[indg])
            positionsD.append(3 * indm + indg)
            colorsD.append(hemiColors[indg])
            labelsD.append(HEMI_LABEL[g])
        compsD.append((len(valuesD) - 2, len(valuesD) - 1, pval))
    draw_difference_axis(axD, valuesD, colorsD, labelsD, 'MI (a.u.)\n(median, 95% CI)', positions=positionsD)
    for indm, rateLabel in enumerate(('Slow', 'Fast')):  # AM rate under each pair of hemispheres, as the group labels in C
        add_group_label(axD, np.mean(positionsD[2 * indm:2 * indm + 2]), rateLabel)
    axD.axhline(0, color='r', ls='--', lw=1.2, zorder=0)
    yLoD, yHiD = axD.get_ylim()
    rngD = yHiD - yLoD
    axD.set_ylim(yLoD, yHiD + 0.2 * rngD)
    for i1, i2, pval in compsD:
        annotate_bracket(axD, positionsD[i1], positionsD[i2], yHiD + 0.04 * rngD, pval, 0.02 * rngD)
    # every other tick of the default (steps of 0.05), so the labels need only two decimals
    step = 2 * np.diff(axD.get_yticks()[:2])[0]
    axD.yaxis.set_major_locator(matplotlib.ticker.MultipleLocator(step))
    axD.yaxis.set_major_formatter(matplotlib.ticker.FormatStrFormatter('%.2f'))
    
    panel_letter(axD, 'D')

    imiDiff = [pairedEachGroup[HEMI_LABEL[g]][1] - pairedEachGroup[HEMI_LABEL[g]][0] for g, _, _ in groups]
    axE = fig.add_subplot(gs[1, 2])
    pval = stat_two_groups('Fig4', 'E', f'MI 64 Hz - MI 4 Hz: {HEMI_LABEL["RL"]} vs {HEMI_LABEL["LR"]}',
                           imiDiff[0], imiDiff[1], alternative='greater')
    draw_difference_axis(axE, imiDiff, hemiColors,
                         [HEMI_LABEL[g] for g, _, _ in groups],
                         'MI$_{\\mathrm{Fast}}$ - MI$_{\\mathrm{Slow}}$\n(median, 95% CI)')
    yLoE, yHiE = axE.get_ylim()
    axE.set_ylim(yLoE, yHiE + 0.2 * (yHiE - yLoE))
    annotate_bracket(axE, 0, 1, yHiE + 0.04 * (yHiE - yLoE), pval, 0.02 * (yHiE - yLoE))
    # add_group_label(axE, 0.5, 'Fast - Slow', transform=axE.transAxes)
    panel_letter(axE, 'E')

    apply_poster_style(fig)
    place_poster_letters(fig)
    return fig


# ==========================================
# EQUATIONS (for the poster text): the indices used in the figures, rendered as SVG
# ==========================================
EQUATION_PT = POSTER_TEXT_PT['label']  # font size (pt) of the rendered equations
EQUATION_DENOM_GAP_PT = 6  # extra space (pt) between each fraction bar and its denominator
EQUATIONS = {  # file name (OUT_DIR/equations/<name>.svg): mathtext
    # Figure 1: laser modulation of the firing rate (studyutils.modulation_index(off, on))
    'equation_fig1_MI': r'MI = $\dfrac{\mathrm{FR}_{\mathrm{on}} - \mathrm{FR}_{\mathrm{off}}}'
                        +r'{\mathrm{FR}_{\mathrm{on}} + \mathrm{FR}_{\mathrm{off}}}$',
    # Figure 2: frequency selectivity, the Fano factor of the tuning curve (metricAnnotation)
    'equation_fig2_SI': r'SI = $\dfrac{\sigma_{\mathrm{Tuning\ curve}}^{2}}{\mu_{\mathrm{Tuning\ curve}}}$',
    # 'equation_fig2_SI': r'SI = $\dfrac{\mathrm{Var[Tuning\ curve]}}{\mathrm{E[Tuning\ curve]}}$',
    # Figure 4: laser modulation of the selectivity
    'equation_fig4_MI': r'MI = $\dfrac{\mathrm{SI}_{\mathrm{on}} - \mathrm{SI}_{\mathrm{off}}}'
                        +r'{\mathrm{SI}_{\mathrm{on}} + \mathrm{SI}_{\mathrm{off}}}$',
}

EQUATION_SCRIPT_SCALE = {'equation_fig1_MI':0.55,
                         'equation_fig2_SI':0.55,
                         'equation_fig4_MI':0.55}  # size of sub- / superscripts relative to the text they belong to (matplotlib's default: 0.7)

def save_equation_svgs():
    """
    Save each equation of EQUATIONS as its own SVG (cropped to the equation, transparent), in the poster font (Helvetica, with
    STIX sans for the Greek letters if Helvetica lacks them). The characters are saved as text (as in the figures, svg.fonttype
    'none': each one placed on its own), the fraction bars as lines. The denominators are then moved down by EQUATION_DENOM_GAP_PT
    (mathtext sets them very close to the bar) and the page is made that much taller. Sub- / superscripts are set
    EQUATION_SCRIPT_SCALE times the size of their base (mathtext's shrink factor, changed while the equations are drawn).
    """
    import matplotlib._mathtext as mathtextInternals
    from matplotlib.mathtext import MathTextParser
    outDir = os.path.join(OUT_DIR, 'equations')
    os.makedirs(outDir, exist_ok=True)
    rc = {'svg.fonttype': 'none', 'mathtext.fontset': 'custom', 'mathtext.rm': 'Helvetica', 'mathtext.it': 'Helvetica:italic',
          'mathtext.bf': 'Helvetica:bold', 'mathtext.sf': 'Helvetica', 'mathtext.fallback': 'stixsans'}
    defaultShrink = mathtextInternals.SHRINK_FACTOR
    
    MathTextParser._parse_cached.cache_clear()  # (parsed text is cached with the old factor otherwise)
    try:
        with matplotlib.rc_context(rc):
            for name, tex in EQUATIONS.items():
                mathtextInternals.SHRINK_FACTOR = EQUATION_SCRIPT_SCALE[name]
                fig = plt.figure(figsize=(6, 2))
                fig.text(0.5, 0.5, tex, fontsize=EQUATION_PT, ha='center', va='center')
                svgPath = os.path.join(outDir, name + '.svg')
                fig.savefig(svgPath, bbox_inches='tight', pad_inches=0.05, transparent=True)
                plt.close(fig)
                if EQUATION_DENOM_GAP_PT:
                    lower_denominators(svgPath, EQUATION_DENOM_GAP_PT)
    finally:
        mathtextInternals.SHRINK_FACTOR = defaultShrink
        MathTextParser._parse_cached.cache_clear()
    print(f"  Equations saved in {outDir}: {', '.join(EQUATIONS)}")


def lower_denominators(svgPath, gap):
    """
    In a mathtext SVG saved with svg.fonttype 'none', move the characters below each fraction bar (<rect>; those within its width
    and below it, in the same group) down by gap (SVG units: pt), and make the page that much taller.
    """
    text = open(svgPath, encoding='utf-8').read()
    bars = [tuple(float(v) for v in m.groups()) for m in
            re.finditer(r'<rect x="([-\d.]+)" y="([-\d.]+)" width="([-\d.]+)" height="([-\d.]+)"', text)]

    def shift(m):
        x, y = float(m.group(1)), float(m.group(2))
        if any(bx - 0.5 <= x <= bx + bw and y > by + bh for bx, by, bw, bh in bars):
            y += gap
        return f'<tspan x="{m.group(1)}" y="{y:g}"'
    text = re.sub(r'<tspan x="([-\d.e]+)" y="([-\d.e]+)"', shift, text)
    root = re.search(r'<svg\b[^>]*>', text)
    tag = re.sub(r'height="([\d.]+)pt"', lambda m: f'height="{float(m.group(1)) + gap:g}pt"', root.group(0), count=1)
    tag = re.sub(r'viewBox="([-\d.]+) ([-\d.]+) ([-\d.]+) ([-\d.]+)"',
                 lambda m: f'viewBox="{m.group(1)} {m.group(2)} {m.group(3)} {float(m.group(4)) + gap:g}"', tag, count=1)
    open(svgPath, 'w', encoding='utf-8').write(text[:root.start()] + tag + text[root.end():])


def main():
    reset_figure_stats()
    print(f"Loading implant databases ({sessionType})...")
    celldb_LR = load_implant_data('LR')
    celldb_RL = load_implant_data('RL')
    if celldb_LR.empty and celldb_RL.empty:
        raise SystemExit(f'No data loaded for {sessionType}.')
    celldb_pooled = pd.concat([celldb_LR, celldb_RL], ignore_index=True)

    selFig1 = np.concatenate([get_selected_cells(celldb_LR, FIG1_SELECTION_METRICS),
                              get_selected_cells(celldb_RL, FIG1_SELECTION_METRICS)])
    selLR = get_selected_cells(celldb_LR, DEFAULT_SELECTION_METRICS)
    selRL = get_selected_cells(celldb_RL, DEFAULT_SELECTION_METRICS)
    selPooled = np.concatenate([selLR, selRL])
    # Alternative figure 3: also the cells that pass every criterion except linFitSig and are not significantly affected
    withoutLinFit = [m for m in DEFAULT_SELECTION_METRICS if m != 'linFitSig']
    unLR, unRL = [get_selected_cells(db, withoutLinFit) & ~get_selected_cells(db, ['linFitSig'])
                  for db in (celldb_LR, celldb_RL)]
    print(f"Selected cells: Figure 1 and 3 {int(selFig1.sum())}, Figures 2, 4 {int(selPooled.sum())} "
          f"(L->R {int(selLR.sum())}, R->L {int(selRL.sum())}); figure 3 alt: {int(unLR.sum())} L->R and {int(unRL.sum())} "
          f"R->L unaffected cells.")

    global MATCH_4B
    if (SAVE_PANEL_SVGS and MATCH_4B_PANELS) or MAKE_ARROW_FIGURES:  # look of the 4B scatters (a throwaway Figure 4; stats dropped)
        nStats = len(figureStats)
        fig4 = plot_figure4(celldb_LR, selLR, celldb_RL, selRL)
        scatters = [ax for ax in fig4.axes if getattr(ax, '_isScatterPanel', False)]
        if scatters:
            ax4 = scatters[0]
            tick = ax4.xaxis.get_major_ticks()[0].tick1line
            MATCH_4B = dict(width=ax4.get_window_extent(fig4._get_renderer()).width / fig4.dpi,
                            spine=ax4.spines['left'].get_linewidth(), tickLength=tick.get_markersize(),
                            tickWidth=tick.get_markeredgewidth())
        del figureStats[nStats:]
        plt.close(fig4)

    # the arrow figures first: their width sets the scaling of the arrow figures, panel 4B and the match4B panels (POSTER_SHRINK)
    global POSTER_SHRINK
    arrowFigs = {}
    if MAKE_ARROW_FIGURES:
        arrowFigs = {'figure2_poster_arrows': plot_figure2_arrows(celldb_pooled, selPooled),
                     'figure3_poster_arrows': plot_figure3_arrows(celldb_pooled, selFig1)}
        if ARROW_FIG_WIDTH_IN:
            widths = [f.get_tightbbox(f._get_renderer()).padded(FIGURE_PAD_INCHES).width for f in arrowFigs.values()]
            POSTER_SHRINK = ARROW_FIG_WIDTH_IN / max(widths)
            print(f"  Arrow figures {', '.join(f'{w:.2f}' for w in widths)} in wide: scaled {POSTER_SHRINK:.3f}x "
                  f"(also panel 4B and the match4B panels)")
        for fig in arrowFigs.values():
            fig._outputScale = POSTER_SHRINK
            fig._drawArrows()

    save_poster_figure(plot_figure1(celldb_pooled, selFig1, fig2Selected=selPooled), 'figure1_poster')
    save_poster_figure(plot_figure2(celldb_pooled, selPooled), 'figure2_poster')
    save_poster_figure(plot_figure3(celldb_pooled, selFig1), 'figure3_poster')
    for name, fig in arrowFigs.items():
        save_poster_figure(fig, name)
    save_poster_figure(plot_figure3_alt(celldb_pooled, selPooled, celldb_LR, selLR, unLR, celldb_RL, selRL, unRL), 'figure3_poster_alt')
    save_poster_figure(plot_figure4(celldb_LR, selLR, celldb_RL, selRL, scaleB=POSTER_SHRINK), 'figure4_poster', exactSize=True)
    figLinFit = plot_linear_fit_example(celldb_pooled, selPooled)
    if figLinFit is not None:
        save_poster_figure(figLinFit, 'methods_linear_fit_example')
    save_equation_svgs()
    save_figure_stats(OUT_DIR)
    print(f"Poster figures saved in {OUT_DIR}")


if __name__ == '__main__':
    main()
