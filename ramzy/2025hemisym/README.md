# Scripts for generating 2025hemisym figures

This folder contains the analysis pipeline for the 2025hemisym study. Mice were recorded in auditory cortex (AC) with
Neuropixels while the contralateral AC was optogenetically silenced. Each trial played a pure tone that was
amplitude-modulated (AM) at a slow (4 Hz) or fast (64 Hz) rate, with the laser either on or off.

* **Implant groups:** `LR` (inactivate left, record right: poni001, poni008, poni009) and `RL` (inactivate right,
  record left: poni005, poni007).
* **Session types:** `optoTuningAMtone` (AM tones ± laser, the main dataset), `optoShamAMtone` (sham-laser control),
  and `optoTuningFreq` (unmodulated pure tones ± laser).

## Before you start

All paths come from `jaratoolbox.settings`, so set these up first:

| Setting | Used for |
|---|---|
| `settings.INFOREC_PATH` | `<subject>_inforec.py` files listing each subject's sessions, probe depths and session types |
| `settings.EPHYS_NEUROPIX_PATH` | Spike-sorted Neuropixels data: `<subject>/<date>_<time>_processed_multi/` (needs `info/settings.xml` for the probe map) |
| behavior data path | Behavior `.h5` files for each session (`currentFreq`, `currentMod`, `laserTrial`), loaded through `ephyscore.Cell` |
| `settings.DATABASE_PATH` | Cell databases are read from and written to `<DATABASE_PATH>/2025hemisym/` |
| `settings.FIGURES_DATA_PATH` | Figures are written to `<FIGURES_DATA_PATH>/2025hemisym/` |

Each recording session must already be **spike-sorted with the jaratoolbox multisession pipeline** (the
`*_processed_multi` folders), and listed in the subject's inforec file.

Which subjects, dates and probe depths go into the analysis is set in [studyparams.py](./studyparams.py)
(`SESSION_DATES_EACH_SUBJECT`, `SHAM_DATES_EACH_SUBJECT`, `PDEPTH_EACH_SUBJECT`, `SUBJECTS_EACH_IMPLANT`). Cells from other
dates or depths are dropped when the databases are loaded. Two global switches there change the file names everywhere:

* `BLNORM = True` uses baseline-normalized firing rates and adds `_norm` to database names.
* `TEST = True` adds `_test` to the database name written by `database_laser_analysis.py`.

## Pipeline overview

```
raw data (spike-sorted ephys + behavior + inforec)
   │
   ▼
1. database_laser_analysis.py <subject> [sessionTypes]       (once per subject)
   └─► celldb_<subject>_laser_freqtuning.h5   /   celldb_<subject>_sham_freqtuning.h5
   │
   ├─► 2. figure_sessions_comparison.py <sessionType> <eventKey>
   │      └─► celldb_<implant>_<sessionType>_freqtuning.h5  +  session comparison figures
   │             │
   │             └─► AMtone_decoder_analysis.py
   │
   ├─► prototype_figures.py            (paper figures 1–4)
   ├─► prototype_figures_robust.py     (robust/hierarchical statistics)
   ├─► poster_figures.py               (poster figures; also needs graphics/*.svg)
   └─► prototype_am_silencing_analysis.py

am_example_figures.py   (no data: draws the AM stimulus cartoons in graphics/)
```

The laser linear fits (laser-on vs laser-off tuning curves) are cached in `<DATABASE_PATH>/2025hemisym/laserfit_cache/`.
The cache is shared by `figure_sessions_comparison.py`, `prototype_figures.py` and `poster_figures.py`. It is rebuilt
automatically when the data or fit settings change, or when `RECALCULATE_LASER_FITS = True`.

---

## 1. Building the cell databases

### [database_laser_analysis.py](./database_laser_analysis.py)

Builds the per-subject cell database and computes the tuning metrics for each cell: firing rate at each frequency,
Gaussian fits, Fano factor, discriminability, laser responses, and so on. The metrics are computed for every condition
(`4Hz_off`, `4Hz_on`, `64Hz_off`, `64Hz_on`, or `0Hz_off/on` for `optoTuningFreq`) and every time window in
`studyparams.EVENT_KEYS` (Evoked, Onset, Interim, Sustained, Offset).

```
$ python database_laser_analysis.py <subject> [sessionType1,sessionType2,...]
$ python database_laser_analysis.py poni001 optoTuningAMtone,optoTuningFreq   # experimental sessions
$ python database_laser_analysis.py poni001 optoShamAMtone                    # sham sessions
```

If no session types are given, it runs `optoTuningAMtone,optoTuningFreq,optoShamAMtone`.

* **Inputs:** `<INFOREC_PATH>/<subject>_inforec.py`, plus the spike-sorted ephys and behavior data for every session it
  lists. Cell depths are computed from the probe map in `<subject>/<date>_<time>_processed_multi/info/settings.xml`.
* **Prerequisites:** spike sorting (multisession). Nothing else in this folder.
* **Output:** `<DATABASE_PATH>/2025hemisym/celldb_<subject>_laser_freqtuning.h5`, or `celldb_<subject>_sham_freqtuning.h5`
  if `optoShamAMtone` is one of the session types (see the note below). The database has one row per cell with columns
  named like `<mod>Hz_<laser>Tone<Metric><EventKey>`, e.g. `64Hz_onToneFanoFactorEvoked`, plus `celldepth`.
* **Run time:** about 5–10 minutes per subject (parallelized with joblib).

> **Note:** the output is renamed from `laser` to `sham` whenever `optoShamAMtone` is in the session list, and this
> includes the default run with no session types. To get `celldb_<subject>_laser_freqtuning.h5`, give the experimental
> session types explicitly, as in the first example above. Then run the sham sessions separately.

---

## 2. Summary figures and implant-level databases

### [figure_sessions_comparison.py](./figure_sessions_comparison.py)

Pools the subjects of each implant group, selects responsive, steady cells with a significant laser fit, and plots how
frequency tuning changes from laser off to laser on. It also saves the pooled, augmented database for each implant group.

```
$ python figure_sessions_comparison.py <sessionType> <eventKey> [loadDB]
$ python figure_sessions_comparison.py optoTuningAMtone Evoked
$ python figure_sessions_comparison.py optoTuningAMtone BTR      # use each cell's "best" time range (by Fano factor)
$ python figure_sessions_comparison.py optoShamAMtone Evoked     # sham sessions
$ python figure_sessions_comparison.py optoTuningFreq Evoked     # unmodulated pure tones
```

Add any third argument (e.g. `1`) to load the implant-level database saved by an earlier run instead of rebuilding it
from the per-subject files.

* **Inputs:**
  * `celldb_<subject>_laser_freqtuning.h5` for every subject in `SUBJECTS_EACH_IMPLANT`, or
    `celldb_<subject>_sham_freqtuning.h5` for `optoShamAMtone`.
  * The `settings.xml` probe maps, used for cell depths.
  * The raw ephys and behavior data, but only if `plotCellReports = True`.
* **Prerequisites:** `database_laser_analysis.py` for all five subjects. For the `loadDB` mode, a previous run of this
  script.
* **Outputs:**
  * **Figures**, saved as PDFs in `<FIGURES_DATA_PATH>/2025hemisym/session_comparisons/` (with a `_sham` suffix for sham
    sessions, or in `session_norm_comparisons` when `BLNORM`):
    * `plots_<eventKey>_compare_<sessionType>.pdf`: the summary figure.
    * `..._barplots.pdf`: between-group bar charts. These are made for AM sessions only, when `BAR_CHARTS = True`.
    * `..._LaserModulation_FanoFactor.pdf`.
    * Per-cell report pages in `<eventKey>_<implant>_selectedCells/`, when `plotCellReports = True`.
  * **Databases**, saved as `<DATABASE_PATH>/2025hemisym/celldb_LR_<sessionType>_freqtuning.h5` and
    `celldb_RL_<sessionType>_freqtuning.h5`. They contain the per-subject databases, filtered to the study's dates and
    depths, plus the best-time-range (`BTR`) columns, the extra tuning metrics and the laser linear-fit columns.
  * **Cache**, in `laserfit_cache/*.pkl`.
* **Switches:** these are set at the top of the file: `plotCellReports`, `BAR_CHARTS`, `metricAnnotation`,
  `RECALCULATE_LASER_FITS`, `RECALCULATE_TUNING_METRICS`.

---

## 3. Paper, poster and exploratory figures

These scripts all read the **per-subject** databases directly, using their own `load_implant_data(implant)` function.
They do not depend on `figure_sessions_comparison.py`. All of them also read the `settings.xml` probe maps to compute
cell depths.

### [prototype_figures.py](./prototype_figures.py)

Generates the four main paper figures (prototype versions), along with supplementary figures and a statistics table.

```
$ python prototype_figures.py
```

It runs for `optoTuningAMtone` and `optoShamAMtone`. Importing the module, as `explore.py` does, does not regenerate
the figures.

* **Inputs:**
  * `celldb_<subject>_laser_freqtuning.h5` and `celldb_<subject>_sham_freqtuning.h5` for all subjects. If one of the
    two is missing, it falls back to the other.
  * The raw ephys and behavior data, used for the example-cell rasters, PSTHs and trial counts.
* **Prerequisites:** `database_laser_analysis.py` for all subjects, run for both the experimental and the sham sessions.
* **Outputs:** saved in `<FIGURES_DATA_PATH>/2025hemisym/paper_prototypes/<sessionType>/`:
  * `figure1_prototype.pdf` … `figure4_prototype.pdf`, with `.svg` copies.
  * `figure_statistics.csv` and `tuning_frequency_tests.csv`.
  * An `extras/` folder with the per-hemisphere versions, supplementary figure 1, waveform features and the laser
    linear-fit figure.
  * For `optoTuningAMtone`, the main figure PDFs are also copied to `paper_prototypes/`.

### [prototype_figures_robust.py](./prototype_figures_robust.py)

A copy of `prototype_figures.py` whose entry point runs a more conservative analysis instead:

* cell selection uses laser-off data only (`responsive` and `highFiring`);
* tuning gain and offset are noise-corrected;
* laser effects are compared against the sham sessions;
* statistics use a hierarchical (mouse/session/cell) bootstrap.

```
$ python prototype_figures_robust.py
```

* **Inputs:** the per-subject laser and sham databases. The robust analysis itself needs only database columns, not raw
  data. Note that the laser fits computed while loading are **not** cached here, so loading is slower.
* **Prerequisites:** `database_laser_analysis.py` for all subjects, run for both the experimental and the sham sessions.
* **Outputs:** saved in `<FIGURES_DATA_PATH>/2025hemisym/paper_prototypes/robust/`:
  * `robust_cell_metrics.csv`: one row per selected cell, for each group and condition.
  * `robust_statistics.csv`: estimates, bootstrap CIs, p-values and Holm-corrected p-values.
  * `figure_robust_analysis.pdf`.

### [poster_figures.py](./poster_figures.py)

Generates the poster versions of the four main figures, with poster-sized text and layout. The script is
self-contained and does not import `prototype_figures.py`.

```
$ python poster_figures.py
```

It uses `optoTuningAMtone` only.

* **Inputs:**
  * The per-subject laser databases.
  * The raw ephys and behavior data, used for the example-cell rasters and trial counts.
  * The setup cartoons in [graphics/](./graphics): `laser_fast_ephys_{LR,RL}.svg`, `tempo_ephys_{LR,RL}.svg` and
    `laser_tempo_ephys_{LR,RL}.svg`.
* **Prerequisites:** `database_laser_analysis.py` for all subjects. If the AM cartoons are used,
  `am_example_figures.py` must have been run first.
* **Outputs:** saved in `<FIGURES_DATA_PATH>/2025hemisym/paper_prototypes/poster/`:
  * `figure{1,2,3,4}_poster.{pdf,svg}`, `figure3_poster_alt`, `figure{2,3}_poster_arrows` and
    `methods_linear_fit_example`.
  * `panels/`, with each lettered panel as its own SVG.
  * `equations/`, with the equations as SVGs.
  * `figure_statistics.csv`.

### [prototype_am_silencing_analysis.py](./prototype_am_silencing_analysis.py)

An exploratory analysis to help decide what Figures 3 and 4 should show. It pools the LR and RL cells and compares
frequency selectivity (Fano factor) for slow vs fast AM, with and without contralateral silencing.

```
$ python prototype_am_silencing_analysis.py
```

* **Inputs:** `celldb_<subject>_laser_freqtuning.h5` for all subjects, and the `settings.xml` probe maps.
* **Prerequisites:** `database_laser_analysis.py`.
* **Output:** `<FIGURES_DATA_PATH>/2025hemisym/paper_prototypes/prototype_am_silencing_analysis.pdf`.

### [AMtone_decoder_analysis.py](./AMtone_decoder_analysis.py)

An exploratory analysis that decodes tone frequency from population spike counts, using PCA followed by multinomial
logistic regression with 5-fold cross-validation. It decodes separately for each condition (slow/fast AM, laser
off/on) and each implant group.

```
$ python AMtone_decoder_analysis.py      # or run interactively (e.g. %run in IPython)
```

* **Inputs:**
  * `celldb_{LR,RL}_optoTuningAMtone_freqtuning.h5`, the implant-level databases.
  * The raw ephys and behavior data for every session in `SESSION_DATES_EACH_SITE`, loaded with
    `ephyscore.CellEnsemble`.
* **Prerequisites:** `database_laser_analysis.py`, then `figure_sessions_comparison.py optoTuningAMtone Evoked`.
* **Output:** nothing is saved. The results are kept in memory in `outputsEachImplant[implant][condition]`, so run it
  interactively to inspect them.

### [explore.py](./explore.py)

A scratch script that imports the data-loading part of `prototype_figures.py` and prints how many cells are loaded and
selected for each implant group. It contains a hard-coded path (`~/research/jaralab/scripts/2025hemisym`) that has to
be changed before it will run here. It needs the same inputs as `prototype_figures.py`.

### [am_example_figures.py](./am_example_figures.py)

Draws the 4 Hz and 64 Hz AM waveform cartoons used on the poster.

```
$ python am_example_figures.py
```

* **Inputs:** none.
* **Outputs:** `graphics/am_4Hz.svg` and `graphics/am_64Hz.svg`, in this folder.

---

## Shared modules (not run directly)

* [studyparams.py](./studyparams.py): subjects, implant groups, session dates and depths, conditions ("reagents"), time
  windows, metric names and cell-selection thresholds.
* [studyutils.py](./studyutils.py): the per-cell feature extraction used by `database_laser_analysis.py`
  (`process_cell`, `process_database_parallel`), cell-selection functions (`find_tone_responsive_cells`,
  `find_steady_cells`, …), laser linear fits and their cache, extra tuning metrics, and cell depths.
* [figparams.py](./figparams.py): fonts, figure sizes and colors for each condition.




# Histological validation of implant targets

## L -> R
![poni001](./histology/poni001_montage.jpg)
![poni008](./histology/poni008_montage.jpg)
![poni009](./histology/poni009_montage.jpg)

## R -> L
![poni005](./histology/poni005_montage.jpg)
![poni007](./histology/poni007_montage.jpg)
