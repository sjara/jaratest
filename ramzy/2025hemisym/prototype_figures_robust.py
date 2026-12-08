"""
prototype_figures_robust.py
Copy of prototype_figures.py whose main entry point runs the robust analysis (see the ROBUST ANALYSIS
block at the end of the file): selection on laser-off data only, noise-corrected tuning gain/offset,
sham-controlled laser effects, and hierarchical (mouse/session/cell) statistics.
All plotting functions of prototype_figures.py are kept unchanged and can still be called.
Outputs go to <paper_prototypes>/robust/.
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


def draw_rotated_difference_histogram(ax, off_data, on_data, max_val):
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
    bins = np.linspace(-limit, limit, 21)  # 20 bins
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
    for fitMethod in ['ols', 'deming']:
        laserFitColumns.update(studyutils.compute_laser_linear_modulation(celldbThisImplant, sessionType, method=fitMethod))
    celldbThisImplant = pd.concat([celldbThisImplant,
                                   pd.DataFrame(laserFitColumns, index=celldbThisImplant.index)], axis=1)

    return celldbThisImplant


# Selection criteria applied to the cells shown in the figures (see get_selected_cells for options)
DEFAULT_SELECTION_METRICS = ['tuningCorrelated']


def get_selected_cells(celldb,metrics=None):
    """
    Applies standard filters: responsive, high firing, baseline-steady, and selective.
    """
    if celldb.empty:
        return np.array([], dtype=bool)

    selectionMetrics = {}    
    selectionMetrics['selective'] = studyutils.find_freq_selective(celldb, minR2=studyparams.MIN_PVAL, sessionType=sessionType)
    
    selectionMetrics['highFiring'] = np.ones(len(celldb), dtype=bool)
    for reagent in studyparams.REAGENTS[sessionType]:
        baselineFiringRate = celldb[reagent+'ToneBaselineFiringRate']
        selectionMetrics['highFiring'] &= (celldb[reagent+'ToneFiringRateBestFreq'+eventKey] >= studyparams.FR_THRESHOLD) | (baselineFiringRate >= studyparams.FR_THRESHOLD)

    selectionMetrics['responsive'] = studyutils.find_tone_responsive_cells(celldb, eventKey, frThreshold=studyparams.FR_THRESHOLD, allreagents=True, sessionType=sessionType)
    selectionMetrics['tuningCorrelated'] = studyutils.find_tuning_correlated_cells(celldb, eventKey, sessionType=sessionType)
    selectionMetrics['steady'] = studyutils.find_steady_cells(celldb, ['BaselineFiringRate'], studyparams.MAX_CHANGE_FACTOR, sessionType=sessionType)
    selectionMetrics['RScell'] = studyutils.find_RS_cells(celldb)
    selectionMetrics['FScell'] = studyutils.find_FS_cells(celldb)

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
    # modulation_index(off, on) = (off-on)/(off+on): positive means the laser decreased firing
    dec = np.sum(is_sig & (mi > 0))
    inc = np.sum(is_sig & (mi < 0))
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


def plot_example_cell_rasters_only(axRasterOff, axRasterOn, dbRow, mod):
    """
    Plots Laser OFF and Laser ON rasters side-by-side without PSTHs or tuning curves.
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
        
    timeRange = [-0.5, 1.0]
    (spikeTimesFromEventOnset, trialIndexForEachSpike, indexLimitsEachTrial) = \
        spikesanalysis.eventlocked_spiketimes(spikeTimes, eventOnsetTimes, timeRange)
        
    trialsEachCond = behavioranalysis.find_trials_each_combination(stimEachTrial, possibleStim, laserEachTrial, possibleLaser)
    
    possibleStimInKHz = possibleStim / 1000.0
    rasterLabels = [''] * nStim
    rasterLabels[-1] = int(possibleStimInKHz[-1])
    for i in range(3, 16, 4):
        rasterLabels[i] = int(np.ceil(possibleStimInKHz[i]))
    rasterLabels[0] = int(possibleStimInKHz[0])
    
    reagentOff = f'{mod}Hz_off'
    colorOff = [figparams.colors[sessionType][reagentOff]] * nStim
    colorOn = [figparams.colorsLight[sessionType][reagentOff]] * nStim
    laserColor = figparams.colors[sessionType]['off']
    
    cell_idx = dbRow.name if hasattr(dbRow, 'name') else 0
    subject = dbRow.subject if 'subject' in dbRow else ''
    
    # Laser OFF Raster
    plt.sca(axRasterOff)
    trialsOffAll = trialsEachCond[:, :, 0]
    pRasterOff, _, _ = extraplots.raster_plot(
        spikeTimesFromEventOnset, indexLimitsEachTrial, timeRange,
        trialsOffAll, labels=rasterLabels, colorEachCond=colorOff, rasterized=True
    )
    plt.setp(pRasterOff, ms=0.8)
    plt.title(f'Laser OFF\nCell #{cell_idx:04d} ({subject})', fontsize=fontSizeLabels - 2)
    plt.ylabel('Freq (kHz)', fontsize=fontSizeLabels)
    axRasterOff.set_xlim(timeRange)
    axRasterOff.set_xlabel('Time (s)', fontsize=fontSizeLabels)
    
    yLimsOff = plt.ylim()
    p_stimOff = plot_stim(yLimsOff, stimDuration, yposOffset=0.6)
    top_yOff = p_stimOff.get_ydata()[0]
    plt.ylim([yLimsOff[0], top_yOff * 1.03])
    
    # Laser ON Raster
    if axRasterOn is not None and trialsEachCond.shape[2] > 1:
        plt.sca(axRasterOn)
        trialsOnAll = trialsEachCond[:, :, 1]
        pRasterOn, _, _ = extraplots.raster_plot(
            spikeTimesFromEventOnset, indexLimitsEachTrial, timeRange,
            trialsOnAll, labels=rasterLabels, colorEachCond=colorOn, rasterized=True
        )
        plt.setp(pRasterOn, ms=0.8)
        plt.title(f'Laser ON\nCell #{cell_idx:04d} ({subject})', fontsize=fontSizeLabels - 2)
        plt.ylabel('Freq (kHz)', fontsize=fontSizeLabels)
        axRasterOn.set_xlim(timeRange)
        axRasterOn.set_xlabel('Time (s)', fontsize=fontSizeLabels)
        
        yLimsOn = plt.ylim()
        p_soundOn = plot_stim(yLimsOn, stimDuration, yposOffset=0.6)
        p_laserOn = plot_stim(yLimsOn, stimDuration, yposOffset=2.1, xposOffset=-0.25, stimColor=laserColor)
        top_yOn = p_laserOn.get_ydata()[0]
        plt.ylim([yLimsOn[0], top_yOn * 1.03])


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
            
            axTuning.plot(possibleStimInKHz, frOff, 'o-', color=lineColorOff, lw=2, ms=4, label='Laser OFF')
            axTuning.plot(possibleStimInKHz, frOn, 's--', color=lineColorOn, lw=2, ms=4, label='Laser ON')
            axTuning.set_xscale('log')
            axTuning.set_xticks([2, 4, 8, 16, 32])
            axTuning.get_xaxis().set_major_formatter(plt.ScalarFormatter())
            axTuning.set_xlabel('Frequency (kHz)', fontsize=fontSizeLabels)
            axTuning.set_ylabel('Firing rate (spk/s)', fontsize=fontSizeLabels)
            axTuning.legend(frameon=False, fontsize=fontSizeTicks-2)
            extraplots.boxoff(axTuning)


# ==========================================
# FIGURE 1: Spontaneous and evoked activity
# ==========================================
def plot_figure1(celldb, selected, hemi_name, output_dir=None):
    target_dir = output_dir if output_dir is not None else outputDir
    print(f"Generating Figure 1 ({hemi_name})...")
    fig = plt.figure(figsize=(10, 10))
    gs = gridspec.GridSpec(2, 2, hspace=0.4, wspace=0.35)
    gs.update(top=0.88)
    if hemi_name in HEMI_LABEL:
        fig.suptitle(f'{HEMI_LABEL[hemi_name]} (inactivate {hemi_name[0]}, record {hemi_name[1]}): '
                     f'64 Hz AM, intact vs inactivated', fontsize=fontSizeLabels + 2)
    
    # Panel A: Setup (Blank/Placeholder)
    axA = fig.add_subplot(gs[0, 0])
    axA.text(0.5, 0.5, 'Panel A: Experimental Setup\n(Blank)', ha='center', va='center', fontsize=14)
    axA.axis('off')
    
    # Panel B: Example Cell Rasters (No PSTH)
    subGsB = gs[0, 1].subgridspec(1, 2, wspace=0.35)
    axB_raster_off = fig.add_subplot(subGsB[0, 0])
    axB_raster_on = fig.add_subplot(subGsB[0, 1])
    
    selected_indices = np.nonzero(selected)[0]
    if len(selected_indices) > 0:
        best_cell_idx = sorted(selected_indices, key=lambda x: celldb.iloc[x]['64Hz_ToneLaserModulation' + eventKey])[-1]
        plot_example_cell_rasters_only(axB_raster_off, axB_raster_on, celldb.iloc[best_cell_idx], 64)
    else:
        axB_raster_off.text(0.5, 0.5, 'No selective cell found', ha='center', va='center')
        
    # Panel C & D: Histograms for Spontaneous and Evoked firing rates (modulation index)
    axC = fig.add_subplot(gs[1, 0])
    axD = fig.add_subplot(gs[1, 1])
    
    if len(selected_indices) > 0:
        cells_df = celldb.iloc[selected_indices]
        
        # Determine laser significance for each neuron
        laser_pval = cells_df['64Hz_onToneLaserPval']
        is_sig = (laser_pval < 0.05).values
        
        # Spontaneous (baseline) Modulation Index
        base_off = cells_df['64Hz_offToneLaserFiringRate']
        base_on = cells_df['64Hz_onToneLaserFiringRate']
        spont_mi = studyutils.modulation_index(base_off, base_on)
        
        # Evoked (average evoked) Modulation Index
        ev_off = cells_df['64Hz_offToneAvgEvokedFiringRate' + eventKey]
        ev_on = cells_df['64Hz_onToneAvgEvokedFiringRate' + eventKey]
        evoked_mi = studyutils.modulation_index(ev_off, ev_on)
        
        # Statistics: off vs on firing rates, and decreased vs increased among significantly modulated cells
        figLabel = f'Fig1 ({HEMI_LABEL.get(hemi_name, hemi_name)})'
        pSpont = stat_paired(figLabel, 'C', 'Spontaneous firing rate: laser off vs on', base_off, base_on)
        pEvoked = stat_paired(figLabel, 'D', 'Evoked firing rate: laser off vs on', ev_off, ev_on)
        for panelName, mi, name in [('C', spont_mi, 'Spontaneous'), ('D', evoked_mi, 'Evoked')]:
            nDec = np.sum(is_sig & (np.asarray(mi) > 0))
            nInc = np.sum(is_sig & (np.asarray(mi) < 0))
            stat_binomial(figLabel, panelName, f'{name}: decreased vs increased among significant cells', nDec, nDec + nInc)

        bins = np.linspace(-1, 1, 50)
        colorSig = cp.TangoPalette['SkyBlue1']
        colorNS = '0.7'
        
        n_total = len(cells_df)
        weights = [np.ones(np.sum(~is_sig)) / n_total * 100, np.ones(np.sum(is_sig)) / n_total * 100]
        
        # Calculate RS vs FS cell proportions
        try:
            is_rs = studyutils.find_RS_cells(cells_df)
            n_rs = np.sum(is_rs)
            n_fs = np.sum(~is_rs)
            pct_rs = (n_rs / n_total) * 100
            pct_fs = (n_fs / n_total) * 100
            cell_type_str = f'RS: {pct_rs:.1f}%\nFS: {pct_fs:.1f}%'
        except Exception:
            cell_type_str = ''
        
        # Plot Panel C: stacked by significance
        axC.hist([spont_mi[~is_sig], spont_mi[is_sig]], bins=bins, weights=weights,
                 color=[colorNS, colorSig], edgecolor='k', stacked=True,
                 label=[f'n.s. (n={np.sum(~is_sig)})', f'p<0.05 (n={np.sum(is_sig)})'])
        axC.axvline(0, color='r', linestyle='--')
        axC.set_xlabel('Spontaneous Modulation Index (AU)', fontsize=fontSizeLabels)
        axC.set_ylabel('Percentage of Neurons (%)', fontsize=fontSizeLabels)
        axC.set_title(f'Spontaneous Modulation (n={n_total})', fontsize=fontSizeLabels)
        axC.legend(fontsize=fontSizeTicks-2, frameon=False, loc='lower center', bbox_to_anchor=(0.5, 1.02), ncol=2)
        if cell_type_str:
            axC.text(0.03, 0.95, cell_type_str, transform=axC.transAxes, fontsize=fontSizeTicks-3, va='top', ha='left')
        axC.text(0.97, 0.95, laser_effect_summary(spont_mi, is_sig) + '\n' + format_pval(pSpont, 'off vs on: p = '), transform=axC.transAxes,
                 fontsize=fontSizeTicks-3, va='top', ha='right')
        extraplots.boxoff(axC)
        
        # Plot Panel D: stacked by significance
        axD.hist([evoked_mi[~is_sig], evoked_mi[is_sig]], bins=bins, weights=weights,
                 color=[colorNS, colorSig], edgecolor='k', stacked=True,
                 label=[f'n.s. (n={np.sum(~is_sig)})', f'p<0.05 (n={np.sum(is_sig)})'])
        axD.axvline(0, color='r', linestyle='--')
        axD.set_xlabel('Evoked Modulation Index (AU)', fontsize=fontSizeLabels)
        axD.set_ylabel('Percentage of Neurons (%)', fontsize=fontSizeLabels)
        axD.set_title(f'Evoked Modulation (n={n_total})', fontsize=fontSizeLabels)
        axD.legend(fontsize=fontSizeTicks-2, frameon=False, loc='lower center', bbox_to_anchor=(0.5, 1.02), ncol=2)
        if cell_type_str:
            axD.text(0.03, 0.95, cell_type_str, transform=axD.transAxes, fontsize=fontSizeTicks-3, va='top', ha='left')
        axD.text(0.97, 0.95, laser_effect_summary(evoked_mi, is_sig) + '\n' + format_pval(pEvoked, 'off vs on: p = '), transform=axD.transAxes,
                 fontsize=fontSizeTicks-3, va='top', ha='right')
        extraplots.boxoff(axD)
        
    plt.savefig(os.path.join(target_dir, f'figure1_prototype_{hemi_name}.pdf'), bbox_inches='tight')
    plt.close()


# ==========================================
# FIGURE 2: Frequency tuning (Pooled)
# ==========================================
def plot_figure2(celldb, selected, hemi_name, output_dir=None):
    target_dir = output_dir if output_dir is not None else outputDir
    print(f"Generating Figure 2 ({hemi_name})...")
    fig = plt.figure(figsize=(10, 10))
    gs = gridspec.GridSpec(2, 2, hspace=0.4, wspace=0.35)
    gs.update(top=0.88)
    if hemi_name in HEMI_LABEL:
        fig.suptitle(f'{HEMI_LABEL[hemi_name]} (inactivate {hemi_name[0]}, record {hemi_name[1]}): '
                     f'64 Hz AM tuning, intact vs inactivated', fontsize=fontSizeLabels + 2)
    
    # Panel A: Setup (Blank/Placeholder)
    axA = fig.add_subplot(gs[0, 0])
    axA.text(0.5, 0.5, 'Panel A: Experimental Setup\n(Blank)', ha='center', va='center', fontsize=14)
    axA.axis('off')
    
    # Panel B: Example Cell (Rasters top, Tuning Curve bottom)
    subGsB = gs[0, 1].subgridspec(2, 1, hspace=0.45)
    subGsB_top = subGsB[0, 0].subgridspec(1, 2, wspace=0.35)
    axB_raster_off = fig.add_subplot(subGsB_top[0, 0])
    axB_raster_on = fig.add_subplot(subGsB_top[0, 1])
    axB_tuning = fig.add_subplot(subGsB[1, 0])
    
    selected_indices = np.nonzero(selected)[0]
    if len(selected_indices) > 0:
        best_cell_idx = sorted(selected_indices, key=lambda x: celldb.iloc[x]['64Hz_ToneLaserModulation' + eventKey])[-1]
        plot_example_cell_rasters_and_tuning(axB_raster_off, axB_raster_on, axB_tuning, celldb.iloc[best_cell_idx], 64)
    else:
        axB_raster_off.text(0.5, 0.5, 'No selective cell found', ha='center', va='center')
        
    # Panel C: Dot plot of selectivity index (FanoFactor) off vs on
    axC = fig.add_subplot(gs[1, 0])
    if len(selected_indices) > 0:
        cells_df = celldb.iloc[selected_indices]
        si_off = cells_df['64Hz_offTone' + metricAnnotation + eventKey]
        si_on = cells_df['64Hz_onTone' + metricAnnotation + eventKey]
        
        axC.scatter(si_off, si_on, color='gray', s=5, alpha=0.4)
        max_val_raw = max(np.nanmax(si_off), np.nanmax(si_on)) if len(si_off) > 0 else 10
        if np.isnan(max_val_raw) or np.isinf(max_val_raw):
            max_val_raw = 10.0
        max_val = 1.35 * max_val_raw
        min_val = min(np.nanmin(si_off), np.nanmin(si_on)) if len(si_off) > 0 else 0
        
        axC.plot([min_val, max_val], [min_val, max_val], 'k--')
        
        # Plot population mean point
        med_off = np.nanmean(si_off)
        med_on = np.nanmean(si_on)
        axC.plot(med_off, med_on, '+m', ms=10, mew=2, zorder=20)
        
        axC.set_xlabel(f'SI off ({metricAnnotation})', fontsize=fontSizeLabels)
        axC.set_ylabel(f'SI on ({metricAnnotation})', fontsize=fontSizeLabels)
        if USE_SYMLOG_SCALE:
            axC.set_yscale('symlog')
            axC.set_xscale('symlog')
        axC.set_xlim([min_val, max_val])
        axC.set_ylim([min_val, max_val])
        axC.set_title(f'Selectivity Index (n={len(selected_indices)})', fontsize=fontSizeLabels)
        
        # Draw miniature rotated difference histogram
        draw_rotated_difference_histogram(axC, si_off, si_on, max_val)
        extraplots.boxoff(axC)
        
        # Stats
        fig2Label = f'Fig2 ({HEMI_LABEL.get(hemi_name, hemi_name)})'
        pval = stat_paired(fig2Label, 'C', f'Selectivity ({metricAnnotation}), 64 Hz: laser off vs on', si_off, si_on)
        axC.text(0.05, 0.9, format_pval(pval), transform=axC.transAxes, fontsize=fontSizeTicks)
        
    # Panel D: Bar chart of modulation indices (separated by flattened vs sharpened)
    axD = fig.add_subplot(gs[1, 1])
    if len(selected_indices) > 0:
        cells_df = celldb.iloc[selected_indices]
        si_off = cells_df['64Hz_offTone' + metricAnnotation + eventKey]
        si_on = cells_df['64Hz_onTone' + metricAnnotation + eventKey]
        
        # Compute modulation index
        mi = (abs(si_on - si_off)) / (si_on + si_off)
        sharpened_mi = mi[si_on > si_off]
        flattened_mi = mi[si_on < si_off]
        
        labels = ['Sharpened', 'Flattened']
        means = [sharpened_mi.mean() if len(sharpened_mi) > 0 else 0,
                 flattened_mi.mean() if len(flattened_mi) > 0 else 0]
        sems = [sharpened_mi.sem() if len(sharpened_mi) > 0 else 0,
                flattened_mi.sem() if len(flattened_mi) > 0 else 0]
                
        axD.bar(labels, means, yerr=sems, color=['g', 'r'], alpha=0.7, edgecolor='k', capsize=5)
        # Statistics: size of the effect (sharpened vs flattened) and how many cells fall in each group
        pMag = stat_two_groups(fig2Label, 'D', 'Modulation index magnitude: sharpened vs flattened',
                               sharpened_mi.values, flattened_mi.values)
        nSharp, nFlat = len(sharpened_mi), len(flattened_mi)
        pCount = stat_binomial(fig2Label, 'D', 'Number of cells sharpened vs flattened', nSharp, nSharp + nFlat)
        axD.text(0.5, 0.97, f'Magnitude: {format_pval(pMag)}\nCount ({nSharp} vs {nFlat}): {format_pval(pCount)}',
                 transform=axD.transAxes, ha='center', va='top', fontsize=fontSizeTicks - 2)
        axD.set_ylabel('Modulation Index (AU)', fontsize=fontSizeLabels)
        axD.axhline(0, color='k', linewidth=0.8)
        extraplots.boxoff(axD)
        
    plt.savefig(os.path.join(target_dir, f'figure2_prototype_{hemi_name}.pdf'), bbox_inches='tight')
    plt.close()


# ==========================================
# FIGURE 3: Freq tuning depending on AM rate
# ==========================================
def plot_example_cell_slow_vs_fast(axRaster4, axRaster64, axTuning4, axTuning64, dbRow, cellIdx, label=''):
    """Rasters (laser off) and tuning curves for one cell at 4 Hz and 64 Hz AM."""
    # Plot 4Hz and 64Hz raster/PSTHs
    oneCell = ephyscore.Cell(dbRow)
    ephysData, bdata = oneCell.load(sessionType)
    stimEachTrial = bdata['currentFreq']
    possibleStim = np.unique(stimEachTrial)
    nStim = len(possibleStim)
    modEachTrial = bdata['currentMod']
    spikeTimes = ephysData['spikeTimes']
    timeRange = [-0.5, 1.0]

    # Raster for 4 Hz
    trialInds4 = np.nonzero((modEachTrial == 4) & (bdata['laserTrial'] == 0))
    eventOnsetTimes4 = ephysData['events']['stimOn'][trialInds4]
    if len(bdata['currentFreq'][trialInds4]) == len(eventOnsetTimes4) - 1:
        eventOnsetTimes4 = eventOnsetTimes4[:-1]
    (spikeTimesFromEventOnset4, trialIndexForEachSpike4, indexLimitsEachTrial4) = \
        spikesanalysis.eventlocked_spiketimes(spikeTimes, eventOnsetTimes4, timeRange)
    trialsEachCond4 = behavioranalysis.find_trials_each_type(bdata['currentFreq'][trialInds4][:len(eventOnsetTimes4)], possibleStim)

    stimDuration = bdata['stimDur'][-1]

    plt.sca(axRaster4)
    pRaster4, _, _ = extraplots.raster_plot(
        spikeTimesFromEventOnset4, indexLimitsEachTrial4, timeRange,
        trialsEachCond4, labels=['']*len(possibleStim), colorEachCond=[figparams.colors[sessionType]['4Hz_off']]*len(possibleStim), rasterized=True
    )
    plt.setp(pRaster4, ms=0.8)
    plt.title(f'{label}: 4 Hz AM\nCell #{cellIdx:04d} ({dbRow.subject})', fontsize=fontSizeLabels - 2)
    axRaster4.set_xlim(timeRange)
    axRaster4.set_xticklabels([])
    yLims4 = plt.ylim()
    p_stim4 = plot_stim(yLims4, stimDuration, yposOffset=0.6)
    top_y4 = p_stim4.get_ydata()[0]
    plt.ylim([yLims4[0], top_y4 * 1.03])

    # Raster for 64 Hz
    trialInds64 = np.nonzero((modEachTrial == 64) & (bdata['laserTrial'] == 0))
    eventOnsetTimes64 = ephysData['events']['stimOn'][trialInds64]
    if len(bdata['currentFreq'][trialInds64]) == len(eventOnsetTimes64) - 1:
        eventOnsetTimes64 = eventOnsetTimes64[:-1]
    (spikeTimesFromEventOnset64, trialIndexForEachSpike64, indexLimitsEachTrial64) = \
        spikesanalysis.eventlocked_spiketimes(spikeTimes, eventOnsetTimes64, timeRange)
    trialsEachCond64 = behavioranalysis.find_trials_each_type(bdata['currentFreq'][trialInds64][:len(eventOnsetTimes64)], possibleStim)

    plt.sca(axRaster64)
    pRaster64, _, _ = extraplots.raster_plot(
        spikeTimesFromEventOnset64, indexLimitsEachTrial64, timeRange,
        trialsEachCond64, labels=['']*len(possibleStim), colorEachCond=[figparams.colors[sessionType]['64Hz_off']]*len(possibleStim), rasterized=True
    )
    plt.setp(pRaster64, ms=0.8)
    plt.title(f'{label}: 64 Hz AM\nCell #{cellIdx:04d} ({dbRow.subject})', fontsize=fontSizeLabels - 2)
    axRaster64.set_xlim(timeRange)
    axRaster64.set_xticklabels([])
    yLims64 = plt.ylim()
    p_stim64 = plot_stim(yLims64, stimDuration, yposOffset=0.6)
    top_y64 = p_stim64.get_ydata()[0]
    plt.ylim([yLims64[0], top_y64 * 1.03])

    # Tuning curve for 4 Hz
    plt.sca(axTuning4)
    fr4_offKey = '4Hz_offToneFiringRateEachFreq' + eventKey
    fr4_onKey = '4Hz_onToneFiringRateEachFreq' + eventKey
    possibleStimInKHz = possibleStim / 1000.0
    if fr4_offKey in dbRow and fr4_onKey in dbRow:
        fr4_off = np.array(dbRow[fr4_offKey])
        fr4_on = np.array(dbRow[fr4_onKey])
        axTuning4.plot(possibleStimInKHz, fr4_off, 'o-', color=figparams.colors[sessionType]['4Hz_off'], lw=2, ms=4, label='Laser OFF (4Hz)')
        axTuning4.plot(possibleStimInKHz, fr4_on, 's--', color=figparams.colors[sessionType]['4Hz_on'], lw=2, ms=4, label='Laser ON (4Hz)')
        axTuning4.set_xscale('log')
        axTuning4.set_xticks([2, 4, 8, 16, 32])
        axTuning4.get_xaxis().set_major_formatter(plt.ScalarFormatter())
        axTuning4.set_xlabel('Frequency (kHz)', fontsize=fontSizeLabels)
        axTuning4.set_ylabel('Firing rate (spk/s)', fontsize=fontSizeLabels)
        axTuning4.legend(frameon=False, fontsize=fontSizeTicks-2)
        extraplots.boxoff(axTuning4)

    # Tuning curve for 64 Hz
    plt.sca(axTuning64)
    fr64_offKey = '64Hz_offToneFiringRateEachFreq' + eventKey
    fr64_onKey = '64Hz_onToneFiringRateEachFreq' + eventKey
    if fr64_offKey in dbRow and fr64_onKey in dbRow:
        fr64_off = np.array(dbRow[fr64_offKey])
        fr64_on = np.array(dbRow[fr64_onKey])
        axTuning64.plot(possibleStimInKHz, fr64_off, 'o-', color=figparams.colors[sessionType]['64Hz_off'], lw=2, ms=4, label='Laser OFF (64Hz)')
        axTuning64.plot(possibleStimInKHz, fr64_on, 's--', color=figparams.colors[sessionType]['64Hz_on'], lw=2, ms=4, label='Laser ON (64Hz)')
        axTuning64.set_xscale('log')
        axTuning64.set_xticks([2, 4, 8, 16, 32])
        axTuning64.get_xaxis().set_major_formatter(plt.ScalarFormatter())
        axTuning64.set_xlabel('Frequency (kHz)', fontsize=fontSizeLabels)
        axTuning64.set_ylabel('Firing rate (spk/s)', fontsize=fontSizeLabels)
        axTuning64.legend(frameon=False, fontsize=fontSizeTicks-2)
        extraplots.boxoff(axTuning64)


def plot_si_slow_vs_fast(ax, cells_df, label='', max_val=None):
    """Scatter of laser-off selectivity (metricAnnotation) at 4 Hz vs 64 Hz AM, with Wilcoxon test."""
    si_slow = cells_df['4Hz_offTone' + metricAnnotation + eventKey]
    si_fast = cells_df['64Hz_offTone' + metricAnnotation + eventKey]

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
    ax.set_title(f'{label} selectivity, laser off (n={len(cells_df)})', fontsize=fontSizeLabels)

    # Draw miniature rotated difference histogram
    draw_rotated_difference_histogram(ax, si_slow, si_fast, max_val)
    extraplots.boxoff(ax)

    # Stats
    pval = stat_paired('Fig3', 'D', f'{label}: selectivity ({metricAnnotation}) 4 Hz vs 64 Hz, laser off', si_slow, si_fast)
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
    ax.set_xticklabels([f'{lab}\n(n={np.sum(np.isfinite(np.asarray(v, dtype=float)))})'
                        + (f'\n{format_pval(pVsZero[i], "vs 0: p = ")}' if pVsZero is not None else '')
                        for i, (lab, v) in enumerate(zip(labels, valuesEachGroup))], fontsize=fontSizeTicks - 1)
    extraplots.boxoff(ax)


def annotate_bracket(ax, x1, x2, y, pval, height):
    """Draw a significance bracket between x1 and x2 at height y."""
    ax.plot([x1, x1, x2, x2], [y - height, y, y, y - height], 'k-', lw=1)
    ax.text((x1 + x2) / 2, y + height, format_pval(pval), ha='center', va='bottom', fontsize=fontSizeTicks - 2)


def plot_figure3(celldb_LR, selected_LR, celldb_RL, selected_RL, output_dir=None):
    """
    Frequency tuning (laser off) for slow (4 Hz) vs fast (64 Hz) AM, compared between the
    left (RL group) and right (LR group) recorded AC.
    """
    target_dir = output_dir if output_dir is not None else outputDir
    print("Generating Figure 3...")
    fig = plt.figure(figsize=(12, 20))
    gs = gridspec.GridSpec(4, 2, hspace=0.45, wspace=0.35)
    gs.update(top=0.94)
    fig.suptitle('Selectivity for slow vs fast AM (laser off): R->L vs L->R', fontsize=fontSizeLabels + 2)

    # Panel A: Setup (Blank/Placeholder)
    axA = fig.add_subplot(gs[0, 0])
    axA.text(0.5, 0.5, 'Panel A: Experimental Setup\n(Blank)', ha='center', va='center', fontsize=14)
    axA.axis('off')

    # Panel B: Histology (Blank/Placeholder)
    axB = fig.add_subplot(gs[0, 1])
    axB.text(0.5, 0.5, 'Panel B: Histology Validation\n(Blank)', ha='center', va='center', fontsize=14)
    axB.axis('off')

    # Left-recorded (RL) first, then right-recorded (LR)
    groups = [('RL', celldb_RL, selected_RL), ('LR', celldb_LR, selected_LR)]
    cellsEachGroup = {g: cdb.iloc[np.nonzero(sel)[0]] for g, cdb, sel in groups}

    # Shared axis limit for the selectivity scatters
    allSI = np.concatenate([df[[f'{m}Hz_offTone' + metricAnnotation + eventKey for m in (4, 64)]].values.ravel().astype(float)
                            for df in cellsEachGroup.values() if len(df) > 0] or [np.array([30.0])])
    maxSI = np.nanmax(allSI) if np.any(np.isfinite(allSI)) else 30.0
    sharedMax = 1.35 * maxSI if np.isfinite(maxSI) and maxSI > 0 else 30.0

    for indg, (group, cdb, sel) in enumerate(groups):
        label = HEMI_LABEL[group]
        # Panel C: Example cell raster + tuning for 4 Hz vs 64 Hz (laser off)
        subGsC = gs[1, indg].subgridspec(2, 2, hspace=0.4, wspace=0.3)
        axC = [fig.add_subplot(subGsC[i, j]) for i, j in [(0, 0), (0, 1), (1, 0), (1, 1)]]
        selected_indices = np.nonzero(sel)[0]
        if len(selected_indices) > 0:
            best_cell_idx = selected_indices[0]
            plot_example_cell_slow_vs_fast(*axC, cdb.iloc[best_cell_idx], best_cell_idx, label)
        else:
            axC[0].text(0.5, 0.5, 'No selected cell', ha='center', va='center')

        # Panel D: SI slow vs fast scatter
        axD = fig.add_subplot(gs[2, indg])
        if len(cellsEachGroup[group]) > 0:
            plot_si_slow_vs_fast(axD, cellsEachGroup[group], label, max_val=sharedMax)

    # Panel E: hemisphere comparison of the AM-rate modulation index
    axE = fig.add_subplot(gs[3, 0])
    miEachGroup = [am_rate_modulation_index(cellsEachGroup[g]) for g, _, _ in groups]
    pVsZero = [stat_vs_zero('Fig3', 'E', f'{HEMI_LABEL[g]}: AM-rate modulation index vs 0', m)
               for (g, _, _), m in zip(groups, miEachGroup)]
    plot_group_box_dots(axE, miEachGroup, [HEMI_LABEL[g] for g, _, _ in groups],
                        colors=[HEMI_COLORS[HEMI_LABEL[g]] for g, _, _ in groups], pVsZero=pVsZero)
    axE.axhline(0, color='k', ls='--', lw=0.8)
    axE.set_ylabel('(SI fast - SI slow) / (SI fast + SI slow)', fontsize=fontSizeLabels - 2)
    axE.set_title('Fast vs slow AM selectivity by hemisphere', fontsize=fontSizeLabels)
    if all(len(m) > 0 for m in miEachGroup):
        pval = stat_two_groups('Fig3', 'E', f'AM-rate modulation index: {HEMI_LABEL[groups[0][0]]} vs {HEMI_LABEL[groups[1][0]]}',
                               miEachGroup[0], miEachGroup[1])
        yTop = max(np.max(m) for m in miEachGroup)
        yRange = yTop - min(np.min(m) for m in miEachGroup)
        annotate_bracket(axE, 0, 1, yTop + 0.08 * yRange, pval, 0.03 * yRange)
        axE.set_ylim(top=yTop + 0.25 * yRange)
    for g, m in zip([g for g, _, _ in groups], miEachGroup):
        if len(m) > 0:
            print(f"  Fig3 {HEMI_LABEL[g]}: median AM-rate MI = {np.median(m):.3f} (n={len(m)})")

    plt.savefig(os.path.join(target_dir, 'figure3_prototype.pdf'), bbox_inches='tight')
    plt.close()


# ==========================================
# FIGURE 4: Contrahemispheric modulation differs between hemis
# ==========================================
def plot_paired_imi(ax, groups, modRates=(4, 64)):
    """
    Box plots of IMI ({mod}Hz_ToneLaserModulation) at each AM rate for each hemisphere, with each
    neuron's values linked across AM rates and a paired Wilcoxon test of 4 Hz vs 64 Hz per hemisphere.

    Args:
        groups: list of (hemisphere label, cells DataFrame).
    Returns:
        pairedEachGroup (dict): label -> array (nMod, nCells) of IMI for neurons valid at every rate.
    """
    nMod = len(modRates)
    pairedEachGroup = {}
    xticks, xticklabels = [], []
    allVals = []
    for indg, (label, df) in enumerate(groups):
        vals = np.array([df[f'{mod}Hz_ToneLaserModulation{eventKey}'].values.astype(float) for mod in modRates]) \
            if len(df) else np.empty((nMod, 0))
        vals = vals[:, np.all(np.isfinite(vals), axis=0)]
        pairedEachGroup[label] = vals
        xpos = indg * (nMod + 1) + np.arange(nMod)
        color = HEMI_COLORS.get(label, '0.5')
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
        if vals.shape[1] > 0:
            # IMI against 0 at each AM rate, and paired comparison of the AM rates
            for i, mod in enumerate(modRates):
                stat_vs_zero('Fig4', 'F', f'{label} {mod} Hz: IMI vs 0', vals[i])
            pval = stat_paired('Fig4', 'F', f'{label}: IMI {modRates[0]} Hz vs {modRates[-1]} Hz', vals[0], vals[-1])
            ax.text(np.mean(xpos), 1.02, format_pval(pval), transform=ax.get_xaxis_transform(),
                    ha='center', fontsize=fontSizeTicks - 2)
            print(f"  Fig4 {label}: median IMI " +
                  ", ".join(f"{mod}Hz={np.median(vals[i]):.3f}" for i, mod in enumerate(modRates)) +
                  f" (n={vals.shape[1]}), paired Wilcoxon {format_pval(pval)}")
        allVals.append(vals.ravel())
        xticks.extend(xpos)
        xticklabels.extend([f'{label}\n{mod} Hz\n(n={vals.shape[1]})' for mod in modRates])
    ax.axhline(0, color='k', ls='--', lw=0.8, zorder=0)
    ax.set_xticks(xticks)
    ax.set_xticklabels(xticklabels, fontsize=fontSizeTicks - 3)
    ax.set_ylabel('Inactivation Modulation Index (IMI)', fontsize=fontSizeLabels)
    extraplots.boxoff(ax)
    return pairedEachGroup


def plot_figure4(celldb_LR, selected_LR, celldb_RL, selected_RL, output_dir=None):
    target_dir = output_dir if output_dir is not None else outputDir
    print("Generating Figure 4...")
    fig = plt.figure(figsize=(12, 20))
    gs = gridspec.GridSpec(4, 2, hspace=0.5, wspace=0.35)
    gs.update(top=0.92)
    fig.suptitle('Laser modulation of frequency tuning: slow vs fast AM, R->L vs L->R', fontsize=fontSizeLabels + 2)
    
    # Panels A & B: Setup cartoons (Blank)
    axA = fig.add_subplot(gs[0, 0])
    axA.text(0.5, 0.5, 'Panel A: R->L setup (inactivate R, record L)\n(Blank)', ha='center', va='center', fontsize=14)
    axA.axis('off')
    
    axB = fig.add_subplot(gs[0, 1])
    axB.text(0.5, 0.5, 'Panel B: L->R setup (inactivate L, record R)\n(Blank)', ha='center', va='center', fontsize=14)
    axB.axis('off')
    
    # Panel C: Example cell, R->L (RL group)
    subGsC = gs[1, 0].subgridspec(2, 1, hspace=0.45)
    subGsC_top = subGsC[0, 0].subgridspec(1, 2, wspace=0.35)
    axC1_raster_off = fig.add_subplot(subGsC_top[0, 0])
    axC1_raster_on = fig.add_subplot(subGsC_top[0, 1])
    axC1_tuning = fig.add_subplot(subGsC[1, 0])
    
    idx_LR = np.nonzero(selected_LR)[0]
    idx_RL = np.nonzero(selected_RL)[0]
    if len(idx_RL) > 0:
        best_cell_idx = idx_RL[0]
        dbRow = celldb_RL.iloc[best_cell_idx]
        plot_example_cell_rasters_and_tuning(axC1_raster_off, axC1_raster_on, axC1_tuning, dbRow, 64)
        axC1_raster_off.set_title(f'R->L - Laser OFF\nCell #{best_cell_idx:04d} ({dbRow.subject})', fontsize=fontSizeLabels - 2)
        axC1_raster_on.set_title(f'R->L - Laser ON\nCell #{best_cell_idx:04d} ({dbRow.subject})', fontsize=fontSizeLabels - 2)
        
    # Panel D: Example cell, L->R (LR group)
    subGsD = gs[1, 1].subgridspec(2, 1, hspace=0.45)
    subGsD_top = subGsD[0, 0].subgridspec(1, 2, wspace=0.35)
    axD1_raster_off = fig.add_subplot(subGsD_top[0, 0])
    axD1_raster_on = fig.add_subplot(subGsD_top[0, 1])
    axD1_tuning = fig.add_subplot(subGsD[1, 0])
    
    if len(idx_LR) > 0:
        best_cell_idx = idx_LR[0]
        dbRow = celldb_LR.iloc[best_cell_idx]
        plot_example_cell_rasters_and_tuning(axD1_raster_off, axD1_raster_on, axD1_tuning, dbRow, 64)
        axD1_raster_off.set_title(f'L->R - Laser OFF\nCell #{best_cell_idx:04d} ({dbRow.subject})', fontsize=fontSizeLabels - 2)
        axD1_raster_on.set_title(f'L->R - Laser ON\nCell #{best_cell_idx:04d} ({dbRow.subject})', fontsize=fontSizeLabels - 2)
        
    # Panel E: Dot plots (SI off vs on for fast & slow AM for each hemi)
    subGsE = gs[2, 0].subgridspec(2, 2, hspace=0.6, wspace=0.45)
    axE_LR4 = fig.add_subplot(subGsE[0, 0])
    axE_LR64 = fig.add_subplot(subGsE[0, 1])
    axE_RL4 = fig.add_subplot(subGsE[1, 0])
    axE_RL64 = fig.add_subplot(subGsE[1, 1])
    
    def plot_si_dots(ax, celldb, mask, mod, hemi_label):
        indices = np.nonzero(mask)[0]
        if len(indices) == 0:
            return
        df = celldb.iloc[indices]
        si_off = df[f'{mod}Hz_offTone' + metricAnnotation + eventKey]
        si_on = df[f'{mod}Hz_onTone' + metricAnnotation + eventKey]
        ax.scatter(si_off, si_on, color='gray', s=5, alpha=0.4)
        max_val_raw = max(np.nanmax(si_off), np.nanmax(si_on)) if len(si_off) > 0 else 10
        if np.isnan(max_val_raw) or np.isinf(max_val_raw):
            max_val_raw = 10.0
        max_val = 1.35 * max_val_raw
        ax.plot([0, max_val], [0, max_val], 'k--')
        
        # Plot population mean point
        med_off = np.nanmean(si_off)
        med_on = np.nanmean(si_on)
        ax.plot(med_off, med_on, '+m', ms=10, mew=2, zorder=20)
        
        ax.set_title(f'{hemi_label} {mod}Hz (n={len(df)})', pad=6, fontsize=fontSizeTicks)
        ax.set_xlabel('SI off', fontsize=fontSizeLabels - 2)
        ax.set_ylabel('SI on', fontsize=fontSizeLabels - 2)
        if USE_SYMLOG_SCALE:
            ax.set_yscale('symlog')
            ax.set_xscale('symlog')
        ax.set_xlim([0, max_val])
        ax.set_ylim([0, max_val])
        ax.set_aspect('equal', adjustable='box')
        
        # Stats: Wilcoxon signed-rank test
        valid = ~np.isnan(si_off) & ~np.isnan(si_on)
        if np.sum(valid) > 0:
            pval = stat_paired('Fig4', 'E', f'{hemi_label} {mod} Hz: selectivity ({metricAnnotation}) laser off vs on',
                               si_off[valid], si_on[valid], alternative='greater')
            ax.text(0.05, 0.82, format_pval(pval), transform=ax.transAxes, fontsize=fontSizeTicks - 3)
        
        # Draw miniature rotated difference histogram
        draw_rotated_difference_histogram(ax, si_off, si_on, max_val)
        extraplots.boxoff(ax)
        
    # Top row: R->L (RL group); bottom row: L->R (LR group)
    plot_si_dots(axE_LR4, celldb_RL, selected_RL, 4, HEMI_LABEL['RL'])
    plot_si_dots(axE_LR64, celldb_RL, selected_RL, 64, HEMI_LABEL['RL'])
    plot_si_dots(axE_RL4, celldb_LR, selected_LR, 4, HEMI_LABEL['LR'])
    plot_si_dots(axE_RL64, celldb_LR, selected_LR, 64, HEMI_LABEL['LR'])
    
    # Panel F: IMI per neuron, 4 Hz vs 64 Hz linked, for each hemisphere
    axF = fig.add_subplot(gs[2, 1])
    imiGroups = [(HEMI_LABEL[g], cdb.iloc[np.nonzero(sel)[0]])
                 for g, cdb, sel in [('RL', celldb_RL, selected_RL), ('LR', celldb_LR, selected_LR)]]
    imiPaired = plot_paired_imi(axF, imiGroups)
    axF.set_title('IMI across AM rates (each line is one neuron)', fontsize=fontSizeLabels - 2, pad=22)

    # Panel H: hemisphere difference in the AM-rate dependence of IMI (IMI 64 Hz - IMI 4 Hz)
    axH = fig.add_subplot(gs[3, 1])
    imiDiff = [imiPaired[h][1] - imiPaired[h][0] for h, _ in imiGroups]
    plot_group_box_dots(axH, imiDiff, [h for h, _ in imiGroups], colors=[HEMI_COLORS[h] for h, _ in imiGroups])
    axH.axhline(0, color='k', ls='--', lw=0.8)
    axH.set_ylabel('IMI 64 Hz - IMI 4 Hz', fontsize=fontSizeLabels)
    axH.set_title('AM-rate dependence of laser modulation', fontsize=fontSizeLabels - 2)
    if all(len(d) > 0 for d in imiDiff):
        pvalDiff = stat_two_groups('Fig4', 'H', f'IMI 64 Hz - IMI 4 Hz: {imiGroups[0][0]} vs {imiGroups[1][0]}',
                                   imiDiff[0], imiDiff[1])
        yTop = max(np.max(d) for d in imiDiff)
        yRange = (yTop - min(np.min(d) for d in imiDiff)) or 0.1
        annotate_bracket(axH, 0, 1, yTop + 0.08 * yRange, pvalDiff, 0.03 * yRange)
        axH.set_ylim(top=yTop + 0.25 * yRange)

    # Panel G: IMI bar charts comparing hemis
    axFG = fig.add_subplot(gs[3, 0])
    imi_data = []
    imi_LR4, imi_LR64 = np.array([]), np.array([])
    imi_RL4, imi_RL64 = np.array([]), np.array([])
    
    if len(idx_LR) > 0:
        df_LR = celldb_LR.iloc[idx_LR]
        imi_LR4 = df_LR['4Hz_ToneLaserModulation' + eventKey].dropna().values
        imi_LR64 = df_LR['64Hz_ToneLaserModulation' + eventKey].dropna().values
        for val in imi_LR4:
            imi_data.append({'Hemi': HEMI_LABEL['LR'], 'AM': 'Slow', 'IMI': val})
        for val in imi_LR64:
            imi_data.append({'Hemi': HEMI_LABEL['LR'], 'AM': 'Fast', 'IMI': val})
            
    if len(idx_RL) > 0:
        df_RL = celldb_RL.iloc[idx_RL]
        imi_RL4 = df_RL['4Hz_ToneLaserModulation' + eventKey].dropna().values
        imi_RL64 = df_RL['64Hz_ToneLaserModulation' + eventKey].dropna().values
        for val in imi_RL4:
            imi_data.append({'Hemi': HEMI_LABEL['RL'], 'AM': 'Slow', 'IMI': val})
        for val in imi_RL64:
            imi_data.append({'Hemi': HEMI_LABEL['RL'], 'AM': 'Fast', 'IMI': val})
            
    if len(imi_data) > 0:
        df_imi = pd.DataFrame(imi_data)
        means = df_imi.groupby(['AM', 'Hemi'])['IMI'].mean().unstack()
        sems = df_imi.groupby(['AM', 'Hemi'])['IMI'].sem().unstack()
        
        if 'Slow' in means.index and 'Fast' in means.index:
            means = means.reindex(['Slow', 'Fast'])
            sems = sems.reindex(['Slow', 'Fast'])
            
        means = means.reindex(columns=['R->L', 'L->R'])
        sems = sems.reindex(columns=['R->L', 'L->R'])
        means.plot(kind='bar', yerr=sems, ax=axFG, capsize=5, edgecolor='k', alpha=0.8,
                   color=[HEMI_COLORS['R->L'], HEMI_COLORS['L->R']])
        axFG.set_ylabel('Inactivation Modulation Index (IMI)', fontsize=fontSizeLabels)
        axFG.set_xlabel('AM rate', fontsize=fontSizeLabels)
        axFG.axhline(0, color='k', linewidth=0.8)
        
        # Mann-Whitney U test (independent samples) comparing R->L vs L->R
        pval_slow = np.nan
        pval_fast = np.nan
        if len(imi_LR4) > 0 and len(imi_RL4) > 0:
            pval_slow = stat_two_groups('Fig4', 'G', f'IMI 4 Hz: {HEMI_LABEL["RL"]} vs {HEMI_LABEL["LR"]}', imi_RL4, imi_LR4)
        if len(imi_LR64) > 0 and len(imi_RL64) > 0:
            pval_fast = stat_two_groups('Fig4', 'G', f'IMI 64 Hz: {HEMI_LABEL["RL"]} vs {HEMI_LABEL["LR"]}', imi_RL64, imi_LR64)
            
        # Top of error bars for bracket annotations
        # nanmax/nanmin: a hemisphere with no cells is an all-NaN column after reindexing
        top = (means + sems.fillna(0)).values
        bottom = (means - sems.fillna(0)).values
        rowSlow = list(means.index).index('Slow') if 'Slow' in means.index else None
        rowFast = list(means.index).index('Fast') if 'Fast' in means.index else None
        safe = lambda f, row: f(row) if np.any(np.isfinite(row)) else 0
        y_max_slow = safe(np.nanmax, top[rowSlow]) if rowSlow is not None else 0
        y_min_slow = safe(np.nanmin, bottom[rowSlow]) if rowSlow is not None else 0
        y_max_fast = safe(np.nanmax, top[rowFast]) if rowFast is not None else 0
        y_min_fast = safe(np.nanmin, bottom[rowFast]) if rowFast is not None else 0
        
        max_y = max(y_max_slow, y_max_fast, 0)
        min_y = min(y_min_slow, y_min_fast, 0)
        y_range = max_y - min_y if max_y != min_y else 0.1
        
        axFG.set_ylim([min_y - 0.15 * y_range, max_y + 0.35 * y_range])
        
        def annotate_comparison(x_center, y_bar, pval):
            x1 = x_center - 0.13
            x2 = x_center + 0.13
            y_line = y_bar + 0.05 * y_range
            h_tick = 0.02 * y_range
            axFG.plot([x1, x1, x2, x2], [y_line - h_tick, y_line, y_line, y_line - h_tick], 'k-', lw=1)
            axFG.text(x_center, y_line + 0.02 * y_range, format_pval(pval), ha='center', va='bottom', fontsize=fontSizeTicks - 2)

        if 'Slow' in means.index and not np.isnan(pval_slow):
            annotate_comparison(0, y_max_slow, pval_slow)
        if 'Fast' in means.index and not np.isnan(pval_fast):
            annotate_comparison(1, y_max_fast, pval_fast)
            
        axFG.set_xticklabels(axFG.get_xticklabels(), rotation=0)
        extraplots.boxoff(axFG)
        
    plt.savefig(os.path.join(target_dir, 'figure4_prototype.pdf'), bbox_inches='tight')
    plt.close()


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
            axTuning.plot(freqInds, frOff, '-o', color='k', ms=3, lw=1.2, label='laser off')
            axTuning.plot(freqInds, frOn, '-o', color='tab:cyan', ms=3, lw=1.2, label='laser on')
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
# DETAILED FIGURE 1: Spontaneous & Evoked Inactivation Comparison
# ==========================================
def plot_figure1_detailed(celldb_LR, selected_LR, celldb_RL, selected_RL, output_dir=None):
    target_dir = output_dir if output_dir is not None else outputDir
    print("Generating Detailed Figure 1...")
    fig = plt.figure(figsize=(16, 13))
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
        pval_LR = stat_vs_zero('Fig1 detailed', 'D', f'{HEMI_LABEL["LR"]} spontaneous MI vs 0', spont_mi_LR)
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
        pval_RL = stat_vs_zero('Fig1 detailed', 'E', f'{HEMI_LABEL["RL"]} spontaneous MI vs 0', spont_mi_RL)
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
            
        pval_comp_spont = stat_two_groups('Fig1 detailed', 'F', f'Spontaneous MI: {HEMI_LABEL["LR"]} vs {HEMI_LABEL["RL"]}', spont_mi_LR, spont_mi_RL)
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
        pval_LR_ev = stat_vs_zero('Fig1 detailed', 'G', f'{HEMI_LABEL["LR"]} evoked MI vs 0', evoked_mi_LR)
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
        pval_RL_ev = stat_vs_zero('Fig1 detailed', 'H', f'{HEMI_LABEL["RL"]} evoked MI vs 0', evoked_mi_RL)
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
            
        pval_comp_evoked = stat_two_groups('Fig1 detailed', 'I', f'Evoked MI: {HEMI_LABEL["LR"]} vs {HEMI_LABEL["RL"]}', evoked_mi_LR, evoked_mi_RL)
        axI.text(0.5, 0.9, f"Mann-Whitney U\n{format_pval(pval_comp_evoked)}", 
                 transform=axI.transAxes, ha='center', fontsize=fontSizeTicks)
                 
    axI.axhline(0, color='r', linestyle='--')
    axI.set_ylabel('Evoked Modulation Index (AU)', fontsize=fontSizeLabels)
    axI.set_title('Evoked MI: Left vs Right Inact', fontsize=fontSizeLabels)
    extraplots.boxoff(axI)

    output_path = os.path.join(target_dir, 'figure1_detailed_prototype.pdf')
    plt.savefig(output_path, bbox_inches='tight')
    plt.close()
    print(f"Saved Detailed Figure 1 to {output_path}")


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
    
    cells_to_process = []
    idx_LR = np.nonzero(selected_LR)[0]
    for idx in idx_LR:
        cells_to_process.append(('LR', idx, celldb_LR.iloc[idx]))
        
    idx_RL = np.nonzero(selected_RL)[0]
    for idx in idx_RL:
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
                    axTuningBoth = fig.add_subplot(gsTuning[2])
                    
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
                
                axFRs = fig.add_subplot(gsExtras[0, 1])
                axFRs.plot(FRsoff, FRson, '.', color=colorsRasterDark['64Hz_off'])
                max_fr_off = np.nanmax(FRsoff) if len(FRsoff) > 0 and not np.isnan(FRsoff).all() else 1.0
                max_fr_on = np.nanmax(FRson) if len(FRson) > 0 and not np.isnan(FRson).all() else 1.0
                maxval = max(max_fr_off, max_fr_on, 1.0)
                if np.isnan(maxval) or np.isinf(maxval):
                    maxval = 1.0
                axFRs.plot([0, maxval], [0, maxval], '--k')
                axFRs.set_xlim([0, maxval])
                axFRs.set_ylim([0, maxval])
                axFRs.set_title('FR each freq', fontsize=fontSizeTicks - 4)
                axFRs.set_xlabel('off', fontsize=fontSizeTicks - 4)
                axFRs.set_ylabel('on', fontsize=fontSizeTicks - 4)
                extraplots.boxoff(axFRs)
                
                for indmod, mod in enumerate(possibleMod):
                    axDprimes = fig.add_subplot(gsExtras[1, indmod])
                    discrimsOff = m_data['discrimsOff']
                    discrimsOn = m_data['discrimsOn']
                    axDprimes.plot(discrimsOff, discrimsOn, '.', color=colorsRasterDark[f'{mod}Hz_off'])
                    max_d_off = np.nanmax(discrimsOff) if len(discrimsOff) > 0 and not np.isnan(discrimsOff).all() else 1.0
                    max_d_on = np.nanmax(discrimsOn) if len(discrimsOn) > 0 and not np.isnan(discrimsOn).all() else 1.0
                    maxval_d = max(max_d_off, max_d_on, 1.0)
                    if np.isnan(maxval_d) or np.isinf(maxval_d):
                        maxval_d = 1.0
                    axDprimes.plot([0, maxval_d], [0, maxval_d], '--k')
                    axDprimes.set_xlim([0, maxval_d])
                    axDprimes.set_ylim([0, maxval_d])
                    axDprimes.set_title(f"d' {mod}Hz", fontsize=fontSizeTicks - 4)
                    axDprimes.set_xlabel('off', fontsize=fontSizeTicks - 4)
                    axDprimes.set_ylabel('on', fontsize=fontSizeTicks - 4)
                    extraplots.boxoff(axDprimes)
                    
            pdf.savefig(fig, bbox_inches='tight')
            plt.close(fig)
            
    print(f"Finished multipage PDF: {pdf_path}")


def generate_figures_for_session(current_session_type):
    global sessionType
    sessionType = current_session_type
    reset_figure_stats()
    
    session_out_dir = os.path.join(outputDir, current_session_type)
    os.makedirs(session_out_dir, exist_ok=True)
    
    print(f"\n==================================================")
    print(f"Generating prototype figures for sessionType: {current_session_type}")
    print(f"Output directory: {session_out_dir}")
    print(f"==================================================\n")

    print("Loading implant databases...")
    celldb_LR = load_implant_data('LR')
    celldb_RL = load_implant_data('RL')

    selected_LR_fig1 = get_selected_cells(celldb_LR, DEFAULT_SELECTION_METRICS)
    selected_RL_fig1 = get_selected_cells(celldb_RL, DEFAULT_SELECTION_METRICS)

    print(f"L->R (LR): loaded {len(celldb_LR)} cells, selected {sum(selected_LR_fig1)} cells.")
    print(f"R->L (RL): loaded {len(celldb_RL)} cells, selected {sum(selected_RL_fig1)} cells.")

    if celldb_LR.empty and celldb_RL.empty:
        print(f"Warning: No data loaded for {current_session_type}. Skipping.")
        return

    # Concatenate for pooled analysis
    celldb_pooled = pd.concat([celldb_LR, celldb_RL], ignore_index=True)
    selected_pooled_fig1 = np.concatenate([selected_LR_fig1, selected_RL_fig1])

    # Plot all figures
    # Figs 1-2: L->R (LR group), left AC intact vs inactivated
    plot_figure1(celldb_LR, selected_LR_fig1, 'LR', output_dir=session_out_dir)
    plot_figure1_detailed(celldb_LR, selected_LR_fig1, celldb_RL, selected_RL_fig1, output_dir=session_out_dir)

    if len(selected_pooled_fig1) > 0 and 'spikeShape' in celldb_pooled.columns:
        plot_waveform_features(celldb_pooled.iloc[selected_pooled_fig1], output_dir=session_out_dir)


    selected_LR = get_selected_cells(celldb_LR, DEFAULT_SELECTION_METRICS)
    selected_RL = get_selected_cells(celldb_RL, DEFAULT_SELECTION_METRICS)

    print(f"L->R (LR): loaded {len(celldb_LR)} cells, selected {sum(selected_LR)} cells.")
    print(f"R->L (RL): loaded {len(celldb_RL)} cells, selected {sum(selected_RL)} cells.")

    selected_pooled = np.concatenate([selected_LR, selected_RL])

    plot_figure2(celldb_LR, selected_LR, 'LR', output_dir=session_out_dir)
    # Figs 3-4: R->L vs L->R
    plot_figure3(celldb_LR, selected_LR, celldb_RL, selected_RL, output_dir=session_out_dir)
    plot_figure4(celldb_LR, selected_LR, celldb_RL, selected_RL, output_dir=session_out_dir)
    for fitMethod in ['ols', 'deming']:
        plot_laser_linear_fit_figure(celldb_LR, selected_LR, celldb_RL, selected_RL, output_dir=session_out_dir, method=fitMethod)

    # Statistics for every comparison drawn above
    save_figure_stats(session_out_dir)

    # Generate cell reports multipage PDFs
    # plot_multipage_cell_reports(celldb_LR, selected_LR_fig1, celldb_RL, selected_RL_fig1, 'cell_reports_fig1.pdf', session_out_dir)
    # plot_multipage_cell_reports(celldb_LR, selected_LR, celldb_RL, selected_RL, 'cell_reports_standard.pdf', session_out_dir)

    if current_session_type == 'optoTuningAMtone':
        import shutil
        for f in os.listdir(session_out_dir):
            if f.endswith('.pdf'):
                shutil.copy(os.path.join(session_out_dir, f), os.path.join(outputDir, f))
    print(f"All prototype figures generated successfully for {current_session_type} in {session_out_dir}.")



# =====================================================================================================
# ROBUST ANALYSIS
#
# This block replaces the per-session figure loop of prototype_figures.py. The plan below was written
# before these analyses were run on the data, and is reported as specified whatever the results.
#
# Problems with the original analyses that this addresses:
#   1. Fano factor (var/mean of the tuning curve) scales with firing rate, so a laser-induced drop in
#      rate looks like a drop in selectivity. -> Separate rate changes from tuning changes:
#      tuning GAIN (noise-corrected slope of laser-on vs laser-off tuning) and OFFSET (spk/s), and a
#      gain-invariant, noise-corrected selectivity (CV of the signal part of the tuning curve).
#   2. Naive on-vs-off slopes are biased toward 0 by noise in the laser-off curve. -> Correct the
#      slope using each cell's own measurement noise (SigmaEachFreq, Ntrials): gain = cov(off,on) /
#      (var(off) - mean noise variance). Unbiased on simulated Poisson data (OLS was not).
#   3. The tuningCorrelated filter selects on the laser outcome. -> Select cells on laser-off data
#      only (responsive + highFiring). Tuning gain/offset additionally require laser-off tuning
#      reliability >= 0.5 (signal variance >= noise variance), also a laser-off-only criterion.
#   4. Cells are not independent (cells within sessions within 3 vs 2 mice). -> Hierarchical
#      bootstrap (resample mice, then sessions within mouse, then cells within session) for all CIs
#      and p-values, and an exact mouse-level permutation test for hemisphere comparisons.
#   5. Laser effects were not compared against the sham sessions (same mice). -> Every laser effect
#      is reported as real minus sham.
#
# Sign convention: laser effect = (on - off) / (on + off); negative means the laser reduced firing.
#
# Primary contrasts (Holm-corrected together; everything else is exploratory):
#   P1  L->R 64 Hz spontaneous-rate effect, real - sham
#   P2  L->R 64 Hz evoked-rate effect, real - sham
#   P3  L->R 64 Hz tuning gain, real - sham
#   P4  L->R 64 Hz tuning offset (spk/s), real - sham
#   P5  L->R laser-off selectivity, fast vs slow AM: (CV64 - CV4)/(CV64 + CV4) vs 0
#   P6  R->L same as P5
#   P7  P5 - P6 (hemisphere difference)
#   P8  L->R gain 64 Hz - gain 4 Hz, real - sham
#   P9  R->L same as P8
#   P10 hemisphere difference in 64 Hz gain (real - sham): L->R - R->L
#   P11 hemisphere difference in (gain 64 - gain 4) (real - sham): L->R - R->L
# =====================================================================================================
ROBUST_SELECTION = ['responsive', 'highFiring']
ROBUST_MIN_RELIABILITY = 0.5
ROBUST_N_BOOT = 2000
ROBUST_SEED = 0
ROBUST_SESSION_TYPES = {'real': 'optoTuningAMtone', 'sham': 'optoShamAMtone'}
ROBUST_MODS = (4, 64)
ROBUST_COLORS = {'real': cp.TangoPalette['SkyBlue2'], 'sham': '0.55'}


def laser_effect(off, on):
    """(on - off) / (on + off); negative means the laser reduced the value. NaN if both are 0."""
    off = np.asarray(off, dtype=float)
    on = np.asarray(on, dtype=float)
    with np.errstate(divide='ignore', invalid='ignore'):
        eff = (on - off) / (on + off)
    eff[~np.isfinite(eff)] = np.nan
    return eff


def noise_corrected_tuning(frOff, sdOff, nOff, frOn, sdOn, nOn, minReliability=ROBUST_MIN_RELIABILITY):
    """
    Decompose one cell's laser-on tuning curve as gain * laser-off curve + offset, correcting the gain
    for measurement noise in the laser-off curve (errors-in-variables with known noise variance).

    Args:
        frOff, frOn (np.array): mean firing rate at each frequency (laser off / on).
        sdOff, sdOn (np.array): across-trial SD of the rate at each frequency (ddof=0, as in process_cell).
        nOff, nOn (float): trials per frequency.
    Returns:
        dict with reliabilityOff (signal / total variance of the laser-off curve), gain, offset (spk/s),
        cvOff, cvOn (SD of the noise-corrected signal / mean rate). gain/offset are NaN if
        reliabilityOff < minReliability.
    """
    out = dict(reliabilityOff=np.nan, gain=np.nan, offset=np.nan, cvOff=np.nan, cvOn=np.nan)
    try:
        frOff, sdOff, frOn, sdOn = (np.asarray(v, dtype=float) for v in (frOff, sdOff, frOn, sdOn))
    except (TypeError, ValueError):
        return out
    if frOff.shape != frOn.shape or frOff.size < 3 or not (nOff >= 2 and nOn >= 2):
        return out
    valid = np.isfinite(frOff) & np.isfinite(frOn) & np.isfinite(sdOff) & np.isfinite(sdOn)
    if valid.sum() < 3:
        return out
    frOff, sdOff, frOn, sdOn = frOff[valid], sdOff[valid], frOn[valid], sdOn[valid]
    noiseOff = np.mean(sdOff**2 / (nOff - 1))   # mean squared standard error of each point
    noiseOn = np.mean(sdOn**2 / (nOn - 1))
    varObsOff = np.var(frOff, ddof=1)
    varObsOn = np.var(frOn, ddof=1)
    varSigOff = varObsOff - noiseOff
    varSigOn = varObsOn - noiseOn
    meanOff, meanOn = np.mean(frOff), np.mean(frOn)
    if meanOff > 0:
        out['cvOff'] = np.sqrt(max(varSigOff, 0)) / meanOff
    if meanOn > 0:
        out['cvOn'] = np.sqrt(max(varSigOn, 0)) / meanOn
    if varObsOff > 0:
        out['reliabilityOff'] = varSigOff / varObsOff
    if varObsOff > 0 and out['reliabilityOff'] >= minReliability:
        cov = np.cov(frOff, frOn, ddof=1)[0, 1]   # noise in off and on is independent: unbiased
        out['gain'] = cov / varSigOff
        out['offset'] = meanOn - out['gain'] * meanOff
    return out


def compute_robust_cell_metrics(celldb, selected, group, condition):
    """Per-cell metrics used by the robust analysis, for the selected cells of one group/condition."""
    df = celldb.iloc[np.nonzero(selected)[0]]
    rows = {'group': group, 'condition': condition, 'mouse': df['subject'].values,
            'session': (df['subject'] + '_' + df['pdepth'].astype(str) + '_' + df['date'].astype(str)).values}
    for mod in ROBUST_MODS:
        off, on = f'{mod}Hz_offTone', f'{mod}Hz_onTone'
        spontOff = df[off + 'LaserFiringRate'].values.astype(float)
        spontOn = df[on + 'LaserFiringRate'].values.astype(float)
        evOff = df[off + 'AvgEvokedFiringRate' + eventKey].values.astype(float)
        evOn = df[on + 'AvgEvokedFiringRate' + eventKey].values.astype(float)
        rows[f'spontEffect_{mod}'] = laser_effect(spontOff, spontOn)
        rows[f'evokedEffect_{mod}'] = laser_effect(evOff, evOn)
        rows[f'drivenChange_{mod}'] = (evOn - spontOn) - (evOff - spontOff)   # spk/s
        rows[f'evokedRateOff_{mod}'] = evOff
        rows[f'fanoOff_{mod}'] = df[off + 'FanoFactor' + eventKey].values.astype(float)
        rows[f'fanoEffect_{mod}'] = laser_effect(df[off + 'FanoFactor' + eventKey].values,
                                                 df[on + 'FanoFactor' + eventKey].values)
        nOff = df[off + 'Ntrials'].values.astype(float) / studyparams.N_FREQ
        nOn = df[on + 'Ntrials'].values.astype(float) / studyparams.N_FREQ
        tun = [noise_corrected_tuning(r[off + 'FiringRateEachFreq' + eventKey], r[off + 'SigmaEachFreq' + eventKey], nO,
                                      r[on + 'FiringRateEachFreq' + eventKey], r[on + 'SigmaEachFreq' + eventKey], nN)
               for (_, r), nO, nN in zip(df.iterrows(), nOff, nOn)]
        for key in ['reliabilityOff', 'gain', 'offset', 'cvOff', 'cvOn']:
            rows[f'{key}_{mod}'] = np.array([t[key] for t in tun], dtype=float)
        rows[f'cvEffect_{mod}'] = laser_effect(rows[f'cvOff_{mod}'], rows[f'cvOn_{mod}'])
    # Laser-off comparisons of fast vs slow AM (positive: larger at 64 Hz)
    rows['amIndexCV'] = laser_effect(rows['cvOff_4'], rows['cvOff_64'])
    rows['amIndexFano'] = laser_effect(rows['fanoOff_4'], rows['fanoOff_64'])
    rows['amIndexRate'] = laser_effect(rows['evokedRateOff_4'], rows['evokedRateOff_64'])
    rows['gainDiff_64_4'] = rows['gain_64'] - rows['gain_4']
    return pd.DataFrame(rows)


def hierarchical_bootstrap(df, column, nBoot=ROBUST_N_BOOT, seed=ROBUST_SEED, stat=np.median):
    """
    Bootstrap distribution of stat(column), resampling mice, then sessions within each mouse,
    then cells within each session (all with replacement). Cells with NaN are dropped first.
    """
    d = df[['mouse', 'session', column]].dropna()
    if len(d) == 0:
        return np.full(nBoot, np.nan)
    rng = np.random.default_rng(seed)
    tree = {m: [g[column].values for _, g in dm.groupby('session')] for m, dm in d.groupby('mouse')}
    mice = list(tree)
    boot = np.empty(nBoot)
    for b in range(nBoot):
        sample = []
        for m in rng.choice(len(mice), len(mice), replace=True):
            sessions = tree[mice[m]]
            for s in rng.choice(len(sessions), len(sessions), replace=True):
                vals = sessions[s]
                sample.append(vals[rng.integers(0, len(vals), len(vals))])
        boot[b] = stat(np.concatenate(sample))
    return boot


def bootstrap_summary(boot, estimate):
    """Estimate, 95% percentile CI and two-sided bootstrap p-value (against 0)."""
    boot = boot[np.isfinite(boot)]
    if len(boot) == 0 or not np.isfinite(estimate):
        return dict(estimate=estimate, ciLow=np.nan, ciHigh=np.nan, p=np.nan)
    p = 2 * min(np.mean(boot <= 0), np.mean(boot >= 0))
    return dict(estimate=estimate, ciLow=np.percentile(boot, 2.5), ciHigh=np.percentile(boot, 97.5),
                p=max(p, 1 / len(boot)))


def mouse_medians(df, column):
    return df.groupby('mouse')[column].median()


def mouse_permutation_p(valuesA, valuesB):
    """Exact two-sided permutation test of mean(A) - mean(B) over all reassignments of mice to groups."""
    import itertools
    a, b = np.asarray(valuesA, dtype=float), np.asarray(valuesB, dtype=float)
    a, b = a[np.isfinite(a)], b[np.isfinite(b)]
    if len(a) == 0 or len(b) == 0:
        return np.nan, 0
    allv = np.concatenate([a, b])
    obs = abs(a.mean() - b.mean())
    diffs = [abs(allv[list(idx)].mean() - np.delete(allv, list(idx)).mean())
             for idx in itertools.combinations(range(len(allv)), len(a))]
    return np.mean(np.array(diffs) >= obs - 1e-12), len(diffs)


class RobustStats:
    """Collects every contrast of the robust analysis with its hierarchical-bootstrap CI and p-value."""

    def __init__(self, metrics):
        self.m = metrics      # all per-cell metrics (both groups, real and sham)
        self.rows = []
        self.cache = {}

    def cells(self, group, condition):
        return self.m[(self.m['group'] == group) & (self.m['condition'] == condition)]

    def boot(self, group, condition, column):
        key = (group, condition, column)
        if key not in self.cache:
            d = self.cells(group, condition)
            est = np.nanmedian(d[column]) if d[column].notna().any() else np.nan
            self.cache[key] = (est, hierarchical_bootstrap(d, column))
        return self.cache[key]

    def _add(self, cid, figure, description, kind, est, boot, n, extra=None):
        row = dict(id=cid, figure=figure, contrast=description, kind=kind, n=n, **bootstrap_summary(boot, est))
        row.update(extra or {})
        self.rows.append(row)
        return row

    def single(self, cid, figure, group, condition, column, description):
        """Median of column in one group/condition vs 0."""
        est, boot = self.boot(group, condition, column)
        d = self.cells(group, condition)
        return self._add(cid, figure, description, 'median vs 0', est, boot,
                         f"{d[column].notna().sum()} cells / {d.dropna(subset=[column])['mouse'].nunique()} mice",
                         self._consistency(d, column))

    def real_vs_sham(self, cid, figure, group, column, description, ref=0.0):
        """(median real - ref) - (median sham - ref) = median real - median sham."""
        estR, bootR = self.boot(group, 'real', column)
        estS, bootS = self.boot(group, 'sham', column)
        dR, dS = self.cells(group, 'real'), self.cells(group, 'sham')
        extra = dict(real=estR, sham=estS, **self._consistency(dR, column, ref))
        # Mouse-level: each mouse's real median minus its own sham median
        mr, ms = mouse_medians(dR, column), mouse_medians(dS, column)
        paired = (mr - ms).dropna()
        extra['miceRealMinusSham'] = '; '.join(f'{k}:{v:+.3f}' for k, v in paired.items())
        return self._add(cid, figure, description, 'real - sham', estR - estS, bootR - bootS,
                         f"{dR[column].notna().sum()}/{dS[column].notna().sum()} cells", extra)

    def between_groups(self, cid, figure, column, description, condition='real', shamCorrected=False):
        """Group difference L->R minus R->L (optionally of real - sham), with a mouse-level permutation test."""
        def eff(group):
            est, boot = self.boot(group, condition, column)
            if shamCorrected:
                estS, bootS = self.boot(group, 'sham', column)
                return est - estS, boot - bootS
            return est, boot
        (eLR, bLR), (eRL, bRL) = eff('LR'), eff('RL')

        def mouse_level(group):
            mr = mouse_medians(self.cells(group, condition), column)
            if shamCorrected:
                mr = mr - mouse_medians(self.cells(group, 'sham'), column)
            return mr.dropna()
        mLR, mRL = mouse_level('LR'), mouse_level('RL')
        pPerm, nPerm = mouse_permutation_p(mLR.values, mRL.values)
        extra = dict(LR=eLR, RL=eRL, mousePermutationP=pPerm, nPermutations=nPerm,
                     miceLR='; '.join(f'{k}:{v:+.3f}' for k, v in mLR.items()),
                     miceRL='; '.join(f'{k}:{v:+.3f}' for k, v in mRL.items()))
        return self._add(cid, figure, description, 'L->R - R->L', eLR - eRL, bLR - bRL,
                         f'{len(mLR)} vs {len(mRL)} mice', extra)

    @staticmethod
    def _consistency(d, column, ref=0.0):
        """How many sessions and mice have a median on each side of ref."""
        d = d.dropna(subset=[column])
        s = d.groupby('session')[column].median() - ref
        m = d.groupby('mouse')[column].median() - ref
        return dict(sessionsNeg=int((s < 0).sum()), sessionsPos=int((s > 0).sum()),
                    miceNeg=int((m < 0).sum()), micePos=int((m > 0).sum()))

    def table(self, primaryIds):
        df = pd.DataFrame(self.rows)
        df['primary'] = df['id'].isin(primaryIds)
        df['pHolm'] = np.nan
        prim = df[df['primary'] & df['p'].notna()].sort_values('p')
        mP = len(prim)
        holm = np.minimum(1, np.maximum.accumulate([(mP - i) * p for i, p in enumerate(prim['p'].values)]))
        df.loc[prim.index, 'pHolm'] = holm
        return df


def run_robust_stats(metrics):
    """All contrasts: primary (P1-P11) first, then exploratory (E*)."""
    S = RobustStats(metrics)
    # ---- Primary ----
    S.real_vs_sham('P1', 'Fig1', 'LR', 'spontEffect_64', 'L->R 64 Hz spontaneous-rate effect (real - sham)')
    S.real_vs_sham('P2', 'Fig1', 'LR', 'evokedEffect_64', 'L->R 64 Hz evoked-rate effect (real - sham)')
    S.real_vs_sham('P3', 'Fig2', 'LR', 'gain_64', 'L->R 64 Hz tuning gain (real - sham)', ref=1.0)
    S.real_vs_sham('P4', 'Fig2', 'LR', 'offset_64', 'L->R 64 Hz tuning offset, spk/s (real - sham)')
    S.single('P5', 'Fig3', 'LR', 'real', 'amIndexCV', 'L->R laser-off selectivity (CV) fast vs slow')
    S.single('P6', 'Fig3', 'RL', 'real', 'amIndexCV', 'R->L laser-off selectivity (CV) fast vs slow')
    S.between_groups('P7', 'Fig3', 'amIndexCV', 'Selectivity (CV) fast vs slow: L->R - R->L')
    S.real_vs_sham('P8', 'Fig4', 'LR', 'gainDiff_64_4', 'L->R gain 64 Hz - gain 4 Hz (real - sham)')
    S.real_vs_sham('P9', 'Fig4', 'RL', 'gainDiff_64_4', 'R->L gain 64 Hz - gain 4 Hz (real - sham)')
    S.between_groups('P10', 'Fig4', 'gain_64', '64 Hz gain (real - sham): L->R - R->L', shamCorrected=True)
    S.between_groups('P11', 'Fig4', 'gainDiff_64_4', 'Gain 64-4 Hz (real - sham): L->R - R->L', shamCorrected=True)
    primary = [f'P{i}' for i in range(1, 12)]

    # ---- Exploratory ----
    k = 0
    def eid():
        nonlocal k
        k += 1
        return f'E{k}'
    for group in ('LR', 'RL'):
        g = HEMI_LABEL[group]
        for mod in ROBUST_MODS:
            if not (group == 'LR' and mod == 64):
                S.real_vs_sham(eid(), 'Fig1', group, f'spontEffect_{mod}', f'{g} {mod} Hz spontaneous-rate effect (real - sham)')
                S.real_vs_sham(eid(), 'Fig1', group, f'evokedEffect_{mod}', f'{g} {mod} Hz evoked-rate effect (real - sham)')
            S.real_vs_sham(eid(), 'Fig1', group, f'drivenChange_{mod}', f'{g} {mod} Hz sound-driven rate change, spk/s (real - sham)')
            if not (group == 'LR' and mod == 64):
                S.real_vs_sham(eid(), 'Fig2/4', group, f'gain_{mod}', f'{g} {mod} Hz tuning gain (real - sham)', ref=1.0)
                S.real_vs_sham(eid(), 'Fig2/4', group, f'offset_{mod}', f'{g} {mod} Hz tuning offset, spk/s (real - sham)')
            S.real_vs_sham(eid(), 'Fig2/4', group, f'cvEffect_{mod}', f'{g} {mod} Hz gain-invariant selectivity (CV) effect (real - sham)')
            S.real_vs_sham(eid(), 'Fig2/4', group, f'fanoEffect_{mod}', f'{g} {mod} Hz Fano-factor effect [original metric] (real - sham)')
        S.single(eid(), 'Fig3', group, 'real', 'amIndexFano', f'{g} laser-off Fano factor fast vs slow [original metric]')
        S.single(eid(), 'Fig3', group, 'real', 'amIndexRate', f'{g} laser-off evoked rate fast vs slow')
        S.single(eid(), 'Fig3', group, 'sham', 'amIndexCV', f'{g} laser-off selectivity (CV) fast vs slow, sham sessions')
    S.between_groups(eid(), 'Fig1', 'spontEffect_64', '64 Hz spontaneous effect (real - sham): L->R - R->L', shamCorrected=True)
    S.between_groups(eid(), 'Fig1', 'evokedEffect_64', '64 Hz evoked effect (real - sham): L->R - R->L', shamCorrected=True)
    S.between_groups(eid(), 'Fig3', 'amIndexFano', 'Fano fast vs slow [original metric]: L->R - R->L')
    return S, S.table(primary)


# ------------------------------- plotting -------------------------------
def plot_forest(ax, rows, title, xlabel='Estimate (95% hierarchical-bootstrap CI)'):
    """Forest plot of contrasts (top to bottom), labelled with Holm or raw p-values."""
    rows = rows.reset_index(drop=True)
    y = np.arange(len(rows))[::-1]
    for yi, (_, r) in zip(y, rows.iterrows()):
        pShow = r['pHolm'] if np.isfinite(r.get('pHolm', np.nan)) else r['p']
        color = 'tab:red' if pShow < 0.05 else 'k'
        ax.plot([r['ciLow'], r['ciHigh']], [yi, yi], color=color, lw=1.5)
        ax.plot(r['estimate'], yi, 'o', color=color, ms=5)
        tag = 'Holm ' if np.isfinite(r.get('pHolm', np.nan)) else ''
        ax.text(1.02, yi, f"{tag}{format_pval(pShow)}", transform=ax.get_yaxis_transform(), va='center',
                fontsize=fontSizeTicks - 4, color=color)
    ax.axvline(0, color='k', ls='--', lw=0.8)
    ax.set_yticks(y)
    ax.set_yticklabels([f"{r['id']}: {r['contrast']}" for _, r in rows.iterrows()], fontsize=fontSizeTicks - 4)
    ax.set_xlabel(xlabel, fontsize=fontSizeTicks - 1)
    ax.set_title(title, fontsize=fontSizeLabels - 1)
    extraplots.boxoff(ax)


def plot_session_panel(ax, S, column, ylabel, ref=0.0, conditions=('real', 'sham')):
    """Per-session medians (small dots, one per session) and hierarchical-bootstrap median +/- 95% CI (bar),
    for each group x condition."""
    xticks, xlabels = [], []
    for indg, group in enumerate(('LR', 'RL')):
        for indc, cond in enumerate(conditions):
            x = indg * (len(conditions) + 1) + indc
            d = S.cells(group, cond).dropna(subset=[column])
            if len(d) == 0:
                continue
            sess = d.groupby('session')[column].median()
            ax.scatter(x + np.linspace(-0.15, 0.15, len(sess)), sess.values, s=12, color=ROBUST_COLORS[cond],
                       edgecolor='k', lw=0.3, zorder=3)
            est, boot = S.boot(group, cond, column)
            summ = bootstrap_summary(boot - ref, est - ref)
            ax.errorbar(x + 0.3, est, yerr=[[est - (summ['ciLow'] + ref)], [(summ['ciHigh'] + ref) - est]],
                        fmt='s', color='k', ms=5, capsize=3, zorder=4)
            xticks.append(x)
            xlabels.append(f'{HEMI_LABEL[group]}\n{cond}\n({len(d)})')
    ax.axhline(ref, color='k', ls='--', lw=0.8)
    ax.set_xticks(xticks)
    ax.set_xticklabels(xlabels, fontsize=fontSizeTicks - 4)
    ax.set_ylabel(ylabel, fontsize=fontSizeTicks - 1)
    extraplots.boxoff(ax)


def plot_robust_figures(S, table, pdfPath):
    from matplotlib.backends.backend_pdf import PdfPages
    with PdfPages(pdfPath) as pdf:
        # Page 1: primary contrasts
        fig, ax = plt.subplots(figsize=(13, 7))
        plot_forest(ax, table[table['primary']], 'Primary contrasts (pre-specified; Holm-corrected; red: p < 0.05)')
        pdf.savefig(fig, bbox_inches='tight'); plt.close(fig)

        # Page 2: firing-rate effects
        fig, axs = plt.subplots(3, 2, figsize=(12, 12))
        for indm, mod in enumerate(ROBUST_MODS):
            plot_session_panel(axs[0, indm], S, f'spontEffect_{mod}', f'Spontaneous effect, {mod} Hz trials\n(on-off)/(on+off)')
            plot_session_panel(axs[1, indm], S, f'evokedEffect_{mod}', f'Evoked effect, {mod} Hz\n(on-off)/(on+off)')
            plot_session_panel(axs[2, indm], S, f'drivenChange_{mod}', f'Sound-driven rate change, {mod} Hz\n(spk/s)')
        fig.suptitle('Laser effects on firing (dots: session medians; squares: median and 95% hierarchical-bootstrap CI)',
                     fontsize=fontSizeLabels)
        fig.tight_layout(); pdf.savefig(fig, bbox_inches='tight'); plt.close(fig)

        # Page 3: tuning gain / offset / gain-invariant selectivity
        fig, axs = plt.subplots(4, 2, figsize=(12, 15))
        for indm, mod in enumerate(ROBUST_MODS):
            plot_session_panel(axs[0, indm], S, f'gain_{mod}', f'Tuning gain, {mod} Hz', ref=1.0)
            plot_session_panel(axs[1, indm], S, f'offset_{mod}', f'Tuning offset, {mod} Hz (spk/s)')
            plot_session_panel(axs[2, indm], S, f'cvEffect_{mod}', f'Selectivity (CV) effect, {mod} Hz')
            plot_session_panel(axs[3, indm], S, f'fanoEffect_{mod}', f'Fano-factor effect [original], {mod} Hz')
        fig.suptitle('Laser effects on frequency tuning (gain/offset: cells with laser-off reliability >= '
                     f'{ROBUST_MIN_RELIABILITY})', fontsize=fontSizeLabels)
        fig.tight_layout(); pdf.savefig(fig, bbox_inches='tight'); plt.close(fig)

        # Page 4: fast vs slow AM (laser off)
        fig, axs = plt.subplots(1, 3, figsize=(15, 4.5))
        for ax, col, lab in zip(axs, ['amIndexCV', 'amIndexFano', 'amIndexRate'],
                                ['Selectivity (CV), fast vs slow', 'Fano factor [original], fast vs slow',
                                 'Evoked rate, fast vs slow']):
            plot_session_panel(ax, S, col, f'{lab}\n(64-4)/(64+4)')
        fig.suptitle('Laser-off responses to fast vs slow AM (sham sessions = independent replication)',
                     fontsize=fontSizeLabels)
        fig.tight_layout(); pdf.savefig(fig, bbox_inches='tight'); plt.close(fig)

        # Page 5: mouse level
        cols = [('spontEffect_64', 'Spont. effect 64 Hz', 0), ('evokedEffect_64', 'Evoked effect 64 Hz', 0),
                ('gain_64', 'Gain 64 Hz', 1), ('gain_4', 'Gain 4 Hz', 1),
                ('offset_64', 'Offset 64 Hz (spk/s)', 0), ('amIndexCV', 'CV fast vs slow', 0)]
        fig, axs = plt.subplots(2, 3, figsize=(15, 8))
        for ax, (col, lab, ref) in zip(axs.ravel(), cols):
            for indg, group in enumerate(('LR', 'RL')):
                mr = mouse_medians(S.cells(group, 'real'), col)
                ms = mouse_medians(S.cells(group, 'sham'), col)
                for mouse in mr.index:
                    xs = [indg * 3, indg * 3 + 1]
                    ax.plot(xs, [mr[mouse], ms.get(mouse, np.nan)], '-o', color=HEMI_COLORS[HEMI_LABEL[group]], ms=5)
                    ax.text(xs[1] + 0.1, ms.get(mouse, mr[mouse]), mouse, ha='left', va='center', fontsize=fontSizeTicks - 5)
            ax.axhline(ref, color='k', ls='--', lw=0.8)
            ax.set_xlim(-0.5, 5.3)
            ax.set_xticks([0, 1, 3, 4])
            ax.set_xticklabels(['L->R\nreal', 'L->R\nsham', 'R->L\nreal', 'R->L\nsham'], fontsize=fontSizeTicks - 3)
            ax.set_title(lab, fontsize=fontSizeTicks)
            extraplots.boxoff(ax)
        fig.suptitle('Per-mouse medians (each line is one mouse)', fontsize=fontSizeLabels)
        fig.tight_layout(); pdf.savefig(fig, bbox_inches='tight'); plt.close(fig)

        # Page 6: diagnostics
        fig, axs = plt.subplots(1, 3, figsize=(15, 4.5))
        d = S.cells('LR', 'real')
        for ax, (x, y, lab) in zip(axs[:2], [('evokedEffect_64', 'fanoEffect_64', 'Fano effect vs evoked-rate effect'),
                                             ('evokedEffect_64', 'cvEffect_64', 'CV effect vs evoked-rate effect')]):
            ok = d[[x, y]].dropna()
            ax.scatter(ok[x], ok[y], s=4, alpha=0.4, color='0.3')
            if len(ok) > 2:
                rho, p = stats.spearmanr(ok[x], ok[y])
                ax.set_title(f'L->R 64 Hz: {lab}\nSpearman rho = {rho:.2f} ({format_pval(p)}, cell level)', fontsize=fontSizeTicks - 1)
            ax.axhline(0, color='k', lw=0.5); ax.axvline(0, color='k', lw=0.5)
            ax.set_xlabel('Evoked-rate effect', fontsize=fontSizeTicks - 1)
            ax.set_ylabel(y, fontsize=fontSizeTicks - 1)
            extraplots.boxoff(ax)
        for group in ('LR', 'RL'):
            for cond, ls in (('real', '-'), ('sham', '--')):
                r = S.cells(group, cond)['reliabilityOff_64'].dropna()
                axs[2].hist(np.clip(r, -1, 1), bins=40, histtype='step', ls=ls, density=True,
                            color=HEMI_COLORS[HEMI_LABEL[group]], label=f'{HEMI_LABEL[group]} {cond}')
        axs[2].axvline(ROBUST_MIN_RELIABILITY, color='k', ls=':')
        axs[2].set_xlabel('Laser-off tuning reliability, 64 Hz', fontsize=fontSizeTicks - 1)
        axs[2].legend(fontsize=fontSizeTicks - 4, frameon=False)
        extraplots.boxoff(axs[2])
        fig.tight_layout(); pdf.savefig(fig, bbox_inches='tight'); plt.close(fig)


def run_robust_analysis():
    global sessionType
    outDir = os.path.join(outputDir, 'robust')
    os.makedirs(outDir, exist_ok=True)
    allMetrics = []
    for condition, st in ROBUST_SESSION_TYPES.items():
        sessionType = st
        for group in ('LR', 'RL'):
            db = load_implant_data(group)
            if db.empty:
                continue
            sel = get_selected_cells(db, ROBUST_SELECTION)
            print(f'{condition} {HEMI_LABEL[group]}: {len(db)} cells loaded, {sel.sum()} selected')
            allMetrics.append(compute_robust_cell_metrics(db, sel, group, condition))
    sessionType = ROBUST_SESSION_TYPES['real']
    metrics = pd.concat(allMetrics, ignore_index=True)
    metrics.to_csv(os.path.join(outDir, 'robust_cell_metrics.csv'), index=False)
    for (group, cond), d in metrics.groupby(['group', 'condition']):
        print(f'  {HEMI_LABEL[group]} {cond}: {len(d)} cells, {d["mouse"].nunique()} mice, {d["session"].nunique()} sessions; '
              f'64 Hz gain estimable (reliability >= {ROBUST_MIN_RELIABILITY}): {d["gain_64"].notna().sum()}, '
              f'4 Hz: {d["gain_4"].notna().sum()}')
    S, table = run_robust_stats(metrics)
    table.to_csv(os.path.join(outDir, 'robust_statistics.csv'), index=False)
    with pd.option_context('display.max_rows', None, 'display.max_colwidth', 70, 'display.width', 250):
        cols = ['id', 'contrast', 'n', 'estimate', 'ciLow', 'ciHigh', 'p', 'pHolm']
        print(table[cols].to_string(index=False, float_format=lambda v: f'{v:.3g}'))
    plot_robust_figures(S, table, os.path.join(outDir, 'figure_robust_analysis.pdf'))
    print(f'Robust analysis written to {outDir}')
    return metrics, S, table


if __name__ == '__main__':
    run_robust_analysis()
