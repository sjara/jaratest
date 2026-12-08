import sys, os
sys.path.insert(0, '/Users/ramzyalmulla/research/jaralab/scripts/2025hemisym')
os.chdir('/Users/ramzyalmulla/research/jaralab/scripts/2025hemisym')
src = open('prototype_figures.py').read().split("for s_type in ['optoTuningAMtone'")[0]
ns = {'__name__': 'pf', '__file__': '/Users/ramzyalmulla/research/jaralab/scripts/2025hemisym/prototype_figures.py'}
exec(compile(src, 'prototype_figures.py', 'exec'), ns)
import numpy as np
pf = type('M', (), ns)
dbs = {}
for imp in ('LR', 'RL'):
    db = ns['load_implant_data'](imp)
    sel = ns['get_selected_cells'](db, ns['DEFAULT_SELECTION_METRICS'])
    dbs[imp] = (db, sel)
    print(imp, len(db), sel.sum())
