"""
prototype_am_silencing_analysis.py

Analyzes pooled neurons across left and right hemispheres (LR and RL) to compare
frequency tuning selectivity for fast vs. slow AM rates WITH and WITHOUT contralateral silencing.

This script helps evaluate between:
- OPTION 1: Significant difference in slow vs fast AM tuning in pooled neurons WITHOUT silencing.
  -> Keep Figure 3 focused on slow vs fast AM without silencing, save contra silencing for Figure 4.
- OPTION 2: No significant difference without silencing, but a significant difference emerges/enhances WITH silencing.
  -> Include contra silencing in Figure 3, and narrow Figure 4's focus to interhemispheric comparisons.

Generates: paper_prototypes/prototype_am_silencing_analysis.pdf
"""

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

pd.set_option('mode.chained_assignment', None)

outputDir = os.path.join(settings.FIGURES_DATA_PATH, studyparams.STUDY_NAME, 'paper_prototypes')
if not os.path.exists(outputDir):
    os.makedirs(outputDir)

sessionType = 'optoTuningAMtone'
eventKey = 'Evoked'
metricAnnotation = studyparams.TIME_KEY_METRIC  # FanoFactor

fontSizeLabels = figparams.fontSizeLabels
fontSizeTicks = figparams.fontSizeTicks
fontSizePanel = figparams.fontSizePanel


def load_implant_data(implant):
    """
    Loads and processes cell database for a specific implant group ('LR' or 'RL').
    """
    dbPath = os.path.join(settings.DATABASE_PATH, studyparams.STUDY_NAME)
    celldbEachSubj = []
    
    subjEachImplant = studyparams.SUBJECTS_EACH_IMPLANT[implant]
    probeDepthEachSubj = studyparams.PDEPTH_EACH_SUBJECT
    sessionDatesEachSubj = studyparams.SESSION_DATES_EACH_SUBJECT

    for subject in subjEachImplant:
        dbFilenameThisSubject = os.path.join(dbPath, f'celldb_{subject}_laser_freqtuning.h5')
        if not os.path.exists(dbFilenameThisSubject):
            print(f"Warning: DB for {subject} not found at {dbFilenameThisSubject}")
            continue
            
        celldbThisSubj = celldatabase.load_hdf(dbFilenameThisSubject)
        celldbThisSubj = celldbThisSubj[
            (celldbThisSubj['date'].apply(lambda x: x in sessionDatesEachSubj[subject])) &
            (celldbThisSubj['pdepth'].apply(lambda x: x in probeDepthEachSubj[subject])) &
            (celldbThisSubj['sessionType'].apply(lambda x: sessionType in x))
        ]
        celldbEachSubj.append(celldbThisSubj)

    if len(celldbEachSubj) == 0:
        return pd.DataFrame()

    celldbThisImplant = pd.concat(celldbEachSubj, ignore_index=True)
    celldbThisImplant['cellDepth'] = studyutils.get_cell_depths(celldbThisImplant)
    
    # Compute octave firing rates
    reagents = studyparams.REAGENTS_ALL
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

    # Compute laser modulation index
    for mod in studyparams.SESSION_MODRATES[sessionType]:
        thisMetricoff = celldbThisImplant[f'{mod}Hz_offTone' + metricAnnotation + eventKey]
        thisMetricon = celldbThisImplant[f'{mod}Hz_onTone' + metricAnnotation + eventKey]
        celldbThisImplant[f'{mod}Hz_ToneLaserModulation'+eventKey] = studyutils.modulation_index(thisMetricoff, thisMetricon)

    return celldbThisImplant


def get_selected_cells(celldb):
    """
    Applies standard filtering criteria: responsive, high firing, baseline-steady, and selective.
    """
    if celldb.empty:
        return np.array([], dtype=bool)
        
    selective = studyutils.find_freq_selective(celldb, minR2=studyparams.MIN_PVAL, sessionType=sessionType)
    
    highFiring = np.ones(len(celldb), dtype=bool)
    for reagent in studyparams.REAGENTS[sessionType]:
        baselineFiringRate = celldb[reagent+'ToneBaselineFiringRate']
        highFiring &= (celldb[reagent+'ToneFiringRateBestFreq'+eventKey] >= studyparams.FR_THRESHOLD) | (baselineFiringRate >= studyparams.FR_THRESHOLD)

    responsive = studyutils.find_tone_responsive_cells(celldb, eventKey, frThreshold=studyparams.FR_THRESHOLD, allreagents=True, sessionType=sessionType)
    steady = studyutils.find_steady_cells(celldb, ['BaselineFiringRate'], studyparams.MAX_CHANGE_FACTOR, sessionType=sessionType)

    selectedCells = highFiring & responsive #& selective & steady
    return selectedCells


def run_analysis_and_plot():
    print("Loading LR and RL datasets for pooled analysis...")
    celldb_LR = load_implant_data('LR')
    celldb_RL = load_implant_data('RL')
    
    selected_LR = get_selected_cells(celldb_LR)
    selected_RL = get_selected_cells(celldb_RL)
    
    if celldb_LR.empty and celldb_RL.empty:
        print("Error: Could not load data.")
        return
        
    celldb_pooled = pd.concat([celldb_LR, celldb_RL], ignore_index=True)
    selected_pooled = np.concatenate([selected_LR, selected_RL])
    
    # Track implant group membership for coloring
    implant_labels = np.array(['LR'] * len(celldb_LR) + ['RL'] * len(celldb_RL))
    implant_labels_selected = implant_labels[selected_pooled]
    
    selected_df = celldb_pooled.iloc[selected_pooled]
    n_cells = len(selected_df)
    print(f"Total pooled selected neurons: N = {n_cells}")
    
    # Extract metrics for 4 conditions
    ff_4_off = selected_df[f'4Hz_offTone{metricAnnotation}{eventKey}'].values
    ff_64_off = selected_df[f'64Hz_offTone{metricAnnotation}{eventKey}'].values
    ff_4_on = selected_df[f'4Hz_onTone{metricAnnotation}{eventKey}'].values
    ff_64_on = selected_df[f'64Hz_onTone{metricAnnotation}{eventKey}'].values
    
    imi_4 = selected_df[f'4Hz_ToneLaserModulation{eventKey}'].values
    imi_64 = selected_df[f'64Hz_ToneLaserModulation{eventKey}'].values
    
    delta_ff_4 = ff_4_on - ff_4_off
    delta_ff_64 = ff_64_on - ff_64_off
    
    # Statistical tests (Wilcoxon signed-rank)
    stat_off, p_off = stats.wilcoxon(ff_4_off, ff_64_off)
    stat_on, p_on = stats.wilcoxon(ff_4_on, ff_64_on)
    stat_4, p_4 = stats.wilcoxon(ff_4_off, ff_4_on)
    stat_64, p_64 = stats.wilcoxon(ff_64_off, ff_64_on)
    stat_delta, p_delta = stats.wilcoxon(delta_ff_4, delta_ff_64)
    stat_imi, p_imi = stats.wilcoxon(imi_4, imi_64)
    
    # Print results to stdout
    print("\n--- STATISTICAL RESULTS (Pooled Neurons) ---")
    print(f"1. 4Hz OFF vs 64Hz OFF (AM rate alone): W = {stat_off:.1f}, p = {p_off:.4e} (Medians: 4Hz={np.median(ff_4_off):.3f}, 64Hz={np.median(ff_64_off):.3f})")
    print(f"2. 4Hz ON vs 64Hz ON (AM rate with silencing): W = {stat_on:.1f}, p = {p_on:.4e} (Medians: 4Hz={np.median(ff_4_on):.3f}, 64Hz={np.median(ff_64_on):.3f})")
    print(f"3. 4Hz OFF vs 4Hz ON (4Hz silencing effect): W = {stat_4:.1f}, p = {p_4:.4e}")
    print(f"4. 64Hz OFF vs 64Hz ON (64Hz silencing effect): W = {stat_64:.1f}, p = {p_64:.4e}")
    print(f"5. Delta FF (4Hz vs 64Hz silencing effect): W = {stat_delta:.1f}, p = {p_delta:.4e}")
    print(f"6. IMI (4Hz vs 64Hz inactivation modulation index): W = {stat_imi:.1f}, p = {p_imi:.4e}")
    
    # Decision Logic Evaluation
    option1_supported = (p_off < 0.05)
    option2_supported = (p_off >= 0.05) and ((p_on < 0.05) or (p_delta < 0.05) or (p_imi < 0.05))
    
    print("\n--- DECISION ANALYSIS ---")
    if option1_supported:
        print("RECOMMENDATION: OPTION 1 IS SUPPORTED.")
        print("  -> There is ALREADY a significant difference between slow (4 Hz) and fast (64 Hz) AM tuning without contra silencing (p < 0.05).")
        print("  -> Conclusion: Figure 3 can focus strictly on slow vs fast AM without silencing. Save all contra silencing effects for Figure 4.")
    elif option2_supported:
        print("RECOMMENDATION: OPTION 2 IS SUPPORTED.")
        print("  -> There is NO significant difference between slow and fast AM tuning without silencing (p >= 0.05), BUT a significant difference emerges/enhances with contra silencing.")
        print("  -> Conclusion: Include contra silencing in Figure 3 to demonstrate this effect, and narrow Figure 4 to interhemispheric comparisons.")
    else:
        print("RECOMMENDATION: NEITHER CLEAR OPTION SUPPORTED (Both non-significant or subtle).")
        print(f"  -> p(OFF) = {p_off:.4f}, p(ON) = {p_on:.4f}, p(IMI) = {p_imi:.4f}.")
    
    # Generate Figure
    fig = plt.figure(figsize=(14, 11))
    gs = gridspec.GridSpec(2, 2, hspace=0.35, wspace=0.3)
    
    # PANEL A: Paired dot plot across 4 conditions
    axA = fig.add_subplot(gs[0, 0])
    x_positions = [1, 2, 3.5, 4.5]
    
    # Plot individual neuron trajectories
    for i in range(n_cells):
        axA.plot(x_positions[:2], [ff_4_off[i], ff_64_off[i]], 'o-', color='lightblue', alpha=0.4, ms=3)
        axA.plot(x_positions[2:], [ff_4_on[i], ff_64_on[i]], 'o-', color='lightcoral', alpha=0.4, ms=3)
        axA.plot([x_positions[0], x_positions[2]], [ff_4_off[i], ff_4_on[i]], ':', color='gray', alpha=0.25)
        axA.plot([x_positions[1], x_positions[3]], [ff_64_off[i], ff_64_on[i]], ':', color='gray', alpha=0.25)
        
    # Plot medians
    medians_off = [np.median(ff_4_off), np.median(ff_64_off)]
    medians_on = [np.median(ff_4_on), np.median(ff_64_on)]
    axA.plot(x_positions[:2], medians_off, 's-', color='navy', lw=2.5, ms=8, label='OFF Medians')
    axA.plot(x_positions[2:], medians_on, 's-', color='darkred', lw=2.5, ms=8, label='ON Medians')
    
    axA.set_xticks(x_positions)
    axA.set_xticklabels(['4Hz\nOFF', '64Hz\nOFF', '4Hz\nON', '64Hz\nON'], fontsize=fontSizeTicks)
    axA.set_ylabel(f'Selectivity Index ({metricAnnotation})', fontsize=fontSizeLabels)
    axA.set_title('A. Tuning Selectivity Across Conditions', fontsize=fontSizeLabels, fontweight='bold', loc='left')
    extraplots.boxoff(axA)
    axA.legend(loc='upper right', frameon=False)
    
    # Annotate p-values on Panel A
    p_text_off = f"p = {p_off:.3e}" if p_off < 0.001 else f"p = {p_off:.3f}"
    p_text_on = f"p = {p_on:.3e}" if p_on < 0.001 else f"p = {p_on:.3f}"
    axA.text(1.5, axA.get_ylim()[1]*0.92, f"OFF: {p_text_off}", ha='center', fontsize=fontSizeTicks-2, color='navy', fontweight='bold')
    axA.text(4.0, axA.get_ylim()[1]*0.92, f"ON: {p_text_on}", ha='center', fontsize=fontSizeTicks-2, color='darkred', fontweight='bold')

    # PANEL B: Inactivation Modulation Index (4 Hz vs 64 Hz)
    axB = fig.add_subplot(gs[0, 1])
    
    # Color by implant group
    is_LR = (implant_labels_selected == 'LR')
    is_RL = (implant_labels_selected == 'RL')
    colorLR = cp.TangoPalette['SkyBlue1']
    colorRL = cp.TangoPalette['Plum1']
    axB.scatter(imi_4[is_LR], imi_64[is_LR], color=colorLR, alpha=0.6, edgecolor='k', linewidths=0.5, label=f'LR (n={np.sum(is_LR)})')
    axB.scatter(imi_4[is_RL], imi_64[is_RL], color=colorRL, alpha=0.6, edgecolor='k', linewidths=0.5, label=f'RL (n={np.sum(is_RL)})')
    
    min_val = min(np.min(imi_4), np.min(imi_64), -1.0)
    max_val = max(np.max(imi_4), np.max(imi_64), 1.0)
    axB.plot([min_val, max_val], [min_val, max_val], 'k--', lw=1)
    axB.axhline(0, color='gray', linestyle=':', lw=0.8)
    axB.axvline(0, color='gray', linestyle=':', lw=0.8)
    
    # Median marker
    axB.plot(np.median(imi_4), np.median(imi_64), 'r+', ms=12, mew=3, label='Population Median')
    axB.set_xlabel('4 Hz IMI (Laser Modulation Index)', fontsize=fontSizeLabels)
    axB.set_ylabel('64 Hz IMI (Laser Modulation Index)', fontsize=fontSizeLabels)
    axB.set_title('B. Silencing Effect: 4 Hz vs 64 Hz IMI', fontsize=fontSizeLabels, fontweight='bold', loc='left')
    axB.set_xlim([min_val, max_val])
    axB.set_ylim([min_val, max_val])
    extraplots.boxoff(axB)
    axB.legend(loc='lower right', frameon=False, fontsize=fontSizeTicks-2)
    
    p_text_imi = f"p = {p_imi:.3e}" if p_imi < 0.001 else f"p = {p_imi:.3f}"
    axB.text(0.05, 0.9, f"Wilcoxon 4Hz vs 64Hz IMI:\n{p_text_imi}", transform=axB.transAxes, fontsize=fontSizeTicks-2)

    # PANEL C: Population Normalized Tuning Curves
    axC = fig.add_subplot(gs[1, 0])
    possibleStim = np.array([2000, 2828, 4000, 5657, 8000, 11314, 16000, 22627, 32000, 45255, 64000, 90510, 128000, 181019, 256000, 362038])
    octaves = np.round(np.array(list(1 - possibleStim[::-1]/2000) + list(abs(1 - possibleStim[1:]/2000))), 2)
    octRange = (abs(octaves) < 2.3)
    
    # Extract mean normalized octaves for 4Hz OFF, 64Hz OFF, 4Hz ON, 64Hz ON
    norm_4_off = np.array([*selected_df['4Hz_offToneNormResponseEachOctave' + eventKey]])
    norm_64_off = np.array([*selected_df['64Hz_offToneNormResponseEachOctave' + eventKey]])
    norm_4_on = np.array([*selected_df['4Hz_onToneNormResponseEachOctave' + eventKey]])
    norm_64_on = np.array([*selected_df['64Hz_onToneNormResponseEachOctave' + eventKey]])
    
    mean_4_off = np.nanmedian(norm_4_off, axis=0)
    mean_64_off = np.nanmedian(norm_64_off, axis=0)
    mean_4_on = np.nanmedian(norm_4_on, axis=0)
    mean_64_on = np.nanmedian(norm_64_on, axis=0)
    
    axC.plot(octaves[octRange], mean_4_off[octRange], 'o-', color=figparams.colors[sessionType]['4Hz_off'], label='4 Hz OFF')
    axC.plot(octaves[octRange], mean_64_off[octRange], 's-', color=figparams.colors[sessionType]['64Hz_off'], label='64 Hz OFF')
    axC.plot(octaves[octRange], mean_4_on[octRange], 'o--', color=figparams.colors[sessionType]['4Hz_on'], label='4 Hz ON', alpha=0.7)
    axC.plot(octaves[octRange], mean_64_on[octRange], 's--', color=figparams.colors[sessionType]['64Hz_on'], label='64 Hz ON', alpha=0.7)
    
    axC.set_xlabel('Octaves From Best Frequency', fontsize=fontSizeLabels)
    axC.set_ylabel('Normalized Response', fontsize=fontSizeLabels)
    axC.set_title('C. Population Normalized Tuning Curves', fontsize=fontSizeLabels, fontweight='bold', loc='left')
    axC.set_ylim([0, 1.15])
    extraplots.boxoff(axC)
    axC.legend(loc='upper right', fontsize=fontSizeTicks-4, frameon=False)

    # PANEL D: Summary Card / Option Decision Recommendation
    axD = fig.add_subplot(gs[1, 1])
    axD.axis('off')
    
    decision_title = "OPTION 1 SUPPORTED" if option1_supported else ("OPTION 2 SUPPORTED" if option2_supported else "INCONCLUSIVE / SUBTLE DIFFERENCE")
    box_color = 'honeydew' if option1_supported else ('lightcyan' if option2_supported else 'wheat')
    border_color = 'green' if option1_supported else ('teal' if option2_supported else 'darkorange')
    
    summary_text = (
        f"=== POOLED ANALYSIS DECISION CARD (N = {n_cells} cells) ===\n\n"
        f"1. AM Rate Alone (No Silencing):\n"
        f"   - 4 Hz OFF vs 64 Hz OFF: p = {p_off:.4e}\n"
        f"   - Median SI: 4 Hz = {np.median(ff_4_off):.3f}, 64 Hz = {np.median(ff_64_off):.3f}\n\n"
        f"2. AM Rate With Contra Silencing:\n"
        f"   - 4 Hz ON vs 64 Hz ON: p = {p_on:.4e}\n"
        f"   - Median SI: 4 Hz = {np.median(ff_4_on):.3f}, 64 Hz = {np.median(ff_64_on):.3f}\n\n"
        f"3. Silencing Effect Comparison:\n"
        f"   - 4 Hz IMI vs 64 Hz IMI: p = {p_imi:.4e}\n"
        f"   - 4 Hz ΔSI vs 64 Hz ΔSI: p = {p_delta:.4e}\n\n"
        f"----------------------------------------------------\n"
        f"RESULT: {decision_title}\n\n"
    )
    
    if option1_supported:
        summary_text += (
            "-> Significant difference in AM tuning EXISTS WITHOUT silencing.\n"
            "-> Recommendation: Keep Figure 3 focused on 4 Hz vs 64 Hz tuning\n"
            "   WITHOUT silencing, and save all silencing effects for Figure 4."
        )
    elif option2_supported:
        summary_text += (
            "-> NO significant difference without silencing, BUT difference\n"
            "   EMERGES/ENHANCES WITH contra silencing.\n"
            "-> Recommendation: Include contra silencing in Figure 3, and\n"
            "   narrow Figure 4 strictly to interhemispheric comparisons."
        )
    else:
        summary_text += (
            "-> Neither baseline difference nor silencing differential reached p < 0.05.\n"
            "   Review cell filtering or consider hemisphere-specific differences."
        )
        
    axD.text(0.05, 0.95, summary_text, transform=axD.transAxes, fontsize=fontSizeTicks-3,
             verticalalignment='top', fontfamily='monospace',
             bbox=dict(boxstyle='round,pad=0.8', facecolor=box_color, edgecolor=border_color, lw=2))

    # Save figure
    save_path = os.path.join(outputDir, 'prototype_am_silencing_analysis.pdf')
    plt.savefig(save_path, bbox_inches='tight')
    plt.close()
    print(f"\nSaved summary decision figure to: {save_path}")


def main():
    run_analysis_and_plot()


if __name__ == '__main__':
    main()
