# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Evan Vickers' two-photon auditory cortex analysis scripts, a subdirectory of the Jaramillo-lab `jaratest` repo (the git root is `..`). There is no package, build, linter, or test suite. Each `.py` file is a standalone argparse CLI script run from the lab Python environment, where `jaratoolbox`, `suite2p` (Cellpose), and `torch` are already set up. There is no `requirements.txt`.

`README.md` is the authoritative user guide: it has the current-script table, full CLI examples, output layouts, and analysis conventions. Read it before changing a workflow. When you add a new script version, update the README's "Recommended current scripts" table and its "Versioning" section.

## Running and checking

```bash
# Every batch script supports --dry-run (session discovery only; no imaging data is loaded)
python sound_tuning_area_analysis_v13.py imag039 --area A1 --dates 20260729 20260730 --dry-run

# The only automated check used here is syntax compilation (the change notes say so)
python -m py_compile <script>.py
```

Real runs need the lab data mounts (`settings.INFO2P_PATH`, `settings.TWOPHOTON_PATH`, behavior files), and they are slow: response tests default to 20000 permutations (4096 for multistim). When validating a change, prefer `--dry-run`, `--n-permutations`, or `--skip-trial-reduction`, or smoke-test the helper functions on synthetic data. That is how earlier changes were validated.

## Versioning model (important)

- Scripts are **copied to a new `_vN` file** rather than edited in place. Old versions are kept so past results can be reproduced. Don't modify an old version unless you're asked to; make changes in the current version, or in a new version if the user wants one. The current versions are listed in `README.md`.
- Each version is **self-contained**. Helpers (info2p loading, Cellpose GREEN/YELLOW classification, FDR, dF/F, plotting) are duplicated across scripts instead of shared. A fix in one script usually needs to be applied by hand to its siblings. The one exception: `natural_sound_response_analysis_v2.py` imports `am_tuning_area_analysis_v9.py` as a module, on purpose, so that the classification, alignment, FDR, and dF/F conventions stay in sync. Renaming or breaking v9 breaks it.
- Output directories are **per mouse and date, then analysis**: `<TEMP_OUTPUT_PATH>/evan/<subject>/<date_tag>/<analysis>/[<area>/]` (for example `/var/tmp/evan/imag039/20261029/sound_tuning_multistim_fov_analysis/A1/`; `quick_bf_check/<session>/`; `posthoc_figures/` next to the analyses). The user periodically moves whole `<subject>/<date>/` folders to the processed folders on the Expansion drive. Older script versions still write the old `evan/<analysis>/<subject>/...` layout; new scripts must use the new one. Output directories are **not versioned**. Running a different version overwrites the previous outputs in the same place. Trial-archive filenames and the `schema_version` field (for example `multistim_v2`, `_trial_response_archive_v13.npz`) are what downstream scripts check for compatibility.
- `*_changes.txt` / `CHANGES_v*.txt` files record what changed per version. Newer drafts sometimes arrive as downloaded zip folders, such as `sound_tuning_NEW_analysis_2026*/` (the original multistim v3 drop). Before using a script from one of these folders, copy it to the top level and add it to the README.

## Automatic planner

`sound_tuning_auto_analysis_v1.py SUBJECT --dates ... [--dry-run]` reads info2p plus each behavior file and decides what to run: the level series (+ both posthoc BF scripts, `--fov-order` = FOV# ascending) for FOVs with ≥ 2 pure-tone levels, multistim v6 for FOVs with any non-pure-tone block (the dual-F0 branch when an FOV has two chord F0s), and stages 2/3 only with a red channel (stage 3 also needs ≥ 2 areas). It imports block detection (`inspect_behavior_session`, `parse_session_filter`, ...) from `sound_tuning_multistim_fov_analysis_v6.py` on purpose (second deliberate cross-script import). Renaming those functions breaks it. When a new sound type is added, add it to v6's `STIM_TYPE_BLOCK` and to the planner. The planner still runs multistim v6, not v7/v8 (moving it would be a planner v2), so it skips AM / fading noise sessions.

## Experiment day (quick BF check)

During an experiment the user wants speed. The steps are in `EXPERIMENT_DAY_quick_bf_steps.txt` (README "Experiment-day steps"):
1. raw `.sbx`/`.mat` to `TWOPHOTON_RAW_PATH/SUBJ/DATE/`;
2. an info2p entry with `'pmt'` (required by `jaratoolbox/scripts/twophoton_preprocess.py`). Draft it for the user to paste; don't edit their info2p without approval;
3. `twophoton_preprocess.py SUBJ DATE SID` (single session → `TWOPHOTON_PATH/SUBJ_processed/DATE/SID/`, no split), then copy the raw `.mat` into `SID/`;
4. `quick_bf_check_v1.py SUBJ DATE SID`.

The later concatenated run + `twophoton_split.py` overwrites `SID/`, as intended. For that full run: pass `--settings s2p_settings_evan.py`, stop after preprocessing so the user can curate in the Suite2p GUI, rename the quick-check `SID/suite2p/` aside first (the split leaves its stale `redcell.npy` etc.), and copy every session's `.mat` into `SID/` yourself (the split doesn't).

## Current multistim pipeline (v8 / v7 / v7)

1. `sound_tuning_multistim_fov_analysis_v8.py`: run once per area.
2. `sound_tuning_multistim_area_layer_green_yellow_analysis_v7.py`
3. `sound_tuning_multistim_cross_area_cellclass_analysis_v7.py`

Stage 1 v8 (`CHANGES_multistim_v8.txt`) = v7 + the last two `sound_tuning.py` stim types + short-imaging tolerance. Things to know:
- **New blocks:** `am_noise` (`am_`; condition = AM rate; index `am_lifetime_sparseness`) and `fading_noise` (`fade_`; condition = index in `FADE_DIRECTIONS`; index `fade_in_vs_fade_out_selectivity`, same as v13's). Every `current_stim_type` of tkparadigms `sound_tuning.py` now has a block.
- **Short imaging:** `align_imaging_events_to_behavior` drops up to `MAX_MISSING_TRAILING_TRIALS` (15) trailing behavior trials when imaging stopped early; `analyze_block` truncates `cond_trial` / `sound_dur` to `diag["n_behavior_trials_used"]`. A missing event in the middle still fails the timing QC.
- **Stray leading TTL:** `get_event_onset()` takes even-indexed Scanbox events as onsets, so one stray event before the first trial turns every onset into a sound offset, and the interval QC can't see it for fixed-duration sounds. `fix_leading_stray_ttl()` (called in `analyze_block`) drops it when the within-pair gaps are longer than the between-pair gaps (imag039 20261029: sessions 011 and 015). Older scripts and `quick_bf_check_v1.py` lack this check.
- **Seeds:** v7 blocks keep v7 seeds (`seed + 1009*k`, k over `V7_BLOCKS` only); new blocks use `seed + 104729*j`. Keep this when adding blocks.
- **Duplicate block types per FOV** still raise; exclude reruns (e.g. imag039 20261029 AM session 005 → 007).
- **Stage 2/3 v7** know all 8 blocks. Each has its own copies of the block tables (`SELECTIVITY_SPEC`, `METRICS`, `PREF(ERENCE)`, `CONDITION_PATTERNS`, `condition_axis`); a new stage-1 block needs entries in both, and in stage 3's `block_metrics_from_curve` (must equal stage 1's `_block_specific_metrics`; the synthetic check is in CHANGES_multistim_v8.txt). Only blocks with data in a subset are analyzed (`blocks_present`), and `block_data_cells` is kept.

Stage 1 v7 (`CHANGES_multistim_v7.txt`) keeps v6's statistics, columns and archive schema and adds per-cell notes. Things to know:
- **Panel notes:** every `individual_tuning_pages` panel and cell-report tuning panel shows the cell's BF at each pure-tone level (`_cell_bf_note`; "n.s." = not BF-eligible), the BF offset from the block's center / chord F0 (`_block_center`), and the SI (`_cell_selectivity_note`). So `analyze_block` no longer draws the tuning pages. It returns their inputs in `meta["_tuning_pages"]`, and `merge_fov_blocks` draws them after the merge, then pops the key before the manifest is saved.
- **Other pure-tone levels:** `split_pure_tone_levels` (replaces `keep_one_pure_tone_level`) keeps the other levels. They are analyzed into `pure_tones_other_levels/<N>dB/` and merged as `pure_<N>dB_*` columns, with seeds `seed + 7919*(k+1)` so the main blocks' seeds are unchanged.
- **BF eligibility:** `pure_bf_eligible` = responsive & response at BF > 0 & q at BF < 0.05, as in the level-series branch and `quick_bf_check_v1.py`.
- **Across-FOV tuning:** `posthoc_figures/multistim_tuning_across_fovs.py <run folder>` overlays each frequency-centered block (chord, FM range, band noise, noise pair) across the FOVs of one run folder into `across_FOV_tuning/`. It reads `fov_outputs/*/` only, so it works after separate per-FOV runs.
- **Output folder:** it is per subject/area/dates, so separate per-FOV runs on one day share `combined/`, and the last run wins. A run including an FOV that has only a different pure-tone level can make the "most FOVs" rule pick that level for every FOV. Run FOVs separately, or pass `--pure-tone-level`.

Stage 1 v6 (`CHANGES_multistim_v6_levels_v2_auto_v1.txt`) adds the blocks `fm_range` (`fmr_`), `band_noise` (`bn_`), and `noise_pair` (`np_`; condition code = 10 × order index + gap, `NOISEPAIR_ORDERS`). Things to know:
- **Block type comes from the behavior file** (`current_stim_type` → `STIM_TYPE_BLOCK`), not the sessionLabel. Sessions without a behavior file are skipped. With a pure-tone level series in an FOV, one level becomes the `pure_tones` block (`--pure-tone-level`; 65 dB on imag041 20261015).
- **Real sound durations:** fm_range and noise_pair sounds are not `stim_duration` long (that's the GUI value). `_trial_sound_duration()` supplies the real length for the alignment QC, which fails with the GUI value.
- **Response window per block** (`BLOCK_RESPONSE_RANGE`): 0–1.4 s for fm_range and noise_pair, 0–1 s otherwise; `*_win0to1` versions of their indices are the sensitivity check.
- **No red channel** handled as in the level-series branch (`RED_RECORDED`, `plot_groups()`).
- Stage 2/3 v6 still know only pure/chord/FM; the new blocks have no stage 2/3 yet (none were needed: 20261015 has no red channel and one area).

The previous version (v4/v5/v5, see `CHANGES_selectivity_annotation_update.txt`) added the selectivity-figure layout and per-cell selectivity labels. Its statistics, output tables and archive format are unchanged in this version. Things to know:
- **Equation placement:** `_selectivity_equation_box(ax, block, fontsize)` calls `ax.axis("off")` and draws the equation directly under the last text already in that axes (`ax.texts[-1]`), or centred if there is none. Always pass it the blank **side panel** after drawing the statistics text there (stages 1/2: `axeq.text(...)` then the box; stage 3: `draw_stats(axs, ...)` then the box). Never pass a data axis.
- **Per-cell labels:** stage 1 prints each cell's selectivity index (`SELECTIVITY_SPEC[block]["metric"]`, formatted by `_format_cell_selectivity`) on the `individual_tuning_pages` panels and the `cell_reports` tuning panels.
- **Fixes in this version:** stage 2 FM significance asterisks are placed at the signed-log FM positions, and kHz tick labels use 3 significant figures.

History worth keeping:
- The downloaded v3 stage 2/3 scripts were built from v2, not v2b, and had lost the v2b fixes. The committed v4 restored them, and v5 keeps them. The fixes are:
  - the `block_data_cells()` filter. Cells from FOVs that never recorded a sound block have all-NaN columns for it, and the filter excludes them from that block's `all_cells` plots, rasters, statistics and responsive-cell subsets;
  - the cross-area pandas fragmentation fix (`allc.copy()` / `allc.assign(...)`).
- For the next version, start from the current scripts and keep `block_data_cells`, including in any new `all_cells` branch.
- Don't use older multistim versions for new analyses.

## Alternate branch: dual-F0 chords (experimental)

`sound_tuning_multistim_dualF0_{fov_analysis,area_layer_green_yellow_analysis,cross_area_cellclass_analysis}_v1.py` is an **alternate branch** built from the main v4/v5/v5 scripts (with the v5/v6/v6 figure-layout changes applied). Its results are provisional until the user has reviewed them. Don't promote it into the main pipeline or the README's recommended list unless asked. README section 3b has the details. Things to keep in mind when editing it:
- **Chord blocks:** chord sessions are split by the `chord3t_F0` in their behavior file into `chord_lowF0` / `chord_highF0` (prefixes `chordlo_` / `chordhi_`). `BLOCK_LABEL` for the chord blocks is filled in at runtime from the F0s.
- **Combined index function:** `dualf0_combined_indices()` computes the combined indices from the per-condition response columns. It exists in **both** stage 1 and stage 3 (stage 3 uses it for trial reduction), and the two copies must stay identical.
- **Two indices, tested separately:** `chord_matched_harmonic_selectivity` is the primary index and `chord_bfresid_harmonic_selectivity` the sensitivity index. They're tested separately, not as one Holm family.
- **Output folders:** they are `sound_tuning_multistim_dualF0_*`, separate from the main pipeline.
- **Same figure layout as main v5/v6/v6:** the equation sits under the statistics in one side panel, FM asterisks are at the signed-log positions, and kHz ticks use 3 significant figures.

## Alternate branch: pure-tone level series (tonotopic mapping)

`sound_tuning_pure_tone_levels_fov_analysis_v2.py` (README section 3c; v2 = v1 + `--sessions` and skipping sessions without behavior) handles days with several `pure_tones_<N>dB` sessions per FOV. The scientific goal is a **tonotopic map built from all levels**: thresholds vary along A1 (e.g. the low-frequency pole may need louder tones), so level is used to recruit cells, and each cell gets a threshold and CF. BF shifts across levels are a secondary check on whether combining levels is safe. Things to know:
- **Scripts:** single stage only (no stage 2/3). Report figures come from `posthoc_figures/bf_level_figures.py` (BF histograms FOV × level, example cells across levels) and `posthoc_figures/bf_level_tonotopy.py` (threshold, CF, center frequency at threshold + 10 / + 20 dB, recruitment, threshold vs CF, ROI maps). Both read stage-1 outputs only; the tonotopy script also reads `suite2p_reference_dir` from each `fov_manifest.json` to load `ops.npy` / `stat.npy`.
- **Column naming:** built from the dual-F0 stage 1's pure-tone parts (helpers copied). Per-level columns are `pure_<N>dB_*`. `level_view()` renames one level back to `pure_*` so the earlier BF functions (`save_combined_bf_outputs`, `plot_bf_across_fovs`) run once per level.
- **No red channel** (`nchannels = 1`): `classify_fov_cells` skips Cellpose, labels every cell GREEN (meaning unclassified) and sets `red_channel_recorded = False`. If no FOV has a red channel, `main()` reduces the module-level `CELL_GROUPS` to `("all",)` and skips GREEN-vs-YELLOW outputs, so figure layouts must size from `len(CELL_GROUPS)`, not a hard-coded 3.
- **Per-cell BF-shift test:** use the centroid permutation version. The argmax version is very conservative. Range-edge cells can show real centroid shifts from truncation.
- **Pilot:** imag041 20261008 is a sparse pilot (few ROIs in the concatenated Suite2p runs; FOV 4 at 75 dB only). The user is collecting new data with all 4 levels in ≥ 3 FOVs along the tonotopic axis. Don't draw conclusions from the pilot.

## Architecture: three-stage pipelines

Every workflow (`sound_tuning`, `am_tuning`, multistim `sound_tuning`, natural sound) follows the same pattern:

1. **Per-area / per-session stage** (`*_area_analysis_vN`, `*_multistim_fov_analysis_vN`, `natural_sound_response_analysis_vN`): loads `settings.INFO2P_PATH/<subject>_info2p.py` dynamically via `importlib` and filters its `sessions` list by paradigm, area, and date. It then loads Suite2p output and behavior, checks imaging/behavior event alignment, classifies ROIs as GREEN/YELLOW with `suite2p.detection.chan2detect.cellpose_overlap` against `meanImg_chan2`, and computes responses and FDR responsiveness. It writes per-session outputs, `combined/` CSVs, `run_manifest.json`, and `.npz` trial-response archives under `settings.TEMP_OUTPUT_PATH/evan/<script_family>/...`.
2. **GREEN vs YELLOW within area × layer** (`*_area_layer_green_yellow_analysis_vN`): reads the stage-1 CSVs from those hard-coded TEMP_OUTPUT_PATH locations. It does not recompute anything from raw data.
3. **Cross-area** (`*_cross_area_cellclass_analysis_vN`): compares A1/AAF/A2 within each cell class. For significant YELLOW results, it reloads the stage-1 trial archives (paths are stored in the CSVs, for example `trial_response_archive_path`) and runs trial-reduction robustness at 100/75/50/25% of trials.

The stage 2 and 3 scripts depend on the exact stage-1 output paths, column names, and archive schema. If you change any of these in stage 1, update the downstream scripts (and bump versions consistently). After a stage-1 schema change, stage 1 must be rerun before stages 2 and 3.

`twophoton_sound_tuning_cli.py` and `twophoton_green_red_colocalization_cli.py` are older single-session tools. They default to writing in `/tmp` and use a different red-cell classification (`redcell.npy`/GMM/percentile), not the Cellpose-overlap GREEN/YELLOW classification.

## Analysis conventions to preserve

(Full details are in the README.)
- Canonical area: `brainArea` containing `A1` → A1; `AAF` → AAF; `A2` or `AuV` → A2.
- Layers: L2/3 = 100 ≤ depth < 300 µm; L4/5 = 300 ≤ depth ≤ 600 µm.
- Cellpose/overlap parameters: IoU 0.15, cellprob −0.5, flow 0.5, diameter = median functional ROI diameter.
- The statistical replicate is the **session** (sound_tuning/am_tuning) or the **FOV** (multistim, where the unique key is subject + date + integer `FOV#` from info2p). Pooled-cell statistics are labeled exploratory only.
- Multistim cross-area with exactly two areas uses Mann-Whitney U with Cliff's delta, not Kruskal-Wallis. With three or more areas it uses KW, then pairwise MWU with Holm correction.
- Primary responsiveness uses `jaratoolbox` `dff=True`. Alternate dF/F definitions are sensitivity analyses only. The response scalar is mean(0–1 s) − mean(−1–0 s).
- `am_tuning` modes `tuningFreq` and `tuningAM` are never pooled. Frequency, AM-rate, and FM axes use log2 spacing.
- Outputs go under `settings.TEMP_OUTPUT_PATH/evan/`, not directly in `/tmp`.
