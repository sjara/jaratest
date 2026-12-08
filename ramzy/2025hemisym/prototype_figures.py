"""
prototype_figures.py
Generates the 4 main figures for the 2025hemisym paper.
Figures are output as PDFs in the study's figures directory.
"""

from scipy import special
import os
import sys
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.gridspec as gridspec
from matplotlib.ticker import PercentFormatter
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
import figparams

# Fix chained assignment warning
pd.set_option('mode.chained_assignment', None)

# Output directory config
outputDir = os.path.join(settings.FIGURES_DATA_PATH, studyparams.STUDY_NAME, 'paper_prototypes')
if not os.path.exists(outputDir):
    os.makedirs(outputDir)

# Default parameter configurations
sessionType = 'optoTuningAMtone'
eventKey = 'Evoked'
metricAnnotation = 'FanoFactor' 
RECALCULATE_LASER_FITS = False  # True to recompute the laser linear fits even if already in the database or cache
LASER_FIT_METHODS = ['ols']  # Add 'deming' to also fit (and plot) the errors-in-variables version (slow: bootstrap)
LASER_FIT_CACHE_DIR = os.path.join(settings.DATABASE_PATH, studyparams.STUDY_NAME, 'laserfit_cache')
USE_SYMLOG_SCALE = True  # Set to True to use symlog scale, False for linear scale 

# Configure font sizes from figparams
fontSizeLabels = figparams.fontSizeLabels
fontSizeTicks = figparams.fontSizeTicks
fontSizePanel = figparams.fontSizePanel


# Group labels follow [inactivated hemisphere]->[recorded hemisphere]
# (LR: inactivate left, record right; RL: inactivate right, record left)
HEMI_LABEL = {'LR': 'L->R', 'RL': 'R->L'}
HEMI_COLORS = {'R->L': cp.TangoPalette['SkyBlue2'], 'L->R': cp.TangoPalette['ScarletRed1']}

DEFAULT_PSTH_SMOOTH_WIN_SIZE = 11  # Default Hanning window size in bins (10ms per bin -> 110ms window)
# Selection criteria applied to the cells shown in the figures (see get_selected_cells for options)
DEFAULT_SELECTION_METRICS = ['responsive','linFitSig','steady']

FIG1_SELECTION_METRICS = ['responsive','steady']

# Selection criteria for the supplemental figure 1 (RS / FS pages add their cell-type criterion on top of these)
SUPP_SELECTION_METRICS = ['steady']
 
def format_sig(pval):
    """Conventional asterisk notation for annotating figures: * p<0.05, ** p<0.01, *** p<0.001, n.s. otherwise."""
    if pval is None or np.isnan(pval):
        return 'n.a.'
    return '***' if pval < 1e-3 else '**' if pval < 1e-2 else '*' if pval < 0.05 else 'n.s.'


def sig_text(ax, x, y, pval, size=None, **kw):
    """Annotate a significance label (stars or n.s.) at (x, y); stars are drawn larger than the 'n.s.' text."""
    label = format_sig(pval)
    base = size or (fontSizeTicks - 1)
    kw.setdefault('ha', 'center')
    return ax.text(x, y, label, fontsize=base + 4 if label.startswith('*') else base - 1, **kw)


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


# ==========================================
# Statistics registry: every comparison drawn in the figures goes through these helpers, which run the
# test, record it (with effect size) in figureStats, and return the p-value for annotating the plot.
# ==========================================
figureStats = []


tuningFreqStats = []  # per-frequency tests drawn as asterisks on tuning curves (written to their own CSV)


def reset_figure_stats():
    figureStats.clear()
    tuningFreqStats.clear()


def _record_stat(figure, panel, comparison, test, n, pval, statistic=np.nan, effect=np.nan,
                 effectName='', medianDiff=np.nan, alternative='two-sided'):
    if RECORD_STATS:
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
    if tuningFreqStats:
        pd.DataFrame(tuningFreqStats).to_csv(os.path.join(output_dir, 'tuning_frequency_tests.csv'), index=False)
    with pd.option_context('display.max_rows', None, 'display.max_colwidth', 60, 'display.width', 250):
        print(f"\n--- Figure statistics (Holm correction within each figure) ---")
        print(df[['figure', 'panel', 'comparison', 'test', 'n', 'p', 'pHolm', 'effect', 'medianDiff']]
              .to_string(index=False, float_format=lambda v: f'{v:.3g}'))
    return df


def draw_rotated_difference_histogram(ax, off_data, on_data, max_val,nbins=25):
    import numpy as np
    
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
        
        ax_inset.fill([x1, x2, x3, x4], [y1, y2, y3, y4], color=figparams.colors[sessionType]['off'], alpha=0.65, 
                            edgecolor=figparams.colors[sessionType]['on'], lw=0.5, zorder=-20, clip_on=False)
        
    # Draw baseline perpendicular to the diagonal
    d_min = bin_edges[0]
    d_max = bin_edges[-1]
    # ax_inset.plot([u0 + d_min / np.sqrt(2), u0 + d_max / np.sqrt(2)], 
    #               [u0 - d_min / np.sqrt(2), u0 - d_max / np.sqrt(2)], 
    #               color='k', lw=0.5, clip_on=False)


def lifetime_sparseness(r):
    """
    Computes lifetime sparseness for a 1D array of responses (firing rates across octaves).
    S = [1 - (sum(r_i)/N)^2 / (sum(r_i^2)/N)] / (1 - 1/N)
    Returns value in range [0, 1].
    """
    r = np.array(r, dtype=float)
    r = np.maximum(r, 0)  # Rectify negative rates
    N = len(r)
    if N <= 1 or np.sum(r) == 0:
        return 0.0
    sum_r = np.sum(r)
    sum_r2 = np.sum(r**2)
    if sum_r2 == 0:
        return 0.0
    mean_sq = (sum_r / N) ** 2
    sq_mean = sum_r2 / N
    sparseness = (1.0 - (mean_sq / sq_mean)) / (1.0 - 1.0 / N)
    return float(sparseness)

def load_implant_data(implant):
    """
    Loads and processes cell database for a specific implant group (e.g., 'LR' or 'RL').
    Matches the processing pipeline in figure_sessions_comparison.py.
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
    nCells = len(celldbThisImplant)
    
    # Calculate cell depths
    celldbThisImplant['cellDepth'] = studyutils.get_cell_depths(celldbThisImplant)
    
    # Compute Octave Firing Rates & Lifetime Sparseness
    reagents = studyparams.REAGENTS[sessionType]
    for reagent in reagents:
        for tKey in studyparams.EVENT_KEYS:
            octaveFRs = []
            for indcell, (indrow, dbRow) in enumerate(celldbThisImplant.iterrows()):
                bestFreqInd = np.argmax(dbRow[reagent+'ToneFiringRateEachFreq'+tKey])
                if bestFreqInd < studyparams.N_FREQ // 2:
                    octaveFRs.append(dbRow[reagent+'ToneFiringRateEachFreq'+tKey][bestFreqInd : studyparams.N_FREQ//2 + bestFreqInd])
                else:
                    octaveFRs.append(dbRow[reagent+'ToneFiringRateEachFreq'+tKey][bestFreqInd - studyparams.N_FREQ//2 + 1 : bestFreqInd + 1][::-1])
            celldbThisImplant[reagent+'ToneFiringRateEachOctave'+tKey] = octaveFRs
            
            # Compute Lifetime Sparseness
            celldbThisImplant[reagent+'ToneLifetimeSparseness'+tKey] = np.array([
                lifetime_sparseness(fr_oct) for fr_oct in octaveFRs
            ])

    # Find and assign best time range (BTR) metrics if requested
    if eventKey == "BTR":
        bestKeys = studyutils.find_best_time_keys(celldbThisImplant, studyparams.TIME_KEY_METRIC, ['Onset','Sustained','Interim','Evoked','Offset'], sessionType=sessionType)
        for indr, reagent in enumerate(studyparams.REAGENTS[sessionType]):
            celldbThisImplant[reagent+'BestTimeRange'] = bestKeys[indr]
            for metric in studyparams.METRICS[6:]:
                BTRs = []
                for indc, dbRow in celldbThisImplant.iterrows():
                    tKey = dbRow[reagent+'BestTimeRange']
                    BTRs.append(dbRow[reagent+'Tone'+metric+tKey])
                celldbThisImplant[reagent+'Tone'+metric+'BTR'] = BTRs

    if metricAnnotation == "ClusteringIndexNorm":
        # Compute ClusteringIndexNorm (η² = 1 - 1/CI²) on the fly from ClusteringIndex
        for reagent in reagents:
            for tKey in studyparams.EVENT_KEYS:
                ci_col = reagent + 'ToneClusteringIndex' + tKey
                norm_col = reagent + 'ToneClusteringIndexNorm' + tKey
                if ci_col in celldbThisImplant.columns:
                    ci_vals = celldbThisImplant[ci_col].astype(float)
                    celldbThisImplant[norm_col] = (1 - 1 / ci_vals)

    # Add Modulation Index (laser vs non-laser) for each rate using LifetimeSparseness
    for mod in studyparams.SESSION_MODRATES[sessionType]:
        thisMetricoff = celldbThisImplant[f'{mod}Hz_offTone' + metricAnnotation + eventKey]
        thisMetricon = celldbThisImplant[f'{mod}Hz_onTone' + metricAnnotation + eventKey]
        celldbThisImplant[f'{mod}Hz_ToneLaserModulation'+eventKey] = studyutils.modulation_index(thisMetricoff, thisMetricon)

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





def get_selected_cells(celldb,metrics=None):
    """
    Applies standard filters: responsive, high firing, baseline-steady, and selective.
    """
    if celldb.empty:
        return np.array([], dtype=bool)

    selectionMetrics = {}    
    selectionMetrics['selective'] = studyutils.find_freq_selective(celldb, minR2=studyparams.MIN_PVAL, sessionType=sessionType)
    
    selectionMetrics['highFiring'] = np.ones(len(celldb), dtype=bool)
    selectionMetrics['lasMod'] = np.ones(len(celldb),dtype=bool)
    for reagent in studyparams.REAGENTS[sessionType]:
        baselineFiringRate = celldb[reagent+'ToneBaselineFiringRate']
        selectionMetrics['highFiring'] &= (celldb[reagent+'ToneFiringRateBestFreq'+eventKey] >= studyparams.FR_THRESHOLD) | (baselineFiringRate >= studyparams.FR_THRESHOLD)
    
    for mod in [4,64]:    
        selectionMetrics['lasMod'] &= (celldb[f'{mod}Hz_onToneLaserPval'] < studyparams.MIN_PVAL)

    selectionMetrics['responsive'] = studyutils.find_tone_responsive_cells(celldb, eventKey, frThreshold=studyparams.FR_THRESHOLD, allreagents=True, sessionType=sessionType)
    selectionMetrics['tuningCorrelated'] = studyutils.find_tuning_correlated_cells(celldb, eventKey, sessionType=sessionType)
    selectionMetrics['steady'] = studyutils.find_steady_cells(celldb, ['BaselineFiringRate'], studyparams.MAX_CHANGE_FACTOR, sessionType=sessionType)
    selectionMetrics['RScell'] = studyutils.find_RS_cells(celldb)
    selectionMetrics['FScell'] = studyutils.find_FS_cells(celldb)
    selectionMetrics['linFitSig'] = studyutils.find_laser_linfit_sig_cells(celldb, eventKey, kinds=('Gain','Offset'))

    selectedCells = np.ones(len(celldb), dtype=bool)
    if metrics is None:
        metrics = [i for i in selectionMetrics.keys()]

    for metric in metrics:
        if metric in selectionMetrics:
            selectedCells &= selectionMetrics[metric]
        else:
            print(f'Metric {metric} is not in selectionMetrics')
    return selectedCells 


def laser_effect_summary(mi, is_sig):
    """Text with % of neurons significantly decreased / increased / unchanged by the laser."""
    mi = np.asarray(mi, dtype=float)
    is_sig = np.asarray(is_sig, dtype=bool)
    n = len(mi)
    if n == 0:
        return ''
    # modulation_index(off, on) = (on-off)/(on+off): negative means the laser decreased firing
    dec = np.sum(is_sig & (mi < 0))
    inc = np.sum(is_sig & (mi > 0))
    return (f'Decreased: {100*dec/n:.1f}%\nIncreased: {100*inc/n:.1f}%\n'
            f'No change: {100*(n-dec-inc)/n:.1f}%')


def plot_stim(yLims, stimDuration, stimLineWidth=6, stimColor=figparams.colorStim, yposOffset=0, xposOffset=0):
    yPos = (1.02 + stimDuration * 0.04 * yposOffset) * yLims[-1] + 0.075 * (yLims[-1] - yLims[0]) * 2 * stimDuration
    pstim = plt.plot([xposOffset, stimDuration], 2 * [yPos], lw=stimLineWidth, color=stimColor,
                     clip_on=False, solid_capstyle='butt')
    return pstim[0]



def calculate_and_smooth_psth(spikeTimesFromEventOnset, indexLimitsEachTrial, 
                                timeRange=[-0.5, 1.0], binWidth=0.010, smoothWinSize=None):
    """
    Computes smoothed PSTH (spikes/sec) for given spike times and trial indices.
    
    Parameters:
        spikeTimesFromEventOnset (np.ndarray): 1D array of spike times relative to event onset.
        indexLimitsEachTrial (np.ndarray): 2D array (2, nTrials) of spike index bounds per trial.
        timeRange (list/tuple): [start, end] time range in seconds.
        binWidth (float): Width of time bin in seconds (default 0.010 s = 10 ms).
        smoothWinSize (int): Size of Hanning smoothing window in bins (default 11 bins = 110 ms).
        
    Returns:
        binCenters (np.ndarray): 1D array of bin center times.
        smoothPSTH (np.ndarray): 1D array of smoothed firing rates in spk/s.
    """
    if smoothWinSize is None:
        smoothWinSize = DEFAULT_PSTH_SMOOTH_WIN_SIZE

    timeVec = np.arange(timeRange[0], timeRange[1] + binWidth, binWidth)
    binCenters = timeVec[:-1] + binWidth / 2.0
    
    if indexLimitsEachTrial.shape[1] == 0 or len(spikeTimesFromEventOnset) == 0:
        return binCenters, np.zeros_like(binCenters)
        
    spikeCountMat = spikesanalysis.spiketimes_to_spikecounts(spikeTimesFromEventOnset, indexLimitsEachTrial, timeVec)
    spikeRateMat = spikeCountMat / binWidth  # Convert count per bin to spikes/second
    psthRaw = spikeRateMat.mean(axis=0)
    
    if smoothWinSize > 1:
        winShape = np.hanning(smoothWinSize)
        winShape = winShape / np.sum(winShape)
        smoothPSTH = np.convolve(psthRaw, winShape, mode='same')
    else:
        smoothPSTH = psthRaw
        
    return binCenters, smoothPSTH


def plot_example_cell_rasters_only(axRasterOff, axRasterOn, dbRow, mod, timeRange=(-0.5, 1.0), spontaneous=False,
                                   sortByFreq=True):
    """
    Plots Laser OFF and Laser ON rasters side-by-side without PSTHs or tuning curves.
    sortByFreq=True: trials grouped by tone frequency, with a color band for each frequency (the same colors in both
    panels, y axis in kHz). sortByFreq=False: trials in the order they were run (y axis = trial number, no color band),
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

    freqColors = [plt.cm.viridis(x) for x in np.linspace(0, 0.9, nStim)]  # one color per frequency, same in both panels
    laserColor = figparams.colors[sessionType]['off']
    xTicks = np.arange(np.ceil(timeRange[0] / 0.5) * 0.5, timeRange[1] + 1e-9, 0.5)

    cell_idx = dbRow.name if hasattr(dbRow, 'name') else 0
    subject = dbRow.subject if 'subject' in dbRow else ''

    def draw(ax, laser, titleText, withLaserBar):
        plt.sca(ax)
        if sortByFreq:
            trials, kw = trialsEachCond[:, :, laser], dict(labels=rasterLabels, colorEachCond=freqColors)
        else:
            trials, kw = (laserEachTrial == laser)[:, None], dict(labels=None, colorEachCond=['k'], fillWidth=0)
        pRaster, _, _ = extraplots.raster_plot(spikeTimesFromEventOnset, indexLimitsEachTrial, timeRange, trials,
                                               rasterized=True, **kw)
        plt.setp(pRaster, ms=0.8)
        ax.set_title(f'{titleText}\nCell #{cell_idx:04d} ({subject})', fontsize=fontSizeLabels - 2, pad=24)
        ax.set_ylabel('Freq (kHz)' if sortByFreq else 'Trial', fontsize=fontSizeLabels)
        ax.set_xlim(timeRange)
        ax.set_xticks(xTicks)
        ax.set_xlabel('Time (s)', fontsize=fontSizeLabels)
        # sound and laser bars above the frame (x in data units, y in axes units), so the frame itself spans the data only
        transform = ax.get_xaxis_transform()
        ax.plot([0, stimDuration], [1.03, 1.03], lw=6, color=figparams.colorStim, clip_on=False, solid_capstyle='butt',
                transform=transform)
        if withLaserBar:
            ax.plot([-0.25, stimDuration], [1.09, 1.09], lw=6, color=laserColor, clip_on=False, solid_capstyle='butt',
                    transform=transform)

    draw(axRasterOff, 0, 'Laser OFF', False)
    if axRasterOn is not None and trialsEachCond.shape[2] > 1:
        draw(axRasterOn, 1, 'Laser ON', True)


def plot_example_cell_rasters_and_tuning(axRasterOff, axRasterOn, axTuning, dbRow, mod):
    """
    Plots Laser OFF and Laser ON rasters side-by-side (top), and frequency tuning curve (bottom).
    """
    plot_example_cell_rasters_only(axRasterOff, axRasterOn, dbRow, mod)
    
    if axTuning is not None:
        plt.sca(axTuning)
        frOffKey = f'{mod}Hz_offToneFiringRateEachFreq' + eventKey
        frOnKey = f'{mod}Hz_onToneFiringRateEachFreq' + eventKey
        
        oneCell = ephyscore.Cell(dbRow)
        _, bdata = oneCell.load(sessionType)
        possibleStim = np.unique(bdata['currentFreq'])
        possibleStimInKHz = possibleStim / 1000.0
        
        lineColorOff = figparams.colors[sessionType][f'{mod}Hz_off']
        lineColorOn = figparams.colors[sessionType][f'{mod}Hz_on']
        
        if frOffKey in dbRow and frOnKey in dbRow:
            frOff = np.array(dbRow[frOffKey])
            frOn = np.array(dbRow[frOnKey])
            
            axTuning.errorbar(possibleStimInKHz, frOff, yerr=get_tuning_sem(dbRow, f'{mod}Hz_off'), fmt='o-',
                              color=lineColorOff, lw=2, ms=4, capsize=2, elinewidth=1, label='Laser OFF')
            axTuning.errorbar(possibleStimInKHz, frOn, yerr=get_tuning_sem(dbRow, f'{mod}Hz_on'), fmt='s--',
                              color=lineColorOn, lw=2, ms=4, capsize=2, elinewidth=1, label='Laser ON')
            axTuning.set_xscale('log')
            axTuning.set_xticks([2, 4, 8, 16, 32])
            axTuning.get_xaxis().set_major_formatter(plt.ScalarFormatter())
            axTuning.set_xlabel('Frequency (kHz)', fontsize=fontSizeLabels)
            axTuning.set_ylabel('Firing rate (spk/s)', fontsize=fontSizeLabels)
            axTuning.legend(frameon=False, fontsize=fontSizeTicks-2)
            extraplots.boxoff(axTuning)


# ==========================================
# Alternative visualizations: every main figure is a multi-page PDF showing identical data on each page.
# Page 1 (style 0) is the primary style; styles 1 and 2 re-draw each panel with a different visualization method:
#   unpaired comparisons : bars (median +- MAD) | ECDFs | beeswarm + median with bootstrap 95% CI
#   paired comparisons   : current plots | ECDFs of the two conditions | estimation (Cumming) plots (slopegraph + effect-size axis)
#   example cells        : rasters / tuning curves | frequency x time PSTH heatmaps | per-frequency scatter + linear fit
#                          (Fig1 keeps its rasters on every page and adds the heatmaps / scatter below them)
#   distributions        : stacked histograms | ECDFs | horizontal rainclouds
# ==========================================
# Pages of each main figure. Every figure is a 2-page PDF: page 1 is the primary style (style 0 everywhere) and page 2
# redraws each panel group in the style listed here (the style numbers above; keys name the panel groups).
# Styles that are not listed on any page stay in the code (dormant) and can be switched back on by editing this table.
FIGURE_PAGE_STYLES = {
    # examples C/D, dist E/F, paired G: rasters + histograms in the primary style, G as an estimation plot
    'fig1': [dict(examples=0, dist=0, paired=2)],
    'fig2': [dict(all=0)],
    'fig3': [dict(all=0)],
    # pairedC: selectivity panels C (scatter), pairedD: MI panels D (estimation plot), unpaired: E/F (bars)
    'fig4': [dict(pairedC=0, pairedD=2, unpaired=2)],  # unpaired 2: estimation plots
}
FIGURE_PAGE_NAMES = {
    'fig1': ['rasters, histograms, estimation plot'],
    'fig2': ['tuning curves, scatter'],
    'fig3': ['tuning curves, scatter'],
    'fig4': ['scatter, slopegraph, estimation plots'],
}
FIGURE_PAD_INCHES = 0.4  # whitespace kept around the content of every saved main figure
RECORD_STATS = True  # False while drawing the alternative pages, so each comparison is recorded only once
# Besides the PDF written by save_multipage, the main figure functions also save each figure in this format
SAVE_ALT_FORMAT = True
ALT_FORMAT_EXTENSION = '.svg'
EXTRAS_SUBDIR = 'extras'  # figures other than figureX_prototype.pdf go to this subdirectory of the session's output directory


def save_multipage(path, drawPage, figKey):
    """Write a multi-page PDF. drawPage(styles) draws one page (styles: see FIGURE_PAGE_STYLES) and returns its figure."""
    from matplotlib.backends.backend_pdf import PdfPages
    global RECORD_STATS
    pages = FIGURE_PAGE_STYLES[figKey]
    with PdfPages(path) as pdf:
        for page, styles in enumerate(pages):
            RECORD_STATS = (page == 0)
            try:
                fig = drawPage(styles)
            finally:
                RECORD_STATS = True
            if fig is None:
                continue
            if len(pages) > 1:
                fig.text(0.01, 0.995, f'Page {page + 1}/{len(pages)}: {FIGURE_PAGE_NAMES[figKey][page]}', ha='left',
                         va='top', fontsize=fontSizeTicks - 2, color='0.4')
            # Crop to the content with a fixed margin on every side (the figures are single-page, so pages no longer
            # need identical canvases); this guarantees a visible margin on the right as well
            pdf.savefig(fig, bbox_inches='tight', pad_inches=FIGURE_PAD_INCHES)
            plt.close(fig)


def symlog10(v):
    v = np.asarray(v, dtype=float)
    return np.sign(v) * np.log10(1.0 + np.abs(v))


ECDF_BOX_ASPECT = 0.6  # height / width of ECDF axes (wider than tall makes the curves easier to read)
SLOPE_BOX_ASPECT = 1.5  # height / width of the session-mean slopegraph axes
DIFF_BOX_ASPECT = 1.0  # height / width of the difference axes below them (same width as the slopegraph above)


def draw_ecdf(ax, values, color, label=None, lw=1.6, medianMarker=True, ls='-'):
    """Empirical cumulative distribution (NaNs ignored), with a marker at the median."""
    v = np.asarray(values, dtype=float)
    v = np.sort(v[np.isfinite(v)])
    if len(v) == 0:
        return
    y = np.arange(1, len(v) + 1) / len(v)
    ax.step(np.r_[v[0], v], np.r_[0, y], where='post', color=color, lw=lw, label=label, ls=ls)
    if medianMarker:
        ax.plot(np.median(v), 0.5, 'o', color=color, ms=5, mec='k', zorder=5)


def draw_raincloud(ax, values, pos, color, orient='v', width=0.4, dotColors=None, seed=0, dotSize=6):
    """
    Raincloud: half density (right of / above pos), narrow box at pos, jittered dots (left of / below pos).
    orient 'v': values on the y axis; 'h': values on the x axis. dotColors: optional color for each value.
    """
    vals = np.asarray(values, dtype=float)
    ok = np.isfinite(vals)
    vals = vals[ok]
    if len(vals) == 0:
        return
    if dotColors is not None:
        dotColors = [c for c, k in zip(dotColors, ok) if k]
    if len(vals) >= 3 and np.std(vals) > 0:
        grid = np.linspace(vals.min(), vals.max(), 200)
        dens = stats.gaussian_kde(vals)(grid)
        dens = dens / dens.max() * width
        fill = ax.fill_betweenx if orient == 'v' else ax.fill_between
        fill(grid, pos + 0.06, pos + 0.06 + dens, color=color, alpha=0.5, lw=0)
    ax.boxplot(vals, positions=[pos], widths=0.1, orientation='vertical' if orient == 'v' else 'horizontal',
               showfliers=False, patch_artist=True, manage_ticks=False,
               boxprops=dict(facecolor='white', edgecolor='k', lw=1), medianprops=dict(color='k', lw=2),
               whiskerprops=dict(lw=1), capprops=dict(lw=0))
    across = pos - 0.12 - np.random.default_rng(seed).uniform(0, 0.28, len(vals))
    x, y = (across, vals) if orient == 'v' else (vals, across)
    ax.scatter(x, y, s=dotSize, c=dotColors if dotColors is not None else color, alpha=0.6, lw=0, zorder=3)


def draw_slopegraph(ax, a, b, xpos=(0, 1), colors=('0.5', '0.5')):
    """Per-neuron lines from a to b with the paired medians as a bold line."""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    for i in range(len(a)):
        ax.plot(xpos, [a[i], b[i]], '-', color='0.6', lw=0.4, alpha=0.5, zorder=1)
    for x, v, c in zip(xpos, (a, b), colors):
        ax.scatter(np.full(len(v), x), v, s=7, color=c, alpha=0.5, zorder=3)
    if len(a) > 0:
        ax.plot(xpos, [np.median(a), np.median(b)], '-o', color='k', lw=3, ms=7, zorder=5)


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


def draw_beeswarm(ax, values, pos, color, maxHalfWidth=0.3, nBins=40, dotSize=6):
    """Deterministic beeswarm: values binned along y, points in each bin spread alternately left/right of pos."""
    v = np.asarray(values, dtype=float)
    v = np.sort(v[np.isfinite(v)])
    if len(v) == 0:
        return
    span = (v[-1] - v[0]) or 1.0
    binIdx = np.minimum(((v - v[0]) / span * nBins).astype(int), nBins - 1)
    maxCount = np.bincount(binIdx).max()
    dx = maxHalfWidth / max(1, maxCount // 2)
    offsets = np.zeros(len(v))
    for b in np.unique(binIdx):
        inds = np.nonzero(binIdx == b)[0]
        k = np.arange(len(inds))
        offsets[inds] = np.where(k % 2 == 0, 1, -1) * ((k + 1) // 2) * dx
    ax.scatter(pos + offsets, v, s=dotSize, color=color, alpha=0.7, lw=0, zorder=3)


def draw_difference_axis(axDiff, diffsEach, colors, labels, diffLabel, rightTicks=False, positions=None):
    """
    Effect-size panel (estimation / Cumming plot) drawn into axDiff: for each set of paired differences, the median
    with its bootstrap 95% CI and the bootstrap distribution of the median, plus a 0 reference line.
    """
    positions = list(range(len(diffsEach))) if positions is None else list(positions)
    for indd, (d, c) in zip(positions, zip(diffsEach, colors)):
        med, lo, hi, boot = bootstrap_median_ci(d)
        if not np.isfinite(med):
            continue
        if len(boot) > 2 and np.std(boot) > 0:
            grid = np.linspace(boot.min(), boot.max(), 200)
            dens = stats.gaussian_kde(boot)(grid)
            axDiff.fill_betweenx(grid, indd + 0.08, indd + 0.08 + dens / dens.max() * 0.35, color=c, alpha=0.4, lw=0)
        axDiff.errorbar(indd, med, yerr=[[med - lo], [hi - med]], fmt='o', color='k', mfc=c, ms=7, lw=2,
                        capsize=0, zorder=5)
    axDiff.axhline(0, color='r', ls='--', lw=0.8, zorder=0)
    axDiff.set_xlim(min(positions) - 0.4, max(positions) + 0.6)
    axDiff.set_xticks(positions)
    axDiff.set_xticklabels(labels, fontsize=fontSizeTicks - 3)
    axDiff.tick_params(labelsize=fontSizeTicks - 3)
    axDiff.set_ylabel(diffLabel, fontsize=fontSizeLabels - 4)
    if rightTicks:
        axDiff.yaxis.tick_right()
        axDiff.yaxis.set_label_position('right')
        axDiff.spines['left'].set_visible(False)
        axDiff.spines['right'].set_visible(True)
    axDiff.spines['top'].set_visible(False)
    if not rightTicks:
        axDiff.spines['right'].set_visible(False)


def append_difference_axis(ax, diffsEach, colors, labels, diffLabel):
    """Effect-size panel appended to the right of ax (the original layout; the figures now put it in its own row)."""
    from mpl_toolkits.axes_grid1 import make_axes_locatable
    axDiff = make_axes_locatable(ax).append_axes('right', size='55%', pad=0.15)
    draw_difference_axis(axDiff, diffsEach, colors, labels, diffLabel, rightTicks=True)
    return axDiff


def unify_ylims(axes, includeZero=True):
    """Give all (non-None) axes in `axes` the same y range: the union of their current ranges, plus 0 if requested."""
    axes = [ax for ax in axes if ax is not None]
    if len(axes) < 2:
        return
    lo = min(min(ax.get_ylim()) for ax in axes)
    hi = max(max(ax.get_ylim()) for ax in axes)
    if includeZero:
        lo, hi = min(lo, 0), max(hi, 0)
    for ax in axes:
        ax.set_ylim(lo, hi)


MOUSE_PALETTE = ['#1b9e77', '#d95f02', '#7570b3', '#e7298a', '#66a61e', '#e6ab02', '#a6761d', '#666666']
MIN_CELLS_PER_SESSION = 5  # sessions with fewer neurons are left out of the per-session medians
SESSION_MEAN_ALPHA = 0.6  # transparency of the per-session lines in the session-mean slopegraphs (so the overall mean stands out)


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


def session_median_table(sessInfo, *arrays, stat=np.median):
    """[(subject, [stat (default median) of each array in this session])] for sessions with enough neurons finite in all arrays."""
    subj, sid = sessInfo
    arrays = [np.asarray(a, dtype=float) for a in arrays]
    table = []
    for thisSid in np.unique(sid):
        inSession = sid == thisSid
        ok = np.all([np.isfinite(a[inSession]) for a in arrays], axis=0)
        if ok.sum() >= MIN_CELLS_PER_SESSION:
            table.append((subj[inSession][0], [stat(a[inSession][ok]) for a in arrays]))
    return table


def draw_session_lines(ax, a, b, sessInfo, xpos=(0, 1)):
    """Per-session medians of a and b joined by a line, one color per mouse (companion to the overall median line)."""
    for subject, (ma, mb) in session_median_table(sessInfo, a, b):
        ax.plot(xpos, [ma, mb], '-o', color=mouse_color(subject), lw=1.5, ms=4, mec='k', mew=0.4, zorder=6)


def draw_session_slopes(ax, a, b, sessInfo, xpos=(0, 1)):
    """
    Slopegraph of per-session means only (one line per recording session, colored by mouse), with the mean of the
    session means as the bold line. Individual neurons are not drawn. Error bars are SD/sqrt(n) (sample SD): across a
    session's neurons for each session mean, and across sessions for the mean of the session means.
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
    sessionMeans = np.array([means for _, means, _ in sessions])
    grandSem = sessionMeans.std(axis=0, ddof=1) / np.sqrt(len(sessions)) if len(sessions) > 1 else np.zeros(2)
    ax.errorbar(xpos, sessionMeans.mean(axis=0), yerr=grandSem, fmt='-o', color='k', lw=3.5, ms=8, capsize=5,
                elinewidth=2.5, capthick=2.5, zorder=8)
    lo = min(min((means - sems).min() for _, means, sems in sessions), 0)
    hi = max(max((means + sems).max() for _, means, sems in sessions), 0)
    pad = 0.1 * (hi - lo)
    return lo - pad, hi + pad


def add_session_note(ax, sessInfos, x=0.5, y=-0.2):
    """Short note under a slopegraph: one color per mouse, how many mice and sessions (no mouse names)."""
    subj = np.concatenate([si[0] for si in sessInfos if si is not None and len(si[0]) > 0] + [np.array([], dtype=str)])
    sid = np.concatenate([si[1] for si in sessInfos if si is not None and len(si[1]) > 0] + [np.array([], dtype=str)])
    sessions = [t for t in np.unique(sid) if np.sum(sid == t) >= MIN_CELLS_PER_SESSION]
    mice = {subj[sid == t][0] for t in sessions}
    ax.text(x, y, f'One color per mouse\nN = {len(mice)} mice, {len(sessions)} sessions', transform=ax.transAxes,
            ha='center', va='top', fontsize=fontSizeTicks - 3, color='0.25')


def add_mouse_legend(fig, subjects):
    """Figure legend for the mouse colors used by the per-session median lines."""
    from matplotlib.lines import Line2D
    handles = [Line2D([], [], marker='o', ls='', mfc=mouse_color(subj), mec='k', ms=7, label=subj)
               for subj in sorted(set(subjects))]
    if handles:
        fig.legend(handles=handles, title='Per-session lines (one color per mouse)', loc='lower center', ncol=len(handles),
                   frameon=False, fontsize=fontSizeTicks - 1, title_fontsize=fontSizeTicks - 1,
                   bbox_to_anchor=(0.5, 0.0))


def plot_paired_alt(ax, a, b, labels, colors, style, pval, valueLabel, diffLabel, symlog=False, zeroLine=False,
                    pInside=False, sessInfo=None, sessionMeansOnly=False, axDiff=None, showN=True, showDiff=True):
    """
    Alternative visualizations of paired values a, b (one pair per neuron).
    style 1: ECDFs of the two conditions (symlog x axis if symlog); style 2: estimation plot, i.e. a slopegraph plus an effect-size
    axis with the median of b - a and its bootstrap 95% CI (differences on the log10(1+|x|) scale if symlog).
    sessInfo (see get_session_info, one entry per neuron) adds per-session median lines to the slopegraph, colored by mouse.
    sessionMeansOnly: draw the slopegraph from the per-session means only (no individual neurons); needs sessInfo.
    axDiff: axes for the effect-size panel (style 2); if None it is appended to the right of ax. showDiff=False draws
    the slopegraph only (no effect-size panel).
    showN: include the number of neurons in the slopegraph's x tick labels (False for narrow panels whose title has n).
    """
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    both = np.isfinite(a) & np.isfinite(b)
    a, b = a[both], b[both]
    sessInfo = mask_session_info(sessInfo, both)
    n = len(a)
    if style == 1:
        # two conditions on the same axes; solid / dashed lines keep them apart when the colors are similar
        draw_ecdf(ax, a, colors[0], f'{labels[0]} (n = {n} units)')
        draw_ecdf(ax, b, colors[1], f'{labels[1]} (n = {n} units)', ls='--')
        if symlog:
            ax.set_xscale('symlog')
        if zeroLine:
            ax.axvline(0, color='r', ls='--', lw=0.8, zorder=0)
        ax.set_xlabel(valueLabel, fontsize=fontSizeLabels - 2)
        ax.set_ylabel('Cumulative fraction of neurons', fontsize=fontSizeLabels - 2)
        ax.set_ylim(0, 1.02)
        ax.legend(frameon=False, fontsize=fontSizeTicks - 3, loc='upper left')
        sig_text(ax, 0.95, 0.05, pval, transform=ax.transAxes, ha='right')
        ax.set_box_aspect(ECDF_BOX_ASPECT)
        extraplots.boxoff(ax)
        return
    sessionMeansOnly = sessionMeansOnly and sessInfo is not None
    if sessionMeansOnly:
        showN, pInside = False, False  # narrow panels: n goes in the title, the p-value above the axes
        yLim = draw_session_slopes(ax, a, b, sessInfo)
        if yLim is not None:
            ax.set_ylim(yLim)
    else:
        draw_slopegraph(ax, a, b, colors=colors)
        if sessInfo is not None:
            draw_session_lines(ax, a, b, sessInfo)
    if symlog and not sessionMeansOnly:
        ax.set_yscale('symlog')
    ax.set_xticks([0, 1])
    ax.set_xticklabels([f'{labels[0]}\n(n = {n} units)' if showN else labels[0].replace(' ', '\n', 1),
                        f'{labels[1]}\n(n = {n} units)' if showN else labels[1].replace(' ', '\n', 1)],
                       fontsize=fontSizeTicks - 3 if sessionMeansOnly else fontSizeTicks - 1)
    ax.set_xlim(-0.4, 1.4)
    ax.set_ylabel(valueLabel + ('\n(mean $\\pm$ SEM)' if sessionMeansOnly else ''),
                  fontsize=fontSizeLabels - 3 if sessionMeansOnly else fontSizeLabels - 2)
    if zeroLine:
        ax.axhline(0, color='r', ls='--', lw=0.8, zorder=0)
    d = symlog10(b) - symlog10(a) if symlog else b - a
    if not showDiff:
        pass
    elif axDiff is not None:
        draw_difference_axis(axDiff, [d], [colors[1]], [f'{labels[1]} -\n{labels[0]}'], diffLabel)
    else:
        append_difference_axis(ax, [d], [colors[1]], [f'{labels[1]} -\n{labels[0]}'], diffLabel)
    if pInside:
        sig_text(ax, 0.05, 0.88, pval, transform=ax.transAxes, ha='left')
    else:  # bracket between the two conditions, above the data
        yLo, yHi = ax.get_ylim()
        rng = yHi - yLo
        ax.set_ylim(yLo, yHi + 0.15 * rng)
        annotate_bracket(ax, 0, 1, yHi + 0.03 * rng, pval, 0.02 * rng)
    extraplots.boxoff(ax)


def plot_si_paired_alt(ax, a, b, labelA, labelB, title, style, pval, titleSize=None, labelSize=None, sessInfo=None,
                       sessionMeansOnly=False, axDiff=None, showN=True):
    """Alternative (style 1 / 2) versions of the selectivity-scatter panels (Fig2D, 3B/D, 4C)."""
    plot_paired_alt(ax, a, b, [labelA, labelB], ['0.5', '0.5'] if style == 2 else ['k', cp.TangoPalette['SkyBlue2']],
                    style, pval, f'SI ({metricAnnotation})',
                    f'SI {labelB} - {labelA}' + ('\n(log scale)' if USE_SYMLOG_SCALE else ''),
                    symlog=USE_SYMLOG_SCALE, pInside=True, sessInfo=sessInfo, sessionMeansOnly=sessionMeansOnly, axDiff=axDiff, showN=showN)
    ax.set_title(title, fontsize=titleSize or fontSizeLabels, pad=18 if (sessionMeansOnly and style == 2) else 6)


def plot_unpaired(ax, valuesEach, labels, colors, style, pval, valueLabel, barLabel, showYLabel=True):
    """
    Unpaired comparison of groups. style 0: bars (median +- MAD); 1: ECDFs; 2: beeswarm of all neurons with the
    median and its bootstrap 95% CI beside it. pval is annotated as a bracket (styles 0, 2) or as text (style 1).
    """
    nEach = [int(np.sum(np.isfinite(np.asarray(v, dtype=float)))) for v in valuesEach]
    if style == 1:
        for v, lab, c, n in zip(valuesEach, labels, colors, nEach):
            draw_ecdf(ax, v, c, f'{lab} (n = {n} units)')
        ax.axvline(0, color='k', lw=0.8, ls='--')
        ax.set_xlabel(valueLabel, fontsize=fontSizeLabels - 2)
        if showYLabel:
            ax.set_ylabel('Cumulative fraction of neurons', fontsize=fontSizeLabels - 2)
        ax.set_ylim(0, 1.02)
        ax.legend(frameon=False, fontsize=fontSizeTicks - 3, loc='upper left')
        if np.isfinite(pval):
            sig_text(ax, 0.95, 0.05, pval, transform=ax.transAxes, ha='right')
        ax.set_box_aspect(ECDF_BOX_ASPECT)
        extraplots.boxoff(ax)
        return
    tops, bottoms = [], []
    for indg, (v, c) in enumerate(zip(valuesEach, colors)):
        if style == 0:
            m, err = median_mad(v)
            ax.bar(indg, m, yerr=err, color=c, alpha=0.8, edgecolor='k', capsize=6, width=0.6)
            if np.isfinite(m):
                tops.append(m + (err if np.isfinite(err) else 0))
                bottoms.append(m - (err if np.isfinite(err) else 0))
        else:
            draw_beeswarm(ax, v, indg, c)
            med, lo, hi, _ = bootstrap_median_ci(v)
            if np.isfinite(med):
                ax.errorbar(indg + 0.42, med, yerr=[[med - lo], [hi - med]], fmt='o', color='k', mfc=c, ms=8, lw=2.5,
                            capsize=0, zorder=5)
            vv = np.asarray(v, dtype=float)
            vv = vv[np.isfinite(vv)]
            if len(vv):
                tops.append(vv.max())
                bottoms.append(vv.min())
    ax.set_xticks(range(len(valuesEach)))
    ax.set_xticklabels([f'{lab}\n(n = {n} units)' for lab, n in zip(labels, nEach)], fontsize=fontSizeTicks)
    if style == 2:
        ax.set_xlim(-0.5, len(valuesEach) - 1 + 0.65)
    ax.axhline(0, color='k', lw=0.8)
    if showYLabel:
        ax.set_ylabel(barLabel if style == 0 else valueLabel, fontsize=fontSizeLabels - 2)
    if np.isfinite(pval) and tops:
        yTop = max(tops + [0])
        yRange = (yTop - min(bottoms + [0])) or 0.1
        annotate_bracket(ax, 0, 1, yTop + 0.06 * yRange, pval, 0.03 * yRange)
    extraplots.boxoff(ax)


_psthCache = {}


def plot_psth_heatmaps(axs, dbRow, conditions, titles=None, timeRange=(-0.5, 1.0), binWidth=0.010, showYLabel=True):
    """
    Frequency x time PSTH heatmaps (smoothed, spk/s) for one cell, one axes per condition on a shared color scale.
    conditions: list of (key, label), key like '64Hz_off' / '64Hz_on'. Colorbar is added next to the last axes.
    """
    cell = ephyscore.Cell(dbRow)
    cacheKey = (str(cell), sessionType)
    if cacheKey not in _psthCache:
        ephysData, bdata = cell.load(sessionType)
        freqEachTrial = np.asarray(bdata['currentFreq'])
        events = np.asarray(ephysData['events']['stimOn'])
        if len(events) == len(freqEachTrial) + 1:
            events = events[:len(freqEachTrial)]
        spikeTimesFromEventOnset, _, indexLimitsEachTrial = \
            spikesanalysis.eventlocked_spiketimes(ephysData['spikeTimes'], events, list(timeRange))
        _psthCache[cacheKey] = (np.asarray(bdata['currentMod']), freqEachTrial, np.asarray(bdata['laserTrial']),
                                spikeTimesFromEventOnset, indexLimitsEachTrial, float(bdata['stimDur'][-1]))
    modEachTrial, freqEachTrial, laserEachTrial, spikeTimes, indexLimits, stimDur = _psthCache[cacheKey]
    possibleFreq = np.unique(freqEachTrial)
    nFreq = len(possibleFreq)
    mats = []
    for key, _ in conditions:
        mod, laser = int(key.split('Hz')[0]), int(key.endswith('_on'))
        rows = []
        for f in possibleFreq:
            mask = (modEachTrial == mod) & (laserEachTrial == laser) & (freqEachTrial == f)
            binCenters, psth = calculate_and_smooth_psth(spikeTimes, indexLimits[:, mask], timeRange=list(timeRange),
                                                         binWidth=binWidth)
            rows.append(psth)
        mats.append(np.array(rows))
    vmax = max(np.nanpercentile(np.concatenate([m.ravel() for m in mats]), 99.5), 1e-6)
    tickInds = sorted(set([0, nFreq - 1] + list(range(3, nFreq, 4))))
    for indax, (ax, mat, (key, label)) in enumerate(zip(axs, mats, conditions)):
        im = ax.imshow(mat, origin='lower', aspect='auto', cmap='magma', vmin=0, vmax=vmax,
                       extent=[binCenters[0], binCenters[-1], -0.5, nFreq - 0.5], interpolation='nearest')
        ax.axvline(0, color='w', lw=0.8)
        ax.axvline(stimDur, color='w', lw=0.8, ls=':')
        ax.set_yticks(tickInds)
        if indax == 0 and showYLabel:
            ax.set_yticklabels([int(np.ceil(possibleFreq[i] / 1000.0)) for i in tickInds], fontsize=fontSizeTicks - 3)
            ax.set_ylabel('Freq (kHz)', fontsize=fontSizeLabels - 2)
        else:
            ax.set_yticklabels([])
        ax.set_xlabel('Time (s)', fontsize=fontSizeLabels - 2)
        ax.set_title(titles[indax] if titles is not None else label, fontsize=fontSizeLabels - 3, loc='left')
    cbar = axs[0].figure.colorbar(im, ax=axs[-1], fraction=0.08, pad=0.04)
    cbar.ax.set_title('spk/s', fontsize=fontSizeTicks - 3, pad=4)
    cbar.ax.tick_params(labelsize=fontSizeTicks - 3)


def plot_condition_scatter(ax, dbRow, keyX, keyY, labelX, labelY, title='', extraPoint=None, showYLabel=True):
    """
    Per-frequency firing rate in condition Y vs condition X (+- SEM) with the identity line and the linear fit.
    Laser off vs on at the same AM rate uses the fit stored in the database; other pairs are fit with np.polyfit.
    extraPoint: optional (x, y, label) shown as a star (e.g., spontaneous rate).
    """
    x = np.asarray(dbRow[f'{keyX}ToneFiringRateEachFreq{eventKey}'], dtype=float)
    y = np.asarray(dbRow[f'{keyY}ToneFiringRateEachFreq{eventKey}'], dtype=float)
    color = figparams.colors[sessionType].get(keyY, 'k')
    ax.errorbar(x, y, xerr=get_tuning_sem(dbRow, keyX), yerr=get_tuning_sem(dbRow, keyY), fmt='o', color=color,
                ms=4, elinewidth=0.8, capsize=0, zorder=3)
    slope = intercept = rsq = np.nan
    modX, modY = keyX.split('Hz')[0], keyY.split('Hz')[0]
    prefix = f'{modX}Hz_ToneLaser{laserFitTag}'
    if modX == modY and keyX.endswith('_off') and keyY.endswith('_on') and f'{prefix}FitSlope{eventKey}' in dbRow.index:
        slope = float(dbRow[f'{prefix}FitSlope{eventKey}'])
        intercept = float(dbRow[f'{prefix}FitIntercept{eventKey}'])
        rsq = float(dbRow[f'{prefix}FitRsquare{eventKey}'])
    else:
        ok = np.isfinite(x) & np.isfinite(y)
        if ok.sum() > 2:
            slope, intercept = np.polyfit(x[ok], y[ok], 1)
            rsq = np.corrcoef(x[ok], y[ok])[0, 1] ** 2
    allVals = np.concatenate([x, y] + ([[extraPoint[0], extraPoint[1]]] if extraPoint is not None else []) + [[1.0]])
    lim = np.array([0, 1.1 * np.nanmax(allVals)])
    ax.plot(lim, lim, 'k--', lw=0.8)
    if np.isfinite(slope) and np.isfinite(intercept):
        ax.plot(lim, slope * lim + intercept, '-', color='r', lw=1.5)
    if extraPoint is not None:
        ax.plot(extraPoint[0], extraPoint[1], '*', color='m', ms=12, mec='k', label=extraPoint[2], zorder=6)
        ax.legend(frameon=False, fontsize=fontSizeTicks - 3, loc='upper left')
    ax.set_xlim(lim)
    ax.set_ylim(lim)
    ax.set_aspect('equal', adjustable='box')
    ax.set_xlabel(f'{labelX} FR (spk/s)', fontsize=fontSizeLabels - 2)
    if showYLabel:
        ax.set_ylabel(f'{labelY} FR (spk/s)', fontsize=fontSizeLabels - 2)
    ax.set_title(f'{title}\nm={slope:.2f}, b={intercept:.2f}, R$^2$={rsq:.2f}', fontsize=fontSizeLabels - 3)
    extraplots.boxoff(ax)


def draw_tuning_example(fig, subSpec, style, dbRow, keyA, keyB, labelA, labelB, title, showYLabel=True, statLabel=None):
    """
    One example cell comparing conditions A and B (keys like '64Hz_off'), drawn in the gridspec slot subSpec:
    style 0: tuning curves (+- SEM); 1: PSTH heatmaps side by side; 2: per-frequency scatter B vs A with linear fit.
    Returns the list of axes (the first one carries the panel letter).
    """
    if style == 1:
        sub = subSpec.subgridspec(1, 2, wspace=0.12)
        axs = [fig.add_subplot(sub[0, 0]), fig.add_subplot(sub[0, 1])]
        plot_psth_heatmaps(axs, dbRow, [(keyA, labelA), (keyB, labelB)], titles=[f'{title}\n{labelA}', labelB],
                           showYLabel=showYLabel)
        return axs
    ax = fig.add_subplot(subSpec)
    if style == 2:
        plot_condition_scatter(ax, dbRow, keyA, keyB, labelA, labelB, title, showYLabel=showYLabel)
    else:
        plot_tuning_curves(ax, dbRow, [(keyA, labelA), (keyB, labelB)], title, ylabel=showYLabel, statLabel=statLabel)
    return [ax]


# ==========================================
# FIGURE 1: Spontaneous and evoked activity
# ==========================================
def plot_histology_panel(axImage, axCartoon, subject):
    """Example histology montage for a subject (left) and a cartoon placeholder of the mouse/probe/laser (right)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'histology', f'{subject}_montage.jpg')
    if os.path.exists(path):
        axImage.imshow(plt.imread(path))
        axImage.set_title(f'Recording site ({subject})', fontsize=fontSizeLabels - 2)
    else:
        axImage.text(0.5, 0.5, f'No histology image\nfor {subject}', ha='center', va='center')
    axImage.axis('off')
    if axCartoon is not None:
        axCartoon.text(0.5, 0.5, 'Cartoon: mouse with\nprobe and laser\n(Blank)', ha='center', va='center', fontsize=12)
        axCartoon.axis('off')


def plot_figure1(celldb, selected, hemi_name, styles=None, fig2Selected=None, savefig=False, outSubDir='', extension='.svg'):
    """
    Spontaneous and sound-evoked activity in the recorded AC is affected by contralateral silencing
    (64 Hz AM; laser off vs on). Panels: A setup, B histology, C/D example cells (spontaneous/evoked),
    E/F modulation-index distributions (spontaneous/evoked), G paired comparison of the two effects.
    styles (see FIGURE_PAGE_STYLES['fig1']) selects the visualization of the example cells ('examples'), the
    distributions E/F ('dist') and the paired panel G ('paired'); returns the figure. The example cells are always
    shown as rasters; examples style 1 / 2 add a row below them with PSTH heatmaps / an on-vs-off scatter with fit.
    Hemisphere name 'pooled' is used for the pooled-hemispheres version. fig2Selected: the cell selection used for
    Figure 2 (same database); panel D shows Figure 2A's example neuron (the loss-of-tuning example) from it.
    savefig: save the figure from inside this function (default False; save_multipage writes the PDF). outSubDir: its
    subdirectory of the session's output directory ('' = the top of it). extension: file type, e.g. '.svg', '.png'.
    """
    styles = styles or FIGURE_PAGE_STYLES['fig1'][0]
    exStyle, distStyle, pairStyle = styles['examples'], styles['dist'], styles['paired']
    print(f"Generating Figure 1 ({hemi_name}), styles {styles}...")
    extraRow = (exStyle != 0)
    rowSummary = 3 if extraRow else 2
    fig = plt.figure(figsize=(17, 14))
    gs = gridspec.GridSpec(4 if extraRow else 3, 6, hspace=0.6, wspace=0.9)
    gs.update(top=0.9, right=0.98)
    figLabel = f'Fig1 ({HEMI_LABEL.get(hemi_name, hemi_name)})'
    if hemi_name in HEMI_LABEL:
        fig.suptitle(f'{HEMI_LABEL[hemi_name]} (inactivate {hemi_name[0]}, record {hemi_name[1]}): '
                     f'64 Hz AM, intact vs inactivated', fontsize=fontSizeLabels + 2)
    elif hemi_name == 'pooled':
        fig.suptitle('64 Hz AM, intact vs inactivated', fontsize=fontSizeLabels + 2)

    selected_indices = np.nonzero(selected)[0]
    cells_df = celldb.iloc[selected_indices]

    # Laser significance and modulation indices (laser off vs on) for each selected neuron
    if len(cells_df) > 0:
        is_sig = (cells_df['64Hz_onToneLaserPval'] < 0.05).values
        base_off = cells_df['64Hz_offToneLaserFiringRate']
        base_on = cells_df['64Hz_onToneLaserFiringRate']
        ev_off = cells_df['64Hz_offToneAvgEvokedFiringRate' + eventKey]
        ev_on = cells_df['64Hz_onToneAvgEvokedFiringRate' + eventKey]
        spont_mi = np.asarray(studyutils.modulation_index(base_off, base_on), dtype=float)
        evoked_mi = np.asarray(studyutils.modulation_index(ev_off, ev_on), dtype=float)

    # Panels A & B: left blank (graphics are added by hand); the layout space and panel letters are kept
    axA = fig.add_subplot(gs[0, 0:3])
    axA.axis('off')
    panel_letter(axA, 'A')
    axB = fig.add_subplot(gs[0, 3:6])
    axB.axis('off')
    panel_letter(axB, 'B')

    # Panels C & D: example rasters. C: a neuron whose silencing effect is large in the spontaneous period but
    # smaller in the evoked period; D: the reverse. The effect in the target period must be strong enough to be
    # obvious in the raster (-MI >= EXAMPLE_MIN_MI, i.e. suppression, and a drop of >= EXAMPLE_MIN_RATE_DROP spk/s,
    # laser off - on), and the candidates are ranked by (-target MI) - |other MI|. C also requires a significant spontaneous laser
    # effect. If no neuron meets all the requirements they are dropped in turn (significance, then thresholds).
    EXAMPLE_MIN_MI = {'spont': 0.3, 'evoked': 0.2}
    EXAMPLE_MIN_RATE_DROP = 3.0
    subGsC = gs[1, 0:3].subgridspec(1, 2, wspace=0.4)
    subGsD = gs[1, 3:6].subgridspec(1, 2, wspace=0.4)
    exampleAxes, extraAxes = [], []
    for indp, subGs in enumerate((subGsC, subGsD)):
        exampleAxes.append([fig.add_subplot(subGs[0, 0]), fig.add_subplot(subGs[0, 1])])
        extraSlot = gs[2, 3 * indp:3 * indp + 3]
        if exStyle == 1:
            subGsExtra = extraSlot.subgridspec(1, 2, wspace=0.25)
            extraAxes.append([fig.add_subplot(subGsExtra[0, 0]), fig.add_subplot(subGsExtra[0, 1])])
        elif exStyle == 2:
            extraAxes.append([fig.add_subplot(extraSlot)])
        else:
            extraAxes.append([])
    axC_off, axD_off = exampleAxes[0][0], exampleAxes[1][0]
    for axs, extraAxs, target, other, wantSig, name in [(exampleAxes[0], extraAxes[0], 'spont', 'evoked', True, 'Spontaneous'),
                                                        (exampleAxes[1], extraAxes[1], 'evoked', 'spont', False, 'Evoked')]:
        best = None
        if len(cells_df) > 0:
            miTarget, miOther = (spont_mi, evoked_mi) if target == 'spont' else (evoked_mi, spont_mi)
            rateDrop = ((base_off - base_on) if target == 'spont' else (ev_off - ev_on)).values.astype(float)
            # MI = (on - off)/(on + off), so suppression by the laser is a negative MI
            score = np.where(np.isfinite(miTarget) & np.isfinite(miOther) & (miTarget < 0),
                             -miTarget - np.abs(miOther), -np.inf)
            strong = (-miTarget >= EXAMPLE_MIN_MI[target]) & (rateDrop >= EXAMPLE_MIN_RATE_DROP)
            sigOk = is_sig if wantSig else np.ones(len(cells_df), dtype=bool)
            for mask in (strong & sigOk, strong, np.ones(len(cells_df), dtype=bool)):
                if np.any(mask & (score > -np.inf)):
                    best = int(np.argmax(np.where(mask, score, -np.inf)))
                    break
        exRow = exIdx = None
        if best is not None:
            exRow, exIdx = cells_df.iloc[best], selected_indices[best]
        if target == 'evoked' and fig2Selected is not None:  # D: the same neuron as Figure 2A
            idx2 = np.nonzero(fig2Selected)[0]
            pos2 = select_tuning_change_examples(celldb.iloc[idx2]).get('loss') if len(idx2) > 0 else None
            if pos2 is not None:
                exRow, exIdx = celldb.iloc[idx2[pos2]], idx2[pos2]
        if exRow is not None:
            cellTag = f'Cell #{exIdx:04d} ({exRow.subject})'
            if RECORD_STATS:
                rowSpontMI = studyutils.modulation_index(exRow['64Hz_offToneLaserFiringRate'], exRow['64Hz_onToneLaserFiringRate'])
                rowEvokedMI = studyutils.modulation_index(exRow['64Hz_offToneAvgEvokedFiringRate' + eventKey],
                                                          exRow['64Hz_onToneAvgEvokedFiringRate' + eventKey])
                print(f"  Fig1 example ({name}): cell #{exIdx:04d} ({exRow.subject}), "
                      f"spontaneous MI = {rowSpontMI:.2f}, evoked MI = {rowEvokedMI:.2f}, spontaneous laser p = "
                      f"{exRow['64Hz_onToneLaserPval']:.3g}")
            plot_example_cell_rasters_only(axs[0], axs[1], exRow, 64, timeRange=(-0.5, 1.0), sortByFreq=(target != 'spont'))
            if exStyle == 1:
                plot_psth_heatmaps(extraAxs, exRow, [('64Hz_off', 'Laser OFF'), ('64Hz_on', 'Laser ON')],
                                   titles=[f'Laser OFF PSTH ({cellTag})', 'Laser ON PSTH'])
            elif exStyle == 2:
                plot_condition_scatter(extraAxs[0], exRow, '64Hz_off', '64Hz_on', 'Laser OFF', 'Laser ON',
                                       f'{name} example: {cellTag}',
                                       extraPoint=(exRow['64Hz_offToneLaserFiringRate'], exRow['64Hz_onToneLaserFiringRate'], 'Spontaneous'))
        else:
            axs[0].text(0.5, 0.5, 'No selective cell found', ha='center', va='center')
            for ax in extraAxs:
                ax.axis('off')
    panel_letter(exampleAxes[0] + extraAxes[0], 'C')
    panel_letter(exampleAxes[1] + extraAxes[1], 'D')

    # Panels E & F: distributions of the modulation index (colored by laser significance), with median and test against 0
    axE = fig.add_subplot(gs[rowSummary, 0:2])
    axF = fig.add_subplot(gs[rowSummary, 2:4])
    axG, axGdiff = fig.add_subplot(gs[rowSummary, 4:6]), None  # G is a slopegraph only (no difference panel)
    if pairStyle == 2:
        axG.set_box_aspect(SLOPE_BOX_ASPECT)  # same shape as the slopegraphs in Fig 4D
    if len(cells_df) > 0:
        bins = np.linspace(-1, 1, 51)
        colorSig = cp.TangoPalette['SkyBlue1']
        colorNS = '0.7'
        n_total = len(cells_df)
        weights = [np.ones(np.sum(~is_sig)) / n_total * 100, np.ones(np.sum(is_sig)) / n_total * 100]
        for ax, mi, name, labelText in [(axE, spont_mi, 'Spontaneous', 'Spontaneous'), (axF, evoked_mi, 'Evoked', 'Evoked')]:
            pZero = stat_vs_zero(figLabel, 'E' if name == 'Spontaneous' else 'F', f'{name} modulation index vs 0', mi)
            ok = np.isfinite(mi)
            med = np.nanmedian(mi)
            labelNS, labelSig = 'n.s.', 'p < 0.05'
            if distStyle == 0:
                ax.hist([mi[~is_sig & ok], mi[is_sig & ok]], bins=bins, weights=[weights[0][ok[~is_sig]], weights[1][ok[is_sig]]],
                        color=[colorNS, colorSig], edgecolor='k', stacked=True, label=[labelNS, labelSig])
                ax.axvline(0, color='k', linestyle='--', lw=1.2)  # zero: black dashed
                ax.set_xlim([-0.8,0.8])
                # ax.axvline(med, color=cp.TangoPalette['Orange2'], lw=3)  # median: the salient color
            elif distStyle == 1:
                draw_ecdf(ax, mi, 'k', f'all (n = {n_total} units)', lw=2)
                draw_ecdf(ax, mi[is_sig], colorSig, labelSig)
                draw_ecdf(ax, mi[~is_sig], colorNS, labelNS)
                ax.axvline(0, color='r', linestyle='--')
                ax.set_ylim(0, 1.02)
                ax.set_box_aspect(ECDF_BOX_ASPECT)
            else:
                draw_raincloud(ax, mi, 0, '0.5', orient='h', width=0.4,
                               dotColors=[colorSig if sig else colorNS for sig in is_sig])
                ax.axvline(0, color='r', linestyle='--')
                ax.set_ylim(-0.45, 0.95)
                ax.set_yticks([])
                ax.scatter([], [], s=12, color=colorNS, label=labelNS)
                ax.scatter([], [], s=12, color=colorSig, label=labelSig)
            ax.set_xlabel(f'{labelText} modulation index', fontsize=fontSizeLabels)
            ax.set_ylabel({0: 'Percentage of neurons (%)', 1: 'Cumulative fraction of neurons', 2: ''}[distStyle],
                          fontsize=fontSizeLabels)
            ax.tick_params(labelsize=fontSizeTicks)
            ax.set_title(f'{name} (n = {n_total} units)', fontsize=fontSizeLabels, pad=10)
            ax.text(0.97, 0.97, format_pval(pZero), transform=ax.transAxes, ha='right', va='top', fontsize=fontSizeTicks)
            ax.legend(fontsize=fontSizeTicks - 1, frameon=False, loc='upper left')
            extraplots.boxoff(ax)
            if distStyle == 2:
                ax.spines['left'].set_visible(False)

        # Panel G: paired comparison of the laser effect on spontaneous vs evoked activity
        pPair = stat_paired(figLabel, 'G', 'Modulation index: spontaneous vs evoked', spont_mi, evoked_mi)
        both = np.isfinite(spont_mi) & np.isfinite(evoked_mi)
        colorsG = [cp.TangoPalette['Butter2'], cp.TangoPalette['SkyBlue1']]
        sessAll = get_session_info(cells_df)
        if pairStyle == 0:
            for i in np.nonzero(both)[0]:
                axG.plot([0, 1], [spont_mi[i], evoked_mi[i]], '-', color='0.6', lw=0.4, alpha=0.5, zorder=1)
            plot_group_box_dots(axG, [spont_mi[both], evoked_mi[both]], ['Spontaneous', 'Evoked'], colors=colorsG)
            draw_session_lines(axG, spont_mi[both], evoked_mi[both], mask_session_info(sessAll, both))
            axG.axhline(0, color='r', ls='--', lw=0.8)
            axG.set_ylabel('Modulation index (AU)', fontsize=fontSizeLabels - 2)
            if np.any(both):
                yTop = max(np.max(spont_mi[both]), np.max(evoked_mi[both]))
                yRange = (yTop - min(np.min(spont_mi[both]), np.min(evoked_mi[both]))) or 0.1
                annotate_bracket(axG, 0, 1, yTop + 0.05 * yRange, pPair, 0.03 * yRange)
                axG.set_ylim(top=yTop + 0.25 * yRange)
        else:
            plot_paired_alt(axG, spont_mi, evoked_mi, ['Spont.', 'Evoked'], colorsG, pairStyle, pPair,
                            'Modulation index (AU)', 'Evoked - spont. MI (AU)', zeroLine=True, sessInfo=sessAll,
                            sessionMeansOnly=True, axDiff=axGdiff, showDiff=False)
        axG.set_title('Spontaneous vs evoked effect' if pairStyle != 2 else f'Spont. vs evoked (n = {int(both.sum())} units)',
                      fontsize=fontSizeLabels - 2, pad=18)
    panel_letter(axE, 'E')
    panel_letter(axF, 'F')
    panel_letter(axG, 'G')
    if pairStyle != 1 and len(cells_df) > 0:  # the ECDF version of G has no session lines
        add_session_note(axG, [get_session_info(cells_df)], y=-0.16)

    finish_figure(fig, 'figure1_prototype' if hemi_name == 'pooled' else f'figure1_prototype_{hemi_name}', 'fig1', styles, savefig, outSubDir, extension)
    return fig


# ==========================================
# FIGURE 2: Frequency tuning (Pooled)
# ==========================================
# ---------------------------------------------------------------------------
# Shared helpers for figures 2-4
# ---------------------------------------------------------------------------
_stimFreqCache = {}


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


_trialInfoCache = {}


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


_trialRateCache = {}


def get_trial_rates_each_freq(dbRow, key):
    """
    Firing rate (spk/s, in the eventKey window) of every trial for each tone frequency, for one condition of one cell
    (key like '64Hz_off' / '64Hz_on'). Returns a list (one array per frequency). Loads the cell's ephys data once.
    """
    cell = ephyscore.Cell(dbRow)
    cacheKey = (str(cell), sessionType)
    timeRanges = studyparams.TIME_RANGES_AM if 'AM' in sessionType else studyparams.TIME_RANGES_FREQ
    window = timeRanges['Evoked' if eventKey == 'BTR' else eventKey]
    if cacheKey not in _trialRateCache:
        ephysData, bdata = cell.load(sessionType)
        freqEachTrial = np.asarray(bdata['currentFreq'])
        events = np.asarray(ephysData['events']['stimOn'])
        if len(events) == len(freqEachTrial) + 1:
            events = events[:len(freqEachTrial)]
        spikeTimes, _, indexLimits = spikesanalysis.eventlocked_spiketimes(ephysData['spikeTimes'], events, [-0.5, 1.0])
        counts = spikesanalysis.spiketimes_to_spikecounts(spikeTimes, indexLimits, window)[:, 0]
        _trialRateCache[cacheKey] = (np.asarray(bdata['currentMod']), freqEachTrial, np.asarray(bdata['laserTrial']),
                                     counts / (window[1] - window[0]))
    modEachTrial, freqEachTrial, laserEachTrial, rateEachTrial = _trialRateCache[cacheKey]
    mod, laser = int(key.split('Hz')[0]), int(key.endswith('_on'))
    return [rateEachTrial[(modEachTrial == mod) & (laserEachTrial == laser) & (freqEachTrial == f)]
            for f in np.unique(freqEachTrial)]


def frequency_tests(dbRow, keyA, keyB):
    """
    Mann-Whitney U test of the trial firing rates in condition A vs B at each tone frequency, Holm-corrected across
    frequencies. Returns the corrected p-value for each frequency (NaN if a condition has no trials).
    """
    ratesA, ratesB = get_trial_rates_each_freq(dbRow, keyA), get_trial_rates_each_freq(dbRow, keyB)
    pvals = np.full(len(ratesA), np.nan)
    for i, (a, b) in enumerate(zip(ratesA, ratesB)):
        if len(a) > 1 and len(b) > 1:
            pvals[i] = 1.0 if (np.ptp(np.concatenate([a, b])) == 0) else stats.mannwhitneyu(a, b).pvalue
    ok = np.isfinite(pvals)
    holm = np.full(len(pvals), np.nan)
    if ok.any():
        order = np.argsort(pvals[ok])
        m = ok.sum()
        adj = np.minimum(1, np.maximum.accumulate((m - np.arange(m)) * pvals[ok][order]))
        tmp = np.empty(m)
        tmp[order] = adj
        holm[ok] = tmp
    return pvals, holm


def plot_tuning_curves(ax, dbRow, conditions, title='', ylabel=True, statLabel=None):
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
    ax.legend(frameon=False, fontsize=fontSizeTicks - 3, loc='upper left', ncol=1, handlelength=1.6,
              borderaxespad=0.2, labelspacing=0.3)
    extraplots.boxoff(ax)


def keep_right_margin(fig):
    """
    Keep the whitespace between the axes and the right edge of the figure when saving with bbox_inches='tight'
    (which otherwise crops to the content, so gridspec right<1 has no visible effect). Adds an invisible patch at the
    right edge of the canvas.
    """
    from matplotlib.patches import Rectangle
    fig.add_artist(Rectangle((0.995, 0.5), 0.005, 0.001, transform=fig.transFigure, facecolor='none', edgecolor='none'))


def panel_letter(axes, letter):
    """
    Register the letter of a panel. axes: an Axes or a list of Axes that make up the panel. The letters are placed by
    finish_figure at the top-left corner of each panel's full extent (axes, titles, labels), so they never overlap
    anything and always sit at the same position relative to their panel.
    """
    axes = list(axes) if isinstance(axes, (list, tuple)) else [axes]
    axes = [ax for ax in axes if ax is not None]
    if axes:
        fig = axes[0].figure
        if not hasattr(fig, '_panelLetters'):
            fig._panelLetters = []
        fig._panelLetters.append((axes, letter))


def place_panel_letters(fig):
    from matplotlib.transforms import Bbox, ScaledTranslation
    fig.draw_without_rendering()  # lays out axes (aspect, tick labels, titles) so extents can be measured
    renderer = fig._get_renderer()
    for axes, letter in getattr(fig, '_panelLetters', []):
        boxes = []
        for ax in axes:
            for bb in (ax.get_tightbbox(renderer), ax.get_window_extent(renderer)):
                if bb is not None and bb.width > 0 and bb.height > 0:
                    boxes.append(bb)
        if not boxes:
            continue
        bb = Bbox.union(boxes).transformed(fig.transFigure.inverted())
        fig.text(bb.x0, bb.y1, letter, ha='left', va='bottom', fontsize=fontSizePanel - 6, fontweight='bold',
                 transform=fig.transFigure + ScaledTranslation(0, 2 / 72, fig.dpi_scale_trans))
    fig._panelLetters = []


def save_figure_file(fig, baseName, figKey, styles, outSubDir='', extension='.svg'):
    """
    Save one drawn page of a main figure as <outputDir>/<sessionType>/<outSubDir>/<baseName><extension>. When the figure has
    several pages (FIGURE_PAGE_STYLES[figKey]) the page number is appended to the name. Returns the path written.
    """
    pages = FIGURE_PAGE_STYLES.get(figKey, [])
    if len(pages) > 1 and styles in pages:
        baseName = f'{baseName}_page{pages.index(styles) + 1}'
    outDir = os.path.join(outputDir, sessionType, outSubDir)
    os.makedirs(outDir, exist_ok=True)
    path = os.path.join(outDir, baseName + '.' + extension.lstrip('.'))
    fig.savefig(path, bbox_inches='tight', pad_inches=FIGURE_PAD_INCHES)
    return path


def finish_figure(fig, baseName=None, figKey=None, styles=None, savefig=False, outSubDir='', extension='.svg'):
    """Place the panel letters; call as the last step of a main figure. savefig: also save it (see save_figure_file)."""
    place_panel_letters(fig)
    if savefig:
        save_figure_file(fig, baseName, figKey, styles, outSubDir, extension)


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


def plot_si_off_vs_on(ax, si_off, si_on, title, statFigure, statPanel, statName, alternative='two-sided',
                      max_val=None, titleSize=None, labelSize=None, style=0, sessInfo=None, sessionMeansOnly=False,
                      axDiff=None, showN=True):
    """
    Selectivity (metricAnnotation) with vs without silencing, Wilcoxon test. style 0: symlog scatter, mean marker,
    rotated difference histogram; 1: slopegraph; 2: raincloud of the on - off differences.
    """
    si_off = np.asarray(si_off, dtype=float)
    si_on = np.asarray(si_on, dtype=float)
    labelSize = labelSize or fontSizeLabels
    titleSize = titleSize or fontSizeLabels
    if style != 0:
        pval = stat_paired(statFigure, statPanel, statName, si_off, si_on, alternative=alternative)
        plot_si_paired_alt(ax, si_off, si_on, 'off', 'on', title, style, pval, titleSize=titleSize, sessInfo=sessInfo,
                           sessionMeansOnly=sessionMeansOnly, axDiff=axDiff, showN=showN)
        return pval
    ax.scatter(si_off, si_on, color='gray', s=5, alpha=0.4)
    if max_val is None:
        raw = np.nanmax([np.nanmax(si_off), np.nanmax(si_on)]) if len(si_off) > 0 else 10
        max_val = 1.35 * (raw if np.isfinite(raw) else 10.0)
    ax.plot([0, max_val], [0, max_val], 'k--')
    ax.plot(np.nanmean(si_off), np.nanmean(si_on), '+m', ms=10, mew=2, zorder=20)
    ax.set_xlabel(f'SI off ({metricAnnotation})', fontsize=labelSize)
    ax.set_ylabel(f'SI on ({metricAnnotation})', fontsize=labelSize)
    if USE_SYMLOG_SCALE:
        ax.set_yscale('symlog')
        ax.set_xscale('symlog')
    ax.set_xlim([0, max_val])
    ax.set_ylim([0, max_val])
    ax.set_aspect('equal', adjustable='box')
    ax.set_title(title, fontsize=titleSize, pad=14)
    draw_rotated_difference_histogram(ax, si_off, si_on, max_val)
    extraplots.boxoff(ax)
    pval = stat_paired(statFigure, statPanel, statName, si_off, si_on, alternative=alternative)
    ax.text(0.05, 0.9, format_pval(pval), transform=ax.transAxes, fontsize=fontSizeTicks - 1)
    return pval


def draw_setup_cartoon(ax, inactivated, recorded):
    """Simple dorsal-view cartoon: [inactivated] hemisphere under the laser, probe in the [recorded] hemisphere."""
    from matplotlib.patches import Ellipse
    xHemi = {'L': -1.0, 'R': 1.0}
    for side, x in xHemi.items():
        isInact = (side == inactivated)
        ax.add_patch(Ellipse((x, 0), 1.7, 2.6, facecolor=cp.TangoPalette['SkyBlue1'] if isInact else '0.85',
                             edgecolor='k', lw=1.5, alpha=0.6 if isInact else 1.0))
        ax.text(x, -1.65, f'{side} AC', ha='center', va='top', fontsize=fontSizeLabels - 2)
    # Laser over the inactivated hemisphere
    xl = xHemi[inactivated]
    for dx in (-0.35, 0, 0.35):
        ax.plot([xl + dx * 0.5, xl + dx], [2.2, 0.6], color=cp.TangoPalette['SkyBlue2'], lw=2)
    ax.plot([xl - 0.25, xl + 0.25], [2.3, 2.3], color='k', lw=5, solid_capstyle='butt')
    ax.text(xl, 2.55, 'Laser', ha='center', va='bottom', fontsize=fontSizeLabels - 3)
    # Probe in the recorded hemisphere
    xp = xHemi[recorded]
    ax.plot([xp, xp], [0.2, 2.2], color='k', lw=2)
    ax.plot([xp], [0.2], 'v', color='k', ms=6)
    ax.text(xp, 2.55, 'Probe', ha='center', va='bottom', fontsize=fontSizeLabels - 3)
    # Direction of the manipulation: inactivated -> recorded
    ax.annotate('', xy=(xHemi[recorded] * 0.35, -0.2), xytext=(xHemi[inactivated] * 0.35, -0.2),
                arrowprops=dict(arrowstyle='->', lw=2, color='r'))
    ax.set_xlim(-2.4, 2.4)
    ax.set_ylim(-2.2, 3.3)
    ax.set_aspect('equal')
    ax.axis('off')
    ax.set_title(f'{inactivated}->{recorded}: inactivate {inactivated}, record {recorded}', fontsize=fontSizeLabels - 2)


def median_mad(x):
    """Median and median absolute deviation (unscaled: median(|x - median(x)|))."""
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if len(x) == 0:
        return np.nan, np.nan
    return np.median(x), 1.2533*(stats.median_abs_deviation(x, scale='normal')/np.sqrt(len(x)))


def mean_ci95(x):
    """Mean and t-based 95% confidence interval half-width."""
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if len(x) < 2:
        return (np.mean(x) if len(x) else np.nan), np.nan
    return np.mean(x), stats.t.ppf(0.975, len(x) - 1) * stats.sem(x)


def plot_figure2(celldb, selected, hemi_name, styles=None, savefig=False, outSubDir='', extension='.svg'):
    """
    Frequency tuning to fast AM is affected by contralateral silencing (e.g., L->R group).
    A-C: example cells (laser off vs on) showing loss, widening and sharpening of tuning.
    D: selectivity with vs without silencing.
    styles (see FIGURE_PAGE_STYLES['fig2']) selects the visualization method; returns the figure. Hemisphere name
    'pooled' is used for the pooled-hemispheres version.
    savefig: save the figure from inside this function (default False; save_multipage writes the PDF). outSubDir: its
    subdirectory of the session's output directory ('' = the top of it). extension: file type, e.g. '.svg', '.png'.
    """
    styles = styles or FIGURE_PAGE_STYLES['fig2'][0]
    style = styles['all']
    print(f"Generating Figure 2 ({hemi_name}), styles {styles}...")
    fig = plt.figure(figsize=(15, 10))
    gs = gridspec.GridSpec(2, 3, hspace=0.5, wspace=0.35, height_ratios=[1, 1.4] if style == 2 else None)
    gs.update(top=0.84, right=0.98, bottom=0.15)
    fig2Label = f'Fig2 ({HEMI_LABEL.get(hemi_name, hemi_name)})'
    if hemi_name in HEMI_LABEL:
        fig.suptitle(f'{HEMI_LABEL[hemi_name]} (inactivate {hemi_name[0]}, record {hemi_name[1]}): '
                     f'64 Hz AM tuning, intact vs inactivated', fontsize=fontSizeLabels + 2)
    elif hemi_name == 'pooled':
        fig.suptitle('64 Hz AM tuning, intact vs inactivated', fontsize=fontSizeLabels + 2)
    selected_indices = np.nonzero(selected)[0]
    cells_df = celldb.iloc[selected_indices]

    chosen = select_tuning_change_examples(cells_df) if len(cells_df) > 0 else {}
    for indp, (kind, letter, desc) in enumerate([('loss', 'A', 'Loss of tuning'), ('widening', 'B', 'Widening of tuning'),
                                                 ('sharpening', 'C', 'Sharpening of tuning')]):
        pos = chosen.get(kind)
        if pos is None:
            ax = fig.add_subplot(gs[0, indp])
            ax.text(0.5, 0.5, f'No example found\n({desc.lower()})', ha='center', va='center')
            ax.axis('off')
            axsEx = [ax]
        else:
            dbRow = cells_df.iloc[pos]
            ffOff = float(dbRow['64Hz_offTone' + metricAnnotation + eventKey])
            ffOn = float(dbRow['64Hz_onTone' + metricAnnotation + eventKey])
            axsEx = draw_tuning_example(fig, gs[0, indp], style, dbRow, '64Hz_off', '64Hz_on',
                                        f'Laser OFF: Fano factor = {ffOff:.1f}', f'Laser ON: Fano factor = {ffOn:.1f}',
                                        f'{desc}\nCell #{selected_indices[pos]:04d} ({dbRow.subject})',
                                        statLabel=fig2Label)
        panel_letter(axsEx, letter)

    if style == 2:  # estimation plot: slopegraph on top, difference panel below
        subGsD = gs[1, 1].subgridspec(2, 1, hspace=0.45, height_ratios=[1.5, 1])  # taller slopegraph (two-line y label)
        axD, axDdiff = fig.add_subplot(subGsD[0]), fig.add_subplot(subGsD[1])
        axD.set_box_aspect(SLOPE_BOX_ASPECT)
        axDdiff.set_box_aspect(DIFF_BOX_ASPECT)
    else:
        axD, axDdiff = fig.add_subplot(gs[1, 1]), None
    if len(cells_df) > 0:
        si_off = cells_df['64Hz_offTone' + metricAnnotation + eventKey].values.astype(float)
        si_on = cells_df['64Hz_onTone' + metricAnnotation + eventKey].values.astype(float)
        nSharp, nWiden = int(np.sum(si_on > si_off)), int(np.sum(si_on < si_off))  # selectivity up / down
        titleD = (f'Frequency selectivity with vs without\ncontralateral silencing (n = {len(cells_df)} units)' if style == 0 else
                  f'Frequency selectivity with vs without\ncontralateral silencing (n = {len(cells_df)} units)\n'
                  f'sharpened {nSharp}, widened {nWiden}')
        plot_si_off_vs_on(axD, si_off, si_on, titleD,
                          fig2Label, 'D', f'Selectivity ({metricAnnotation}), 64 Hz: laser off vs on', style=style,
                          sessInfo=get_session_info(cells_df), sessionMeansOnly=True, axDiff=axDdiff,
                          titleSize=fontSizeLabels if style == 0 else fontSizeTicks - 2)
        stat_binomial(fig2Label, 'D', 'Number of cells sharpened vs flattened', nSharp, nSharp + nWiden)
        if style == 0:  # on the other pages the counts are in the (narrow) panel's title
            axD.text(0.95, 0.05, f'Sharpened: {nSharp}\nWidened: {nWiden}', transform=axD.transAxes,
                     ha='right', va='bottom', fontsize=fontSizeTicks - 2)
    panel_letter([axD, axDdiff], 'D')
    if style == 0:
        axD.title.set_y(1.08)
    if style == 2 and len(cells_df) > 0:
        add_mouse_legend(fig, get_session_info(cells_df)[0])

    finish_figure(fig, 'figure2_prototype' if hemi_name == 'pooled' else f'figure2_prototype_{hemi_name}', 'fig2', styles, savefig, outSubDir, extension)
    return fig


# ==========================================
# FIGURE 3: Freq tuning depending on AM rate
# ==========================================
def plot_si_slow_vs_fast(ax, cells_df, label='', max_val=None, style=0, axDiff=None, statFigure='Fig3',
                         sessionMeansOnly=False, titleLabel=None):
    """
    Laser-off selectivity (metricAnnotation) at 4 Hz vs 64 Hz AM, with Wilcoxon test. style 0: scatter with
    rotated difference histogram; 1: slopegraph; 2: raincloud of the fast - slow differences.
    """
    si_slow = cells_df['4Hz_offTone' + metricAnnotation + eventKey]
    si_fast = cells_df['64Hz_offTone' + metricAnnotation + eventKey]
    shown = label if titleLabel is None else titleLabel  # label used in the figure text (statistics keep `label`)
    if style != 0:
        pval = stat_paired(statFigure, 'B/D', f'{label}: selectivity ({metricAnnotation}) 4 Hz vs 64 Hz, laser off', si_slow, si_fast)
        plot_si_paired_alt(ax, si_slow, si_fast, 'slow 4 Hz', 'fast 64 Hz', (f'{shown}\n' if shown else '') + f'Selectivity, laser off (n = {len(cells_df)} units)',
                           style, pval, sessInfo=get_session_info(cells_df), axDiff=axDiff,
                           sessionMeansOnly=sessionMeansOnly)
        return

    ax.scatter(si_slow, si_fast, color='gray', s=5, alpha=0.4)
    if max_val is None:
        max_val_raw = max(np.nanmax(si_slow), np.nanmax(si_fast)) if len(si_slow) > 0 else 30
        if np.isnan(max_val_raw) or np.isinf(max_val_raw):
            max_val_raw = 30.0
        max_val = 1.35 * max_val_raw
    ax.plot([0, max_val], [0, max_val], 'k--')

    # Plot population mean point
    med_slow = np.nanmean(si_slow)
    med_fast = np.nanmean(si_fast)
    ax.plot(med_slow, med_fast, '+m', ms=10, mew=2, zorder=20)

    ax.set_xlabel(f'SI Slow 4Hz ({metricAnnotation})', fontsize=fontSizeLabels)
    ax.set_ylabel(f'SI Fast 64Hz ({metricAnnotation})', fontsize=fontSizeLabels)
    if USE_SYMLOG_SCALE:
        ax.set_yscale('symlog')
        ax.set_xscale('symlog')
    ax.set_xlim([0, max_val])
    ax.set_ylim([0, max_val])
    ax.set_aspect('equal', adjustable='box')
    ax.set_title((f'{shown} s' if shown else 'S') + f'electivity, laser off (n = {len(cells_df)} units)', fontsize=fontSizeLabels, pad=14)

    # Draw miniature rotated difference histogram
    draw_rotated_difference_histogram(ax, si_slow, si_fast, max_val)
    extraplots.boxoff(ax)

    # Stats
    pval = stat_paired(statFigure, 'B/D', f'{label}: selectivity ({metricAnnotation}) 4 Hz vs 64 Hz, laser off', si_slow, si_fast)
    ax.text(0.05, 0.9, format_pval(pval), transform=ax.transAxes, fontsize=fontSizeTicks)


def am_rate_modulation_index(cells_df):
    """Per-neuron (SI64 - SI4)/(SI64 + SI4) using the laser-off selectivity (metricAnnotation)."""
    si_slow = cells_df['4Hz_offTone' + metricAnnotation + eventKey].values.astype(float)
    si_fast = cells_df['64Hz_offTone' + metricAnnotation + eventKey].values.astype(float)
    mi = studyutils.modulation_index(si_fast, si_slow)
    return mi[np.isfinite(mi)]


def plot_group_box_dots(ax, valuesEachGroup, labels, colors=None, jitter=0.12, seed=0, pVsZero=None):
    """Box plots with overlaid jittered dots, one box per group. pVsZero: optional p-value per group, shown under its label."""
    rng = np.random.default_rng(seed)
    for indg, vals in enumerate(valuesEachGroup):
        vals = np.asarray(vals, dtype=float)
        vals = vals[np.isfinite(vals)]
        if len(vals) == 0:
            continue
        color = colors[indg] if colors is not None else '0.5'
        bp = ax.boxplot(vals, positions=[indg], widths=0.5, showfliers=False, patch_artist=True, manage_ticks=False)
        for box in bp['boxes']:
            box.set(facecolor=color, alpha=0.3, edgecolor='k')
        for med in bp['medians']:
            med.set(color='k', lw=2)
        ax.scatter(indg + rng.uniform(-jitter, jitter, len(vals)), vals, s=7, color=color, alpha=0.7, zorder=3)
    ax.set_xticks(range(len(valuesEachGroup)))
    ax.set_xticklabels([f'{lab}\n(n = {np.sum(np.isfinite(np.asarray(v, dtype=float)))} units)'
                        + (f'\n{format_pval(pVsZero[i], "vs 0: p = ")}' if pVsZero is not None else '')
                        for i, (lab, v) in enumerate(zip(labels, valuesEachGroup))], fontsize=fontSizeTicks - 1)
    extraplots.boxoff(ax)


def annotate_bracket(ax, x1, x2, y, pval, height):
    """Draw a significance bracket between x1 and x2 at height y."""
    ax.plot([x1, x1, x2, x2], [y - height, y, y, y - height], 'k-', lw=1)
    sig_text(ax, (x1 + x2) / 2, y + height * 0.3, pval, va='bottom')


def _plot_figure3(groups, styles, statFigure, title, baseName, savefig=False, outSubDir='', extension='.svg'):
    """
    Frequency tuning depends on AM rate (laser off). Setup placeholder on top; for each group of cells: example
    tuning curves for 4 vs 64 Hz AM (A, C) and a summary of selectivity for slow vs fast AM across all selected
    neurons (B, D). styles (see FIGURE_PAGE_STYLES['fig3']) selects the visualization method; returns the figure.
    groups: list of dicts with name, label, summaryLabel, df (selected cells), idx (their positions in the database
    they came from), letterEx, letterSum. statFigure is the label used in the statistics table.
    """
    style = styles['all']
    nG = len(groups)
    print(f"Generating {statFigure}, styles {styles}...")
    fig = plt.figure(figsize=(13, 6 + 5 * nG))
    gs = gridspec.GridSpec(1 + nG, 2, hspace=0.6, wspace=0.3, height_ratios=[0.6] + [1] * nG)
    gs.update(top=0.94, right=0.98)
    fig.suptitle(title, fontsize=fontSizeLabels + 2)

    axSetup = fig.add_subplot(gs[0, :])  # setup graphic: left blank (added by hand); this row has no panel letter
    axSetup.axis('off')

    # Shared axis limit for the selectivity scatters
    allSI = [grp['df'][[f'{m}Hz_offTone' + metricAnnotation + eventKey for m in (4, 64)]].values.ravel().astype(float)
             for grp in groups if len(grp['df']) > 0]
    maxSI = np.nanmax(np.concatenate(allSI)) if len(allSI) > 0 else 30.0
    sharedMax = 1.35 * maxSI if np.isfinite(maxSI) and maxSI > 0 else 30.0

    axesSlope, axesDiff = [], []
    for indg, grp in enumerate(groups):
        df, label = grp['df'], grp['label']
        shownLabel = '' if grp['name'] == 'pooled' else grp['label']  # no 'pooled' on the figure

        # Example tuning curves: the neuron most selective for fast AM and the one most selective for slow AM
        subGsEx = gs[1 + indg, 0].subgridspec(1, 2, wspace=0.55 if style == 1 else 0.35)
        picks = []
        if len(df) > 0:
            # (fast - slow)/(fast + slow): the maximum is the most fast-AM selective neuron
            mi = studyutils.modulation_index(df['4Hz_offTone' + metricAnnotation + eventKey].values.astype(float),
                                             df['64Hz_offTone' + metricAnnotation + eventKey].values.astype(float))
            mi = np.where(np.isfinite(mi), mi, np.nan)
            # prefer neurons whose tuning peak (at the rate they prefer) is inside the tested frequency range
            def peak_inside(rate):
                pk = np.array([int(np.argmax(np.asarray(v, dtype=float))) for v in df[f'{rate}Hz_offToneFiringRateEachFreq{eventKey}']])
                return (pk >= 2) & (pk <= studyparams.N_FREQ - 3)
            miFast = np.where(peak_inside(64), mi, np.nan)
            miSlow = np.where(peak_inside(4), mi, np.nan)
            if not np.any(np.isfinite(miFast)):
                miFast = mi
            if not np.any(np.isfinite(miSlow)):
                miSlow = mi
            picks = [('Fast-AM selective', int(np.nanargmax(miFast))), ('Slow-AM selective', int(np.nanargmin(miSlow)))] \
                if np.any(np.isfinite(mi)) else []
        axEx = []
        for indp in range(2):
            if indp < len(picks):
                desc, pos = picks[indp]
                dbRow = df.iloc[pos]
                axEx.append(draw_tuning_example(fig, subGsEx[0, indp], style, dbRow, '4Hz_off', '64Hz_off', '4 Hz AM',
                                                '64 Hz AM',
                                                (f'{shownLabel}: ' if shownLabel else '') + f'{desc}\nCell #{grp["idx"][pos]:04d} ({dbRow.subject})',
                                                showYLabel=(indp == 0), statLabel=statFigure)[0])
            else:
                axOff = fig.add_subplot(subGsEx[0, indp])
                axOff.axis('off')
                axEx.append(axOff)
        panel_letter(axEx, grp['letterEx'])

        # Summary: selectivity for slow vs fast AM across all selected neurons
        if style == 2:  # estimation plot: slopegraph on top, difference panel below
            subGsSum = gs[1 + indg, 1].subgridspec(2, 1, hspace=0.45, height_ratios=[1.5, 1])
            axSum, axSumDiff = fig.add_subplot(subGsSum[0]), fig.add_subplot(subGsSum[1])
            axSum.set_box_aspect(SLOPE_BOX_ASPECT)
            axSumDiff.set_box_aspect(DIFF_BOX_ASPECT)
        else:
            axSum, axSumDiff = fig.add_subplot(gs[1 + indg, 1]), None
        axesSlope.append(axSum)
        axesDiff.append(axSumDiff)
        if len(df) > 0:
            plot_si_slow_vs_fast(axSum, df, grp['summaryLabel'], max_val=sharedMax, style=style, axDiff=axSumDiff,
                                 statFigure=statFigure, sessionMeansOnly=True,
                                 titleLabel='' if grp['name'] == 'pooled' else None)
        panel_letter([axSum, axSumDiff], grp['letterSum'])

    if style == 2:  # the slopegraph panels share one y range and so do the difference panels
        unify_ylims(axesSlope, includeZero=False)
        unify_ylims(axesDiff)

    # AM-rate modulation index: test against 0 in each group, and hemisphere comparison when both are present
    byName = {grp['name']: grp for grp in groups}
    if 'LR' in byName and 'RL' in byName:
        stat_two_groups(statFigure, 'B/D', f'AM-rate modulation index: {HEMI_LABEL["RL"]} vs {HEMI_LABEL["LR"]}',
                        am_rate_modulation_index(byName['RL']['df']), am_rate_modulation_index(byName['LR']['df']))
    for grp in sorted(groups, key=lambda g: g['name'] != 'RL'):  # R->L first, as before
        m = am_rate_modulation_index(grp['df'])
        stat_vs_zero(statFigure, 'B/D', f'{grp["label"]}: AM-rate modulation index vs 0', m)
        if len(m) > 0 and RECORD_STATS:
            print(f"  {statFigure} {grp['label']}: median AM-rate MI = {np.median(m):.3f} (n = {len(m)} units)")

    if style == 2:
        add_mouse_legend(fig, np.concatenate([get_session_info(grp['df'])[0] for grp in groups if len(grp['df']) > 0]
                                             + [np.array([], dtype=str)]))

    finish_figure(fig, baseName, 'fig3', styles, savefig, outSubDir, extension)
    return fig


def plot_figure3(celldb_LR, selected_LR, celldb_RL, selected_RL, styles=None, savefig=False, outSubDir='', extension='.svg'):
    """
    Figure 3 with the recorded hemispheres shown separately (right AC = L->R group, left AC = R->L group).
    savefig: save the figure from inside this function (default False; save_multipage writes the PDF). outSubDir: its
    subdirectory of the session's output directory ('' = the top of it). extension: file type, e.g. '.svg', '.png'.
    """
    styles = styles or FIGURE_PAGE_STYLES['fig3'][0]
    groups = []
    for name, cdb, sel, letterEx, letterSum, recorded in [('LR', celldb_LR, selected_LR, 'A', 'B', 'right'),
                                                          ('RL', celldb_RL, selected_RL, 'C', 'D', 'left')]:
        groups.append(dict(name=name, label=HEMI_LABEL[name], summaryLabel=f'{HEMI_LABEL[name]} ({recorded} AC)',
                           df=cdb.iloc[np.nonzero(sel)[0]], idx=np.nonzero(sel)[0], letterEx=letterEx, letterSum=letterSum))
    return _plot_figure3(groups, styles, 'Fig3', 'Selectivity for slow vs fast AM (laser off)', 'figure3_prototype_hemiseparate',
                         savefig, outSubDir, extension)


def plot_figure3_pooled(celldb_pooled, selected_pooled, styles=None, savefig=False, outSubDir='', extension='.svg'):
    """
    Figure 3 with the hemispheres pooled (one group of all selected cells).
    savefig: save the figure from inside this function (default False; save_multipage writes the PDF). outSubDir: its
    subdirectory of the session's output directory ('' = the top of it). extension: file type, e.g. '.svg', '.png'.
    """
    styles = styles or FIGURE_PAGE_STYLES['fig3'][0]
    groups = [dict(name='pooled', label='pooled', summaryLabel='pooled (both ACs)',
                   df=celldb_pooled.iloc[np.nonzero(selected_pooled)[0]], idx=np.nonzero(selected_pooled)[0],
                   letterEx='A', letterSum='B')]
    return _plot_figure3(groups, styles, 'Fig3 (pooled)', 'Selectivity for slow vs fast AM (laser off)', 'figure3_prototype',
                         savefig, outSubDir, extension)


# ==========================================
# FIGURE 4: Contrahemispheric modulation differs between hemis
# ==========================================
def plot_paired_imi(ax, groups, modRates=(4, 64), style=0, axDiff=None, showDiff=True):
    """
    MI ({mod}Hz_ToneLaserModulation) at each AM rate for each hemisphere, with a paired Wilcoxon test of 4 Hz vs
    64 Hz per hemisphere. style 0: box plots with each neuron's values linked across AM rates; 1: ECDFs of the
    MI at each AM rate; 2: estimation plot (slopegraph + effect-size axis of last - first AM rate).

    Args:
        groups: list of (hemisphere label, cells DataFrame).
    Returns:
        pairedEachGroup (dict): label -> array (nMod, nCells) of MI for neurons valid at every rate.
    """
    nMod = len(modRates)
    if nMod != 2:
        style = 0
    pairedEachGroup = {}
    xticks, xticklabels = [], []
    diffsEach = []
    for indg, (label, df) in enumerate(groups):
        vals = np.array([df[f'{mod}Hz_ToneLaserModulation{eventKey}'].values.astype(float) for mod in modRates]) \
            if len(df) else np.empty((nMod, 0))
        keep = np.all(np.isfinite(vals), axis=0)
        vals = vals[:, keep]
        sess = mask_session_info(get_session_info(df), keep) if len(df) else None
        pairedEachGroup[label] = vals
        xpos = indg * (nMod + 1) + np.arange(nMod)
        color = HEMI_COLORS.get(label, '0.5')
        if style == 0:
            for indc in range(vals.shape[1]):
                ax.plot(xpos, vals[:, indc], '-', color='0.6', lw=0.4, alpha=0.5, zorder=1)
            for i in range(nMod):
                if vals.shape[1] == 0:
                    continue
                bp = ax.boxplot(vals[i], positions=[xpos[i]], widths=0.6, showfliers=False,
                                patch_artist=True, manage_ticks=False)
                for box in bp['boxes']:
                    box.set(facecolor=color, alpha=0.3, edgecolor='k')
                for med in bp['medians']:
                    med.set(color='k', lw=2)
                ax.scatter(np.full(vals.shape[1], xpos[i]), vals[i], s=7, color=color, zorder=3)
            if sess is not None and vals.shape[1] > 0:
                draw_session_lines(ax, vals[0], vals[1], sess, xpos=xpos)
        elif style == 1:
            for i, mod in enumerate(modRates):
                draw_ecdf(ax, vals[i], color, f'{mod} Hz (n = {vals.shape[1]} units)', ls='--' if i == 0 else '-')
        else:
            yLim = draw_session_slopes(ax, vals[0], vals[1], sess, xpos=xpos) \
                if sess is not None and vals.shape[1] > 0 else None  # per-session means only
            if yLim is not None:
                cur = ax.get_ylim()  # the y axis is shared between hemispheres, so keep the union of the ranges
                ax.set_ylim(min(cur[0], yLim[0]), max(cur[1], yLim[1]))
            else:
                draw_slopegraph(ax, vals[0], vals[1], xpos=xpos, colors=(color, color))
            diffsEach.append((vals[1] - vals[0], color, f'{label}\n{modRates[-1]}-{modRates[0]} Hz'))
        if vals.shape[1] > 0:
            # MI against 0 at each AM rate, and paired comparison of the AM rates
            for i, mod in enumerate(modRates):
                stat_vs_zero('Fig4', 'F', f'{label} {mod} Hz: MI vs 0', vals[i])
            pval = stat_paired('Fig4', 'F', f'{label}: MI {modRates[0]} Hz vs {modRates[-1]} Hz', vals[0], vals[-1])
            if style == 2:  # slopegraph: the bracket is drawn once the (shared) y range is known, see plot_figure4
                ax._pairedBracket = (xpos[0], xpos[-1], pval)
            else:
                sig_text(ax, 0.5 if style == 1 else np.mean(xpos), 1.0, pval,
                         transform=ax.transAxes if style == 1 else ax.get_xaxis_transform(), ha='center')
            if RECORD_STATS:
                print(f"  Fig4 {label}: median MI " +
                      ", ".join(f"{mod}Hz={np.median(vals[i]):.3f}" for i, mod in enumerate(modRates)) +
                      f" (n = {vals.shape[1]} units), paired Wilcoxon {format_pval(pval)}")
        xticks.extend(xpos)
        if style == 2 and len(groups) == 1:  # narrow panel: n is in the title, the group in the title / difference label
            xticklabels.extend([f'{mod} Hz' for mod in modRates])
        else:
            xticklabels.extend([f'{label}\n{mod} Hz\n(n = {vals.shape[1]} units)' for mod in modRates])
    if style == 1:
        ax.axvline(0, color='r', ls='--', lw=0.8, zorder=0)
        ax.set_xlabel('MI', fontsize=fontSizeLabels - 2)
        ax.set_ylabel('Cumulative fraction of neurons', fontsize=fontSizeLabels - 2)
        ax.set_ylim(0, 1.02)
        ax.legend(frameon=False, fontsize=fontSizeTicks - 3, loc='upper left')
        ax.set_box_aspect(ECDF_BOX_ASPECT)
        extraplots.boxoff(ax)
        return pairedEachGroup
    ax.axhline(0, color='k' if style == 0 else 'r', ls='--', lw=0.8, zorder=0)
    ax.set_xticks(xticks)
    ax.set_xticklabels(xticklabels, fontsize=fontSizeTicks - 3)
    ax.set_ylabel('MI\n(mean $\\pm$ SEM)' if style == 2 else 'MI', fontsize=fontSizeLabels - 3 if style == 2 else fontSizeLabels - 2)
    extraplots.boxoff(ax)
    if style == 2 and diffsEach and showDiff:
        diffArgs = ([d[0] for d in diffsEach], [d[1] for d in diffsEach], [d[2] for d in diffsEach], 'MI difference')
        if axDiff is not None:
            draw_difference_axis(axDiff, *diffArgs)
        else:
            append_difference_axis(ax, *diffArgs)
    return pairedEachGroup


def plot_figure4(celldb_LR, selected_LR, celldb_RL, selected_RL, styles=None, savefig=False, outSubDir='', extension='.svg'):
    """
    Contrahemispheric modulation of frequency tuning differs between hemispheres.
    A, B: setup cartoons (R->L, L->R). C: selectivity with/without silencing for slow and fast AM per hemisphere.
    D: MI for slow and fast AM on the same axes, one axes per hemisphere. E: median MI with MAD,
    slow and fast AM on separate axes, hemispheres compared on the same axes. F: median fast MI - slow MI
    (paired neurons) compared between hemispheres.
    styles (see FIGURE_PAGE_STYLES['fig4']) selects the visualization of panel C ('pairedC'), panel D ('pairedD') and
    the unpaired panels E/F ('unpaired'); returns the figure. Paired style 2 is the estimation plot (a row of
    session-mean slopegraphs over a row of difference panels, each row sharing its y range). When C and D are both
    style 2 they share one sub-grid across the middle row so all their panels have the same size; otherwise each
    panel has its own slot (C left, D right).
    savefig: save the figure from inside this function (default False; save_multipage writes the PDF). outSubDir: its
    subdirectory of the session's output directory ('' = the top of it). extension: file type, e.g. '.svg', '.png'.
    """
    styles = styles or FIGURE_PAGE_STYLES['fig4'][0]
    cS, dS, unpairedS = styles['pairedC'], styles['pairedD'], styles['unpaired']
    shared = (cS == 2 and dS == 2)
    print(f"Generating Figure 4, styles {styles}...")
    if cS == 1 or dS == 1:  # ECDFs: C and D get a full-width row each so the panels are wider than tall
        fig = plt.figure(figsize=(16, 18))
        gs = gridspec.GridSpec(4, 2, hspace=0.6, wspace=0.3, height_ratios=[0.8, 0.8, 0.8, 1])
        rowC, rowD, rowE = 1, 2, 3
    else:
        fig = plt.figure(figsize=(14, 18))
        gs = gridspec.GridSpec(3, 2, hspace=0.5, wspace=0.3, height_ratios=[0.8, 1.3, 1])
        rowC, rowD, rowE = 1, 1, 2
    gs.update(top=0.94, right=0.98)
    fig.suptitle('Laser modulation of frequency tuning: slow vs fast AM, R->L vs L->R', fontsize=fontSizeLabels + 2)

    # Panels A & B: left blank (graphics are added by hand); the layout space and panel letters are kept
    axA = fig.add_subplot(gs[0, 0])
    axA.axis('off')
    panel_letter(axA, 'A')
    axB = fig.add_subplot(gs[0, 1])
    axB.axis('off')
    panel_letter(axB, 'B')

    # Left-recorded (RL) first, then right-recorded (LR)
    groups = [('RL', celldb_RL, selected_RL), ('LR', celldb_LR, selected_LR)]
    dfEachGroup = {g: cdb.iloc[np.nonzero(sel)[0]] for g, cdb, sel in groups}

    # Panel C: selectivity with/without silencing (rows: hemisphere, columns: AM rate; one row of four when wide)
    if cS == 0:
        subGsC = gs[rowC, 0].subgridspec(2, 2, hspace=0.6, wspace=0.5)
    elif shared:
        # C and D share one grid so all panels are the same size: columns 0-3 are C, column 4 is a narrow spacer and
        # columns 5-6 are D; row 0 holds the slopegraphs and row 1 the difference panels
        subGsC = subGsCD = gs[rowC, :].subgridspec(2, 7, hspace=0.5, wspace=0.45, height_ratios=[1.5, 1],
                                                    width_ratios=[1, 1, 1, 1, 0.5, 1, 1])
    elif cS == 2:  # C alone in the left half: row 0 the four slopegraphs, row 1 the four difference panels
        subGsC = gs[rowC, 0].subgridspec(2, 4, hspace=0.5, wspace=0.6, height_ratios=[1.5, 1])
    else:
        subGsC = gs[rowC, :].subgridspec(1, 4, wspace=0.45)
    axesC, axesCdiff = [], []
    for indg, (g, _, _) in enumerate(groups):
        df = dfEachGroup[g]
        for indm, mod in enumerate((4, 64)):
            col = 2 * indg + indm
            ax = fig.add_subplot(subGsC[indg, indm] if cS == 0 else subGsC[0, col])
            axDiffC = fig.add_subplot(subGsC[1, col]) if cS == 2 else None
            axesC.append(ax)
            axesCdiff.append(axDiffC)
            if len(df) == 0:
                ax.axis('off')
                if axDiffC is not None:
                    axDiffC.axis('off')
                continue
            # Silencing reduces selectivity, so the one-sided test checks off > on
            plot_si_off_vs_on(ax, df[f'{mod}Hz_offTone' + metricAnnotation + eventKey],
                              df[f'{mod}Hz_onTone' + metricAnnotation + eventKey],
                              f'{HEMI_LABEL[g]} {mod} Hz' + ('\n' if cS == 2 else ' ') + f'(n = {len(df)} units)', 'Fig4', 'C',
                              f'{HEMI_LABEL[g]} {mod} Hz: selectivity ({metricAnnotation}) laser off vs on',
                              alternative='greater', titleSize=fontSizeTicks, labelSize=fontSizeLabels - 2, style=cS,
                              sessInfo=get_session_info(df), sessionMeansOnly=True, axDiff=axDiffC,
                              showN=(cS != 2))  # narrow panels: n is in the title
    if cS == 2:  # one y range for the slopegraph row and one for the difference row
        unify_ylims(axesC)
        unify_ylims(axesCdiff)
        for colC, (axC_, axCd_) in enumerate(zip(axesC, axesCdiff)):
            axC_.set_box_aspect(SLOPE_BOX_ASPECT)
            axCd_.set_box_aspect(DIFF_BOX_ASPECT)
            if colC > 0:  # same y range in every column: keep the y axis only on the first
                for axHide in (axC_, axCd_):
                    axHide.set_ylabel('')
                    axHide.tick_params(labelleft=False)
    panel_letter(axesC + axesCdiff, 'C')

    # Panel D: MI for slow and fast AM, one axes (or slopegraph + difference pair) per hemisphere
    if dS == 0:
        subGsD = gs[rowD, 1].subgridspec(1, 2, wspace=0.15)
    elif shared:  # columns 5-6 of the grid shared with C
        subGsD = subGsCD
    elif dS == 2:  # D alone in the right half: the two slopegraphs (their effect sizes are shown in panel F)
        subGsD = gs[rowD, 1].subgridspec(1, 2, wspace=0.3)
    else:
        subGsD = gs[rowD, :].subgridspec(1, 2, wspace=0.25)
    pairedEachGroup = {}
    axD, axDdiff = [], []
    for indg, (g, _, _) in enumerate(groups):
        colD = indg + (5 if shared else 0)
        ax = fig.add_subplot(subGsD[0, colD], sharey=axD[0] if axD else None)
        axD.append(ax)
        axDd = fig.add_subplot(subGsD[1, colD], sharey=axDdiff[0] if axDdiff else None) if (dS == 2 and shared) else None
        axDdiff.append(axDd)
        pairedEachGroup.update(plot_paired_imi(ax, [(HEMI_LABEL[g], dfEachGroup[g])], style=dS, axDiff=axDd, showDiff=shared))
        ax.set_title({0: f'{HEMI_LABEL[g]}: MI, slow vs fast AM\n(each line is one neuron)',
                      1: f'{HEMI_LABEL[g]}: MI, slow vs fast AM\n(cumulative distributions)',
                      2: f'{HEMI_LABEL[g]} (n = {pairedEachGroup[HEMI_LABEL[g]].shape[1]} units)\nMI, slow vs fast'}[dS],  # narrow
                     fontsize=fontSizeLabels - 3, pad=18)
        if indg > 0:
            for axHide in (ax, axDd):
                if axHide is not None:
                    axHide.set_ylabel('')
                    axHide.tick_params(labelleft=False)
    if dS == 2:
        brackets = [(ax_, ax_._pairedBracket) for ax_ in axD if hasattr(ax_, '_pairedBracket')]
        if brackets:  # the y axis is shared between hemispheres: add headroom once, then bracket each slopegraph
            yLoD, yHiD = axD[0].get_ylim()
            rngD = yHiD - yLoD
            axD[0].set_ylim(yLoD, yHiD + 0.15 * rngD)
            for ax_, (x1, x2, pvalD) in brackets:
                annotate_bracket(ax_, x1, x2, yHiD + 0.03 * rngD, pvalD, 0.02 * rngD)
        for axD_, axDd_ in zip(axD, axDdiff):
            axD_.set_box_aspect(SLOPE_BOX_ASPECT)
            if axDd_ is not None:
                axDd_.set_box_aspect(DIFF_BOX_ASPECT)
        if shared:
            unify_ylims(axDdiff)
    panel_letter(axD + axDdiff, 'D')

    # Panels E & F as estimation plots (unpairedS == 2): E has all four groups on the same axes (beeswarm over
    # effect-size panel, with a bracket for each R->L vs L->R comparison); F compares the paired AM-rate effect
    # (fast - slow MI, per neuron) of the two hemispheres on the same axes
    if unpairedS == 2:
        hemiColors = [HEMI_COLORS[HEMI_LABEL[g]] for g, _, _ in groups]
        subGsEF = gs[rowE, :].subgridspec(1, 2, width_ratios=[2.2, 1], wspace=0.35)
        axE = fig.add_subplot(subGsEF[0, 0])
        valuesE, positionsE, colorsE, labelsE, compsE = [], [], [], [], []
        for indm, mod in enumerate((4, 64)):
            imiEach = [dfEachGroup[g][f'{mod}Hz_ToneLaserModulation{eventKey}'].values.astype(float) for g, _, _ in groups]
            pval = stat_two_groups('Fig4', 'E', f'MI {mod} Hz: {HEMI_LABEL["RL"]} vs {HEMI_LABEL["LR"]}',
                                   imiEach[0], imiEach[1], alternative='greater' if mod == 64 else 'less')
            for indg, (g, _, _) in enumerate(groups):
                valuesE.append(imiEach[indg])
                positionsE.append(3 * indm + indg)
                colorsE.append(hemiColors[indg])
                labelsE.append(f'{HEMI_LABEL[g]}\n{mod} Hz\n(n = {int(np.sum(np.isfinite(imiEach[indg])))} units)')
            compsE.append((len(valuesE) - 2, len(valuesE) - 1, pval))
        draw_difference_axis(axE, valuesE, colorsE, labelsE, 'MI\n(median, 95% CI)', positions=positionsE)
        axE.axhline(0, color='k', lw=0.8, zorder=0)
        yLoE, yHiE = axE.get_ylim()
        rngE = yHiE - yLoE
        axE.set_ylim(yLoE, yHiE + 0.2 * rngE)
        for i1, i2, pval in compsE:  # R->L vs L->R at each AM rate (unpaired groups)
            annotate_bracket(axE, positionsE[i1], positionsE[i2], yHiE + 0.04 * rngE, pval, 0.02 * rngE)
        panel_letter(axE, 'E')

        imiDiff = [pairedEachGroup[HEMI_LABEL[g]][1] - pairedEachGroup[HEMI_LABEL[g]][0] for g, _, _ in groups]
        axF = fig.add_subplot(subGsEF[0, 1])
        pval = stat_two_groups('Fig4', 'F', f'MI 64 Hz - MI 4 Hz: {HEMI_LABEL["RL"]} vs {HEMI_LABEL["LR"]}',
                               imiDiff[0], imiDiff[1], alternative='greater')
        draw_difference_axis(axF, imiDiff, hemiColors,
                             [f'{HEMI_LABEL[g]}\n(n = {len(d)} units)' for (g, _, _), d in zip(groups, imiDiff)],
                             'MI$_{64Hz}$ - MI$_{4Hz}$\n(median, 95% CI)')
        yLoF, yHiF = axF.get_ylim()
        axF.set_ylim(yLoF, yHiF + 0.2 * (yHiF - yLoF))
        annotate_bracket(axF, 0, 1, yHiF + 0.04 * (yHiF - yLoF), pval, 0.02 * (yHiF - yLoF))
        axF.set_title('Fast - slow (paired)', fontsize=fontSizeLabels - 2, pad=14)
        panel_letter(axF, 'F')
    else:
        # Panel E: median MI with MAD, slow and fast AM on separate axes, hemispheres compared on the same axes
        subGsE = gs[rowE, :].subgridspec(1, 3, wspace=0.35)
        axE = []
        for indm, (mod, name) in enumerate([(4, 'Slow (4 Hz)'), (64, 'Fast (64 Hz)')]):
            ax = fig.add_subplot(subGsE[0, indm], sharey=axE[0] if axE else None)
            axE.append(ax)
            imiEach = [dfEachGroup[g][f'{mod}Hz_ToneLaserModulation{eventKey}'].values.astype(float) for g, _, _ in groups]
            pval = stat_two_groups('Fig4', 'E', f'MI {mod} Hz: {HEMI_LABEL["RL"]} vs {HEMI_LABEL["LR"]}',
                                   imiEach[0], imiEach[1], alternative='greater' if mod == 64 else 'less')
            plot_unpaired(ax, imiEach, [HEMI_LABEL[g] for g, _, _ in groups], [HEMI_COLORS[HEMI_LABEL[g]] for g, _, _ in groups],
                          unpairedS, pval, 'MI', 'Median MI (MAD)', showYLabel=(indm == 0))
            ax.set_title(name, fontsize=fontSizeLabels - 2, pad=14)
        panel_letter(axE, 'E')

        # Panel F: hemisphere difference in the AM-rate dependence of MI (fast - slow, neurons valid at both rates)
        imiDiff = [pairedEachGroup[HEMI_LABEL[g]][1] - pairedEachGroup[HEMI_LABEL[g]][0] for g, _, _ in groups]
        axF = fig.add_subplot(subGsE[0, 2])
        pval = stat_two_groups('Fig4', 'F', f'MI 64 Hz - MI 4 Hz: {HEMI_LABEL["RL"]} vs {HEMI_LABEL["LR"]}',
                               imiDiff[0], imiDiff[1], alternative='greater')
        plot_unpaired(axF, imiDiff, [HEMI_LABEL[g] for g, _, _ in groups], [HEMI_COLORS[HEMI_LABEL[g]] for g, _, _ in groups],
                      unpairedS, pval, 'MI$_{64Hz}$ - MI$_{4Hz}$', 'Median MI$_{64Hz}$ - MI$_{4Hz}$ (MAD)')
        axF.set_title('Fast - slow', fontsize=fontSizeLabels - 2, pad=14)
        panel_letter(axF, 'F')
    if dS == 2:
        for axD_, dfD in zip(axD, dfEachGroup.values()):  # one note per slopegraph (mice and sessions differ by hemisphere)
            if len(dfD) > 0:
                add_session_note(axD_, [get_session_info(dfD)], x=0.5, y=-0.22)

    finish_figure(fig, 'figure4_prototype', 'fig4', styles, savefig, outSubDir, extension)
    return fig


# ==========================================
# FIGURE: Linear fit of laser-on vs laser-off tuning (gain vs offset modulation)
# ==========================================
laserFitTag = ''  # Column tag of the fit method being plotted: '' (OLS) or 'Deming'
LASERFIT_CATEGORIES = ['none', 'gain', 'offset', 'both']
LASERFIT_STACK_ORDER = ['none', 'offset', 'gain', 'both']  # bar stacking order, bottom to top (rarest on top)
LASERFIT_COLORS = {'none': '0.7', 'gain': 'tab:blue', 'offset': 'tab:orange', 'both': 'tab:purple', 'invalid': 'k'}


def laser_fit_categories(df, mod, tKey, tag=None):
    """
    Return an array of category labels ('none','gain','offset','both','invalid') per cell.
    tag selects the fit method's columns ('' OLS, 'Deming'); default is the current laserFitTag.
    """
    prefix = f'{mod}Hz_ToneLaser{laserFitTag if tag is None else tag}'
    gain = df[prefix+'GainModulated'+tKey].values.astype(bool)
    offset = df[prefix+'OffsetModulated'+tKey].values.astype(bool)
    valid = np.isfinite(df[prefix+'FitSlope'+tKey].values.astype(float))
    cats = np.full(len(df), 'none', dtype=object)
    cats[gain & ~offset] = 'gain'
    cats[~gain & offset] = 'offset'
    cats[gain & offset] = 'both'
    cats[~valid] = 'invalid'
    return cats


def print_laser_fit_summary(df, hemi_label):
    modRates = studyparams.SESSION_MODRATES[sessionType]
    print(f"--- Laser linear-fit summary: {hemi_label} (n={len(df)} cells) ---")
    for mod in modRates:
        prefix = f'{mod}Hz_ToneLaser{laserFitTag}'
        for tKey in studyparams.EVENT_KEYS:
            if prefix+'FitSlope'+tKey not in df.columns:
                continue
            cats = laser_fit_categories(df, mod, tKey)
            counts = {c: int(np.sum(cats == c)) for c in LASERFIT_CATEGORIES + ['invalid']}
            gainSign = df[prefix+'GainSign'+tKey].values
            offsetSign = df[prefix+'OffsetSign'+tKey].values
            status = pd.Series(df[prefix+'FitStatus'+tKey].values).value_counts().to_dict()
            print(f"  {mod}Hz {tKey:9s}: {counts} | divisive={np.sum(gainSign<0)} multiplicative={np.sum(gainSign>0)} "
                  f"subtractive={np.sum(offsetSign<0)} additive={np.sum(offsetSign>0)} | "
                  f"median slope={np.nanmedian(df[prefix+'FitSlope'+tKey]):.3f} "
                  f"median intercept={np.nanmedian(df[prefix+'FitIntercept'+tKey]):.3f} | status={status}")


def _laser_fit_arrays(df, mod, tKey):
    """Pull the fit columns for one mod rate / event window out of df as float arrays."""
    prefix = f'{mod}Hz_ToneLaser{laserFitTag}'
    names = {'slope': 'FitSlope', 'slopeLo': 'FitSlopeCIlow', 'slopeHi': 'FitSlopeCIhigh',
             'icpt': 'FitIntercept', 'icptLo': 'FitInterceptCIlow', 'icptHi': 'FitInterceptCIhigh',
             'rsq': 'FitRsquare'}
    return {k: df[prefix+v+tKey].values.astype(float) for k, v in names.items()}


def plot_laser_fit_examples_page(pdf, df, title):
    """
    Page of example cells. For each AM rate there is one example each of strongest gain
    modulation, strongest offset modulation, and a non-modulated cell with a good fit.
    Each example shows the on-vs-off scatter with the fit (left) and the overlaid
    laser-off / laser-on tuning curves (right) so the validity of the fit can be judged.
    """
    modRates = [m for m in studyparams.SESSION_MODRATES[sessionType]
                if f'{m}Hz_ToneLaser{laserFitTag}FitSlope{eventKey}' in df.columns]
    examplesEachMod = {}
    for mod in modRates:
        cats = laser_fit_categories(df, mod, eventKey)
        a = _laser_fit_arrays(df, mod, eventKey)
        valid = np.isfinite(a['slope'])
        slopeDist = np.where(a['slopeHi'] < 1, 1 - a['slopeHi'], np.where(a['slopeLo'] > 1, a['slopeLo'] - 1, -np.inf))
        icptDist = np.where(a['icptHi'] < 0, -a['icptHi'], np.where(a['icptLo'] > 0, a['icptLo'], -np.inf))
        examples = []
        if np.any(np.isin(cats, ['gain', 'both'])):
            examples.append(('gain', int(np.argmin(np.where(valid, slopeDist, -np.inf)))))
        if np.any(np.isin(cats, ['offset', 'both'])):
            examples.append(('offset', int(np.argmax(np.where(valid, icptDist, -np.inf)))))
        noneInds = np.nonzero(cats == 'none')[0]
        if len(noneInds) > 0:
            rsq = a['rsq'][noneInds]
            examples.append(('none', int(noneInds[np.nanargmax(rsq)] if np.any(np.isfinite(rsq)) else noneInds[0])))
        examplesEachMod[mod] = examples

    nRows = 3
    fig = plt.figure(figsize=(6 * len(modRates) * 1.7, 4 * nRows))
    gs = gridspec.GridSpec(nRows, len(modRates), hspace=0.7, wspace=0.3)
    fig.suptitle(title, fontsize=fontSizeLabels + 2)
    freqInds = np.arange(1, studyparams.N_FREQ + 1)
    for indm, mod in enumerate(modRates):
        a = _laser_fit_arrays(df, mod, eventKey)
        cats = laser_fit_categories(df, mod, eventKey)
        for inde in range(nRows):
            subGs = gs[inde, indm].subgridspec(1, 2, wspace=0.45)
            axScatter = fig.add_subplot(subGs[0, 0])
            axTuning = fig.add_subplot(subGs[0, 1])
            if inde >= len(examplesEachMod[mod]):
                axScatter.axis('off')
                axTuning.axis('off')
                continue
            label, indc = examplesEachMod[mod][inde]
            dbRow = df.iloc[indc]
            color = LASERFIT_COLORS[cats[indc]]
            frOff = np.asarray(dbRow[f'{mod}Hz_offToneFiringRateEachFreq{eventKey}'], dtype=float)
            frOn = np.asarray(dbRow[f'{mod}Hz_onToneFiringRateEachFreq{eventKey}'], dtype=float)

            # Scatter + fit
            lim = [0, 1.1 * np.nanmax(np.concatenate([frOff, frOn, [1]]))]
            axScatter.scatter(frOff, frOn, s=22, color=color, edgecolor='k', lw=0.4, zorder=3)
            axScatter.plot(lim, lim, 'k--', lw=0.8)
            axScatter.plot(lim, a['slope'][indc] * np.array(lim) + a['icpt'][indc], color=color, lw=1.5)
            axScatter.set_xlim(lim)
            axScatter.set_ylim(lim)
            axScatter.set_aspect('equal', adjustable='box')
            axScatter.set_xlabel('FR laser off (spk/s)', fontsize=fontSizeTicks - 2)
            axScatter.set_ylabel('FR laser on (spk/s)', fontsize=fontSizeTicks - 2)
            axScatter.set_title(f'{mod}Hz {label} (cell {indc}, {dbRow.subject}, {dbRow.implant})\n'
                                f'm={a["slope"][indc]:.2f} [{a["slopeLo"][indc]:.2f},{a["slopeHi"][indc]:.2f}]  '
                                f'b={a["icpt"][indc]:.2f} [{a["icptLo"][indc]:.2f},{a["icptHi"][indc]:.2f}]  '
                                f'R2={a["rsq"][indc]:.2f}',
                                fontsize=fontSizeTicks - 4, loc='left')
            extraplots.boxoff(axScatter)

            # Overlaid tuning curves, plus the laser-off curve passed through the fit
            axTuning.errorbar(freqInds, frOff, yerr=get_tuning_sem(dbRow, f'{mod}Hz_off'), fmt='-o', color='k', ms=3,
                              lw=1.2, capsize=2, elinewidth=0.8, label='laser off')
            axTuning.errorbar(freqInds, frOn, yerr=get_tuning_sem(dbRow, f'{mod}Hz_on'), fmt='-o', color='tab:cyan',
                              ms=3, lw=1.2, capsize=2, elinewidth=0.8, label='laser on')
            axTuning.plot(freqInds, a['slope'][indc] * frOff + a['icpt'][indc], '--', color=color, lw=1.5,
                          label='fit(off)')
            axTuning.set_xlabel('Frequency index', fontsize=fontSizeTicks - 2)
            axTuning.set_ylabel('FR (spk/s)', fontsize=fontSizeTicks - 2)
            axTuning.legend(fontsize=fontSizeTicks - 5, frameon=False)
            extraplots.boxoff(axTuning)
    pdf.savefig(fig, bbox_inches='tight')
    plt.close(fig)


def laser_fit_axis_limits(df, modRates, nBins=30, otherDfs=()):
    """
    Axis limits for the population pages, computed once (from the pooled data) per AM rate so
    that the pooled, LR and RL pages can be compared directly.
    otherDfs (e.g., the LR and RL data) are only used so the percentage histogram y-limit fits all pages.
    Returns {mod: dict(slopeLim, icptLim, slopeBins, icptBins, histMax, nCells, forestXlim)}.
    """
    limits = {}
    for mod in modRates:
        cats = laser_fit_categories(df, mod, eventKey)
        a = _laser_fit_arrays(df, mod, eventKey)
        valid = np.isfinite(a['slope'])
        lim = {'nCells': int(np.sum(valid))}
        for name, vals, ref in [('slope', a['slope'], 1), ('icpt', a['icpt'], 0)]:
            v = vals[valid]
            lo, hi = np.nanpercentile(v, [1, 99]) if len(v) > 0 else (ref - 1, ref + 1)
            lo, hi = min(lo, ref), max(hi, ref)
            lim[name+'Lim'] = (lo, hi)
            lim[name+'Bins'] = np.linspace(lo, hi, nBins + 1)
        lim['histMax'] = {}
        for name, vals in [('slope', a['slope']), ('icpt', a['icpt'])]:
            bins = lim[name+'Bins']
            peak = 0
            for dfThis in (df,) + tuple(otherDfs):
                aThis = _laser_fit_arrays(dfThis, mod, eventKey)
                vThis = aThis[name][np.isfinite(aThis['slope'])]
                if len(vThis) > 0:
                    counts, _ = np.histogram(np.clip(vThis, bins[0], bins[-1]), bins=bins)
                    peak = max(peak, 100 * counts.max() / len(vThis))
            lim['histMax'][name] = peak if peak > 0 else 1
        ci = np.concatenate([a['slopeLo'][valid], a['slopeHi'][valid]])
        xlo, xhi = np.nanpercentile(ci, [2, 98]) if len(ci) > 0 else (0, 2)
        lim['forestXlim'] = (min(xlo, 0), max(xhi, 2))
        limits[mod] = lim
    return limits


def plot_laser_fit_population_page(pdf, df, title, limits=None):
    """
    Page of population summaries. For each AM rate (rows): slope vs intercept scatter coloured by
    category, histograms of slope and intercept (significant cells in red), and a forest plot of
    the slope confidence intervals sorted by slope.
    limits (dict from laser_fit_axis_limits) fixes the axes so different pages are comparable;
    if None they are computed from df.
    """
    modRates = [m for m in studyparams.SESSION_MODRATES[sessionType]
                if f'{m}Hz_ToneLaser{laserFitTag}FitSlope{eventKey}' in df.columns]
    nMod = len(modRates)
    if limits is None:
        limits = laser_fit_axis_limits(df, modRates)
    fig = plt.figure(figsize=(18, 5 * nMod))
    gs = gridspec.GridSpec(nMod, 3, hspace=0.5, wspace=0.4)
    fig.suptitle(f'{title} ({eventKey}, n={len(df)})', fontsize=fontSizeLabels + 2)
    for indm, mod in enumerate(modRates):
        cats = laser_fit_categories(df, mod, eventKey)
        a = _laser_fit_arrays(df, mod, eventKey)
        slope, slopeLo, slopeHi, icpt = a['slope'], a['slopeLo'], a['slopeHi'], a['icpt']
        valid = np.isfinite(slope)
        lim = limits[mod]

        # -- Slope vs intercept, coloured by category --
        axB = fig.add_subplot(gs[indm, 0])
        for cat in LASERFIT_CATEGORIES:
            m = cats == cat
            axB.scatter(slope[m], icpt[m], s=8, alpha=0.6, color=LASERFIT_COLORS[cat], label=f'{cat} ({np.sum(m)})')
        axB.axvline(1, color='k', ls='--', lw=0.8)
        axB.axhline(0, color='k', ls='--', lw=0.8)
        axB.set_xlim(lim['slopeLim'])
        axB.set_ylim(lim['icptLim'])
        axB.set_xlabel('Slope', fontsize=fontSizeTicks)
        axB.set_ylabel('Intercept (spk/s)', fontsize=fontSizeTicks)
        axB.set_title(f'{mod}Hz slope vs intercept (invalid={np.sum(cats == "invalid")})', fontsize=fontSizeTicks)
        axB.legend(fontsize=fontSizeTicks - 4, frameon=False)
        extraplots.boxoff(axB)

        # -- Histograms of slope and intercept (significant cells stacked) --
        subGsC = gs[indm, 1].subgridspec(2, 1, hspace=0.6)
        for indp, (vals, sig, ref, name, key) in enumerate([
                (slope, np.isin(cats, ['gain', 'both']), 1, 'Slope', 'slope'),
                (icpt, np.isin(cats, ['offset', 'both']), 0, 'Intercept', 'icpt')]):
            axC = fig.add_subplot(subGsC[indp, 0])
            v = vals[valid]
            bins = lim[key+'Bins']
            if len(v) > 0:
                wt = np.full(np.sum(valid), 100.0 / np.sum(valid))  # each cell counts for 1/N of 100%
                axC.hist([np.clip(vals[valid & ~sig], bins[0], bins[-1]), np.clip(vals[valid & sig], bins[0], bins[-1])],
                         bins=bins, stacked=True, color=['0.7', 'tab:red'], label=['n.s.', 'sig'],
                         weights=[np.full(np.sum(valid & ~sig), wt[0]), np.full(np.sum(valid & sig), wt[0])])
                axC.axvline(ref, color='k', ls='--', lw=0.8)
                axC.axvline(np.nanmedian(v), color='m', lw=1)
            axC.set_xlim(bins[0], bins[-1])
            axC.set_ylim(0, 1.1 * lim['histMax'][key])
            axC.set_xlabel(name, fontsize=fontSizeTicks - 2)
            axC.set_ylabel('% of cells', fontsize=fontSizeTicks - 2)
            axC.set_title(f'{mod}Hz {name}: {np.sum(sig)}/{np.sum(valid)} sig', fontsize=fontSizeTicks - 2)
            if indp == 0:
                axC.legend(fontsize=fontSizeTicks - 4, frameon=False)
            extraplots.boxoff(axC)

        # -- Forest plot of slope CIs sorted by slope --
        axD = fig.add_subplot(gs[indm, 2])
        order = np.argsort(np.where(valid, slope, np.inf))[:np.sum(valid)]
        sigSlope = np.isin(cats, ['gain', 'both'])
        pctile = 100 * (np.arange(len(order)) + 0.5) / max(len(order), 1)  # percentile rank by slope
        for rank, indc in enumerate(order):
            axD.plot([slopeLo[indc], slopeHi[indc]], [pctile[rank], pctile[rank]],
                     color='tab:red' if sigSlope[indc] else '0.6', lw=0.6, zorder=20 if sigSlope[indc] else 0)
        axD.plot(slope[order], pctile, 'k.', ms=1.5)
        axD.axvline(1, color='k', ls='--', lw=0.8)
        axD.set_xlim(lim['forestXlim'])
        axD.set_ylim(0, 100)
        axD.set_xlabel('Slope (95% CI)', fontsize=fontSizeTicks)
        axD.set_ylabel('Cell percentile (by slope)', fontsize=fontSizeTicks)
        axD.set_title(f'{mod}Hz slope CIs', fontsize=fontSizeTicks)
        extraplots.boxoff(axD)
    pdf.savefig(fig, bbox_inches='tight')
    plt.close(fig)


def plot_paired_box_dots(ax, groups, modRates, valueKey, sigKey, ref, ylabel):
    """
    Box plots (significant neurons only) with overlaid dots (all neurons) and lines connecting
    each neuron across AM rates.

    Args:
        groups: list of (label, df) (e.g., one per hemisphere).
        valueKey: column stem of the value to plot ('FitSlope' or 'FitIntercept').
        sigKey: column stem of the significance flag ('GainModulated' or 'OffsetModulated').
        ref: reference line (1 for slope, 0 for intercept).
    Dots are red where that fit was significant for that AM rate, gray otherwise.
    Only neurons with a valid fit at every AM rate are included.
    """
    nMod = len(modRates)
    allVals = []
    xticks, xticklabels = [], []
    for indg, (label, df) in enumerate(groups):
        if len(df) == 0:
            continue
        vals = np.array([df[f'{mod}Hz_ToneLaser{laserFitTag}{valueKey}{eventKey}'].values.astype(float) for mod in modRates])
        sigs = np.array([df[f'{mod}Hz_ToneLaser{laserFitTag}{sigKey}{eventKey}'].values.astype(bool) for mod in modRates])
        ok = np.all(np.isfinite(vals), axis=0)
        vals, sigs = vals[:, ok], sigs[:, ok]
        allVals.append(vals.ravel())
        xpos = indg * (nMod + 1) + np.arange(nMod)
        # Box plots use only the neurons significant at that AM rate
        for i in range(nMod):
            if np.sum(sigs[i]) > 0:
                bp = ax.boxplot(vals[i, sigs[i]], positions=[xpos[i]], widths=0.6, showfliers=False,
                                patch_artist=True, manage_ticks=False)
                for box in bp['boxes']:
                    box.set(facecolor='tab:red', alpha=0.25, edgecolor='k')
                for item in bp['whiskers'] + bp['caps']:
                    item.set(color='k')
                for med in bp['medians']:
                    med.set(color='k', lw=2)
        for i in range(nMod - 1):
            for indc in range(vals.shape[1]):
                isSig = sigs[i, indc] or sigs[i+1, indc]
                ax.plot(xpos[i:i+2], vals[i:i+2, indc], '-', color='tab:red' if isSig else '0.6',
                        lw=0.4, alpha=0.5, zorder=2 if isSig else 1)
        for i in range(nMod):
            ax.scatter(np.full(vals.shape[1], xpos[i]), vals[i], s=7,
                       color=np.where(sigs[i], 'tab:red', '0.4'), zorder=3)
        xticks.extend(xpos)
        xticklabels.extend([f'{label}\n{mod}Hz\nn={vals.shape[1]}\nsig={np.sum(sigs[i])}' for i, mod in enumerate(modRates)])
    ax.axhline(ref, color='k', ls='--', lw=0.8, zorder=0)
    if len(allVals) > 0:
        lo, hi = np.nanpercentile(np.concatenate(allVals), [1, 99])
        pad = 0.1 * (max(hi, ref) - min(lo, ref))
        ax.set_ylim(min(lo, ref) - pad, max(hi, ref) + pad)
    ax.set_xticks(xticks)
    ax.set_xticklabels(xticklabels, fontsize=fontSizeTicks - 3)
    ax.set_ylabel(ylabel, fontsize=fontSizeTicks)
    extraplots.boxoff(ax)


def plot_laser_fit_summary_page(pdf, celldb_LR, selected_LR, celldb_RL, selected_RL, df_sel):
    """
    Category fractions per hemisphere/AM rate, fraction modulated per event window, and paired
    box/dot plots of slope and intercept across AM rates.
    """
    modRates = [m for m in studyparams.SESSION_MODRATES[sessionType]
                if f'{m}Hz_ToneLaser{laserFitTag}FitSlope{eventKey}' in df_sel.columns]
    fig = plt.figure(figsize=(18, 10.5))
    gs = gridspec.GridSpec(2, 2, wspace=0.35, hspace=0.55)

    # -- Fraction in each category (offset-only, the rarest, stacked on top) --
    axE = fig.add_subplot(gs[0, 0])
    groups = []
    for hemi, cdb, sel in [('LR', celldb_LR, selected_LR), ('RL', celldb_RL, selected_RL)]:
        dfh = cdb.iloc[np.nonzero(sel)[0]]
        for mod in modRates:
            groups.append((f'{hemi}\n{mod}Hz', laser_fit_categories(dfh, mod, eventKey) if len(dfh) else np.array([])))
    xpos = np.arange(len(groups))
    bottoms = np.zeros(len(groups))
    for cat in LASERFIT_STACK_ORDER:
        fracs = np.array([np.mean(c[c != 'invalid'] == cat) if np.any(c != 'invalid') else 0 for _, c in groups])
        axE.bar(xpos, fracs, bottom=bottoms, color=LASERFIT_COLORS[cat], edgecolor='k', label=cat)
        bottoms += fracs
    for x, (_, c) in zip(xpos, groups):
        axE.text(x, 1.02, f'n={np.sum(c != "invalid")}', ha='center', fontsize=fontSizeTicks - 3)
    axE.set_xticks(xpos)
    axE.set_xticklabels([g[0] for g in groups], fontsize=fontSizeTicks - 2)
    axE.set_ylim([0, 1.12])
    axE.set_ylabel('Fraction of cells', fontsize=fontSizeTicks)
    axE.set_title(f'Modulation category ({eventKey})', fontsize=fontSizeTicks)
    handles, labels = axE.get_legend_handles_labels()
    axE.legend(handles[::-1], labels[::-1], fontsize=fontSizeTicks - 3, frameon=False,
               bbox_to_anchor=(1.0, 1.0), loc='upper left')
    extraplots.boxoff(axE)

    # -- Fraction gain/offset modulated per event window --
    axF = fig.add_subplot(gs[0, 1])
    tKeys = [k for k in studyparams.EVENT_KEYS if f'{modRates[0]}Hz_ToneLaser{laserFitTag}FitSlope{k}' in df_sel.columns]
    for mod, ls in zip(modRates, ['-', '--', ':']):
        for kind, color in [('Gain', LASERFIT_COLORS['gain']), ('Offset', LASERFIT_COLORS['offset'])]:
            fracs = []
            for k in tKeys:
                validK = np.isfinite(df_sel[f'{mod}Hz_ToneLaser{laserFitTag}FitSlope{k}'].values.astype(float))
                sigK = df_sel[f'{mod}Hz_ToneLaser{laserFitTag}{kind}Modulated{k}'].values.astype(bool)
                fracs.append(np.sum(sigK & validK) / max(np.sum(validK), 1))
            axF.plot(tKeys, fracs, ls=ls, marker='o', color=color, label=f'{mod}Hz {kind.lower()}')
    axF.axhline(0.05, color='k', ls=':', lw=0.8)
    axF.set_ylabel('Fraction significant', fontsize=fontSizeTicks)
    axF.set_xlabel('Event window', fontsize=fontSizeTicks)
    axF.set_title('Fraction modulated per event window (LR+RL)', fontsize=fontSizeTicks)
    axF.legend(fontsize=fontSizeTicks - 3, frameon=False)
    extraplots.boxoff(axF)

    # -- Paired box/dot plots across AM rates (each line is one neuron) --
    hemiGroups = [('LR', celldb_LR.iloc[np.nonzero(selected_LR)[0]]),
                  ('RL', celldb_RL.iloc[np.nonzero(selected_RL)[0]])]
    axSlope = fig.add_subplot(gs[1, 0])
    plot_paired_box_dots(axSlope, hemiGroups, modRates, 'FitSlope', 'GainModulated', 1, 'Slope')
    axSlope.set_title(f'Slope across AM rates ({eventKey}; red = significant)', fontsize=fontSizeTicks)
    axIcpt = fig.add_subplot(gs[1, 1])
    plot_paired_box_dots(axIcpt, hemiGroups, modRates, 'FitIntercept', 'OffsetModulated', 0, 'Intercept (spk/s)')
    axIcpt.set_title(f'Intercept across AM rates ({eventKey}; red = significant)', fontsize=fontSizeTicks)
    pdf.savefig(fig, bbox_inches='tight')
    plt.close(fig)


def plot_laser_fit_method_comparison_page(pdf, df):
    """
    Compare the OLS and Deming fits for each AM rate: slope and intercept estimates (OLS vs
    Deming) and a confusion matrix of the modulation categories under each method.
    """
    modRates = [m for m in studyparams.SESSION_MODRATES[sessionType]
                if f'{m}Hz_ToneLaserFitSlope{eventKey}' in df.columns
                and f'{m}Hz_ToneLaserDemingFitSlope{eventKey}' in df.columns]
    fig = plt.figure(figsize=(18, 5 * len(modRates)))
    gs = gridspec.GridSpec(len(modRates), 3, hspace=0.5, wspace=0.4)
    fig.suptitle(f'OLS vs Deming ({eventKey}, n={len(df)})', fontsize=fontSizeLabels + 2)
    catLabels = LASERFIT_CATEGORIES + ['invalid']
    for indm, mod in enumerate(modRates):
        for indp, (field, name, ref) in enumerate([('Slope', 'Slope', 1), ('Intercept', 'Intercept (spk/s)', 0)]):
            ax = fig.add_subplot(gs[indm, indp])
            ols = df[f'{mod}Hz_ToneLaserFit{field}{eventKey}'].values.astype(float)
            dem = df[f'{mod}Hz_ToneLaserDemingFit{field}{eventKey}'].values.astype(float)
            ok = np.isfinite(ols) & np.isfinite(dem)
            ax.scatter(ols[ok], dem[ok], s=8, alpha=0.6, color='0.3')
            if np.any(ok):
                lo, hi = np.nanpercentile(np.concatenate([ols[ok], dem[ok]]), [1, 99])
                lo, hi = min(lo, ref), max(hi, ref)
                ax.plot([lo, hi], [lo, hi], 'k--', lw=0.8)
                ax.set_xlim(lo, hi)
                ax.set_ylim(lo, hi)
                ax.set_aspect('equal', adjustable='box')
            ax.set_xlabel(f'OLS {name}', fontsize=fontSizeTicks)
            ax.set_ylabel(f'Deming {name}', fontsize=fontSizeTicks)
            ax.set_title(f'{mod}Hz {field} (n={np.sum(ok)})', fontsize=fontSizeTicks)
            extraplots.boxoff(ax)

        catsOls = laser_fit_categories(df, mod, eventKey, tag='')
        catsDem = laser_fit_categories(df, mod, eventKey, tag='Deming')
        confusion = np.array([[np.sum((catsOls == r) & (catsDem == c)) for c in catLabels] for r in catLabels])
        axM = fig.add_subplot(gs[indm, 2])
        axM.imshow(confusion, cmap='Blues')
        for (i, j), val in np.ndenumerate(confusion):
            axM.text(j, i, str(val), ha='center', va='center',
                     color='w' if val > confusion.max() / 2 else 'k', fontsize=fontSizeTicks - 1)
        axM.set_xticks(range(len(catLabels)))
        axM.set_xticklabels(catLabels, fontsize=fontSizeTicks - 3)
        axM.set_yticks(range(len(catLabels)))
        axM.set_yticklabels(catLabels, fontsize=fontSizeTicks - 3)
        axM.set_xlabel('Deming category', fontsize=fontSizeTicks)
        axM.set_ylabel('OLS category', fontsize=fontSizeTicks)
        axM.set_title(f'{mod}Hz category agreement', fontsize=fontSizeTicks)
    pdf.savefig(fig, bbox_inches='tight')
    plt.close(fig)


def plot_laser_linear_fit_figure(celldb_LR, selected_LR, celldb_RL, selected_RL, output_dir=None, method='ols'):
    """
    Multipage validation PDF for the linear-fit classification of laser modulation
    (FRon = slope*FRoff + intercept), for method 'ols' or 'deming'. Pages:
      1. Example cells (scatter + fit, and overlaid tuning curves)
      2. Population plots, pooled hemispheres
      3. Population plots, LR only
      4. Population plots, RL only
      5. Category fractions, event-window summary, paired box/dot plots
      6. (Deming only) comparison with the OLS classification
    """
    from matplotlib.backends.backend_pdf import PdfPages
    global laserFitTag
    laserFitTag = '' if method == 'ols' else method.capitalize()
    methodLabel = 'OLS' if method == 'ols' else method.capitalize()
    fileName = 'figure_laserfit_prototype.pdf' if method == 'ols' else f'figure_laserfit_{method}_prototype.pdf'
    target_dir = output_dir if output_dir is not None else outputDir
    print(f"Generating laser linear-fit figure ({methodLabel})...")
    if f'4Hz_ToneLaser{laserFitTag}FitSlope{eventKey}' not in pd.concat([celldb_LR, celldb_RL]).columns:
        print("  No laser fit columns found. Skipping.")
        return

    df_LR = celldb_LR.iloc[np.nonzero(selected_LR)[0]]
    df_RL = celldb_RL.iloc[np.nonzero(selected_RL)[0]]
    df_sel = pd.concat([df_LR, df_RL], ignore_index=True)
    print_laser_fit_summary(celldb_LR, f'{methodLabel} LR all cells')
    print_laser_fit_summary(celldb_RL, f'{methodLabel} RL all cells')
    print_laser_fit_summary(df_sel, f'{methodLabel} LR+RL selected cells')

    with PdfPages(os.path.join(target_dir, fileName)) as pdf:
        plot_laser_fit_examples_page(pdf, df_sel, f'{methodLabel} example fits ({eventKey}, responsive cells, LR+RL)')
        # Shared axis limits (from the pooled data) so pages 2-4 are directly comparable
        modRatesFit = [m for m in studyparams.SESSION_MODRATES[sessionType]
                       if f'{m}Hz_ToneLaser{laserFitTag}FitSlope{eventKey}' in df_sel.columns]
        popLimits = laser_fit_axis_limits(df_sel, modRatesFit, otherDfs=(df_LR.reset_index(drop=True), df_RL.reset_index(drop=True)))
        plot_laser_fit_population_page(pdf, df_sel, f'{methodLabel} linear fit: pooled hemispheres', popLimits)
        plot_laser_fit_population_page(pdf, df_LR.reset_index(drop=True), f'{methodLabel} linear fit: LR', popLimits)
        plot_laser_fit_population_page(pdf, df_RL.reset_index(drop=True), f'{methodLabel} linear fit: RL', popLimits)
        plot_laser_fit_summary_page(pdf, celldb_LR, selected_LR, celldb_RL, selected_RL, df_sel)
        if method == 'deming' and f'4Hz_ToneLaserFitSlope{eventKey}' in df_sel.columns:
            plot_laser_fit_method_comparison_page(pdf, df_sel)
    laserFitTag = ''


def plot_waveform_features(celldb, filename='waveform_fwhm_vs_trough_peak.pdf', output_dir=None):
    target_dir = output_dir if output_dir is not None else outputDir
    """
    Plots:
    1. Full Width at Half Maximum (FWHM) vs. Trough-to-Peak time for all cells.
       Colors Fast Spiking (FS) cells in red and Regular Spiking (RS) cells in black.
    2. Overlay of mean RS (black) and FS (red) waveforms shaded with ±1 SD.
    """
    print("Generating Waveform Features plot (FWHM vs Trough-to-Peak & Mean Waveforms)...")
    if celldb.empty or 'spikeShape' not in celldb.columns:
        print("Warning: 'spikeShape' missing or empty celldb. Skipping waveform features plot.")
        return

    is_rs, trough_to_peak, fwhm = studyutils.find_RS_cells(celldb, return_metrics=True)
    
    valid = ~np.isnan(trough_to_peak) & ~np.isnan(fwhm)
    is_rs_valid = is_rs & valid
    is_fs_valid = (~is_rs) & valid

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.5), gridspec_kw={'wspace': 0.35})
    
    # Identify hemisphere for each cell
    if 'implant' in celldb.columns:
        hemi = celldb['implant'].values
    else:
        hemi = np.array(['LR'] * len(celldb))

    colorLR = cp.TangoPalette['SkyBlue1']
    colorRL = cp.TangoPalette['Plum1']
    
    is_LR = (hemi == 'LR')
    is_RL = (hemi == 'RL')

    # Subplot 1: Scatter plot (FWHM vs Trough-to-Peak)
    # RS cells (circles)
    mask_LR_RS = is_LR & is_rs_valid
    mask_RL_RS = is_RL & is_rs_valid
    # FS cells (crosses)
    mask_LR_FS = is_LR & is_fs_valid
    mask_RL_FS = is_RL & is_fs_valid

    if np.sum(mask_LR_RS) > 0:
        ax1.scatter(trough_to_peak[mask_LR_RS], fwhm[mask_LR_RS], color=colorLR, marker='o', alpha=0.7,
                    edgecolor='k', linewidths=0.5, label=f'LR RS (n={np.sum(mask_LR_RS)})', s=25)
    if np.sum(mask_RL_RS) > 0:
        ax1.scatter(trough_to_peak[mask_RL_RS], fwhm[mask_RL_RS], color=colorRL, marker='o', alpha=0.7,
                    edgecolor='k', linewidths=0.5, label=f'RL RS (n={np.sum(mask_RL_RS)})', s=25)
    if np.sum(mask_LR_FS) > 0:
        ax1.scatter(trough_to_peak[mask_LR_FS], fwhm[mask_LR_FS], color=colorLR, marker='x', alpha=0.9,
                    linewidths=1.5, label=f'LR FS (n={np.sum(mask_LR_FS)})', s=35)
    if np.sum(mask_RL_FS) > 0:
        ax1.scatter(trough_to_peak[mask_RL_FS], fwhm[mask_RL_FS], color=colorRL, marker='x', alpha=0.9,
                    linewidths=1.5, label=f'RL FS (n={np.sum(mask_RL_FS)})', s=35)

    ax1.axvline(300, color='gray', linestyle='--', label='300 µs threshold')

    ax1.set_xlabel('Trough to Peak Time (µs)', fontsize=fontSizeLabels)
    ax1.set_ylabel('Full Width at Half Maximum (µs)', fontsize=fontSizeLabels)
    ax1.set_title(f'Spike Waveform Features (n={np.sum(is_rs_valid) + np.sum(is_fs_valid)})', fontsize=fontSizeLabels, fontweight='bold')
    ax1.legend(frameon=False, fontsize=fontSizeTicks-2)
    extraplots.boxoff(ax1)

    # Subplot 2: Overlay of mean RS and FS waveforms ± SD
    spike_shapes = celldb['spikeShape'].values
    aligned_rs_waves = []
    aligned_fs_waves = []
    samplingRate = 30000.0
    target_trough = 20
    nt = 61

    for i, shape in enumerate(spike_shapes):
        if not valid[i]:
            continue
        arr = np.array(shape, dtype=float)
        if len(arr) < nt:
            continue
        arr = arr[:nt]
        
        # Baseline subtract and normalize trough to -1
        trough_idx = np.argmin(arr)
        baseline = arr[0]
        arr_norm = arr - baseline
        trough_val = arr_norm[trough_idx]
        if abs(trough_val) > 0:
            arr_norm = arr_norm / abs(trough_val)
            
        # Align trough to target_trough
        shift = target_trough - trough_idx
        if shift != 0:
            arr_aligned = np.roll(arr_norm, shift)
            if shift > 0:
                arr_aligned[:shift] = 0.0
            else:
                arr_aligned[shift:] = 0.0
        else:
            arr_aligned = arr_norm

        if is_rs[i]:
            aligned_rs_waves.append(arr_aligned)
        else:
            aligned_fs_waves.append(arr_aligned)

    time_vec_ms = (np.arange(nt) - target_trough) * (1000.0 / samplingRate)

    if len(aligned_rs_waves) > 0:
        aligned_rs_waves = np.array(aligned_rs_waves)
        ax2.plot(time_vec_ms, aligned_rs_waves.T, color='black', alpha=0.08, lw=0.5)
        ax2.plot([], [], color='black', lw=1.5, label=f'RS cells (n={len(aligned_rs_waves)})')

    if len(aligned_fs_waves) > 0:
        aligned_fs_waves = np.array(aligned_fs_waves)
        ax2.plot(time_vec_ms, aligned_fs_waves.T, color='red', alpha=0.2, lw=0.6)
        ax2.plot([], [], color='red', lw=1.5, label=f'FS cells (n={len(aligned_fs_waves)})')

    ax2.set_xlabel('Time from trough (ms)', fontsize=fontSizeLabels)
    ax2.set_ylabel('Normalized amplitude', fontsize=fontSizeLabels)
    ax2.set_title('Overlaid Spike Waveforms', fontsize=fontSizeLabels, fontweight='bold')
    ax2.set_ylim([-1.2,0.5])
    ax2.legend(frameon=False, fontsize=fontSizeTicks-2)
    extraplots.boxoff(ax2)

    output_path = os.path.join(target_dir, filename)
    plt.savefig(output_path, bbox_inches='tight')
    plt.close()
    print(f"Saved waveform features plot to {output_path}")


# ==========================================
# SUPPLEMENTAL FIGURE 1: Spontaneous & Evoked Inactivation Comparison (all / RS / FS cells)
# ==========================================
def plot_supp_figure1_page(celldb_LR, selected_LR, celldb_RL, selected_RL, statLabel, pageTitle):
    """
    One page of supplemental figure 1 (spontaneous & evoked inactivation effects, both hemispheres) for the
    given selected cells. statLabel is the figure label used in the statistics table. Returns the figure.
    """
    fig = plt.figure(figsize=(16, 13))
    fig.suptitle(pageTitle, fontsize=fontSizeLabels + 2)
    gs = gridspec.GridSpec(3, 3, hspace=0.45, wspace=0.35)
    gs.update(top=0.92, bottom=0.08, left=0.06, right=0.98)
    
    # --------------------------------------------------
    # Panel A: Setup Cartoon (Blank)
    # --------------------------------------------------
    axA = fig.add_subplot(gs[0, 0])
    axA.text(0.5, 0.5, 'Panel A: Recording Setup\n(Head-fixed, Neuropixels,\nLaser, Sound)', 
             ha='center', va='center', fontsize=12)
    axA.axis('off')
    
    # --------------------------------------------------
    # Panel B: Example Cell - Spontaneous Modulation (Rasters Only)
    # --------------------------------------------------
    subGsB = gs[0, 1].subgridspec(1, 2, wspace=0.35)
    axB_raster_off = fig.add_subplot(subGsB[0, 0])
    axB_raster_on = fig.add_subplot(subGsB[0, 1])
    
    selected_indices_LR = np.nonzero(selected_LR)[0]
    cell_spont = None
    if len(selected_indices_LR) > 0:
        cells_df_LR = celldb_LR.iloc[selected_indices_LR]
        sig_spont = cells_df_LR[cells_df_LR['64Hz_onToneLaserPval'] < 0.05]
        if not sig_spont.empty:
            spont_mi_vals = studyutils.modulation_index(sig_spont['64Hz_offToneLaserFiringRate'], 
                                                        sig_spont['64Hz_onToneLaserFiringRate'])
            best_idx = spont_mi_vals.abs().idxmax()
            cell_spont = celldb_LR.loc[best_idx]
        else:
            cell_spont = cells_df_LR.iloc[0]
            
        plot_example_cell_rasters_only(axB_raster_off, axB_raster_on, cell_spont, 64)
        spont_idx = cell_spont.name if hasattr(cell_spont, 'name') else 0
        axB_raster_off.set_title(f'Spont Mod - Laser OFF\nCell #{spont_idx:04d} ({cell_spont.subject})', fontsize=fontSizeLabels-2)
        axB_raster_on.set_title(f'Spont Mod - Laser ON\nCell #{spont_idx:04d} ({cell_spont.subject})', fontsize=fontSizeLabels-2)
    else:
        axB_raster_off.text(0.5, 0.5, 'No cell found', ha='center', va='center')

    # --------------------------------------------------
    # Panel C: Example Cell - Sound-Evoked Modulation ONLY (Rasters Only)
    # --------------------------------------------------
    subGsC = gs[0, 2].subgridspec(1, 2, wspace=0.35)
    axC_raster_off = fig.add_subplot(subGsC[0, 0])
    axC_raster_on = fig.add_subplot(subGsC[0, 1])
    
    cell_evoked = None
    if len(selected_indices_LR) > 0:
        cells_df_LR = celldb_LR.iloc[selected_indices_LR]
        non_sig_spont = cells_df_LR[cells_df_LR['64Hz_onToneLaserPval'] >= 0.05]
        if not non_sig_spont.empty:
            ev_off = non_sig_spont['64Hz_offToneAvgEvokedFiringRate' + eventKey]
            ev_on = non_sig_spont['64Hz_onToneAvgEvokedFiringRate' + eventKey]
            ev_mi_vals = studyutils.modulation_index(ev_off, ev_on)
            best_idx = ev_mi_vals.abs().idxmax()
            cell_evoked = celldb_LR.loc[best_idx]
        else:
            cell_evoked = cells_df_LR.iloc[0]
            
        plot_example_cell_rasters_only(axC_raster_off, axC_raster_on, cell_evoked, 64)
        evoked_idx = cell_evoked.name if hasattr(cell_evoked, 'name') else 0
        axC_raster_off.set_title(f'Evoked Mod - Laser OFF\nCell #{evoked_idx:04d} ({cell_evoked.subject})', fontsize=fontSizeLabels-2)
        axC_raster_on.set_title(f'Evoked Mod - Laser ON\nCell #{evoked_idx:04d} ({cell_evoked.subject})', fontsize=fontSizeLabels-2)
    else:
        axC_raster_off.text(0.5, 0.5, 'No cell found', ha='center', va='center')

    idx_LR = np.nonzero(selected_LR)[0]
    idx_RL = np.nonzero(selected_RL)[0]
    
    cells_LR = celldb_LR.iloc[idx_LR] if len(idx_LR) > 0 else pd.DataFrame()
    cells_RL = celldb_RL.iloc[idx_RL] if len(idx_RL) > 0 else pd.DataFrame()
    
    colorLR = cp.TangoPalette['SkyBlue1']
    colorRL = cp.TangoPalette['Plum1']
    colorNS = '0.7'
    bins = np.linspace(-1, 1, 40)
    
    # Spontaneous calculations
    if not cells_LR.empty:
        spont_off_LR = cells_LR['64Hz_offToneLaserFiringRate']
        spont_on_LR = cells_LR['64Hz_onToneLaserFiringRate']
        spont_mi_LR = studyutils.modulation_index(spont_off_LR, spont_on_LR).dropna()
        sig_spont_LR = (cells_LR['64Hz_onToneLaserPval'] < 0.05).loc[spont_mi_LR.index].values
    else:
        spont_mi_LR = pd.Series(dtype=float)
        sig_spont_LR = np.array([])
        
    if not cells_RL.empty:
        spont_off_RL = cells_RL['64Hz_offToneLaserFiringRate']
        spont_on_RL = cells_RL['64Hz_onToneLaserFiringRate']
        spont_mi_RL = studyutils.modulation_index(spont_off_RL, spont_on_RL).dropna()
        sig_spont_RL = (cells_RL['64Hz_onToneLaserPval'] < 0.05).loc[spont_mi_RL.index].values
    else:
        spont_mi_RL = pd.Series(dtype=float)
        sig_spont_RL = np.array([])

    # --------------------------------------------------
    # Panel D: Spontaneous MI Histogram - LR Group
    # --------------------------------------------------
    axD = fig.add_subplot(gs[1, 0])
    if len(spont_mi_LR) > 0:
        n_tot = len(spont_mi_LR)
        w_LR = [np.ones(np.sum(~sig_spont_LR))/n_tot*100, np.ones(np.sum(sig_spont_LR))/n_tot*100]
        axD.hist([spont_mi_LR[~sig_spont_LR], spont_mi_LR[sig_spont_LR]], bins=bins, weights=w_LR,
                 color=[colorNS, colorLR], edgecolor='k', stacked=True)
        axD.axvline(0, color='r', linestyle='--')
        
        med_LR = np.nanmedian(spont_mi_LR)
        pval_LR = stat_vs_zero(statLabel, 'D', f'{HEMI_LABEL["LR"]} spontaneous MI vs 0', spont_mi_LR)
        axD.text(0.05, 0.88, f"LR Spont MI\nMedian = {med_LR:.3f}\n{format_pval(pval_LR, 'p vs 0 = ')}", 
                 transform=axD.transAxes, fontsize=fontSizeTicks-1, va='top')
        axD.set_xlabel('Spontaneous Modulation Index (AU)', fontsize=fontSizeLabels)
    axD.set_ylabel('Percentage of Neurons (%)', fontsize=fontSizeLabels)
    axD.set_title(f'Left Inactivation (LR Group, n={len(spont_mi_LR)})', fontsize=fontSizeLabels)
    extraplots.boxoff(axD)
 
    # --------------------------------------------------
    # Panel E: Spontaneous MI Histogram - RL Group
    # --------------------------------------------------
    axE = fig.add_subplot(gs[1, 1])
    if len(spont_mi_RL) > 0:
        n_tot = len(spont_mi_RL)
        w_RL = [np.ones(np.sum(~sig_spont_RL))/n_tot*100, np.ones(np.sum(sig_spont_RL))/n_tot*100]
        axE.hist([spont_mi_RL[~sig_spont_RL], spont_mi_RL[sig_spont_RL]], bins=bins, weights=w_RL,
                 color=[colorNS, colorRL], edgecolor='k', stacked=True)
        axE.axvline(0, color='r', linestyle='--')
        
        med_RL = np.nanmedian(spont_mi_RL)
        pval_RL = stat_vs_zero(statLabel, 'E', f'{HEMI_LABEL["RL"]} spontaneous MI vs 0', spont_mi_RL)
        axE.text(0.05, 0.88, f"RL Spont MI\nMedian = {med_RL:.3f}\n{format_pval(pval_RL, 'p vs 0 = ')}", 
                 transform=axE.transAxes, fontsize=fontSizeTicks-1, va='top')
        
    axE.set_xlabel('Spontaneous Modulation Index (AU)', fontsize=fontSizeLabels)
    axE.set_ylabel('Percentage of Neurons (%)', fontsize=fontSizeLabels)
    axE.set_title(f'Right Inactivation (RL Group, n={len(spont_mi_RL)})', fontsize=fontSizeLabels)
    extraplots.boxoff(axE)

    # --------------------------------------------------
    # Panel F: Box Plot - Spontaneous MI Comparison (LR vs RL)
    # --------------------------------------------------
    axF = fig.add_subplot(gs[1, 2])
    colors = [colorLR, colorRL]
    if len(spont_mi_LR) > 0 and len(spont_mi_RL) > 0:
        bplot = axF.boxplot([spont_mi_LR, spont_mi_RL], tick_labels=['LR (L-inact)', 'RL (R-inact)'], 
                            patch_artist=True, widths=0.4)
        for patch, color in zip(bplot['boxes'], colors):
            patch.set_facecolor(color)
            patch.set_alpha(0.7)
        for median in bplot['medians']:
            median.set(color='k', linewidth=2)
            
        pval_comp_spont = stat_two_groups(statLabel, 'F', f'Spontaneous MI: {HEMI_LABEL["LR"]} vs {HEMI_LABEL["RL"]}', spont_mi_LR, spont_mi_RL)
        axF.text(0.5, 0.9, f"Mann-Whitney U\n{format_pval(pval_comp_spont)}", 
                 transform=axF.transAxes, ha='center', fontsize=fontSizeTicks)
                 
    axF.axhline(0, color='r', linestyle='--')
    axF.set_ylabel('Spontaneous Modulation Index (AU)', fontsize=fontSizeLabels)
    axF.set_title('Spontaneous MI: Left vs Right Inact', fontsize=fontSizeLabels)
    extraplots.boxoff(axF)

    # Evoked calculations
    if not cells_LR.empty:
        ev_off_LR = cells_LR['64Hz_offToneAvgEvokedFiringRate' + eventKey]
        ev_on_LR = cells_LR['64Hz_onToneAvgEvokedFiringRate' + eventKey]
        evoked_mi_LR = studyutils.modulation_index(ev_off_LR, ev_on_LR).dropna()
        sig_evoked_LR = (cells_LR['64Hz_onToneLaserPval'] < 0.05).loc[evoked_mi_LR.index].values
    else:
        evoked_mi_LR = pd.Series(dtype=float)
        sig_evoked_LR = np.array([])
        
    if not cells_RL.empty:
        ev_off_RL = cells_RL['64Hz_offToneAvgEvokedFiringRate' + eventKey]
        ev_on_RL = cells_RL['64Hz_onToneAvgEvokedFiringRate' + eventKey]
        evoked_mi_RL = studyutils.modulation_index(ev_off_RL, ev_on_RL).dropna()
        sig_evoked_RL = (cells_RL['64Hz_onToneLaserPval'] < 0.05).loc[evoked_mi_RL.index].values
    else:
        evoked_mi_RL = pd.Series(dtype=float)
        sig_evoked_RL = np.array([])

    # --------------------------------------------------
    # Panel G: Evoked MI Histogram - LR Group
    # --------------------------------------------------
    axG = fig.add_subplot(gs[2, 0])
    if len(evoked_mi_LR) > 0:
        n_tot = len(evoked_mi_LR)
        w_LR_ev = [np.ones(np.sum(~sig_evoked_LR))/n_tot*100, np.ones(np.sum(sig_evoked_LR))/n_tot*100]
        axG.hist([evoked_mi_LR[~sig_evoked_LR], evoked_mi_LR[sig_evoked_LR]], bins=bins, weights=w_LR_ev,
                 color=[colorNS, colorLR], edgecolor='k', stacked=True)
        axG.axvline(0, color='r', linestyle='--')
        
        med_LR_ev = np.nanmedian(evoked_mi_LR)
        pval_LR_ev = stat_vs_zero(statLabel, 'G', f'{HEMI_LABEL["LR"]} evoked MI vs 0', evoked_mi_LR)
        axG.text(0.05, 0.88, f"LR Evoked MI\nMedian = {med_LR_ev:.3f}\n{format_pval(pval_LR_ev, 'p vs 0 = ')}", 
                 transform=axG.transAxes, fontsize=fontSizeTicks-1, va='top')
        axG.set_xlabel('Evoked Modulation Index (AU)', fontsize=fontSizeLabels)
    axG.set_ylabel('Percentage of Neurons (%)', fontsize=fontSizeLabels)
    axG.set_title(f'Left Inactivation (LR Group, n={len(evoked_mi_LR)})', fontsize=fontSizeLabels)
    extraplots.boxoff(axG)
 
    # --------------------------------------------------
    # Panel H: Evoked MI Histogram - RL Group
    # --------------------------------------------------
    axH = fig.add_subplot(gs[2, 1])
    if len(evoked_mi_RL) > 0:
        n_tot = len(evoked_mi_RL)
        w_RL_ev = [np.ones(np.sum(~sig_evoked_RL))/n_tot*100, np.ones(np.sum(sig_evoked_RL))/n_tot*100]
        axH.hist([evoked_mi_RL[~sig_evoked_RL], evoked_mi_RL[sig_evoked_RL]], bins=bins, weights=w_RL_ev,
                 color=[colorNS, colorRL], edgecolor='k', stacked=True)
        axH.axvline(0, color='r', linestyle='--')
        
        med_RL_ev = np.nanmedian(evoked_mi_RL)
        pval_RL_ev = stat_vs_zero(statLabel, 'H', f'{HEMI_LABEL["RL"]} evoked MI vs 0', evoked_mi_RL)
        axH.text(0.05, 0.88, f"RL Evoked MI\nMedian = {med_RL_ev:.3f}\n{format_pval(pval_RL_ev, 'p vs 0 = ')}", 
                 transform=axH.transAxes, fontsize=fontSizeTicks-1, va='top')
        
    axH.set_xlabel('Evoked Modulation Index (AU)', fontsize=fontSizeLabels)
    axH.set_ylabel('Percentage of Neurons (%)', fontsize=fontSizeLabels)
    axH.set_title(f'Right Inactivation (RL Group, n={len(evoked_mi_RL)})', fontsize=fontSizeLabels)
    extraplots.boxoff(axH)

    # --------------------------------------------------
    # Panel I: Box Plot - Evoked MI Comparison (LR vs RL)
    # --------------------------------------------------
    axI = fig.add_subplot(gs[2, 2])
    if len(evoked_mi_LR) > 0 and len(evoked_mi_RL) > 0:
        bplot_ev = axI.boxplot([evoked_mi_LR, evoked_mi_RL], tick_labels=['LR (L-inact)', 'RL (R-inact)'], 
                               patch_artist=True, widths=0.4)
        for patch, color in zip(bplot_ev['boxes'], colors):
            patch.set_facecolor(color)
            patch.set_alpha(0.7)
        for median in bplot_ev['medians']:
            median.set(color='k', linewidth=2)
            
        pval_comp_evoked = stat_two_groups(statLabel, 'I', f'Evoked MI: {HEMI_LABEL["LR"]} vs {HEMI_LABEL["RL"]}', evoked_mi_LR, evoked_mi_RL)
        axI.text(0.5, 0.9, f"Mann-Whitney U\n{format_pval(pval_comp_evoked)}", 
                 transform=axI.transAxes, ha='center', fontsize=fontSizeTicks)
                 
    axI.axhline(0, color='r', linestyle='--')
    axI.set_ylabel('Evoked Modulation Index (AU)', fontsize=fontSizeLabels)
    axI.set_title('Evoked MI: Left vs Right Inact', fontsize=fontSizeLabels)
    extraplots.boxoff(axI)

    return fig


def plot_supp_figure1(celldb_LR, celldb_RL, output_dir=None):
    """
    Supplemental figure 1 (suppFig1): 3-page PDF of the spontaneous & evoked inactivation effects for
    all cells, regular-spiking (RS) cells and fast-spiking (FS) cells. Cells are selected with SUPP_SELECTION_METRICS.
    """
    from matplotlib.backends.backend_pdf import PdfPages
    target_dir = output_dir if output_dir is not None else outputDir
    print("Generating Supplemental Figure 1...")
    pages = [('All cells', []), ('RS cells', ['RScell']), ('FS cells', ['FScell'])]
    output_path = os.path.join(target_dir, 'supplemental_figure1_prototype.pdf')
    with PdfPages(output_path) as pdf:
        for label, extraMetrics in pages:
            selected_LR = get_selected_cells(celldb_LR, SUPP_SELECTION_METRICS + extraMetrics)
            selected_RL = get_selected_cells(celldb_RL, SUPP_SELECTION_METRICS + extraMetrics)
            print(f"  SuppFig1 {label}: L->R {int(np.sum(selected_LR))} cells, R->L {int(np.sum(selected_RL))} cells.")
            fig = plot_supp_figure1_page(celldb_LR, selected_LR, celldb_RL, selected_RL, f'SuppFig1 ({label})',
                                         f'Supplemental Figure 1: {label} (64 Hz AM, intact vs inactivated)')
            pdf.savefig(fig, bbox_inches='tight')
            plt.close(fig)
    print(f"Saved Supplemental Figure 1 to {output_path}")




def process_single_cell(hemi, orig_idx, dbRow, sessionType, eventKey, metricAnnotation):
    try:
        oneCell = ephyscore.Cell(dbRow)
        ephysData, bdata = oneCell.load(sessionType)
        
        stimEachTrial = bdata['currentFreq']
        possibleStim = np.unique(stimEachTrial)
        nStim = len(possibleStim)
        possibleStimInKHz = possibleStim / 1000.0
        stimDuration = bdata['stimDur'][-1]
        
        modEachTrial = bdata['currentMod']
        spikeTimes = ephysData['spikeTimes']
        timeRange = [-0.5, 1.0]
        
        possibleMod = studyparams.SESSION_MODRATES[sessionType]
        TIME_RANGES = studyparams.TIME_RANGES_AM if 'AM' in sessionType else studyparams.TIME_RANGES_FREQ
        
        mod_data = {}
        for mod in possibleMod:
            mod = int(mod)
            trialInds = np.nonzero(modEachTrial == mod)
            eventOnsetTimes = ephysData['events']['stimOn'][trialInds]
            stimEachTrial_mod = bdata['currentFreq'][trialInds]
            laserEachTrial = bdata['laserTrial'][trialInds]
            possibleLaser = np.unique(laserEachTrial)
            
            if len(stimEachTrial_mod) == len(eventOnsetTimes) - 1:
                eventOnsetTimes = eventOnsetTimes[:len(stimEachTrial_mod)]
                
            (spikeTimesFromEventOnset, trialIndexForEachSpike, indexLimitsEachTrial) = \
                spikesanalysis.eventlocked_spiketimes(spikeTimes, eventOnsetTimes, timeRange)
                
            trialsEachCond = behavioranalysis.find_trials_each_combination(stimEachTrial_mod, possibleStim, laserEachTrial, possibleLaser)
            
            nTrialson = sum(laserEachTrial)
            nTrialsoff = sum(1 - laserEachTrial)
            
            # Tuning curve data
            tuning_data = {}
            for reagent_tg in [f'{mod}Hz_off', f'{mod}Hz_on']:
                laser = 0 if 'off' in reagent_tg else 1
                nTrialsEachCond = np.array([sum((bdata['currentMod'] == mod) & (bdata['currentFreq'] == stim) & (bdata['laserTrial'] == laser)) for stim in possibleStim])
                firingRates = dbRow[reagent_tg + 'ToneFiringRateEachFreq' + eventKey]
                errBars = dbRow[reagent_tg + 'ToneSigmaEachFreq' + eventKey] / np.sqrt(np.maximum(nTrialsEachCond, 1))
                tuning_data[reagent_tg] = {
                    'firingRates': firingRates,
                    'errBars': errBars
                }
                
            discrimsOff = abs(dbRow[f'{mod}Hz_offToneDiscrimEachFreq{eventKey}'])
            discrimsOn = abs(dbRow[f'{mod}Hz_onToneDiscrimEachFreq{eventKey}'])
            
            btr_range = None
            if eventKey == 'BTR':
                reagent_off = f'{mod}Hz_off'
                btr_range = TIME_RANGES[dbRow[reagent_off + 'BestTimeRange']]
            
            mod_data[mod] = {
                'spikeTimesFromEventOnset': spikeTimesFromEventOnset,
                'indexLimitsEachTrial': indexLimitsEachTrial,
                'trialsEachCond': trialsEachCond,
                'nTrialson': nTrialson,
                'nTrialsoff': nTrialsoff,
                'tuning_data': tuning_data,
                'discrimsOff': discrimsOff,
                'discrimsOn': discrimsOn,
                'modIndex': dbRow[f'{mod}Hz_ToneLaserModulation{eventKey}'],
                'annoMetricoff': dbRow[f'{mod}Hz_offTone{metricAnnotation}{eventKey}'],
                'annoMetricon': dbRow[f'{mod}Hz_onTone{metricAnnotation}{eventKey}'],
                'btr_range': btr_range
            }
            
        spikeShape = dbRow['spikeShape']
        FRsoff = dbRow[f'64Hz_offToneFiringRateEachFreq{eventKey}']
        FRson = dbRow[f'64Hz_onToneFiringRateEachFreq{eventKey}']
        
        return {
            'status': 'success',
            'hemi': hemi,
            'orig_idx': orig_idx,
            'subject': dbRow.subject,
            'pdepth': dbRow.pdepth,
            'date': dbRow.date,
            'possibleStim': possibleStim,
            'possibleStimInKHz': possibleStimInKHz,
            'stimDuration': stimDuration,
            'mod_data': mod_data,
            'spikeShape': spikeShape,
            'FRsoff': FRsoff,
            'FRson': FRson
        }
    except Exception as e:
        return {
            'status': 'error',
            'hemi': hemi,
            'orig_idx': orig_idx,
            'error': str(e)
        }


def plot_multipage_cell_reports(celldb_LR, selected_LR, celldb_RL, selected_RL, filename, output_dir):
    from matplotlib.backends.backend_pdf import PdfPages
    import matplotlib.gridspec as gridspec
    from joblib import Parallel, delayed
    
    print(f"Loading/processing cell data for: {filename} in parallel...")
    
    def indices_sorted_by_modulation(celldb, selected):
        """Indices of selected cells ordered by modulation index (mean across AM rates; most suppressed first, NaN last)."""
        idx = np.nonzero(selected)[0]
        modCols = [f'{mod}Hz_ToneLaserModulation{eventKey}' for mod in studyparams.SESSION_MODRATES[sessionType]]
        modCols = [c for c in modCols if c in celldb.columns]
        if len(idx) == 0 or len(modCols) == 0:
            return idx
        with np.errstate(all='ignore'):
            mi = np.nanmean(celldb[modCols].values.astype(float)[idx], axis=1)
        return idx[np.argsort(np.where(np.isnan(mi), np.inf, -mi), kind='stable')]

    cells_to_process = []
    for idx in indices_sorted_by_modulation(celldb_LR, selected_LR):
        cells_to_process.append(('LR', idx, celldb_LR.iloc[idx]))
    for idx in indices_sorted_by_modulation(celldb_RL, selected_RL):
        cells_to_process.append(('RL', idx, celldb_RL.iloc[idx]))

    if len(cells_to_process) == 0:
        print(f"No selected cells to plot for cell report {filename}. Skipping.")
        return
        
    processed_results = Parallel(n_jobs=-2)(
        delayed(process_single_cell)(hemi, orig_idx, dbRow, sessionType, eventKey, metricAnnotation)
        for hemi, orig_idx, dbRow in cells_to_process
    )
    
    cells_to_plot = [res for res in processed_results if res['status'] == 'success']
    
    print(f"Plotting {len(cells_to_plot)} cells into {filename}...")
    pdf_path = os.path.join(output_dir, filename)
    cells_per_page = 6
    chunked_cells = [cells_to_plot[i:i+cells_per_page] for i in range(0, len(cells_to_plot), cells_per_page)]
    
    nRates = len(studyparams.SESSION_MODRATES[sessionType])
    possibleMod = studyparams.SESSION_MODRATES[sessionType]
    
    TIME_RANGES = studyparams.TIME_RANGES_AM if 'AM' in sessionType else studyparams.TIME_RANGES_FREQ
    
    with PdfPages(pdf_path) as pdf:
        for page_num, page_cells in enumerate(chunked_cells):
            fig = plt.figure(figsize=(24, 14))
            fig.set_facecolor('w')
            
            gsMain = gridspec.GridSpec(3, 6, height_ratios=[0.4, 0.3, 0.3])
            gsMain.update(left=0.04, right=0.98, top=0.92, bottom=0.08, wspace=0.35, hspace=0.45)
            
            for indcell, cell_data in enumerate(page_cells):
                hemi = cell_data['hemi']
                orig_idx = cell_data['orig_idx']
                subject = cell_data['subject']
                pdepth = cell_data['pdepth']
                date = cell_data['date']
                possibleStim = cell_data['possibleStim']
                possibleStimInKHz = cell_data['possibleStimInKHz']
                stimDuration = cell_data['stimDuration']
                mod_data = cell_data['mod_data']
                spikeShape = cell_data['spikeShape']
                FRsoff = cell_data['FRsoff']
                FRson = cell_data['FRson']
                
                gsRasters = gsMain[0, indcell].subgridspec(nRates, 1, hspace=0.15)
                gsTuning = gsMain[1, indcell].subgridspec(nRates + 1, 1, hspace=0.8)
                gsExtras = gsMain[2, indcell].subgridspec(2, 2, hspace=0.8, wspace=0.4)
                
                nStim = len(possibleStim)
                timeRange = [-0.5, 1.0]
                
                maxFR = -np.inf
                minFR = np.inf
                for mod in possibleMod:
                    tuning_info = mod_data[mod]['tuning_data']
                    for reagent_tg in [f'{mod}Hz_off', f'{mod}Hz_on']:
                        if reagent_tg in tuning_info:
                            rates = tuning_info[reagent_tg]['firingRates']
                            if len(rates) > 0:
                                valid_rates = np.array(rates)[~np.isnan(rates)]
                                if len(valid_rates) > 0:
                                    maxFR = max(maxFR, np.max(valid_rates))
                                    minFR = min(minFR, np.min(valid_rates))
                if maxFR == -np.inf or np.isnan(maxFR) or np.isinf(maxFR):
                    maxFR = 10.0
                if minFR == np.inf or np.isnan(minFR) or np.isinf(minFR):
                    minFR = 0.0
                
                colorsRasterDark = figparams.colors[sessionType]
                colorsRasterLight = figparams.colorsLight[sessionType]
                
                allFitsBoth = []
                axTuningBoth = fig.add_subplot(gsTuning[nRates])
                
                for indmod, mod in enumerate(possibleMod):
                    m_data = mod_data[mod]
                    spikeTimesFromEventOnset = m_data['spikeTimesFromEventOnset']
                    indexLimitsEachTrial = m_data['indexLimitsEachTrial']
                    trialsEachCond = m_data['trialsEachCond']
                    nTrialson = m_data['nTrialson']
                    nTrialsoff = m_data['nTrialsoff']
                    
                    # 1. Plot Raster
                    axRaster = fig.add_subplot(gsRasters[indmod])
                    rasterLabels = [''] * nStim
                    rasterLabels[-1] = int(possibleStimInKHz[-1])
                    rasterLabels[0] = int(possibleStimInKHz[0])
                    rasterLabels *= trialsEachCond.shape[2]
                    
                    reagent_name = f'{mod}Hz_off'
                    colorEachCond = [colorsRasterDark[reagent_name], colorsRasterLight[reagent_name]] * nStim
                    pRasterS, _, _ = extraplots.raster_plot(
                        spikeTimesFromEventOnset, indexLimitsEachTrial, timeRange,
                        np.reshape(trialsEachCond, (trialsEachCond.shape[0], np.prod(trialsEachCond.shape[1:])), 'F'),
                        labels=rasterLabels, colorEachCond=colorEachCond, rasterized=True
                    )
                    plt.axvline(stimDuration, color='0.75', zorder=-10)
                    plt.setp(pRasterS, ms=0.5)
                    
                    plt.axhline(nTrialsoff, color='r', linestyle='dashed', zorder=-10)
                    plt.yticks([nTrialsoff // 2, nTrialsoff + nTrialson // 2], ['off', 'on'], minor=True)
                    axRaster.tick_params(axis='y', which='minor', left=False, right=True, labelleft=False, labelright=True)
                    
                    if indmod == 1:
                        axRaster.set_xlabel('Time (s)', fontsize=fontSizeLabels - 3)
                    axRaster.set_ylabel('Freq (kHz)', fontsize=fontSizeLabels - 3)
                    
                    if indmod == 0:
                        plot_stim(plt.ylim(), stimDuration, yposOffset=0.6)
                        plot_stim(plt.ylim(), stimDuration, yposOffset=2.1, xposOffset=-0.25, stimColor=colorsRasterDark['off'])
                        axRaster.set_title(f'{hemi} #{orig_idx:04d}, {subject}\n{pdepth}µm, {date}', fontsize=fontSizeTicks - 3)
                        axRaster.set_xticklabels([])
                    else:
                        axRaster.set_xticklabels([])
                        
                    # Time Highlight
                    if eventKey == 'BTR':
                        btr_range = m_data['btr_range']
                        if btr_range is not None:
                            plt.fill_between(btr_range, *plt.ylim(), color=figparams.colorLaser, alpha=0.4, zorder=-10)
                    elif eventKey != 'Evoked':
                        plt.fill_between(TIME_RANGES[eventKey], *plt.ylim(), color=figparams.colorLaser, alpha=0.4, zorder=-10)
                        
                    # 2. Plot Tuning Curves
                    axTuning = fig.add_subplot(gsTuning[indmod])
                    
                    reagentsThisMod = [f'{mod}Hz_off', f'{mod}Hz_on']
                    allFits = []
                    
                    for reagent_tg in reagentsThisMod:
                        laser = 0 if 'off' in reagent_tg else 1
                        firingRates = m_data['tuning_data'][reagent_tg]['firingRates']
                        errBars = m_data['tuning_data'][reagent_tg]['errBars']
                        
                        plt.sca(axTuning)
                        pfit = plt.plot(np.log2(possibleStim), firingRates, '--', color=colorsRasterDark[reagent_tg], alpha=0.6)
                        plt.errorbar(np.log2(possibleStim), firingRates, yerr=errBars, fmt='.', color=colorsRasterDark[reagent_tg])
                        allFits.append(pfit[0])
                        
                        extraplots.boxoff(axTuning)
                        xTicks = np.array([2000, 4000, 8000, 16000, 32000])
                        axTuning.set_xticks(np.log2(xTicks))
                        axTuning.set_xticklabels((xTicks / 1000).astype(int))
                        if indmod == 1:
                            axTuning.set_xlabel('Frequency (kHz)', fontsize=fontSizeLabels - 4)
                        axTuning.set_ylabel('spk/s', fontsize=fontSizeLabels - 4)
                        axTuning.legend(allFits, ['off', 'on'], handlelength=1, loc='upper right', bbox_to_anchor=(1, 1.25), fontsize=fontSizeTicks - 4)
                        plt.ylim([minFR * 0.9, maxFR * 1.1])
                        
                        if not laser:
                            plt.sca(axTuningBoth)
                            pfitBoth = plt.plot(np.log2(possibleStim), firingRates, '--', color=colorsRasterDark[reagent_tg], alpha=0.6)
                            plt.errorbar(np.log2(possibleStim), firingRates, yerr=errBars, fmt='.', color=colorsRasterDark[reagent_tg])
                            allFitsBoth.append(pfitBoth[0])
                            
                    plt.sca(axTuningBoth)
                    extraplots.boxoff(axTuningBoth)
                    axTuningBoth.set_xticks(np.log2(xTicks))
                    axTuningBoth.set_xticklabels((xTicks / 1000).astype(int))
                    axTuningBoth.set_ylabel('spk/s', fontsize=fontSizeLabels - 4)
                    plt.ylim([minFR * 0.9, maxFR * 1.1])
                    
                    modIndex = m_data['modIndex']
                    annoMetricoff = m_data['annoMetricoff']
                    annoMetricon = m_data['annoMetricon']
                    
                    if indmod == 0:
                        axTuning.set_title(f'{metricAnnotation}\n{mod}Hz: off={annoMetricoff:0.2f}, on={annoMetricon:0.2f}\nModIdx={modIndex:0.2f}', fontsize=fontSizeTicks - 4)
                    else:
                        axTuning.set_title(f'{mod}Hz: off={annoMetricoff:0.2f}, on={annoMetricon:0.2f}\nModIdx={modIndex:0.2f}', fontsize=fontSizeTicks - 4)
                        
                plt.sca(axTuningBoth)
                axTuningBoth.legend(allFitsBoth, ['slow', 'fast'], handlelength=1, loc='upper right', bbox_to_anchor=(1, 1.25), fontsize=fontSizeTicks - 4)
                
                # 3. Plot Extras
                axSpikeShape = fig.add_subplot(gsExtras[0, 0])
                timeVecSpike = 1000 * np.arange(len(spikeShape)) / 30000.0
                axSpikeShape.plot(timeVecSpike, spikeShape, '-k')
                axSpikeShape.set_title('Spike Shape', fontsize=fontSizeTicks - 4)
                axSpikeShape.set_xlabel('ms', fontsize=fontSizeTicks - 4)
                extraplots.boxoff(axSpikeShape)
                
                axResid = fig.add_subplot(gsExtras[0, 1])
                residsEachMod = []

                dbRowThisCell = (celldb_LR if hemi == 'LR' else celldb_RL).iloc[orig_idx]
                for indmod, mod in enumerate(possibleMod):
                    axFit = fig.add_subplot(gsExtras[1, indmod])
                    tuningInfo = mod_data[mod]['tuning_data']
                    frOff = np.asarray(tuningInfo[f'{mod}Hz_off']['firingRates'], dtype=float)
                    frOn = np.asarray(tuningInfo[f'{mod}Hz_on']['firingRates'], dtype=float)
                    axFit.plot(frOff, frOn, '.', color=colorsRasterDark[f'{mod}Hz_off'])
                    maxval_fr = np.nanmax(np.concatenate([frOff, frOn, [1.0]]))
                    if not np.isfinite(maxval_fr):
                        maxval_fr = 1.0
                    lim = np.array([0, 1.05 * maxval_fr])
                    axFit.plot(lim, lim, '--k', lw=0.8)

                    # Linear fit (on = slope * off + intercept): database values if present, otherwise refit here
                    fitPrefix = f'{mod}Hz_ToneLaser{laserFitTag}'
                    if f'{fitPrefix}FitSlope{eventKey}' in dbRowThisCell.index:
                        slope = float(dbRowThisCell[f'{fitPrefix}FitSlope{eventKey}'])
                        intercept = float(dbRowThisCell[f'{fitPrefix}FitIntercept{eventKey}'])
                        rsq = float(dbRowThisCell[f'{fitPrefix}FitRsquare{eventKey}'])
                    else:
                        ok = np.isfinite(frOff) & np.isfinite(frOn)
                        slope, intercept = np.polyfit(frOff[ok], frOn[ok], 1) if ok.sum() > 1 else (np.nan, np.nan)
                        rsq = np.corrcoef(frOff[ok], frOn[ok])[0, 1] ** 2 if ok.sum() > 1 else np.nan
                    if np.isfinite(slope) and np.isfinite(intercept):
                        axFit.plot(lim, slope * lim + intercept, '-', color='r', lw=1.2)
                    residsEachMod.append((mod, frOff, frOn - (slope * frOff + intercept)))
                    axFit.set_xlim(lim)
                    axFit.set_ylim(lim)
                    axFit.set_title(f'{mod}Hz: m={slope:.2f}, b={intercept:.2f}, R$^2$={rsq:.2f}', fontsize=fontSizeTicks - 4)
                    axFit.set_xlabel('FR off (spk/s)', fontsize=fontSizeTicks - 4)
                    axFit.set_ylabel('FR on (spk/s)', fontsize=fontSizeTicks - 4)
                    extraplots.boxoff(axFit)

                # Residuals of the linear fits (on - fit(off)) vs laser-off rate, all AM rates overlaid
                for mod, frOffMod, resid in residsEachMod:
                    axResid.plot(frOffMod, resid, '.', color=colorsRasterDark[f'{mod}Hz_off'], label=f'{mod}Hz')
                axResid.axhline(0, color='k', ls='--', lw=0.8)
                axResid.set_title('Fit residuals', fontsize=fontSizeTicks - 4)
                axResid.set_xlabel('FR off (spk/s)', fontsize=fontSizeTicks - 4)
                axResid.set_ylabel('on - fit (spk/s)', fontsize=fontSizeTicks - 4)
                axResid.legend(frameon=False, handlelength=1, fontsize=fontSizeTicks - 5)
                extraplots.boxoff(axResid)
                    
            pdf.savefig(fig, bbox_inches='tight')
            plt.close(fig)
            
    print(f"Finished multipage PDF: {pdf_path}")


def generate_figures_for_session(current_session_type):
    global sessionType
    sessionType = current_session_type
    reset_figure_stats()
    
    session_out_dir = os.path.join(outputDir, current_session_type)
    os.makedirs(session_out_dir, exist_ok=True)
    extras_dir = os.path.join(session_out_dir, EXTRAS_SUBDIR)
    os.makedirs(extras_dir, exist_ok=True)
    # savefig / outSubDir / extension for the plotting functions (main figures at the top, the rest in extras)
    mainOut = dict(savefig=SAVE_ALT_FORMAT, outSubDir='', extension=ALT_FORMAT_EXTENSION)
    extraOut = dict(savefig=SAVE_ALT_FORMAT, outSubDir=EXTRAS_SUBDIR, extension=ALT_FORMAT_EXTENSION)
    
    print(f"\n==================================================")
    print(f"Generating prototype figures for sessionType: {current_session_type}")
    print(f"Output directory: {session_out_dir}")
    print(f"==================================================\n")

    print("Loading implant databases...")
    celldb_LR = load_implant_data('LR')
    celldb_RL = load_implant_data('RL')

    selected_LR_fig1 = get_selected_cells(celldb_LR, FIG1_SELECTION_METRICS)
    selected_RL_fig1 = get_selected_cells(celldb_RL, FIG1_SELECTION_METRICS)

    print(f"L->R (LR): loaded {len(celldb_LR)} cells, selected {sum(selected_LR_fig1)} cells.")
    print(f"R->L (RL): loaded {len(celldb_RL)} cells, selected {sum(selected_RL_fig1)} cells.")

    if celldb_LR.empty and celldb_RL.empty:
        print(f"Warning: No data loaded for {current_session_type}. Skipping.")
        return

    # Concatenate for pooled analysis
    celldb_pooled = pd.concat([celldb_LR, celldb_RL], ignore_index=True)
    selected_pooled_fig1 = np.concatenate([selected_LR_fig1, selected_RL_fig1])

    # Figure 2's cell selection comes first because Figure 1D shows Figure 2A's example neuron
    selected_LR = get_selected_cells(celldb_LR, DEFAULT_SELECTION_METRICS)
    selected_RL = get_selected_cells(celldb_RL, DEFAULT_SELECTION_METRICS)
    selected_pooled = np.concatenate([selected_LR, selected_RL])

    # Plot all figures
    # Figs 1-2: L->R (LR group), left AC intact vs inactivated
    save_multipage(os.path.join(extras_dir, 'figure1_prototype_LR.pdf'),
                   lambda styles: plot_figure1(celldb_LR, selected_LR_fig1, 'LR', styles=styles, fig2Selected=selected_LR,
                                               **extraOut), 'fig1')
    save_multipage(os.path.join(session_out_dir, 'figure1_prototype.pdf'),
                   lambda styles: plot_figure1(celldb_pooled, selected_pooled_fig1, 'pooled', styles=styles,
                                               fig2Selected=selected_pooled, **mainOut), 'fig1')
    plot_supp_figure1(celldb_LR, celldb_RL, output_dir=extras_dir)

    if len(selected_pooled_fig1) > 0 and 'spikeShape' in celldb_pooled.columns:
        plot_waveform_features(celldb_pooled.iloc[selected_pooled_fig1], output_dir=extras_dir)


    print(f"L->R (LR): loaded {len(celldb_LR)} cells, selected {sum(selected_LR)} cells.")
    print(f"R->L (RL): loaded {len(celldb_RL)} cells, selected {sum(selected_RL)} cells.")

    save_multipage(os.path.join(extras_dir, 'figure2_prototype_LR.pdf'),
                   lambda styles: plot_figure2(celldb_LR, selected_LR, 'LR', styles=styles, **extraOut), 'fig2')
    save_multipage(os.path.join(session_out_dir, 'figure2_prototype.pdf'),
                   lambda styles: plot_figure2(celldb_pooled, selected_pooled, 'pooled', styles=styles, **mainOut), 'fig2')
    
    # Figs 3-4: R->L vs L->R
    save_multipage(os.path.join(extras_dir, 'figure3_prototype_hemiseparate.pdf'),
                   lambda styles: plot_figure3(celldb_LR, selected_LR, celldb_RL, selected_RL, styles=styles, **extraOut), 'fig3')
    save_multipage(os.path.join(session_out_dir, 'figure3_prototype.pdf'),
                   lambda styles: plot_figure3_pooled(celldb_pooled, selected_pooled, styles=styles, **mainOut), 'fig3')
    save_multipage(os.path.join(session_out_dir, 'figure4_prototype.pdf'),
                   lambda styles: plot_figure4(celldb_LR, selected_LR, celldb_RL, selected_RL, styles=styles, **mainOut), 'fig4')
    # for fitMethod in ['ols', 'deming']:
    #     plot_laser_linear_fit_figure(celldb_LR, selected_LR, celldb_RL, selected_RL, output_dir=extras_dir, method=fitMethod)

    plot_laser_linear_fit_figure(celldb_LR, selected_LR, celldb_RL, selected_RL, output_dir=extras_dir, method='ols')

    # Statistics for every comparison drawn above
    save_figure_stats(session_out_dir)

    # Generate cell reports multipage PDFs
    # plot_multipage_cell_reports(celldb_LR, selected_LR_fig1, celldb_RL, selected_RL_fig1, 'cell_reports_fig1.pdf', extras_dir)
    # plot_multipage_cell_reports(celldb_LR, selected_LR, celldb_RL, selected_RL, 'cell_reports_standard.pdf', extras_dir)

    if current_session_type == 'optoTuningAMtone':
        import re
        import shutil
        for f in os.listdir(session_out_dir):
            if re.fullmatch(r'figure\d+_prototype\.pdf', f):  # main figures only; extras stay in the session's extras subdirectory
                shutil.copy(os.path.join(session_out_dir, f), os.path.join(outputDir, f))
    print(f"All prototype figures generated successfully for {current_session_type} in {session_out_dir}.")


if __name__ == '__main__':  # importing this module (e.g., from poster_figures.py) does not regenerate the figures
    for s_type in ['optoTuningAMtone', 'optoShamAMtone']:
        generate_figures_for_session(s_type)

