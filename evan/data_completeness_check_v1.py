"""Read-only audit of 2p data for one or more mice: raw files, behavior, info2p, Suite2p output,
multistim stage-1 coverage, and the Expansion results backup.

For every info2p session it checks:
  raw        <TWOPHOTON_RAW_PATH>/<subj>/<date>/<subj>_<date>_<sid>.sbx and .mat exist, and the .sbx size is a
             whole number of frames (a partial copy is not); frame count vs the Scanbox config and info2p nFrames
  events     Scanbox sound-onset events (.mat info.frame) vs behavior trials: too few = imaging stopped early,
             an odd count or extra events = possible stray TTL
  behavior   <BEHAVIOR_PATH>/<subj>/<subj>_<paradigm>_<date>_<sid>.h5 exists. A session with no behavior file and
             a short recording (< 50% of info2p nFrames) is listed as aborted, not as missing data
  processed  <TWOPHOTON_PATH>/<subj>_processed/<date>/<sid>/suite2p/plane0 (or the same folder on the Expansion
             drive) has F/Fneu/spks/iscell/stat/ops, F has the same number of frames as the .sbx, iscell and stat
             match, the .mat was copied in; whether it is the split of a concatenated run or a single-session
             (quick-check) run, and whether a concatenated run was split
  stage 1    the session is in a multistim stage-1 fov_manifest.csv (only checked on dates that have stage-1 output)
  sync       every file under <TEMP_OUTPUT_PATH>/evan/<subj>/<date>/ is in <subj>_scratch/<date>/ on the Expansion
             drive (binary files also by size; CSV/JSON/TXT/MD differ because the sync rewrites their paths)

And in the other direction:
  - raw .sbx or behavior files with no info2p entry, duplicate info2p entries
  - behavior files whose session number has no raw recording, matched by file time to a raw recording that has
    no behavior file (suggested rename)
  - Suite2p temporary binaries in SUITE2P_FAST_DIR, with whether each is still needed

Sessions whose info2p comment block has a line starting with "abort" (e.g. '#aborted - no Cells!'), and problems
listed in data_completeness_known_exclusions.csv, are reported as 'expected' instead of ISSUE (--show-known: off).

Nothing is modified. The report is printed and saved (with a per-session CSV) to
<TEMP_OUTPUT_PATH>/evan/<subject>/data_completeness_check/ unless --no-save.

Usage:
  python data_completeness_check_v1.py imag039 imag043 imag044 imag045
  python data_completeness_check_v1.py imag044 --dates 20261201 20261202
  python data_completeness_check_v1.py imag043 --no-save
Exit code 1 if any ISSUE was found, else 0.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import glob
import importlib.util
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import scipy.io as sio

try:
    from jaratoolbox import settings
    RAW_ROOT = Path(settings.TWOPHOTON_RAW_PATH)
    PROC_ROOT = Path(settings.TWOPHOTON_PATH)
    BEH_ROOT = Path(settings.BEHAVIOR_PATH)
    INFO2P_ROOT = Path(settings.INFO2P_PATH)
    RES_ROOT = Path(settings.TEMP_OUTPUT_PATH) / "evan"
    BIN_ROOT = Path(getattr(settings, "SUITE2P_FAST_DIR", "/var/tmp/s2pbin/"))
except Exception:  # fall back to the lab defaults
    RAW_ROOT = Path("/run/media/jarauser/Expansion/mim_jara_2p")
    PROC_ROOT = Path("/data/twophoton")
    BEH_ROOT = Path("/mnt/jarahubdata/behavior")
    INFO2P_ROOT = Path.home() / "src/jarainfo/info2p"
    RES_ROOT = Path("/var/tmp/evan")
    BIN_ROOT = Path("/var/tmp/s2pbin")

NEEDED_S2P = ("F.npy", "Fneu.npy", "spks.npy", "iscell.npy", "stat.npy", "ops.npy")
TEXT_SUFFIXES = (".csv", ".json", ".txt", ".md", ".tsv")  # rewritten by sync_results_to_expansion.py
ABORTED_FRACTION = 0.5          # no behavior + fewer frames than this fraction of nFrames = aborted session
MAX_MISSING_TRAILING = 15       # stage 1 tolerates up to this many trials with no imaging event
BEHAVIOR_MATCH_SECONDS = 300    # behavior file saved within this many seconds of a raw .mat = same session
TRIAL_KEYS = ("current_stim_type", "ISI", "stim_duration", "current_intensity")
KNOWN_FILE = Path(__file__).with_name("data_completeness_known_exclusions.csv")


def load_known(path: Path) -> dict[tuple[str, str, str], list[tuple[str, str]]]:
    """Known, accepted problems: (subject, date, session) -> [(match text or '' for any, reason)]."""
    known = defaultdict(list)
    if path and path.exists():
        with open(path) as fh:
            for r in csv.DictReader(fh):
                if r.get("subject", "").strip().startswith("#"):
                    continue
                key = (r["subject"].strip(), r["date"].strip(), r["session"].strip().zfill(3))
                known[key].append(((r.get("match") or "").strip(), (r.get("reason") or "").strip()))
    return known


KNOWN: dict = {}
# Evan's '#' comments under each info2p entry; a line that STARTS with "abort" marks that session aborted.
# (Only the start of the line: "#use this band noise ..., not session 004 (aborted)" is about another session.)
ABORT_COMMENT = re.compile(r"^abort", re.IGNORECASE)
COMMENTS: dict = {}
KNOWN_ON = True   # False with --show-known: neither the CSV nor abort comments are applied


def load_info2p_comments(subject: str) -> dict[tuple[str, str], list[str]]:
    """(date, session) -> the '#' comment lines written after that entry's sessions.append, up to the next entry."""
    path = INFO2P_ROOT / f"{subject}_info2p.py"
    comments: dict[tuple[str, str], list[str]] = defaultdict(list)
    if not path.exists():
        return comments
    key, buf, in_entry = None, "", False
    for line in path.read_text().splitlines():
        s = line.strip()
        if re.match(r"newSession\s*=", s):
            key, buf, in_entry = None, s, True
            continue
        if in_entry:
            buf += s
            if s.startswith("sessions.append"):
                in_entry = False
                d = re.search(r"['\"]date['\"]\s*:\s*['\"](\d{8})['\"]", buf)
                ss = re.search(r"['\"]session['\"]\s*:\s*['\"](\d+)['\"]", buf)
                key = (d.group(1), ss.group(1).zfill(3)) if d and ss else None
            continue
        if key and s.startswith("#") and s.lstrip("#").strip():
            comments[key].append(s.lstrip("#").strip())
    return comments


# ---------------------------------------------------------------- loading helpers
def load_info2p(subject: str) -> list[dict] | None:
    path = INFO2P_ROOT / f"{subject}_info2p.py"
    if not path.exists():
        return None
    spec = importlib.util.spec_from_file_location(f"info2p_{subject}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return list(mod.sessions)


def raw_frames(sbx: Path, mat: Path) -> dict:
    """Frames in the .sbx from its size and the .mat header; Scanbox config frames; number of sound events."""
    out = {"frames": None, "config_frames": None, "n_events": None, "leading_stray": False, "error": None}
    try:
        info = sio.loadmat(mat, squeeze_me=True)["info"]
        names = info.dtype.names
        sz = np.atleast_1d(info["sz"].item()).astype(int)
        nch = 2 if int(info["channels"].item()) == 1 else 1
        out["frames"] = sbx.stat().st_size / (int(np.prod(sz)) * 2 * nch)
        try:
            out["config_frames"] = int(info["config"].item()["frames"])
        except Exception:
            pass
        if "frame" in names:
            frame = np.atleast_1d(info["frame"].item()).astype(float)
            out["n_events"] = int(frame.size)
            # same test as fix_leading_stray_ttl() in sound_tuning_multistim_fov_analysis_v8.py: if the
            # even-indexed gaps (which should be onset -> offset = sound) are longer than the odd ones (ISI),
            # the first event is stray and every "onset" is really an offset
            if frame.size >= 6:
                d = np.diff(frame)
                out["leading_stray"] = bool(np.median(d[0::2]) > np.median(d[1::2]))
    except Exception as e:  # noqa: BLE001
        out["error"] = f"cannot read .mat header ({e})"
    return out


def behavior_trials(h5: Path) -> int | None:
    try:
        import h5py
        with h5py.File(h5, "r") as f:
            r = f["resultsData"]
            for k in TRIAL_KEYS:
                if k in r:
                    return int(len(r[k]))
    except Exception:  # noqa: BLE001
        return None
    return None


def processed_status(subject: str, date: str, sid: str) -> dict | None:
    for root, where in ((PROC_ROOT / f"{subject}_processed", "local"), (RAW_ROOT / f"{subject}_processed", "Expansion")):
        sdir = root / date / sid
        p0 = sdir / "suite2p" / "plane0"
        if not p0.is_dir():
            continue
        st = {"where": where, "kind": "single", "concat": "", "missing": [], "F_frames": None,
              "has_mat": (sdir / f"{subject}_{date}_{sid}.mat").exists(), "problems": []}
        st["missing"] = [f for f in NEEDED_S2P if not (p0 / f).exists()]
        ms = p0 / "multisession.csv"
        if ms.exists():
            with open(ms) as fh:
                rows = list(csv.DictReader(fh))
            if len(rows) > 1:
                st["kind"] = "split"
                st["concat"] = "-".join(r["session"].rsplit("_", 1)[-1] for r in rows)
        if (p0 / "F.npy").exists():
            try:
                st["F_frames"] = int(np.load(p0 / "F.npy", mmap_mode="r").shape[1])
            except Exception as e:  # noqa: BLE001
                st["problems"].append(f"F.npy unreadable ({e})")
        if (p0 / "iscell.npy").exists() and (p0 / "stat.npy").exists():
            try:
                n_ic = len(np.load(p0 / "iscell.npy"))
                n_st = len(np.load(p0 / "stat.npy", allow_pickle=True))
                if n_ic != n_st:
                    st["problems"].append(f"iscell has {n_ic} rows but stat has {n_st} ROIs")
            except Exception as e:  # noqa: BLE001
                st["problems"].append(f"iscell/stat unreadable ({e})")
        return st
    return None


def concat_runs(subject: str, date: str) -> dict[str, list[str]]:
    runs = {}
    for root in (PROC_ROOT / f"{subject}_processed", RAW_ROOT / f"{subject}_processed"):
        for d in glob.glob(str(root / date / "*-*")):
            if os.path.isdir(d):
                runs[os.path.basename(d)] = os.path.basename(d).split("-")
    return runs


def stage1_sessions(subject: str, date: str) -> dict[str, set[str]]:
    found = defaultdict(set)
    for root in (RES_ROOT / subject / date, RAW_ROOT / f"{subject}_scratch" / date):
        for f in glob.glob(str(root / "sound_tuning_multistim*fov_analysis*" / "**" / "fov_manifest.csv"), recursive=True):
            with open(f) as fh:
                for r in csv.DictReader(fh):
                    if r.get("date") == date:
                        found[str(r["session"]).zfill(3)].add(os.path.relpath(f, root).split(os.sep)[0])
    return found


def file_tree(root: Path) -> dict[str, int]:
    out = {}
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d != "_sync_replaced"]
        for fn in fns:
            if fn == "_sync_info.json":
                continue
            p = os.path.join(dp, fn)
            try:
                out[os.path.relpath(p, root)] = os.path.getsize(p)
            except OSError:
                pass
    return out


# ---------------------------------------------------------------- per-date audit
def audit_date(subject: str, date: str, entries: list[dict], out: list[str], rows: list[dict]) -> int:
    issues, notes, expected = [], [], []
    runs = concat_runs(subject, date)
    member_of = {sid: name for name, sids in runs.items() for sid in sids}
    s1 = stage1_sessions(subject, date)
    kinds = defaultdict(int)
    unsplit = defaultdict(list)
    pending = []

    seen = defaultdict(list)
    for e in entries:
        seen[e["session"]].append(e)
    for sid, es in seen.items():
        if len(es) > 1:
            labels = ", ".join(f"{x.get('sessionLabel')} ({x.get('nFrames')} frames)" for x in es)
            issues.append(f"{sid}: info2p has {len(es)} entries for this session: {labels}")

    for sid in sorted(seen):
        e = seen[sid][-1]
        row = {"subject": subject, "date": date, "session": sid, "FOV#": e.get("FOV#", ""),
               "brainArea": e.get("brainArea", ""), "sessionLabel": e.get("sessionLabel", ""),
               "info2p_nFrames": e.get("nFrames", ""),
               "info2p_comments": " | ".join(COMMENTS.get((subject, date, sid), []))}
        paradigm = e.get("paradigm", "sound_tuning")
        stem = RAW_ROOT / subject / date / f"{subject}_{date}_{sid}"
        sbx, mat = stem.with_suffix(".sbx"), stem.with_suffix(".mat")
        row["raw_sbx"], row["raw_mat"] = sbx.exists(), mat.exists()
        if not sbx.exists():
            issues.append(f"{sid}: raw .sbx MISSING ({sbx})")
        if not mat.exists():
            issues.append(f"{sid}: raw .mat MISSING ({mat})")

        nfr = None
        rf = {}
        if sbx.exists() and mat.exists():
            rf = raw_frames(sbx, mat)
            if rf["error"]:
                issues.append(f"{sid}: {rf['error']}")
            elif abs(rf["frames"] - round(rf["frames"])) > 1e-9:
                issues.append(f"{sid}: .sbx size is {rf['frames']:.2f} frames, not a whole number -> incomplete or corrupt copy")
            else:
                nfr = int(round(rf["frames"]))
        row["raw_frames"] = nfr if nfr is not None else ""

        beh = BEH_ROOT / subject / f"{subject}_{paradigm}_{date}_{sid}.h5"
        row["behavior"] = beh.exists()
        n_trials = behavior_trials(beh) if beh.exists() else None
        row["behavior_trials"] = n_trials if n_trials is not None else ""
        info_n = e.get("nFrames")
        short = nfr is not None and info_n and nfr < ABORTED_FRACTION * info_n
        if not beh.exists():
            if short:
                expected.append(f"{sid}: aborted ({nfr} of ~{info_n} frames) and no behavior file - leave out of runs")
            else:
                issues.append(f"{sid}: behavior file MISSING ({beh.name}); recording has {nfr} frames")
        if nfr is not None and not short:
            cfg = rf.get("config_frames")
            if cfg and cfg > 0 and nfr != cfg:
                notes.append(f"{sid}: .sbx has {nfr} frames, Scanbox config asked for {cfg} (stopped early?)")
            if info_n and nfr != info_n:
                notes.append(f"{sid}: .sbx has {nfr} frames, info2p nFrames says {info_n} (analysis uses the real count)")

        n_ev = rf.get("n_events")
        row["scanbox_events"] = n_ev if n_ev is not None else ""
        if n_ev is not None and n_trials:
            stray = rf.get("leading_stray", False)
            onsets = (n_ev - int(stray) + 1) // 2
            if stray:
                notes.append(f"{sid}: stray Scanbox event before the first sound (onset/offset pairing flipped); "
                             "multistim v8 drops it, older scripts and quick_bf_check_v1 do not")
            if onsets < n_trials - MAX_MISSING_TRAILING:
                issues.append(f"{sid}: {onsets} imaging sound onsets for {n_trials} behavior trials (> {MAX_MISSING_TRAILING} missing; stage 1 alignment will fail)")
            elif onsets < n_trials:
                notes.append(f"{sid}: {onsets} imaging onsets for {n_trials} trials (imaging stopped early; v8 drops the last {n_trials - onsets})")
            elif onsets > n_trials + 2:
                notes.append(f"{sid}: {onsets} imaging onsets for {n_trials} behavior trials (extra Scanbox events)")

        ps = processed_status(subject, date, sid)
        if ps is None:
            row["processed"] = "none"
            if sid in member_of:
                row["processed"] = f"in {member_of[sid]}, not split"
                unsplit[member_of[sid]].append(sid)
            kinds["none"] += 1
        else:
            kind = ps["kind"]
            if kind == "single" and sid in member_of:
                kind = "single (concat not split)"
                issues.append(f"{sid}: in concatenated run {member_of[sid]} but {sid}/ still holds the single-session (quick-check) output -> split not done")
            row["processed"] = f"{kind} ({ps['where']})"
            kinds[ps["kind"]] += 1
            if ps["missing"]:
                issues.append(f"{sid}: Suite2p folder ({ps['where']}) is missing {', '.join(ps['missing'])}")
            for p in ps["problems"]:
                issues.append(f"{sid}: {p}")
            if not ps["has_mat"]:
                issues.append(f"{sid}: {subject}_{date}_{sid}.mat not copied into the processed {sid}/ folder")
            if nfr is not None and ps["F_frames"] is not None and ps["F_frames"] != nfr:
                issues.append(f"{sid}: Suite2p traces have {ps['F_frames']} frames but the .sbx has {nfr} -> processed from an incomplete file; reprocess")
        row["in_stage1"] = ",".join(sorted(s1.get(sid, []))) if s1 else ""
        if s1 and beh.exists() and not short and sid not in s1 and ps is not None and ps["kind"] == "split":
            notes.append(f"{sid}: split but not in any stage-1 fov_manifest ({e.get('sessionLabel')}); excluded on purpose?")
        rows.append(row)

    for name, sids in unsplit.items():
        if len(sids) == len(runs[name]):
            pending.append(f"concatenated run {name} is not split yet (waiting for curation?): run twophoton_split.py, then copy the .mat files")
        else:
            issues.append(f"concatenated run {name} is only partly split: {', '.join(sids)} missing")

    # raw recordings / behavior files without info2p entries, and behavior files saved under the wrong number
    raw_ids = {re.match(rf"{subject}_{date}_(\d{{3}})\.sbx$", os.path.basename(p)).group(1): p
               for p in glob.glob(str(RAW_ROOT / subject / date / f"{subject}_{date}_*.sbx"))
               if re.match(rf"{subject}_{date}_(\d{{3}})\.sbx$", os.path.basename(p))}
    beh_ids = {}
    for p in glob.glob(str(BEH_ROOT / subject / f"{subject}_*_{date}_*.h5")):
        m = re.search(rf"_{date}_(\d{{3}})\.h5$", p)
        if m:
            beh_ids[m.group(1)] = p
    for sid in sorted(set(raw_ids) - set(seen)):
        issues.append(f"{sid}: raw recording exists but there is NO info2p entry")
    raw_no_beh = [s for s in raw_ids if s not in beh_ids]
    for sid in sorted(set(beh_ids) - set(seen)):
        if sid in raw_ids:
            continue  # already reported above
        msg = f"{sid}: behavior file {os.path.basename(beh_ids[sid])} has no raw recording or info2p entry"
        bt = os.path.getmtime(beh_ids[sid])
        best = None
        for rs in raw_no_beh:
            mt = Path(raw_ids[rs]).with_suffix(".mat")
            t = os.path.getmtime(mt if mt.exists() else raw_ids[rs])
            if abs(t - bt) <= BEHAVIOR_MATCH_SECONDS and (best is None or abs(t - bt) < best[1]):
                best = (rs, abs(t - bt))
        if best:
            msg += f"; saved {best[1]:.0f} s from raw {best[0]}, which has no behavior file -> probably {best[0]} (rename to _{best[0]}.h5)"
        issues.append(msg)

    # results backup
    loc, scr = RES_ROOT / subject / date, RAW_ROOT / f"{subject}_scratch" / date
    if loc.is_dir():
        tl = file_tree(loc)
        if scr.is_dir():
            ts = file_tree(scr)
            missing = [k for k in tl if k not in ts]
            sizes = [k for k in tl if k in ts and ts[k] != tl[k] and not k.endswith(TEXT_SUFFIXES)]
            sync = f"results: {len(tl)} local files, {len(ts)} on Expansion"
            if missing:
                issues.append(f"sync: {len(missing)} local result files are not on Expansion (rerun sync_results_to_expansion.py {subject}/{date}), e.g. {missing[:3]}")
            if sizes:
                issues.append(f"sync: {len(sizes)} files differ in size from the Expansion copy, e.g. {sizes[:3]}")
            if not missing and not sizes:
                sync += " (all present)"
        else:
            sync = f"results: {len(tl)} local files, not synced to Expansion yet"
    elif scr.is_dir():
        sync = "results: on Expansion only (local copy removed)"
    else:
        sync = "results: none"

    # sessions marked aborted in Evan's info2p comments, then known, accepted problems
    # (data_completeness_known_exclusions.csv) -> "expected"
    def is_known(line: str) -> str | None:
        sid = line.split(":", 1)[0]
        aborted = [c for c in COMMENTS.get((subject, date, sid), []) if ABORT_COMMENT.match(c)] if KNOWN_ON else []
        if aborted:
            return f"info2p comment '{aborted[0]}'"
        for match, reason in KNOWN.get((subject, date, sid), []):
            if not match or match in line:
                return reason
        return None
    for bucket in (issues, notes):
        for line in list(bucket):
            reason = is_known(line)
            if reason is not None:
                bucket.remove(line)
                expected.append(f"{line} [known: {reason}]")

    proc = f"split {kinds['split']}, single/quick {kinds['single']}, unprocessed {kinds['none']}"
    out.append(f"\n{subject} {date}: {len(seen)} info2p sessions | Suite2p: {proc} | concatenated runs: {', '.join(sorted(runs)) or 'none'}")
    out.append(f"  stage 1 covers {len(s1)} sessions | {sync}")
    out += ([f"  ISSUE    {x}" for x in issues] + [f"  pending  {x}" for x in pending]
            + [f"  note     {x}" for x in notes] + [f"  expected {x}" for x in expected])
    return len(issues)


def audit_binaries(out: list[str]) -> None:
    if not BIN_ROOT.is_dir():
        return
    runs = defaultdict(int)
    for p in BIN_ROOT.iterdir():
        runs[p.name.split(".")[0]] += p.stat().st_size if p.is_file() else 0
    if not runs:
        return
    out.append(f"\nSuite2p temporary binaries in {BIN_ROOT} ({sum(runs.values()) / 1e9:.0f} GB):")
    for name, size in sorted(runs.items()):
        m = re.match(r"(imag\d+)_(\d{8})_(.+)$", name)
        status = "?"
        if m:
            subj, date, sids = m.groups()
            if "-" in sids:
                first = sids.split("-")[0]
                ps = processed_status(subj, date, first)
                status = ("split done -> safe to delete" if ps and ps["kind"] == "split"
                          else "concatenated run not split yet (curation pending?) -> keep")
            else:
                ok = (RES_ROOT / subj / date / "quick_bf_check" / sids).is_dir()
                status = "single-session run, quick BF done -> safe to delete" if ok else "single-session run -> check before deleting"
        out.append(f"  {name}: {size / 1e9:.0f} GB  {status}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("subjects", nargs="+")
    ap.add_argument("--dates", nargs="+", help="only these dates (YYYYMMDD)")
    ap.add_argument("--no-save", action="store_true", help="print only; do not write the report/CSV")
    ap.add_argument("--known", type=Path, default=KNOWN_FILE,
                    help="CSV of known, accepted problems (subject,date,session,match,reason) reported as 'expected'")
    ap.add_argument("--show-known", action="store_true", help="ignore the known-exclusions file (report everything as found)")
    args = ap.parse_args()
    global KNOWN, KNOWN_ON
    KNOWN = {} if args.show_known else load_known(args.known)
    KNOWN_ON = not args.show_known
    if not args.show_known:
        print(f"known exclusions: {sum(len(v) for v in KNOWN.values())} from {args.known}")

    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
    n_issues = 0
    for subject in args.subjects:
        out, rows = [f"################ {subject}  (data completeness check, {stamp}) ################"], []
        sessions = load_info2p(subject)
        global COMMENTS
        COMMENTS = {(subject, d, s): c for (d, s), c in load_info2p_comments(subject).items()}
        if sessions is None:
            out.append(f"  no info2p file ({INFO2P_ROOT / (subject + '_info2p.py')}); nothing to check")
        else:
            bydate = defaultdict(list)
            for s in sessions:
                bydate[str(s["date"])].append(s)
            raw_dates = {os.path.basename(d) for d in glob.glob(str(RAW_ROOT / subject / "2*"))}
            for d in sorted(raw_dates - set(bydate)):
                if not args.dates or d in args.dates:
                    out.append(f"\n{subject} {d}: raw folder exists but info2p has NO sessions for this date")
                    n_issues += 1
            for date in sorted(bydate):
                if args.dates and date not in args.dates:
                    continue
                n_issues += audit_date(subject, date, bydate[date], out, rows)
        text = "\n".join(out)
        print(text, flush=True)
        if not args.no_save and rows:
            od = RES_ROOT / subject / "data_completeness_check"
            od.mkdir(parents=True, exist_ok=True)
            (od / f"report_{stamp}.txt").write_text(text + "\n")
            with open(od / f"sessions_{stamp}.csv", "w", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
                w.writeheader()
                w.writerows(rows)
            print(f"\nsaved: {od / f'report_{stamp}.txt'}  and  sessions_{stamp}.csv")
    tail: list[str] = []
    audit_binaries(tail)
    if tail:
        print("\n".join(tail))
    print(f"\n{n_issues} issue(s) found.")
    return 1 if n_issues else 0


if __name__ == "__main__":
    sys.exit(main())
