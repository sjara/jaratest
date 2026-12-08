"""
am_example_figures.py
Plots two amplitude-modulated sinusoids (AM rates of 4 Hz and 64 Hz) over 1 second, each saved as its own SVG with a
transparent background. The carrier is much slower than the tones used in the experiment so that the individual carrier
oscillations can be seen. Text styling matches poster_figures.py (Helvetica, editable SVG text, POSTER_TEXT_PT sizes).
Output: <this folder>/graphics/am_4Hz.svg and am_64Hz.svg
"""

import os
import numpy as np
import matplotlib as mpl
import matplotlib.pyplot as plt

mpl.rcParams['font.family'] = 'Helvetica'  # same as figparams.py
mpl.rcParams['svg.fonttype'] = 'none'  # text stays text (not outlines) in the SVG

POSTER_TEXT_PT = dict(tick=24, label=30)  # as in poster_figures.py
TICK_LABEL_PAD_PT = 5
AXIS_LABEL_PAD_PT = 8
LINE_SCALE = 2.0

MOD_RATES = [4, 64]  # Hz, AM rate
CARRIER_HZ = 256  # slow enough (8 cycles per 64 Hz envelope cycle) to resolve individual oscillations
DURATION = 1.0  # s
SAMPLE_RATE = 48000
FIG_SIZE = (8, 2)  # inches
LINE_WIDTH = 0.6 * LINE_SCALE
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'graphics')
TRANSPARENT_BACKGROUND = True


def am_signal(modRate, carrierRate=CARRIER_HZ, duration=DURATION, sampleRate=SAMPLE_RATE):
    """Time axis and 100%-depth amplitude-modulated sinusoid, envelope (1 + cos)/2 starting at 0."""
    t = np.arange(int(duration * sampleRate)) / sampleRate
    envelope = 0.5 * (1 - np.cos(2 * np.pi * modRate * t))
    return t, envelope * np.sin(2 * np.pi * carrierRate * t), envelope


def plot_am(modRate):
    t, signal, envelope = am_signal(modRate)
    fig, ax = plt.subplots(figsize=FIG_SIZE)
    ax.plot(t, signal, color='k', lw=LINE_WIDTH)
    ax.set_xlim(0, DURATION)
    ax.set_ylim(-1.1, 1.1)
    ax.set_xticks([0, 0.25, 0.5, 0.75, 1])
    ax.set_yticks([])
    ax.set_xlabel('Time (s)', fontsize=POSTER_TEXT_PT['label'], labelpad=mpl.rcParams['axes.labelpad'] + AXIS_LABEL_PAD_PT)
    ax.tick_params(axis='x', labelsize=POSTER_TEXT_PT['tick'], length=mpl.rcParams['xtick.major.size'] * LINE_SCALE,
                   width=mpl.rcParams['xtick.major.width'] * LINE_SCALE, pad=mpl.rcParams['xtick.major.pad'] + TICK_LABEL_PAD_PT)
    for side in ('top', 'right', 'left'):
        ax.spines[side].set_visible(False)
    ax.spines['bottom'].set_linewidth(mpl.rcParams['axes.linewidth'] * LINE_SCALE)
    return fig


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    for modRate in MOD_RATES:
        fig = plot_am(modRate)
        path = os.path.join(OUT_DIR, f'am_{modRate}Hz.svg')
        fig.savefig(path, bbox_inches='tight', pad_inches=0.4, transparent=TRANSPARENT_BACKGROUND)
        plt.close(fig)
        print('Saved', path)


if __name__ == '__main__':
    main()
