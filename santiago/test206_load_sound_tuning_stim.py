"""
Create arrays of stimuli for data saved with tkparadigms/sound_tuning.py
"""

import numpy as np
from jaratoolbox import loadbehavior
from jaratoolbox import behavioranalysis
from importlib import reload
reload(behavioranalysis)

stimfile = '/data/behavior/test000/test000_sound_tuning_20260721_001.h5'

bdata = loadbehavior.BehaviorData(stimfile)

stim_type_labels = bdata.labels['current_stim_type']
stim_type = bdata['current_stim_type']

am_rate = bdata['current_AM_rate']
possible_am_rates = np.unique(am_rate[stim_type == stim_type_labels['AM_noise']])

fade_direction = bdata['fade_direction']
possible_fade_directions = np.unique(fade_direction[stim_type == stim_type_labels['Fading_noise']])

extra_params = {
    stim_type_labels['AM_noise']: (am_rate, possible_am_rates),
    stim_type_labels['Fading_noise']: (fade_direction, possible_fade_directions),
}

trials_each_cond_by_type = behavioranalysis.find_trials_each_stim_condition(
    stim_type, extra_params)

for stype, trials_each_sub_cond in trials_each_cond_by_type.items():
    sub_values = extra_params[stype][1]
    for indv, val in enumerate(sub_values):
        print((stim_type_labels[stype], val), trials_each_sub_cond[:, indv].sum())
