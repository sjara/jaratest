# Two-photon preprocessing: from raw recording to analysis-ready folders

How Evan's imaging data are preprocessed, from the raw Scanbox files to per-session Suite2p folders that the analysis scripts can read. Follow the steps in order. Commands use placeholders:

- `SUBJ`: the subject, e.g. `imag045`
- `DATE`: the recording date, `YYYYMMDD`, e.g. `20261217`
- `SID`: a 3-digit session number, e.g. `001`
- `SIDS`: dash-separated session numbers for one FOV, e.g. `001-002-003-004-005-006-007`

Analysis (multistim stage 1 and later) starts after step 9; see `README.md` section 3.

## 0. One-time setup

**Python environment.** Run every command in Evan's virtualenv:

```bash
source ~/.virtualenvs/suite2p2026/bin/activate
```

It has `jaratoolbox`, `suite2p` (with Cellpose) and `torch` installed.

**Repositories.**

| Repository | Folder | What it provides |
|---|---|---|
| `jaratoolbox` | `~/src/jaratoolbox` | `scripts/twophoton_preprocess.py`, `scripts/twophoton_split.py` |
| `jarainfo` | `~/src/jarainfo` | `info2p/SUBJ_info2p.py`: one entry per imaging session |
| `jaratest` | `~/src/jaratest/evan` | `preprocessing/twophoton_preprocess_slim.py`, `preprocessing/s2p_settings_evan.py`, quick BF check, data check and analysis scripts |

**Evan's preprocessing additions are temporarily in jaratest.** `twophoton_preprocess_slim.py` (the RAM-capped preprocess) and `s2p_settings_evan.py` (Evan's Suite2p settings) belong in jaratoolbox, but they aren't merged there yet. Until they are, use the copies in `~/src/jaratest/evan/preprocessing/`.

That folder also has `jaratoolbox_evan-slim-preprocess.patch`, the full jaratoolbox commit. Besides the two files, it makes two small fixes to `jaratoolbox/suite2ptools.py`:
- it deletes a stale "already registered" marker when a concatenated binary is rebuilt, so a re-run registers again;
- it keeps the `run` options from the settings file.

Apply it once to your jaratoolbox checkout:

```bash
cd ~/src/jaratoolbox
git am ~/src/jaratest/evan/preprocessing/jaratoolbox_evan-slim-preprocess.patch
```

On Evan's workstation it is already applied (jaratoolbox branch `evan-slim-preprocess`). Once Santiago merges it into jaratoolbox `master`, the scripts will be in `~/src/jaratoolbox/scripts/` and this step goes away.

**Where the data live** (set in `jaratoolbox/settings.py`):

| What | Path |
|---|---|
| Raw `.sbx` / `.mat` | `/run/media/jarauser/Expansion/mim_jara_2p/SUBJ/DATE/` (external Expansion drive) |
| Behavior `.h5` | `/mnt/jarahubdata/behavior/SUBJ/` |
| Suite2p output | `/data/twophoton/SUBJ_processed/DATE/` |
| Suite2p temporary binaries | `/var/tmp/s2pbin/` |
| Analysis outputs | `/var/tmp/evan/SUBJ/DATE/` |
| Long-term backup | `/run/media/jarauser/Expansion/mim_jara_2p/SUBJ_processed/DATE/` (Suite2p) and `SUBJ_scratch/DATE/` (analysis) |

## 1. Copy the raw files

Copy each session's `SUBJ_DATE_SID.sbx` and `SUBJ_DATE_SID.mat` from the acquisition computer to `/run/media/jarauser/Expansion/mim_jara_2p/SUBJ/DATE/`. Create the `DATE` folder if needed. Keep the file names exactly as Scanbox wrote them.

An `.sbx` is 8 to 20 GB, so the copy takes a few minutes. Don't start processing a session until its copy has finished: the file size must stop changing.

## 2. Check that the behavior file was saved

Each session needs a behavior file at `/mnt/jarahubdata/behavior/SUBJ/SUBJ_sound_tuning_DATE_SID.h5`. The session number must match the imaging session. Without this file the analysis skips the session.

## 3. Add the session to info2p

Add an entry for every session to `~/src/jarainfo/info2p/SUBJ_info2p.py`, then commit and push it (`git pull` on the analysis computer brings it over). Copy the fields from an existing entry:

```python
newSession = {'subject':subject, 'date':'DATE','session': 'SID', 'FOV#':1,
              'fps': 9.96, 'magnification': 2.0, 'depth': 150.0, 'angle': 44.1,
              'laserPower': 32,'wavelength': 920, 'nFrames': 7550,
              'brainArea': 'AAF_highFreq', 'sessionLabel': 'pure_tones_72dB',
              'pmt': [0,1], 'paradigm':'sound_tuning'}
sessions.append(newSession)
#320 trials
#72 dB SPL
#center freq 9884 Hz
#session start at 1:42 pm
```

- `'pmt'` is required: `[0]` = green only, `[0,1]` = green + red. The preprocessing script stops with "No info2p entry found" without the entry.
- `'FOV#'` groups sessions recorded in the same field of view. Step 5 concatenates by it.
- **The `#` comment lines under each entry matter.** Write the trial count, sound level, the center frequency or chord F0 set in the GUI for that FOV, the session start time, and anything that went wrong. If a session was stopped, write a line starting with `aborted` (e.g. `#aborted - no Cells!`): the data check treats those sessions as expected to be missing.

## 4. During the experiment: quick BF check (optional)

To pick the center frequency for the next sound blocks right after a pure-tone session, process that session on its own and run the quick BF check. The full steps are in `EXPERIMENT_DAY_quick_bf_steps.txt`. In short:

```bash
cd ~/src/jaratoolbox/scripts
python twophoton_preprocess.py SUBJ DATE SID --settings ~/src/jaratest/evan/preprocessing/s2p_settings_evan.py
cp /run/media/jarauser/Expansion/mim_jara_2p/SUBJ/DATE/SUBJ_DATE_SID.mat /data/twophoton/SUBJ_processed/DATE/SID/
cd ~/src/jaratest/evan
python quick_bf_check_v1.py SUBJ DATE SID
```

This writes a temporary Suite2p result to `/data/twophoton/SUBJ_processed/DATE/SID/suite2p/`, which step 7 moves aside.

## 5. After the experiment: one concatenated Suite2p run per FOV

Concatenate all sessions of one FOV into one Suite2p run, so that each ROI is the same cell in every session.

1. **List each FOV's sessions** from info2p (`'FOV#'`). Leave out sessions whose comments say they were aborted. Never mix FOVs in one run.
2. **Check the setup with a dry run.** This only prints the settings and paths:

   ```bash
   cd ~/src/jaratest/evan/preprocessing
   python twophoton_preprocess_slim.py SUBJ DATE SIDS --settings s2p_settings_evan.py --max-ram-gb 30 --dry-run
   ```

3. **Run it** with the same command, without `--dry-run`:

   ```bash
   python twophoton_preprocess_slim.py SUBJ DATE SIDS --settings s2p_settings_evan.py --max-ram-gb 30
   ```

   - **Always pass `--settings s2p_settings_evan.py`.** It sets `threshold_scaling` 0.5 and `max_overlap` 0.75. With the defaults, the detection threshold rises with recording length, and long concatenations lose many cells.
   - **Use the slim script for concatenations, with `--max-ram-gb 30`.** The standard `twophoton_preprocess.py` runs out of memory during ROI detection on 7 to 8 sessions and can freeze the computer.
   - **Run one FOV at a time.** Each run needs the whole workstation; it stops early if `/var/tmp/s2pbin/` doesn't have room for the concatenated binary.
   - **If the run dies after registration,** resume without registering again by adding `--steps dv` (detect + deconvolve).

The output goes to `/data/twophoton/SUBJ_processed/DATE/SIDS/suite2p/plane0/`, and the binary to `/var/tmp/s2pbin/SUBJ_DATE_SIDS.bin`.

## 6. Curate the ROIs in the Suite2p GUI

**Stop here after step 5.** Don't split before curating: the split copies the cell labels (`iscell.npy`) into every session folder, and the analysis uses those labels.

```bash
python -m suite2p
```

In the GUI, use File > Load processed data and open `/data/twophoton/SUBJ_processed/DATE/SIDS/suite2p/plane0/stat.npy`. Go through the ROIs and move each one to "cell" or "not cell". Suite2p writes your choices to `iscell.npy` in the same folder. Afterwards, check that the file's modification time has updated.

> **Evan: add your curation criteria here** (what makes an ROI a cell or not a cell, and how you use the red channel).

## 7. Move the quick-check folders aside

For every session in the run that had a quick BF check in step 4, rename its single-session result:

```bash
cd /data/twophoton/SUBJ_processed/DATE
mv SID/suite2p SID/suite2p_quickcheck
```

The split would overwrite only some files in `SID/suite2p/` and leave others from the quick check (such as `redcell.npy`) mixed in with the new ones. The name `suite2p_quickcheck` is the one `posthoc_figures/quick_bf_poster.py` looks for.

## 8. Split the run back into sessions

```bash
cd ~/src/jaratoolbox/scripts
python twophoton_split.py SUBJ DATE SIDS
```

This writes `/data/twophoton/SUBJ_processed/DATE/SID/suite2p/plane0/` for every session in `SIDS`. All sessions share the same ROIs, numbered the same way.

## 9. Copy the Scanbox `.mat` into every session folder

The split doesn't copy the `.mat` files, and the analysis needs them:

```bash
RAW=/run/media/jarauser/Expansion/mim_jara_2p/SUBJ/DATE
OUT=/data/twophoton/SUBJ_processed/DATE
for s in 001 002 003; do cp $RAW/SUBJ_DATE_$s.mat $OUT/$s/; done   # list every SID in SIDS
```

The folders are now ready for analysis (`README.md` section 3).

## 10. Check that nothing is missing

```bash
cd ~/src/jaratest/evan
python data_completeness_check_v1.py SUBJ --dates DATE
```

This is read-only. It checks every info2p session for:
- raw files that are missing or only partly copied;
- behavior files;
- imaging events vs behavior trials;
- Suite2p output: present, complete and split, with the `.mat` copied in;
- leftover temporary binaries.

Sessions whose info2p comments start with "aborted" are reported as expected, not as problems.

## 11. Back up the Suite2p output to the Expansion drive

```bash
rsync -rtL --exclude 'data.bin' --exclude 'data_chan2.bin' --info=progress2 \
    /data/twophoton/SUBJ_processed/DATE/ \
    /run/media/jarauser/Expansion/mim_jara_2p/SUBJ_processed/DATE/
```

- The exFAT drive can't store links, so `-L` copies what each link points to. This matters for `ops.npy`: in every split session folder it is a link to the concatenated run's `ops.npy`, and it needs to be backed up as a real file.
- The two `--exclude` options skip `data.bin` and `data_chan2.bin`. These are links to the large binaries in `/var/tmp/s2pbin/`, which aren't backed up.
- **Never delete anything on the Expansion drive.** It is the long-term store.
- If a folder there needs to be replaced, copy the new one under a new name (e.g. `suite2p_reprocessed_YYYYMMDD/`) and tell Evan.

Analysis results are backed up separately with `python sync_results_to_expansion.py` (in `~/src/jaratest/evan`).

## 12. Free the disk space

Once steps 8 to 11 are done, delete the run's binary in `/var/tmp/s2pbin/` (`SUBJ_DATE_SIDS.bin`, plus its channel-2 binary). Quick-check binaries from step 4 can be deleted as soon as the check is done.

Keep the binary of any run that hasn't been curated and split yet: re-running detection with `--steps dv` needs it.
