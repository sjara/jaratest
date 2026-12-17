"""Copy analysis results from TEMP_OUTPUT_PATH/evan/<subject>/<date>/ to the Expansion drive.

Destination: <dest-root>/<subject>_scratch/<date>/  (default dest-root /run/media/jarauser/Expansion/mim_jara_2p)

- Never deletes anything: not the local folder, not anything on the Expansion drive.
  If a destination file exists with different content, the old version is first moved to
  <dest>/<date>/_sync_replaced/<timestamp>/<same relative path>, then the new one is written.
- Absolute paths stored in CSV / JSON / TXT / MD files (/var/tmp/evan/<subject>/<date>...) are rewritten in the
  copy to point at the Expansion location, so stage 3 can reload trial archives after the local copy is deleted.
  The local files are left unchanged.
- Every written file is read back and checked against the expected content (SHA-256).
- Re-running is safe: unchanged files are skipped, so it only copies what changed since the last sync.

Usage:
  python sync_results_to_expansion.py                     # every <subject>/<date> folder under TEMP_OUTPUT_PATH/evan
  python sync_results_to_expansion.py imag043             # one subject
  python sync_results_to_expansion.py imag043/20261110    # one date folder
  python sync_results_to_expansion.py --dry-run
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

TEXT_SUFFIXES = {".csv", ".json", ".txt", ".md", ".tsv"}
DEFAULT_DEST_ROOT = Path("/run/media/jarauser/Expansion/mim_jara_2p")
DATE_RE = re.compile(r"^\d{8}(_\d{8})*$")
SYNC_DIRNAME = "_sync_replaced"
SYNC_INFO = "_sync_info.json"


def default_src_root() -> Path:
    try:
        from jaratoolbox import settings
        return Path(settings.TEMP_OUTPUT_PATH) / "evan"
    except Exception:
        return Path("/var/tmp/evan")


def path_pattern(src_root: Path) -> re.Pattern:
    # /var/tmp/evan/<subject>/<date_tag> followed by a path separator, quote, comma, whitespace or end of text
    return re.compile(re.escape(str(src_root)) + r"/([A-Za-z0-9]+)/(\d{8}(?:_\d{8})*)(?=[/\"',;\s\]\)]|$)")


def rewrite_text(data: bytes, pat: re.Pattern, dest_root: Path) -> tuple[bytes, int]:
    text = data.decode("utf-8", errors="surrogateescape")
    new, n = pat.subn(lambda m: f"{dest_root}/{m.group(1)}_scratch/{m.group(2)}", text)
    return (new.encode("utf-8", errors="surrogateescape"), n) if n else (data, 0)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def same_binary(src: Path, dst: Path) -> bool:
    a, b = src.stat(), dst.stat()
    return a.st_size == b.st_size and abs(a.st_mtime - b.st_mtime) <= 2.0


def sync_date_folder(src: Path, dst: Path, pat: re.Pattern, dest_root: Path, stamp: str, dry: bool) -> dict:
    st = {"copied": 0, "updated": 0, "skipped": 0, "paths_rewritten_files": 0, "paths_rewritten": 0,
          "replaced_kept_in": None, "bytes": 0, "verify_failures": []}
    for p in sorted(src.rglob("*")):
        if p.is_dir() or p.is_symlink():
            continue
        rel = p.relative_to(src)
        q = dst / rel
        rewritten = None
        if p.suffix.lower() in TEXT_SUFFIXES:
            raw = p.read_bytes()
            out, n = rewrite_text(raw, pat, dest_root)
            if n:
                rewritten = out
                st["paths_rewritten_files"] += 1; st["paths_rewritten"] += n
        if q.exists():
            if rewritten is not None:
                if q.read_bytes() == rewritten:
                    st["skipped"] += 1; continue
            elif same_binary(p, q):
                st["skipped"] += 1; continue
            # different version already on the drive: keep it, never delete
            keep = dst / SYNC_DIRNAME / stamp / rel
            st["replaced_kept_in"] = str(dst / SYNC_DIRNAME / stamp)
            if not dry:
                keep.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(q), str(keep))
            st["updated"] += 1
        else:
            st["copied"] += 1
        st["bytes"] += p.stat().st_size
        if dry:
            continue
        q.parent.mkdir(parents=True, exist_ok=True)
        if rewritten is not None:
            q.write_bytes(rewritten)
            s = p.stat(); os.utime(q, (s.st_atime, s.st_mtime))
            ok = sha256_file(q) == sha256_bytes(rewritten)
        else:
            shutil.copyfile(p, q)
            s = p.stat(); os.utime(q, (s.st_atime, s.st_mtime))
            ok = sha256_file(q) == sha256_file(p)
        if not ok:
            st["verify_failures"].append(str(rel))
    return st


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("targets", nargs="*", help="SUBJECT or SUBJECT/DATE (default: everything)")
    ap.add_argument("--src-root", type=Path, default=default_src_root())
    ap.add_argument("--dest-root", type=Path, default=DEFAULT_DEST_ROOT)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    src_root, dest_root = args.src_root.resolve(), args.dest_root
    if not dest_root.is_dir():
        sys.exit(f"Destination not mounted / not found: {dest_root}")

    folders = []
    targets = args.targets or [d.name for d in sorted(src_root.iterdir()) if d.is_dir()]
    for t in targets:
        parts = t.strip("/").split("/")
        subj_dir = src_root / parts[0]
        dates = [subj_dir / parts[1]] if len(parts) > 1 else sorted(d for d in subj_dir.iterdir() if d.is_dir())
        folders += [d for d in dates if d.is_dir() and DATE_RE.match(d.name)]
    if not folders:
        sys.exit("No <subject>/<date> folders found.")

    pat = path_pattern(src_root)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    total_fail = 0
    print(f"{'DRY RUN: ' if args.dry_run else ''}{src_root} -> {dest_root}/<subject>_scratch/<date>")
    for src in folders:
        subj, date = src.parent.name, src.name
        dst = dest_root / f"{subj}_scratch" / date
        t0 = time.time()
        st = sync_date_folder(src, dst, pat, dest_root, stamp, args.dry_run)
        total_fail += len(st["verify_failures"])
        print(f"{subj}/{date}: new {st['copied']}, updated {st['updated']}, unchanged {st['skipped']}, "
              f"{st['bytes']/1e9:.2f} GB, paths rewritten {st['paths_rewritten']} in {st['paths_rewritten_files']} files, "
              f"verify failures {len(st['verify_failures'])} ({time.time()-t0:.0f} s)")
        if st["replaced_kept_in"]:
            print(f"    older versions of updated files kept in {st['replaced_kept_in']}")
        for f in st["verify_failures"][:10]:
            print(f"    VERIFY FAILED: {f}")
        if not args.dry_run and (st["copied"] or st["updated"]):
            info = {"source": str(src), "synced_at": time.strftime("%Y-%m-%d %H:%M:%S"), **st}
            hist = []
            if (dst / SYNC_INFO).exists():
                try:
                    hist = json.loads((dst / SYNC_INFO).read_text()).get("history", [])
                except Exception:
                    pass
            (dst / SYNC_INFO).write_text(json.dumps({"history": hist + [info]}, indent=2))
    print("ALL VERIFIED" if total_fail == 0 else f"{total_fail} FILES FAILED VERIFICATION")
    return 1 if total_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
