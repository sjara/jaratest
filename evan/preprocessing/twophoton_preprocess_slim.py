#!/usr/bin/env python3
"""
Concatenate two-photon sessions and run Suite2p, capping peak RAM use.

Same interface as twophoton_preprocess.py, but before running Suite2p it
adjusts a few settings so the pipeline stays within a RAM budget
(--max-ram-gb, default: half of total system RAM). This makes it safe to
concatenate many large sessions (e.g. 10 x 796x796 sessions).

Where the RAM goes (measured with Suite2p 1.1 on 796x796 frames):
  - Concatenation, registration, and extraction work in batches, so their
    RAM use does not grow with the number of sessions.
  - ROI detection (sparsery) bins the movie into at most
    settings['detection']['nbins'] frames of float32 and makes several
    copies of it, peaking at ~4.5x the binned movie. With the Suite2p
    default nbins=5000 this is ~56 GB for 796x796 frames. This script
    lowers nbins to fit the budget (more frames get averaged per bin).
  - Registration metrics (PC-based, only used by the GUI's "View
    registration metrics") load 2000 frames and peak at ~13.5 GB for
    796x796 frames. This script skips them if they don't fit the budget.

Usage:
    python twophoton_preprocess_slim.py imag029 20260424 006-007-008-009-010 \\
        --settings s2p_settings_template.py --steps crdv --max-ram-gb 24

Once you have curated the results, use twophoton_split.py to split them
back into per-session folders.
"""

import os
import argparse
import json
from jaratoolbox import suite2ptools
from jaratoolbox.loadtwophoton import SbxReader, load_scanbox_mat_file

STEP_CODES = {
    'c': 'concatenate',
    'r': 'register',
    'd': 'detect',
    'v': 'deconvolve',
}

DETECTION_RAM_FACTOR = 4.5  # Peak detection RAM / size of float32 binned movie
REGMETRICS_NSAMP = 2000  # Frames Suite2p samples for registration metrics (when Ly or Lx > 700)
REGMETRICS_BYTES_PER_PIXEL = 10.6  # Peak regmetrics RAM / (nsamp * Ly * Lx)
BASE_RAM_GB = 3.0  # Python, torch, CUDA libraries, etc.
MIN_NBINS = 500
CHUNK_SIZE = 100  # Frames loaded at a time during concatenation


def parse_steps(steps_arg):
    try:
        return [STEP_CODES[code] for code in steps_arg]
    except KeyError as err:
        raise argparse.ArgumentTypeError(
            f"Unknown step code '{err.args[0]}'. Valid codes: "
            + ', '.join(f"{code} ({name})" for code, name in STEP_CODES.items()))


def total_ram_gb():
    return os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 1e9


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__,
                                      formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('subject', help="Subject ID, e.g. 'imag029'.")
    parser.add_argument('session_date', help="Session date, e.g. '20260424'.")
    parser.add_argument('session_ids', type=lambda s: s.split('-'),
                         help="Dash-separated session IDs to concatenate, e.g. 006-007.")
    parser.add_argument('--settings', default=None,
                         help='Path to a Python settings-override file (see '
                              's2p_settings_template.py). If omitted, uses '
                              'default_s2p_settings() unmodified.')
    parser.add_argument('--steps', type=parse_steps, default=list(STEP_CODES.values()),
                         help="Steps to run, as a string of one-letter codes (no separator): "
                              "c=concatenate, r=register, d=detect, v=deconvolve. "
                              "E.g. 'crdv' runs all four; 'rd' runs only register and detect. "
                              "Default: crdv (all steps).")
    parser.add_argument('--max-ram-gb', type=float, default=round(total_ram_gb() / 2, 1),
                         help='Approximate peak RAM budget for Suite2p, in GB. '
                              'Default: half of total system RAM.')
    parser.add_argument('--dry-run', action='store_true',
                         help='Resolve channels, load settings, and print the paths/settings '
                              'that would be used, without concatenating or running Suite2p.')
    return parser.parse_args()


def apply_ram_budget(settings_2p, Ly, Lx, max_ram_gb):
    """
    Lower detection nbins and disable registration metrics to fit max_ram_gb.

    Modifies settings_2p in place and returns it.
    """
    budget_bytes = (max_ram_gb - BASE_RAM_GB) * 1e9
    if budget_bytes <= 0:
        raise ValueError(f'--max-ram-gb must be larger than {BASE_RAM_GB} GB.')

    frame_bytes = Ly * Lx * 4  # float32
    budget_nbins = int(budget_bytes / (DETECTION_RAM_FACTOR * frame_bytes))
    detection = settings_2p.setdefault('detection', {})
    requested_nbins = detection.get('nbins', 5000)
    nbins = min(requested_nbins, budget_nbins)
    if nbins < MIN_NBINS:
        raise ValueError(f'A RAM budget of {max_ram_gb} GB only allows nbins={nbins} for '
                         f'{Ly}x{Lx} frames. Increase --max-ram-gb.')
    detection['nbins'] = nbins
    detection_gb = DETECTION_RAM_FACTOR * nbins * frame_bytes / 1e9 + BASE_RAM_GB
    print(f'Detection nbins: {nbins} (requested {requested_nbins}), '
          f'estimated peak ~{detection_gb:.1f} GB')

    regmetrics_gb = REGMETRICS_NSAMP * Ly * Lx * REGMETRICS_BYTES_PER_PIXEL / 1e9 + BASE_RAM_GB
    do_regmetrics = regmetrics_gb <= max_ram_gb
    settings_2p.setdefault('run', {})['do_regmetrics'] = do_regmetrics
    print(f'Registration metrics: {"on" if do_regmetrics else "off"} '
          f'(estimated peak ~{regmetrics_gb:.1f} GB)')
    return settings_2p


def check_disk_space(paths, anat_channel):
    """Raise an error if the fast disk can't hold the concatenated binaries."""
    n_out_channels = 1 if anat_channel is None else 2
    needed_bytes = 0
    for sbx_base in paths['sbx_file_list']:
        with SbxReader(sbx_base) as reader:
            needed_bytes += reader.num_frames * reader.lines_per_frame * reader.pixels_per_line * 2 * n_out_channels
    fast_dir = os.path.dirname(paths['concat_binary_path'])
    os.makedirs(fast_dir, exist_ok=True)
    stat = os.statvfs(fast_dir)
    free_bytes = stat.f_bavail * stat.f_frsize
    # Existing binaries get deleted and rewritten, so their space counts as free
    existing = [paths['concat_binary_path'],
                suite2ptools.chan2_binary_path_for_binary(paths['concat_binary_path'])]
    free_bytes += sum(os.path.getsize(f) for f in existing if os.path.exists(f))
    print(f'Disk: need ~{needed_bytes / 1e9:.1f} GB in {fast_dir}, '
          f'{free_bytes / 1e9:.1f} GB available')
    if needed_bytes > free_bytes:
        raise RuntimeError(f'Not enough disk space in {fast_dir} for the concatenated binary.')


def main():
    args = parse_args()
    channel, anat_channel = suite2ptools.resolve_channels(
        args.subject, args.session_date, args.session_ids)
    settings_2p = suite2ptools.load_s2p_settings(args.settings)
    steps = args.steps
    paths = suite2ptools.session_paths(args.subject, args.session_date, args.session_ids)

    sbxinfo = load_scanbox_mat_file(paths['mat_path'])
    Ly, Lx = int(sbxinfo['sz'][0]), int(sbxinfo['sz'][1])
    print(f'RAM budget: {args.max_ram_gb} GB (total system RAM {total_ram_gb():.1f} GB)')
    settings_2p = apply_ram_budget(settings_2p, Ly, Lx, args.max_ram_gb)

    if 'concatenate' in steps:
        check_disk_space(paths, anat_channel)

    if args.dry_run:
        print(f"steps: {steps}")
        print(f"channel: {channel}")
        print(f"anat_channel: {anat_channel}")
        print(f"settings:\n{json.dumps(settings_2p, indent=4)}")
        print(f"paths:\n{json.dumps(paths, indent=4)}")
        return

    result = suite2ptools.process_sessions(
        args.subject, args.session_date, args.session_ids, steps,
        channel=channel, anat_channel=anat_channel, chunk_size=CHUNK_SIZE,
        settings_2p=settings_2p)
    print(result)


if __name__ == '__main__':
    main()
