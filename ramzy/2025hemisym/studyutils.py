"""
Functions for 2025hemisym project.
"""

import os
import numpy as np
from jaratoolbox import settings,spikesanalysis,behavioranalysis,ephyscore,loadneuropix
from joblib import Parallel,delayed
import importlib
from scipy import stats
from scipy import optimize
from scipy.signal import savgol_filter
import studyparams 
import warnings
import functools
import hashlib
import pickle


warnings.simplefilter('ignore')


def find_tone_responsive_cells(celldb, eventKey='Evoked',frThreshold=10, allreagents=True,
                               sessionType='optoTuningFreq'):
    """
    Find cells that are responsive to at least one of the pure tones tested during tuning.

    Args:
        celldb (pandas.DataFrame): The celldb dataframe.
        frThreshold (float): The minimum firing rate to consider a cell responsive.
        allreagents (bool): If True, the cell must be responsive under all reagent conditions.
    Returns:
        responsive (np.array): Each item is a boolean.
    """
    N_FREQ = 16
    # Apply bonferroni correction
    alpha = 0.05/N_FREQ
    modRates = studyparams.SESSION_MODRATES[sessionType]
    responsive = np.zeros(len(celldb),dtype=bool)
        
    for mod in modRates:
        responsive |= (((celldb[f'{mod}Hz_offToneResponseMinPval'+eventKey] <= alpha)))

        

    # for mod in modRates:
    #     responsive &= ((celldb[f'{mod}Hz_offToneResponseMinPval'+eventKey] <= alpha) &
    #                    ((celldb[f'{mod}Hz_offToneFiringRateBestFreq'+eventKey] >= frThreshold) | 
    #                     (celldb[f'{mod}Hz_offToneBaselineFiringRate'] >= frThreshold)))
    # responsive = np.ones(len(celldb),dtype=bool)    
    # for mod in modRates:
    #     responsive &= ((celldb[f'{mod}Hz_offToneResponseMinPval'+eventKey] <= alpha) | \
    #                    ((celldb[f'{mod}Hz_offToneDiscrimBestFreq'+eventKey] >= studyparams.MIN_DPRIME))) 
        
    #     responsive &= (celldb[f'{mod}Hz_offToneFiringRateBestFreq'+eventKey] >= frThreshold)

    return responsive


def find_tuning_correlated_cells(celldb, eventKey='Evoked', minR=studyparams.MIN_LASER_FIT_R,
                                 sessionType='optoTuningAMtone'):
    """
    Find cells whose laser-off and laser-on tuning curves are correlated (Pearson r >= minR)
    for every AM rate. Cells with an invalid fit (r is NaN) are excluded.

    Args:
        celldb (pandas.DataFrame): The celldb dataframe. Needs the columns from
                                   compute_laser_linear_modulation.
        minR (float): Minimum correlation coefficient (signed, so anti-correlated cells fail).
    Returns:
        correlated (np.array): Each item is a boolean.
    """
    correlated = np.ones(len(celldb), dtype=bool)
    for mod in studyparams.SESSION_MODRATES[sessionType]:
        r = celldb[f'{mod}Hz_ToneLaserFitRvalue{eventKey}'].values.astype(float)
        correlated &= (r >= minR)  # NaN compares False
    return correlated


def find_laser_modulated_cells(celldb, eventKey='Evoked', sessionType='optoTuningAMtone',
                               method='ols', kinds=('Gain', 'Offset')):
    """
    Find cells whose tuning was significantly modulated by the laser (linear-fit CI excludes
    slope=1 for 'Gain', or intercept=0 for 'Offset') for at least one AM rate.

    Args:
        celldb (pandas.DataFrame): The celldb dataframe. Needs the columns from
                                   compute_laser_linear_modulation.
        method (str): Fit method whose columns to use ('ols', 'bootstrap' or 'deming').
        kinds (tuple): Which modulation types count: any of 'Gain' (slope), 'Offset' (intercept).
    Returns:
        modulated (np.array): Each item is a boolean.
    """
    methodTag = '' if method == 'ols' else method.capitalize()
    modulated = np.zeros(len(celldb), dtype=bool)
    for mod in studyparams.SESSION_MODRATES[sessionType]:
        for kind in kinds:
            modulated |= celldb[f'{mod}Hz_ToneLaser{methodTag}{kind}Modulated{eventKey}'].values.astype(bool)
    return modulated

def find_laser_linfit_sig_cells(celldb, eventKey='Evoked', sessionType='optoTuningAMtone',kinds=('Gain',)):
    """
    Find cells whose tuning was significantly modulated by the laser (linear-fit CI excludes
    slope=1 for 'Gain', or intercept=0 for 'Offset') for at least one AM rate.

    Args:
        celldb (pandas.DataFrame): The celldb dataframe. Needs the columns from
                                   compute_laser_linear_modulation.
        method (str): Fit method whose columns to use ('ols', 'bootstrap' or 'deming').
        kinds (tuple): Which modulation types count: any of 'Gain' (slope), 'Offset' (intercept).
    Returns:
        modulated (np.array): Each item is a boolean.
    """
    modulated = np.zeros(len(celldb), dtype=bool)
    for mod in studyparams.SESSION_MODRATES[sessionType]:
        for kind in kinds:
            modulated |= (celldb[f'{mod}Hz_ToneLaser{kind}Modulated{eventKey}'].values.astype(bool)) 

    return modulated

def find_steady_cells(celldb, params, maxChangeFactor=1.2,sessionType='optoTuningFreq'):
    """
    Find cells that are steady during the pure tone presentation.

    Args:
        celldb (pandas.DataFrame): The celldb dataframe.
        params (list): List of strings with the names of the parameters to check.
        maxChangeFactor (float): The maximum factor by which the parameter can change
                                 to be considered steady.
    Returns:
        steady (np.array): Each item is a boolean.
    """
    steady = np.ones(len(celldb), dtype=bool)
    if 'AMtone' in sessionType:
        reagents = studyparams.REAGENTS[sessionType]
        sessionPre = studyparams.SESSION_PREFIXES[sessionType]

    
        prefixes = [reagent+sessionPre for reagent in reagents]
        modRates = studyparams.SESSION_MODRATES[sessionType]
        
        for param in params:
            if "Laser" in param:
                offString = f'{modRates[0]}Hz_onTone'
                offParam = celldb[offString+param]

                for mod in studyparams.SESSION_MODRATES['optoTuningAMtone']:
                    prefix = f'{mod}Hz_onTone'
                    changeParam = (celldb[prefix+param] / offParam )
                    steadyThisParam =  ( (changeParam < maxChangeFactor) & (changeParam > 1/maxChangeFactor) )
                    steady &= steadyThisParam

            else:
                for mod in modRates:
                    offString = f'{mod}Hz_offTone'
                    offParam = celldb[offString+param]

                    
                    for prefix in prefixes:
                        if prefix[:3] in offString and 'off' not in prefix:
                            changeParam = (celldb[prefix+param] / offParam )
                            steadyThisParam =  ( (changeParam < maxChangeFactor) & (changeParam > 1/maxChangeFactor) )
                            steady &= steadyThisParam
                    # print(sum(steady))
    else:
        reagents = studyparams.REAGENTS[sessionType]
        sessionPre = studyparams.SESSION_PREFIXES[sessionType]
        prefixes = [reagent+sessionPre for reagent in reagents]
        for param in params:
            changeParam = (celldb[prefixes[0]+param] / celldb[prefixes[1]+param] )
            steadyThisParam =  ( (changeParam < maxChangeFactor) & (changeParam > 1/maxChangeFactor) )
            steady = steady & steadyThisParam
    return steady


def find_freq_selective(celldb, eventKey='Evoked', 
                        minR2=studyparams.MIN_PVAL,
                        minD=studyparams.MIN_DPRIME,
                        minFano=studyparams.MIN_FANO,
                        sessionType='optoTuningFreq'):
    """
    Find cells that are frequency selective and have a good fit.

    Args:
        celldb (pandas.DataFrame): The celldb dataframe.
        minR2 (float): The minimum r-square to consider a cell frequency selective.
    Returns:
        freqSelective (np.array): Each item is a boolean.
    """
    sessionPre = studyparams.SESSION_PREFIXES[sessionType]
    reagents = studyparams.REAGENTS[sessionType]
    prefixes = [reagent+sessionPre for reagent in reagents if 'off' in reagent]
    freqSelectiveOff = (celldb[prefixes[0]+'SelectivityPval'+eventKey] <= minR2) 
    goodFRratio = (celldb[prefixes[0]+'AvgEvokedFiringRate'+eventKey]/celldb[prefixes[0]+'FiringRateBestFreq'+eventKey] <0.6)
    goodDoff = (celldb[prefixes[0]+'DiscrimBestFreq'+eventKey]>=minD)
    goodFano = (celldb[prefixes[0]+'FanoFactor'+eventKey] >= minFano)
    goodFI = (celldb[prefixes[0]+'FanoIndex'+eventKey] >= minFano)
    # goodZ = (celldb[prefixes[0]+'ZscoreBestFreq'+eventKey] >= minFano)
    goodSI = (celldb[prefixes[0]+'SelectivityIndex'+eventKey] >= minFano)
    highFiring = (celldb[prefixes[0]+'FiringRateBestFreq'+eventKey] >= studyparams.FR_THRESHOLD)
    for prefix in prefixes[1:]:
        goodFRratio &= (celldb[prefix+'AvgEvokedFiringRate'+eventKey]/celldb[prefix+'FiringRateBestFreq'+eventKey] <0.6)
        goodFano |= (celldb[prefix+'FanoFactor'+eventKey] >= minFano)
        goodFI &= (celldb[prefix+'FanoIndex'+eventKey] >= minFano)
        # goodZ |= (celldb[prefix+'ZscoreBestFreq'+eventKey] >= minFano)
        goodSI &= (celldb[prefix+'SelectivityIndex'+eventKey] >= minFano)
        freqSelectiveOff &= (celldb[prefix+'SelectivityPval'+eventKey] <= minR2)
        goodDoff &= (celldb[prefix+'DiscrimBestFreq'+eventKey] >= minD)
        highFiring &= (celldb[prefix+'FiringRateBestFreq'+eventKey] >= studyparams.FR_THRESHOLD)
    
    # freqSelectiveOn = (celldb[prefixes[1]+'SelectivityPval'+eventKey]<0.05)
    # goodFitOff = (celldb[prefixes[0]+'GaussianRsquare'+eventKey] > minR2)
    # goodFitOn = (celldb[prefixes[-1]+'GaussianRsquare'+eventKey] > minR2)
    return freqSelectiveOff #| goodZ  #| goodFano #& highFiring #& goodDoff #(freqSelectiveOff & goodFitOff) #| (freqSelectiveOn & goodFitOn)
    
    
def find_good_gaussian_fit(celldb,eventKey='Evoked', minR2=0.05,sessionType = 'optoTuningFreq'):
    """
    Find cells that have a good Gaussian fit in both pre and saline conditions.

    Args:
        celldb (pandas.DataFrame): The celldb dataframe.
        minR2 (float): The minimum r-square to consider a cell frequency selective.
    Returns:
        goodFit (np.array): Each item is a boolean.
    """

    sessionPre = studyparams.SESSION_PREFIXES[sessionType]
    reagents = studyparams.REAGENTS[sessionType]


    if 'poni' in sessionType:
        prefixes = [reagent+sessionPre for reagent in reagents]
    else:
        prefixes = [reagent+sessionPre for reagent in reagents]

    goodFit = (celldb[prefixes[0]+'GaussianRsquare'+eventKey] > minR2)

    if 'optoTuningAMtone' in sessionType:
        goodFit = ((celldb['4Hz_offTone'+'GaussianRsquare'+eventKey] >= minR2) | \
                    (celldb['64Hz_offTone'+'GaussianRsquare'+eventKey] >= minR2)) 

    # if 'poni' in sessionType:
    #     for prefix in prefixes:
    #         goodFit &= (celldb[prefix+'GaussianRsquare'+eventKey] > minR2)

    return goodFit 

def find_good_dprime(celldb, eventKey = 'Evoked',minDisc=0.2, sessionType='optoTuningAMtone',
                     frThreshold=studyparams.FR_THRESHOLD):
    sessionPre = studyparams.SESSION_PREFIXES[sessionType]
    reagents = studyparams.REAGENTS[sessionType]

    prefixes = [reagent+sessionPre for reagent in reagents]


    goodDprime = np.zeros(len(celldb),dtype=bool)

    for prefix in prefixes:
        goodDprime |= (celldb[prefix + 'DiscrimBestFreq'+eventKey] >= minDisc) 


    return goodDprime

def moving_average(data, window_size=studyparams.SMOOTHING_WINDOW):
    """
    Calculates the simple moving average of a 1D NumPy array.

    Args:
        data (np.ndarray): The input 1D NumPy array.
        window_size (int): The size of the moving average window.

    Returns:
        np.ndarray: The smoothed array.
    """
    if window_size <= 0:
        raise ValueError("Window size must be a positive integer.")
    if window_size > len(data):
        raise ValueError("Window size cannot be greater than the data length.")

    # Create a kernel of ones for averaging
    kernel = np.ones(window_size) / window_size

    # Convolve the data with the kernel
    # mode='same' to ensure data keeps the same shape, should not be an issue with smaller window sizes
    
    smoothed_data = np.convolve(data, kernel, mode='same')
    # smoothed_data = savgol_filter(data,window_size,2)
    

    return smoothed_data



def find_best_time_keys(celldb,metric,
                        eventKeys=studyparams.EVENT_KEYS,
                        sessionType='optoTuningFreq'):
    if metric in ['Ntrials','BaselineFiringRate','BaselineFiringRate']:
        print('Invalid Metric!')
        return 0
    
    greaterThans = ['GaussianA','GaussianRsquare','GaussianMaxChange','DiscrimBestFreq','FanoFactor','SelectivityKstat',
                    'SigmaAvgFR','DiscrimRatio','SelectivityIndex','FanoIndex','EvokedSigmaRMS']
    lessThans = ['ResponseMinPval','GaussianSigma','SelectivityPval','GaussianBandwidth']
    sessionPre = studyparams.SESSION_PREFIXES[sessionType]
    reagents = studyparams.REAGENTS[sessionType]
    bestKeys=[np.zeros(len(celldb),dtype='U15')+'Evoked' for i in range(len(reagents))]

    # for indr in range(len(reagents)):
    #     prefix = str(reagents[indr].replace('on','off').replace('C1','off').replace('C2','off'))+sessionPre
    #     bestKey = 'Evoked'
    #     cellInd = 0
        
    #     for indRow,dbRow in celldb.iterrows():
    #         for tKey in eventKeys:
    #             metricBestKey = dbRow[prefix+metric+bestKey]#*dbRow[prefix+'GaussianRsquare'+bestKey]
    #             metricThisKey = dbRow[prefix+metric+tKey]#*dbRow[prefix+'GaussianRsquare'+tKey]

    #             if metric in greaterThans and metricThisKey > metricBestKey:
    #                 bestKey = tKey

    #             elif metric in lessThans and metricThisKey < metricBestKey:
    #                 bestKey = tKey

    #             elif metric in ['BestFreq'] :
    #                 changeParamThisKey = (np.log2(celldb[prefix+metric+tKey])/np.log2(celldb[prefix+metric+tKey]))
    #                 changeParamBestKey = (np.log2(celldb[prefix+metric+bestKey])/np.log2(celldb[prefix+metric+bestKey]))

    #                 if changeParamThisKey < changeParamBestKey:
    #                     bestKey = tKey
                
    #             bestKeys[indr][cellInd] = bestKey
    #         cellInd += 1

    bestKey = eventKeys[0]
    cellInd = 0
    
    for indRow,dbRow in celldb.iterrows():
        for tKey in eventKeys[1:]:
            if 'Pval' in metric:
                metricBestKey = np.prod(np.concat([[dbRow[f'{mod}Hz_offTone'+metric+bestKey],dbRow[f'{mod}Hz_onTone'+metric+bestKey]] for mod in studyparams.SESSION_MODRATES[sessionType]]))
                metricThisKey = np.prod(np.concat([[dbRow[f'{mod}Hz_offTone'+metric+tKey],dbRow[f'{mod}Hz_onTone'+metric+tKey]] for mod in studyparams.SESSION_MODRATES[sessionType]]))
            else:
                metricBestKey = np.sum(np.concat([[dbRow[f'{mod}Hz_offTone'+metric+bestKey],dbRow[f'{mod}Hz_onTone'+metric+bestKey]] for mod in studyparams.SESSION_MODRATES[sessionType]]))
                metricThisKey = np.sum(np.concat([[dbRow[f'{mod}Hz_offTone'+metric+tKey],dbRow[f'{mod}Hz_onTone'+metric+tKey]] for mod in studyparams.SESSION_MODRATES[sessionType]]))
            
            if metric == 'SelectivityPval':
                othermetric = 'DiscrimBestFreq'
                metricBestKey /= np.sum(np.concat([[dbRow[f'{mod}Hz_offTone'+othermetric+bestKey],dbRow[f'{mod}Hz_onTone'+othermetric+bestKey]] for mod in studyparams.SESSION_MODRATES[sessionType]]))
                metricThisKey /= np.sum(np.concat([[dbRow[f'{mod}Hz_offTone'+othermetric+tKey],dbRow[f'{mod}Hz_onTone'+othermetric+tKey]] for mod in studyparams.SESSION_MODRATES[sessionType]]))

                # othermetric = 'ResponseMinPval'
                # metricBestKey *= np.prod(np.concat([[dbRow[f'{mod}Hz_offTone'+othermetric+bestKey],dbRow[f'{mod}Hz_onTone'+othermetric+bestKey]] for mod in studyparams.SESSION_MODRATES[sessionType]]))
                # metricThisKey *= np.prod(np.concat([[dbRow[f'{mod}Hz_offToqne'+othermetric+tKey],dbRow[f'{mod}Hz_onTone'+othermetric+tKey]] for mod in studyparams.SESSION_MODRATES[sessionType]]))
            # elif 'FanoFactor' in metric or 'SigmaAvgFR' in metric:
            #     othermetric = 'FanoIndex'
            #     metricBestKey *= np.sum(np.concat([[abs(dbRow[f'{mod}Hz_offTone'+othermetric+bestKey]),abs(dbRow[f'{mod}Hz_onTone'+othermetric+bestKey])] for mod in studyparams.SESSION_MODRATES[sessionType]]))
            #     metricThisKey *= np.sum(np.concat([[abs(dbRow[f'{mod}Hz_offTone'+othermetric+tKey]),abs(dbRow[f'{mod}Hz_onTone'+othermetric+tKey])] for mod in studyparams.SESSION_MODRATES[sessionType]]))
                
                # othermetric = 'EvokedSigmaRMS'
                # metricBestKey /= np.prod(np.concat([[dbRow[f'{mod}Hz_offTone'+othermetric+bestKey],dbRow[f'{mod}Hz_onTone'+othermetric+bestKey]] for mod in studyparams.SESSION_MODRATES[sessionType]]))
                # metricThisKey /= np.prod(np.concat([[dbRow[f'{mod}Hz_offTone'+othermetric+tKey],dbRow[f'{mod}Hz_onTone'+othermetric+tKey]] for mod in studyparams.SESSION_MODRATES[sessionType]]))

            # elif metric == 'SelectivityKstat':
            #     metricBestKey *= np.sum([np.sum([dbRow[f'{mod}Hz_offToneFiringRateBestFreq'+bestKey],dbRow[f'{mod}Hz_onToneFiringRateBestFreq'+bestKey]]) for mod in studyparams.SESSION_MODRATES[sessionType]])
            #     metricThisKey *= np.sum([np.sum([dbRow[f'{mod}Hz_offToneFiringRateBestFreq'+tKey],dbRow[f'{mod}Hz_onToneFiringRateBestFreq'+tKey]]) for mod in studyparams.SESSION_MODRATES[sessionType]])

            elif 'GaussianA' in metric:
                metricBestKey = np.sum(np.concat([[abs(dbRow[f'{mod}Hz_offTone'+metric+bestKey]),abs(dbRow[f'{mod}Hz_onTone'+metric+bestKey])] for mod in studyparams.SESSION_MODRATES[sessionType]]))
                metricThisKey = np.sum(np.concat([[abs(dbRow[f'{mod}Hz_offTone'+metric+tKey]),abs(dbRow[f'{mod}Hz_onTone'+metric+tKey])] for mod in studyparams.SESSION_MODRATES[sessionType]]))

            if metric in greaterThans and metricThisKey > metricBestKey:
                bestKey = tKey

            elif metric in lessThans and metricThisKey < metricBestKey:
                bestKey = tKey

        for indr in range(len(reagents)):
            bestKeys[indr][cellInd] = bestKey
        cellInd += 1
        
            
    return bestKeys

def modulation_index(vec1, vec2):
    """
    Calculate the modulation index between two vectors.

    Args:
        vec1 (np.array): The first vector.
        vec2 (np.array): The second vector.
    Returns:
        modIndex (float): The modulation index.
    """
    modIndex = (vec2 - vec1) / (vec1 + vec2)
    return modIndex


LASER_FIT_FIELDS = ['Slope', 'SlopeCIlow', 'SlopeCIhigh',
                    'Intercept', 'InterceptCIlow', 'InterceptCIhigh',
                    'Rsquare', 'Rvalue', 'Npoints']


@functools.lru_cache(maxsize=None)
def _bootstrap_indices(nPoints, nBoot, seed):
    """Bootstrap resample indices. Cached since the seed is fixed, so every fit of the same size reuses them."""
    return np.random.default_rng(seed).integers(0, nPoints, size=(nBoot, nPoints))


@functools.lru_cache(maxsize=None)
def _t_crit(alpha, df):
    return stats.t.ppf(1 - alpha/2, df)


def _deming_slope_intercept(x, y, delta=1.0):
    """
    Deming regression slope/intercept; works on the last axis so x, y can be (nBoot, nPoints).
    delta = var(error in y) / var(error in x); delta=1 is orthogonal regression.
    Returns NaN where the slope is undefined (no covariance between x and y).
    """
    n = x.shape[-1]
    xm = x.mean(axis=-1, keepdims=True)
    ym = y.mean(axis=-1, keepdims=True)
    sxx = ((x - xm)**2).sum(axis=-1) / (n - 1)
    syy = ((y - ym)**2).sum(axis=-1) / (n - 1)
    sxy = ((x - xm) * (y - ym)).sum(axis=-1) / (n - 1)
    with np.errstate(divide='ignore', invalid='ignore'):
        slope = (syy - delta*sxx + np.sqrt((syy - delta*sxx)**2 + 4*delta*sxy**2)) / (2*sxy)
    slope = np.where(sxy == 0, np.nan, slope)
    intercept = ym[..., 0] - slope * xm[..., 0]
    return slope, intercept


def _ols_slope_intercept(x, y):
    """OLS slope/intercept on the last axis (so x, y can be (nBoot, nPoints)). NaN if x is constant."""
    xm = x.mean(axis=-1, keepdims=True)
    ym = y.mean(axis=-1, keepdims=True)
    sxx = ((x - xm)**2).sum(axis=-1)
    sxy = ((x - xm) * (y - ym)).sum(axis=-1)
    with np.errstate(divide='ignore', invalid='ignore'):
        slope = np.where(sxx == 0, np.nan, sxy / sxx)
    intercept = ym[..., 0] - slope * xm[..., 0]
    return slope, intercept


def fit_laser_linear_model(frOff, frOn, alpha=0.05, minPoints=3, method='ols',
                           delta=1.0, nBoot=2000, seed=0):
    """
    Fit an OLS linear model FRon = slope*FRoff + intercept across stimuli for one cell.

    A slope CI that excludes 1 indicates multiplicative (>1) or divisive (<1) modulation.
    An intercept CI that excludes 0 indicates additive (>0) or subtractive (<0) modulation.

    Args:
        frOff (np.array): Firing rate for each stimulus with laser off.
        frOn (np.array): Firing rate for each stimulus with laser on.
        alpha (float): Significance level for the (1-alpha) confidence intervals.
        minPoints (int): Minimum number of valid (finite) points required to fit.
        method (str): 'ols' (least squares, t-based CI), 'bootstrap' (same least squares
                      estimate, but percentile bootstrap CI over stimuli) or 'deming'
                      (errors-in-variables regression, which avoids the slope attenuation OLS has
                      when frOff is noisy; bootstrap CI over stimuli).
        delta (float): Deming only: var(error in frOn) / var(error in frOff).
        nBoot (int): Bootstrap methods: number of bootstrap resamples.
        seed (int): Bootstrap methods: random seed, so results are reproducible.
    Returns:
        fitResult (dict): Keys from LASER_FIT_FIELDS plus 'SlopeSig', 'InterceptSig' (bool),
                          'SlopeSign', 'InterceptSign' (-1, 0, +1) and 'Status' (str).
                          Values are NaN (flags False/0) when the fit is invalid.
    """
    fitResult = {field: np.nan for field in LASER_FIT_FIELDS}
    fitResult.update({'SlopeSig': False, 'InterceptSig': False,
                      'SlopeSign': 0, 'InterceptSign': 0, 'Status': 'ok'})
    try:
        frOff = np.asarray(frOff, dtype=float).ravel()
        frOn = np.asarray(frOn, dtype=float).ravel()
    except (TypeError, ValueError):
        fitResult['Status'] = 'badInput'
        return fitResult
    if frOff.shape != frOn.shape:
        fitResult['Status'] = 'lengthMismatch'
        return fitResult

    valid = np.isfinite(frOff) & np.isfinite(frOn)
    nPoints = int(valid.sum())
    fitResult['Npoints'] = nPoints
    if nPoints < max(minPoints, 3):
        fitResult['Status'] = 'tooFewPoints'
        return fitResult
    frOff, frOn = frOff[valid], frOn[valid]
    if np.ptp(frOff) == 0:
        fitResult['Status'] = 'constantOff'
        return fitResult

    if method == 'ols':
        res = stats.linregress(frOff, frOn)
        tCrit = _t_crit(alpha, nPoints - 2)
        slopeSE = res.stderr if np.isfinite(res.stderr) else 0.0
        interceptSE = res.intercept_stderr if np.isfinite(res.intercept_stderr) else 0.0

        fitResult['Slope'] = res.slope
        fitResult['SlopeCIlow'] = res.slope - tCrit*slopeSE
        fitResult['SlopeCIhigh'] = res.slope + tCrit*slopeSE
        fitResult['Intercept'] = res.intercept
        fitResult['InterceptCIlow'] = res.intercept - tCrit*interceptSE
        fitResult['InterceptCIhigh'] = res.intercept + tCrit*interceptSE
        fitResult['Rsquare'] = res.rvalue**2 if np.isfinite(res.rvalue) else np.nan
        fitResult['Rvalue'] = res.rvalue
    elif method in ('deming', 'bootstrap'):
        if method == 'deming':
            estimator = lambda x, y: _deming_slope_intercept(x, y, delta)
        else:
            estimator = _ols_slope_intercept
        slope, intercept = estimator(frOff, frOn)
        slope, intercept = float(slope), float(intercept)
        if not np.isfinite(slope):
            fitResult['Status'] = 'degenerate'  # No covariance between off and on
            return fitResult
        bootInds = _bootstrap_indices(nPoints, nBoot, seed)
        bootSlopes, bootIntercepts = estimator(frOff[bootInds], frOn[bootInds])
        okBoot = np.isfinite(bootSlopes)
        if okBoot.mean() < 0.5:
            fitResult['Status'] = 'bootstrapUnstable'
            return fitResult
        pcts = [100*alpha/2, 100*(1 - alpha/2)]
        fitResult['Slope'] = slope
        fitResult['SlopeCIlow'], fitResult['SlopeCIhigh'] = np.percentile(bootSlopes[okBoot], pcts)
        fitResult['Intercept'] = intercept
        fitResult['InterceptCIlow'], fitResult['InterceptCIhigh'] = np.percentile(bootIntercepts[okBoot], pcts)
        r = np.corrcoef(frOff, frOn)[0, 1]
        fitResult['Rsquare'] = r**2 if np.isfinite(r) else np.nan
        fitResult['Rvalue'] = r
    else:
        raise ValueError(f"Unknown method '{method}'. Use 'ols', 'bootstrap' or 'deming'.")

    if fitResult['SlopeCIhigh'] < 1:
        fitResult['SlopeSig'], fitResult['SlopeSign'] = True, -1
    elif fitResult['SlopeCIlow'] > 1:
        fitResult['SlopeSig'], fitResult['SlopeSign'] = True, 1
    if fitResult['InterceptCIhigh'] < 0:
        fitResult['InterceptSig'], fitResult['InterceptSign'] = True, -1
    elif fitResult['InterceptCIlow'] > 0:
        fitResult['InterceptSig'], fitResult['InterceptSign'] = True, 1
    return fitResult


def laser_fit_columns_exist(celldb, sessionType, eventKeys=studyparams.EVENT_KEYS, method='ols'):
    """
    Check whether the columns made by compute_laser_linear_modulation are already in celldb
    (e.g., loaded from a saved database), so the fits do not need to be recalculated.
    Only event windows whose firing-rate columns are in celldb are required, since the others
    are skipped by compute_laser_linear_modulation.

    Returns:
        (bool) True if every column that would be computed is already present.
    """
    methodTag = '' if method == 'ols' else method.capitalize()
    nExpected = 0
    for mod in studyparams.SESSION_MODRATES[sessionType]:
        for tKey in eventKeys:
            if (f'{mod}Hz_offToneFiringRateEachFreq{tKey}' not in celldb.columns or
                    f'{mod}Hz_onToneFiringRateEachFreq{tKey}' not in celldb.columns):
                continue
            prefix = f'{mod}Hz_ToneLaser{methodTag}'
            names = ([prefix+'Fit'+field+tKey for field in LASER_FIT_FIELDS] +
                     [prefix+'FitStatus'+tKey] +
                     [prefix+kind+suffix+tKey for kind in ('Gain', 'Offset') for suffix in ('Modulated', 'Sign')])
            if not all(name in celldb.columns for name in names):
                return False
            nExpected += 1
    return nExpected > 0


def compute_laser_linear_modulation(celldb, sessionType, eventKeys=studyparams.EVENT_KEYS,
                                    alpha=0.05, method='ols', **fitKwargs):
    """
    Fit laser-on vs laser-off tuning curves (FiringRateEachFreq) with a linear model for
    every cell, mod rate and event window.

    Args:
        celldb (pandas.DataFrame): The celldb dataframe.
        sessionType (str): Session type (used to find mod rates).
        eventKeys (list): Event windows to analyze.
        alpha (float): Significance level for confidence intervals.
        method (str): 'ols', 'bootstrap' or 'deming' (see fit_laser_linear_model). Extra keyword arguments
                      (delta, nBoot, seed) are passed to the fit.
    Returns:
        newColumns (dict): Column name -> array (len(celldb)). With tag = '' for OLS and
            'Bootstrap' / 'Deming' for those methods, names are
            '{mod}Hz_ToneLaser{tag}Fit{Field}{tKey}' for fields in LASER_FIT_FIELDS and 'Status', plus
            '{mod}Hz_ToneLaser{tag}GainModulated{tKey}', '{mod}Hz_ToneLaser{tag}GainSign{tKey}',
            '{mod}Hz_ToneLaser{tag}OffsetModulated{tKey}', '{mod}Hz_ToneLaser{tag}OffsetSign{tKey}'.
    """
    nCells = len(celldb)
    newColumns = {}
    methodTag = '' if method == 'ols' else method.capitalize()
    for mod in studyparams.SESSION_MODRATES[sessionType]:
        for tKey in eventKeys:
            offKey = f'{mod}Hz_offToneFiringRateEachFreq{tKey}'
            onKey = f'{mod}Hz_onToneFiringRateEachFreq{tKey}'
            if offKey not in celldb.columns or onKey not in celldb.columns:
                print(f'Warning: missing {offKey} or {onKey}. Skipping linear laser fit.')
                continue
            prefix = f'{mod}Hz_ToneLaser{methodTag}'
            cols = {field: np.full(nCells, np.nan) for field in LASER_FIT_FIELDS}
            status = np.empty(nCells, dtype=object)
            gainSig = np.zeros(nCells, dtype=bool)
            gainSign = np.zeros(nCells, dtype=int)
            offsetSig = np.zeros(nCells, dtype=bool)
            offsetSign = np.zeros(nCells, dtype=int)
            for indc, (frOff, frOn) in enumerate(zip(celldb[offKey], celldb[onKey])):
                fit = fit_laser_linear_model(frOff, frOn, alpha=alpha, method=method, **fitKwargs)
                for field in LASER_FIT_FIELDS:
                    cols[field][indc] = fit[field]
                status[indc] = fit['Status']
                gainSig[indc], gainSign[indc] = fit['SlopeSig'], fit['SlopeSign']
                offsetSig[indc], offsetSign[indc] = fit['InterceptSig'], fit['InterceptSign']
            for field in LASER_FIT_FIELDS:
                newColumns[prefix+'Fit'+field+tKey] = cols[field]
            newColumns[prefix+'FitStatus'+tKey] = status
            newColumns[prefix+'GainModulated'+tKey] = gainSig
            newColumns[prefix+'GainSign'+tKey] = gainSign
            newColumns[prefix+'OffsetModulated'+tKey] = offsetSig
            newColumns[prefix+'OffsetSign'+tKey] = offsetSign
    return newColumns

# -- Additional tuning-selectivity metrics (computed from the stored tuning curves) --
# Column names follow the usual scheme: reagent+'Tone'+Name+eventKey (e.g., '4Hz_offToneOmegaSquaredEvoked').
TUNING_METRIC_NAMES = ['OmegaSquared',
                       'FisherInfoMean', 'FisherInfoMax', 'FisherInfoCorrected',
                       'GaussianBandwidth',
                       'RickerSigma', 'RickerBandwidth', 'RickerRsquare']

# Tone frequencies are assumed to be log-spaced between 2 and 40 kHz (the fallback used by
# prototype_figures.get_stim_frequencies). Used as the x-axis (in octaves) for the Ricker fit.
STIM_OCTAVES = np.log2(np.logspace(np.log10(2000), np.log10(40000), studyparams.N_FREQ))

# Full width at half maximum of the Ricker central lobe, in units of its sigma
RICKER_FWHM_FACTOR = 2 * optimize.brentq(lambda u: (1 - u**2) * np.exp(-u**2 / 2) - 0.5, 0, 1)


def ricker(x, a, x0, sigma, y0):
    """Ricker (Mexican hat) wavelet: a*(1-u^2)*exp(-u^2/2) + y0, with u=(x-x0)/sigma."""
    u2 = ((x - x0) / sigma)**2
    return a * (1 - u2) * np.exp(-u2 / 2) + y0


def fit_ricker(meanRates, octaves=STIM_OCTAVES):
    """
    Fit a Ricker wavelet to a tuning curve, with the same bounds as the Gaussian fit in process_cell.

    Args:
        meanRates (np.array): Mean firing rate for each frequency.
        octaves (np.array): Position of each frequency (octaves).
    Returns:
        (sigma, rsquare): Width parameter (octaves) and fit R-square. NaN if the fit is not possible.
    """
    meanRates = np.asarray(meanRates, dtype=float)
    if len(meanRates) != len(octaves) or not np.all(np.isfinite(meanRates)) or np.ptp(meanRates) == 0:
        return np.nan, np.nan
    baseline = meanRates.min()
    p0 = [meanRates.max() - baseline, octaves[np.argmax(meanRates)], 1.0, baseline]
    bounds = ([0, octaves[0], studyparams.MIN_SIGMA, 0], [np.inf, octaves[-1], studyparams.MAX_SIGMA, np.inf])
    try:
        params, _ = optimize.curve_fit(ricker, octaves, meanRates, p0=p0, bounds=bounds, maxfev=2000)
    except (RuntimeError, ValueError):
        return np.nan, np.nan
    ssTotal = np.sum((meanRates - meanRates.mean())**2)
    ssResid = np.sum((meanRates - ricker(octaves, *params))**2)
    return params[2], 1 - ssResid/ssTotal


def tuning_metrics_one_cell(meanRates, sigmas, nTrialsTotal, gaussianSigma=np.nan, octaves=STIM_OCTAVES):
    """
    Calculate the additional tuning metrics for one cell and one condition/event window.

    Args:
        meanRates (np.array): Mean firing rate for each frequency (FiringRateEachFreq).
        sigmas (np.array): Trial-to-trial std of the firing rate for each frequency (SigmaEachFreq).
        nTrialsTotal (float): Total number of trials (Ntrials). Trials per frequency is nTrialsTotal/nFreq.
        gaussianSigma (float): Sigma (octaves) from the Gaussian fit (GaussianSigma), for GaussianBandwidth.
    Returns:
        metrics (dict): One float for each name in TUNING_METRIC_NAMES (NaN where not computable).
    """
    metrics = {name: np.nan for name in TUNING_METRIC_NAMES}
    meanRates = np.asarray(meanRates, dtype=float)
    sigmas = np.asarray(sigmas, dtype=float)
    nFreq = len(meanRates)
    if nFreq < 3 or len(sigmas) != nFreq or not (np.all(np.isfinite(meanRates)) and np.all(np.isfinite(sigmas))):
        return metrics
    nPerFreq = nTrialsTotal / nFreq

    # Omega-squared: eta-squared corrected for the sampling noise (no floor, unbiased by trial count)
    if np.isfinite(nPerFreq) and nPerFreq > 1:
        ssBetween = nPerFreq * np.sum((meanRates - meanRates.mean())**2)
        ssWithin = nPerFreq * np.sum(sigmas**2)  # sigmas are population std, so this is the sum of squares
        msWithin = ssWithin / (nFreq * (nPerFreq - 1))
        denominator = ssBetween + ssWithin + msWithin
        if denominator > 0:
            metrics['OmegaSquared'] = (ssBetween - (nFreq - 1)*msWithin) / denominator

        # Fisher information between neighboring frequencies: d'^2 = (change in mean)^2 / pooled variance.
        # The corrected version subtracts the expected contribution of sampling noise (2/n per pair).
        pooledVar = (sigmas[:-1]**2 + sigmas[1:]**2) / 2
        valid = pooledVar > 0
        if np.any(valid):
            dprimeSq = np.diff(meanRates)[valid]**2 / pooledVar[valid]
            metrics['FisherInfoMean'] = dprimeSq.mean()
            metrics['FisherInfoMax'] = dprimeSq.max()
            metrics['FisherInfoCorrected'] = (dprimeSq - 2.0/nPerFreq).mean()

    # Gaussian bandwidth (octaves, full width at half max) from the stored Gaussian fit
    metrics['GaussianBandwidth'] = 2.355 * gaussianSigma

    # Ricker wavelet fit: width parameter, central-lobe FWHM, and R-square
    sigma, rsquare = fit_ricker(meanRates, octaves)
    metrics['RickerSigma'] = sigma
    metrics['RickerBandwidth'] = RICKER_FWHM_FACTOR * sigma
    metrics['RickerRsquare'] = rsquare
    return metrics


def _tuning_metric_columns(reagent, tKey):
    return [reagent+'Tone'+name+tKey for name in TUNING_METRIC_NAMES]


def tuning_metric_columns_exist(celldb, reagents, eventKeys=studyparams.EVENT_KEYS):
    """
    Check whether the tuning metric columns are already in celldb (e.g., loaded from a saved
    database) so they do not need to be recalculated. Columns that are entirely NaN (e.g.,
    placeholders made when a database is built) count as missing.
    """
    nChecked = 0
    for reagent in reagents:
        for tKey in eventKeys:
            if reagent+'ToneFiringRateEachFreq'+tKey not in celldb.columns:
                continue  # Cannot be computed for this one anyway
            for colName in _tuning_metric_columns(reagent, tKey):
                if colName not in celldb.columns or not np.any(np.isfinite(celldb[colName].values.astype(float))):
                    return False
            nChecked += 1
    return nChecked > 0


def compute_tuning_metrics(celldb, reagents, eventKeys=studyparams.EVENT_KEYS, octaves=STIM_OCTAVES, n_jobs=-2):
    """
    Calculate the additional tuning metrics (TUNING_METRIC_NAMES) for every cell.

    Args:
        celldb (pandas.DataFrame): The celldb dataframe (needs the FiringRateEachFreq, SigmaEachFreq
                                   and Ntrials columns, and GaussianSigma for GaussianBandwidth).
        reagents (list): Condition prefixes (e.g., studyparams.REAGENTS[sessionType]).
        eventKeys (list): Event windows to process.
    Returns:
        newColumns (dict): Column name -> array (len(celldb)), named reagent+'Tone'+metric+eventKey.
    """
    newColumns = {}
    for reagent in reagents:
        nTrials = celldb[reagent+'ToneNtrials'].values.astype(float) if reagent+'ToneNtrials' in celldb.columns else None
        for tKey in eventKeys:
            rateKey, sigmaKey = reagent+'ToneFiringRateEachFreq'+tKey, reagent+'ToneSigmaEachFreq'+tKey
            if nTrials is None or rateKey not in celldb.columns or sigmaKey not in celldb.columns:
                print(f'Warning: missing data for {reagent} {tKey}. Skipping tuning metrics.')
                continue
            gaussKey = reagent+'ToneGaussianSigma'+tKey
            gaussSigmas = celldb[gaussKey].values.astype(float) if gaussKey in celldb.columns else np.full(len(celldb), np.nan)
            results = Parallel(n_jobs=n_jobs)(
                delayed(tuning_metrics_one_cell)(rates, sigmas, nTr, gSigma, octaves)
                for rates, sigmas, nTr, gSigma in zip(celldb[rateKey], celldb[sigmaKey], nTrials, gaussSigmas))
            for name in TUNING_METRIC_NAMES:
                newColumns[reagent+'Tone'+name+tKey] = np.array([res[name] for res in results], dtype=float)
    return newColumns


def assign_best_time_range_metrics(celldb, reagents, metricNames=TUNING_METRIC_NAMES, eventKeys=studyparams.EVENT_KEYS):
    """
    Add the 'BTR' (best time range) version of each metric: the value from the event window chosen for
    each cell in reagent+'BestTimeRange', as done for the other metrics in figure_sessions_comparison.

    Returns:
        newColumns (dict): Column name -> array, named reagent+'Tone'+metric+'BTR'.
    """
    newColumns = {}
    for reagent in reagents:
        bestKeyCol = reagent+'BestTimeRange'
        if bestKeyCol not in celldb.columns:
            continue
        for name in metricNames:
            if not all(reagent+'Tone'+name+tKey in celldb.columns for tKey in eventKeys):
                continue
            values = np.full(len(celldb), np.nan)
            for indc, bestKey in enumerate(celldb[bestKeyCol].values):
                if bestKey in eventKeys:
                    values[indc] = celldb[reagent+'Tone'+name+bestKey].values[indc]
            newColumns[reagent+'Tone'+name+'BTR'] = values
    return newColumns


LASER_FIT_CACHE_VERSION = 1  # Increase if the fitting code changes in a way that changes its results


def compute_laser_linear_modulation_cached(celldb, sessionType, cacheDir, cacheTag='',
                                           eventKeys=studyparams.EVENT_KEYS, alpha=0.05,
                                           method='ols', recalculate=False, **fitKwargs):
    """
    Same as compute_laser_linear_modulation, but saves the result to cacheDir and reuses it on
    later calls. The cache file name includes a hash of the tuning curves, the fit settings and
    LASER_FIT_CACHE_VERSION, so it is recomputed automatically if the data or settings change.

    Args:
        cacheDir (str): Directory for the cache files (created if needed).
        cacheTag (str): Label added to the file name to make it easy to recognize (e.g., 'LR_optoTuningAMtone').
        recalculate (bool): If True, ignore any existing cache file and overwrite it.
    Returns:
        newColumns (dict): As in compute_laser_linear_modulation.
    """
    hasher = hashlib.sha1()
    hasher.update(repr((LASER_FIT_CACHE_VERSION, method, alpha, sorted(fitKwargs.items()),
                        list(eventKeys), len(celldb))).encode())
    for mod in studyparams.SESSION_MODRATES[sessionType]:
        for tKey in eventKeys:
            for state in ['off', 'on']:
                colName = f'{mod}Hz_{state}ToneFiringRateEachFreq{tKey}'
                if colName in celldb.columns:
                    hasher.update(colName.encode())
                    hasher.update(np.ascontiguousarray(np.vstack(celldb[colName].values), dtype=float).tobytes())
    cacheFile = os.path.join(cacheDir, f'laserfit_{cacheTag}_{method}_{hasher.hexdigest()[:16]}.pkl')

    if not recalculate and os.path.exists(cacheFile):
        try:
            with open(cacheFile, 'rb') as fh:
                newColumns = pickle.load(fh)
            print(f'Loaded cached {method} laser fits: {os.path.basename(cacheFile)}')
            return newColumns
        except Exception as e:
            print(f'Could not read {cacheFile} ({e}). Recalculating.')

    newColumns = compute_laser_linear_modulation(celldb, sessionType, eventKeys=eventKeys,
                                                 alpha=alpha, method=method, **fitKwargs)
    os.makedirs(cacheDir, exist_ok=True)
    tmpFile = cacheFile + '.tmp'
    with open(tmpFile, 'wb') as fh:
        pickle.dump(newColumns, fh)
    os.replace(tmpFile, cacheFile)  # Atomic, so an interrupted run cannot leave a corrupt cache
    return newColumns


def log2_slope(slope):
    """
    log2 of a fit slope (symmetric for divisive/multiplicative changes, 0 = no change).
    Returns NaN where the slope is not finite or <= 0.
    """
    slope = np.asarray(slope, dtype=float)
    out = np.full(slope.shape, np.nan)
    ok = np.isfinite(slope) & (slope > 0)
    out[ok] = np.log2(slope[ok])
    return out

def peak_trough_time(celldb, samplingRate=30000, nt=61):
    """
    Calculates trough-to-peak duration and Full Width at Half Maximum (FWHM) 
    in microseconds for each cell in celldb.
    FWHM is the width of the waveform at the midpoint between the trough and peak.
    """
    nCells = len(celldb)
    timeDiffEachCell = np.empty(nCells)
    fwhmEachCell = np.empty(nCells)
    dt = 1000000.0 / samplingRate  # microseconds per sample
    
    spikeShapes = celldb['spikeShape']

    for inds, spikeShape in enumerate(spikeShapes):
        spikeShape = np.array(spikeShape, dtype=float)
        if len(spikeShape) == 0 or np.isnan(spikeShape).all():
            timeDiffEachCell[inds] = np.nan
            fwhmEachCell[inds] = np.nan
            continue

        troughInd = np.argmin(spikeShape)
        peakInd = troughInd + np.argmax(spikeShape[troughInd:])
        
        # Trough to peak duration in microseconds
        timeDiffEachCell[inds] = (peakInd - troughInd) * dt
        
        # Full width at half maximum (FWHM) at midpoint between trough and baseline voltage
        v_baseline = np.mean(spikeShape[:50*samplingRate])
        v_trough = spikeShape[troughInd]
        v_mid = 0.5 * (v_trough + v_baseline)
        
        # Left crossing before trough (falling edge)
        left_cross = np.where(spikeShape[:troughInd] >= v_mid)[0]
        if len(left_cross) > 0:
            i1 = left_cross[-1]
            i2 = i1 + 1
            if i2 < len(spikeShape) and spikeShape[i2] != spikeShape[i1]:
                t_left = i1 + (v_mid - spikeShape[i1]) / (spikeShape[i2] - spikeShape[i1])
            else:
                t_left = float(i1)
        else:
            t_left = 0.0

        # Right crossing after trough (rising edge)
        right_cross = np.where(spikeShape[troughInd:] >= v_mid)[0]
        if len(right_cross) > 0:
            i2 = troughInd + right_cross[0]
            i1 = i2 - 1
            if i1 >= 0 and spikeShape[i2] != spikeShape[i1]:
                t_right = i1 + (v_mid - spikeShape[i1]) / (spikeShape[i2] - spikeShape[i1])
            else:
                t_right = float(i2)
        else:
            t_right = float(len(spikeShape) - 1)

        fwhmEachCell[inds] = (t_right - t_left) * dt

    return timeDiffEachCell, fwhmEachCell


def find_RS_cells(celldb, samplingRate=30000, return_metrics=False):
    """
    Categorizes cells into Regular Spiking (RS) vs Fast Spiking (FS).
    
    Args:
        celldb (DataFrame): Database containing 'spikeShape' for each cell.
        samplingRate (int): Sampling rate in Hz (default 30000).
        return_metrics (bool): If True, returns (is_rs, trough_to_peak, fwhm).
        
    Returns:
        is_rs (np.array): Boolean mask (True for RS, False for FS).
        trough_to_peak (optional): Trough to peak time in microseconds.
        fwhm (optional): Full width at half maximum in microseconds.
    """
    timeDiffEachCell, fwhmEachCell = peak_trough_time(celldb, samplingRate)
    is_rs = (timeDiffEachCell >= 500) | (fwhmEachCell >= 250)
    if return_metrics:
        return is_rs, timeDiffEachCell, fwhmEachCell
    return is_rs

def find_FS_cells(celldb, samplingRate=30000, return_metrics=False):
    """
    Categorizes cells into Fast Spiking (FS) cells.
    
    Args:
        celldb (DataFrame): Database containing 'spikeShape' for each cell.
        samplingRate (int): Sampling rate in Hz (default 30000).
        return_metrics (bool): If True, returns (is_fs, trough_to_peak, fwhm).
        
    Returns:
        is_rs (np.array): Boolean mask (True for RS, False for FS).
        trough_to_peak (optional): Trough to peak time in microseconds.
        fwhm (optional): Full width at half maximum in microseconds.
    """
    is_rs, timeDiffEachCell, fwhmEachCell = find_RS_cells(celldb,samplingRate,return_metrics=True)
    if return_metrics:
        return ~(is_rs), timeDiffEachCell, fwhmEachCell

    else:    
        return ~(is_rs)


def load_laser_data():
    """
    Load the running data for all subjects.
    
    Returns:
        runningData (dict): Each item is a dict with the running data for each subject.
    """
    dbPath = os.path.join(settings.DATABASE_PATH, studyparams.STUDY_NAME)
    laserData = {}
    for subject in studyparams.SUBJECTS:
        laserData[subject] = dict(np.load(os.path.join(dbPath, f'laser_{subject}.npz')))
    return laserData

def combine_trials_each_cond(trials1, trials2):
        """
        Combine two sets of "trialsEachCond" arrays.

        This version assumes the two sets contain the same number of conditions.

        Args:
            trials1 (np.array): array of boolean (nTrials, nCond) indicating trials for each condition.
            trials2 (np.array): same as trials1 but for another set of conditions.
        Return:
            trialsEachCond: combined boolean array of trials for each condition.
        """
        tec1 = np.vstack((trials1, np.zeros(trials2.shape)))
        tec2 = np.vstack((np.zeros(trials1.shape), trials2))
        tec = np.hstack((tec1, tec2))
        return tec.astype(bool)

def combine_index_limits(spikeTimesFromEventOnset1, spikeTimesFromEventOnset2,
                         indexLimitsEachTrial1, indexLimitsEachTrial2):
        """
        Combine the spikeTimesFromEventOnset and indexLimitsEachTrial from two ephys sessions.

        Args:
            spikeTimesFromEventOnset1, spikeTimesFromEventOnset2, indexLimitsEachTrial1, indexLimitsEachTrial2
        Returns:
            (SpikeTimes, IndexLimits)
        """
        stfeo = np.concatenate((spikeTimesFromEventOnset1, spikeTimesFromEventOnset2))
        ilet = np.hstack((indexLimitsEachTrial1, indexLimitsEachTrial2 + len(spikeTimesFromEventOnset1)))
        nTrials1 = indexLimitsEachTrial1.shape[1]
        nTrials2 = indexLimitsEachTrial2.shape[1]
        tec1 = np.vstack((np.ones((nTrials1,1)), np.zeros((nTrials2,1))))
        tec2 = np.vstack((np.zeros((nTrials1,1)), np.ones((nTrials2,1))))
        tec = np.hstack((tec1, tec2))
        return (stfeo, ilet, tec)

def get_cell_depths(celldb):
    cellDepths = []
    pmapEachSite = {}
        

    for indr,dbRow in celldb.iterrows():

        
        subject = dbRow.subject
        pdepth = dbRow.pdepth
        currSite = f'{subject}_{pdepth}'

        ### --- Load Probe Map ---
        if currSite not in pmapEachSite:
            oneSession = f'{dbRow.date}_{dbRow.ephysTime[0]}'
            ephysPath = os.path.join(settings.EPHYS_NEUROPIX_PATH,
                                            subject, f'{oneSession}_processed_multi')
            xmlpath = os.path.join(ephysPath,'info','settings.xml')
            pmapEachSite[currSite] = loadneuropix.ProbeMap(xmlpath)

        pmap = pmapEachSite[currSite]

        ### --- Get Cell Depth ---
        bestChannel = dbRow.bestChannel
        cellDepths.append(pdepth - pmap.ypos[bestChannel])

    return np.array(cellDepths)


def process_cell(sessionType, sessionPre, reagents, dbRow, timeRange, 
                 timeRangeDuration, eventTimeKeys, measurements, studyparams, 
                 PLOT=False, TEST=False):
    '''
    Extracts features from a cell's spiking data. Use with parallelization (e.g., jobslib, multiprocessing)
    so database generation doesn't take forever.

    Returns:
        indRow (int): dataframe index of current cell, important for reincorporating this row's features
                            with the cell database
        columnsDict (dict): dictionary containing extracted features for this cell. 
    '''

    columnsDict = {}
    indRow = dbRow.name 

    try:
        oneCell = ephyscore.Cell(dbRow)
        ephysData, bdata = oneCell.load(sessionType)
    except Exception as e:
        print(f"Error processing {indRow}: {str(e)}")
        return columnsDict

    oneCell = ephyscore.Cell(dbRow)
    ephysData, bdata = oneCell.load(sessionType)

    if 'AMtone' in sessionType:
        modEachTrial = bdata['currentMod']
        possbileMod = np.unique(modEachTrial)
    else:
        modEachTrial = np.zeros(len(bdata['currentFreq']))
        possbileMod = np.unique(modEachTrial)

    if 'opto' in sessionType:
        laserEachTrial = np.array(['on' if i else 'off' for i in bdata['laserTrial']])
        possibleLaser = np.unique(laserEachTrial)
    else:
        laserEachTrial = np.array([f'C{i+1}' if i>=0 else 'off' for i in bdata['currentStimCol']])
        possibleLaser = np.unique(laserEachTrial)
    stimEachTrialAll = bdata['currentFreq']
    nTrialsAll = len(stimEachTrialAll)
    reagentEachTrial = np.array([f'{int(modEachTrial[i])}Hz_{laserEachTrial[i]}' for i in range(nTrialsAll)])
    possibleReagents = np.unique(reagentEachTrial)

    spikeTimesAll = ephysData['spikeTimes']
    eventOnsetTimesAll = ephysData['events']['stimOn']

    

    # If the ephys data is 1 more than the bdata, delete the last ephys trial.
    if len(stimEachTrialAll) == len(eventOnsetTimesAll)-1:
        eventOnsetTimesAll = eventOnsetTimesAll[:nTrialsAll]
    assert len(stimEachTrialAll) == len(eventOnsetTimesAll), \
        "Number of trials in behavior and ephys do not match for {oneCell}"

    # print(nTrialsAll,len(spikeTimesAll),len(eventOnsetTimesAll),len(stimEachTrialAll))

    for mod in reagents:
        reagent = sessionPre+str(mod)
        reagentOff = reagent.replace('on','off')
        trialInds = (reagentEachTrial==mod)
        # print(trialInds)

        spikeTimes = spikeTimesAll
        eventOnsetTimes = eventOnsetTimesAll[trialInds]

        stimEachTrial = stimEachTrialAll[trialInds]
        nTrials = len(stimEachTrial)
        
        # print(nTrials,len(spikeTimes),len(eventOnsetTimes))

        if nTrials == 0:
            break

        # -- Doing this before selecting trials by running/notrunning --
        possibleStim = np.unique(stimEachTrial)
        nStim = len(possibleStim)
        
        spikeTimesFromEventOnset, trialIndexForEachSpike, indexLimitsEachTrial = \
            spikesanalysis.eventlocked_spiketimes(spikeTimes, eventOnsetTimes, timeRange['Full'])

        trialsEachCond = behavioranalysis.find_trials_each_type(stimEachTrial, possibleStim)

        # -- Estimate baseline firing rate --
        spikeCountMatBase = spikesanalysis.spiketimes_to_spikecounts(spikeTimesFromEventOnset,
                                                                indexLimitsEachTrial,
                                                                timeRange['Baseline'])
        baselineFiringRate = spikeCountMatBase.mean()/timeRangeDuration['Baseline']
        baselineSigma = np.std(spikeCountMatBase/timeRangeDuration['Baseline'])

        spikeCountMatLaser = spikesanalysis.spiketimes_to_spikecounts(spikeTimesFromEventOnset,
                                                                indexLimitsEachTrial,
                                                                [-0.25,0])
        laserFiringRate = spikeCountMatLaser.mean()/0.25
        laserSigma = np.std(spikeCountMatLaser/0.25)

        # -- Store non-Event data in columns dictionary
        columnsDict[reagent+'ToneBaselineFiringRate'] = baselineFiringRate
        columnsDict[reagent+'ToneBaselineSigma'] = baselineSigma
        columnsDict[reagent+'ToneNtrials'] = nTrials
        columnsDict[reagent+'ToneLaserFiringRate'] = laserFiringRate
        columnsDict[reagent+'ToneLaserSigma'] = laserSigma
        
        try:
            wStatLaser, pValLaser = stats.wilcoxon(spikeCountMatLaser[:,0], spikesanalysis.spiketimes_to_spikecounts(spikeTimesFromEventOnset,
                                                                indexLimitsEachTrial,
                                                                [-0.5,-0.25])[:,0])
        except ValueError:
            pValLaser = 1.0
        
        columnsDict[reagent+'ToneLaserPval'] = pValLaser

        # try:
        #     wStatLaser, pValLaser = stats.wilcoxon(laserFiringRate, baselineFiringRate)
        # except ValueError:
        #     pValLaser = 1.0
        # columnsDict[reagent + 'ToneLaserPval'] = pValLaser

        for tKey in eventTimeKeys:
            # -- Estimate evoked firing rate for each stim --
            spikeCountMat = spikesanalysis.spiketimes_to_spikecounts(spikeTimesFromEventOnset,
                                                                    indexLimitsEachTrial,
                                                                    timeRange[tKey])
            nSpikesEachTrial = spikeCountMat[:,0]  # Flatten it

            # -- Calculate nSpikes for each freq to test selectivity --
            nSpikesEachStim = []
            avgFiringRateEachStim = np.empty(nStim)
            sigmaEachStim = np.empty(nStim)
            sigmaEachShuffledStim = np.empty(nStim)
            dprimeEachFreq = np.empty(nStim)
            pValEvokedEachStim = np.empty(nStim)
            

            for indStim, frequency in enumerate(possibleStim):
                nSpikesThisStim = nSpikesEachTrial[trialsEachCond[:,indStim]]
                nSpikesEachStim.append(nSpikesThisStim)
                avgFiringRateEachStim[indStim] = nSpikesThisStim.mean()/timeRangeDuration[tKey]
                # medFiringRateEachStim[indStim] = nSpikesThisStim.median()/timeRangeDuration[tKey]
                sigmaEachStim[indStim] =np.std(nSpikesThisStim/timeRangeDuration[tKey])
                
                sigmaEachShuffledStim[indStim] = np.std(nSpikesEachTrial[np.random.permutation(trialsEachCond,axis=1)[:,indStim]]/timeRangeDuration[tKey])

                dprimeEachFreq[indStim] = \
                    abs(avgFiringRateEachStim[indStim]-baselineFiringRate)/np.sqrt(0.5*(sigmaEachStim[indStim]**2 + baselineSigma**2))

                # -- Normalize to Baseline --
                if studyparams.BLNORM:
                    if baselineFiringRate > 0:
                        avgFiringRateEachStim[indStim] /= baselineFiringRate
                        sigmaEachStim[indStim] /= baselineFiringRate
                        baselineFiringRate = 1

                # -- Calculate p-value for each stim --
                baselineSpikesThisStim = spikeCountMatBase[trialsEachCond[:,indStim],0]
                try:
                    wStat, pValThisStim = stats.wilcoxon(nSpikesThisStim, baselineSpikesThisStim)
                except ValueError:
                    pValThisStim = 1
                pValEvokedEachStim[indStim] = pValThisStim
            try:
                nTrialsEachCond = trialsEachCond.sum(axis=0)>0
                nSpks = [nSpikesEachStim[ind] for ind in np.flatnonzero(nTrialsEachCond)]
                kStat, pValKruskal = stats.kruskal(*nSpks)
                #kStat, pValKruskal = stats.kruskal(*nSpikesEachStim)
            except ValueError:
                kStat = 0
                pValKruskal = 1
            pValEvokedMin = np.min(pValEvokedEachStim)

            nSpikesAllStims = np.concat(nSpikesEachStim)
            pooledSigma = np.std(nSpikesAllStims/timeRangeDuration[tKey])

            # Corrected trial label shuffling across trials for ClusteringIndex
            n_shuffles = 50
            shuffled_rms_list = []
            for _ in range(n_shuffles):
                shuffledSpikes = np.random.permutation(nSpikesEachTrial)
                sigmas_shuffled = []
                for s in range(nStim):
                    mask_stim = trialsEachCond[:, s]
                    if np.sum(mask_stim) > 0:
                        sigmas_shuffled.append(np.std(shuffledSpikes[mask_stim] / timeRangeDuration[tKey]))
                if len(sigmas_shuffled) > 0:
                    shuffled_rms_list.append(np.sqrt(np.mean(np.array(sigmas_shuffled)**2)))

            mean_shuffled_rms = np.mean(shuffled_rms_list) if len(shuffled_rms_list) > 0 else pooledSigma

            # -- Fit Gaussian to tuning data --
            freqEachTrial = stimEachTrial
            possibleFreq = possibleStim
            logFreq = np.log2(freqEachTrial)
            possibleLogFreq = np.log2(possibleFreq)
            maxEvokedFiringRate = np.nanmax(avgFiringRateEachStim)
            smoothedFiringRates = moving_average(avgFiringRateEachStim)
            
            changeFromBaseline = avgFiringRateEachStim - baselineFiringRate
            maxChangeFromBaseline = changeFromBaseline[np.nanargmax(np.abs(changeFromBaseline))]
            avgEvokedFiringRate = np.nanmean(avgFiringRateEachStim)

            
            #baselineFiringRate
            # PARAMS: a, x0, sigma, y0
            minS = studyparams.MIN_SIGMA
            maxS = studyparams.MAX_SIGMA
            if maxChangeFromBaseline >= 0:
                p0 = [maxChangeFromBaseline, possibleLogFreq[nStim//2], 1, baselineFiringRate]
                bounds = ([0, possibleLogFreq[0], minS, 0],
                        [np.inf, possibleLogFreq[-1], maxS, np.inf])
            else:
                p0 = [maxChangeFromBaseline, possibleLogFreq[nStim//2], 1, baselineFiringRate]
                bounds = ([-np.inf, possibleLogFreq[0], minS, 0],
                        [0, possibleLogFreq[-1], maxS, np.inf])
            try:
                firingRateEachTrial = nSpikesEachTrial/timeRangeDuration[tKey]
                fitParams, pcov = optimize.curve_fit(spikesanalysis.gaussian, logFreq,
                                                    firingRateEachTrial, p0=p0, bounds=bounds)
            except RuntimeError:
                # print("Could not fit gaussian curve to tuning data.")
                fitParams = np.full(4, np.nan)
                Rsquared = 0
            else:
                gaussianResp = spikesanalysis.gaussian(logFreq, *fitParams)
                residuals = firingRateEachTrial - gaussianResp
                ssquared = np.sum(residuals**2)
                ssTotal = np.sum((firingRateEachTrial-np.mean(firingRateEachTrial))**2)
                if ssTotal:
                    Rsquared = 1 - (ssquared/ssTotal)
                else:
                    # print("Divide by zero error...ssTotal is zero")
                    Rsquared = 0
                fullWidthHalfMax = 2.355*fitParams[2] # Sigma is fitParams[2]

            # -- Store results in dictionary --
            
            columnsDict[reagent+'ToneResponseMinPval'+tKey] = pValEvokedMin
            columnsDict[reagent+'ToneSelectivityPval'+tKey] = pValKruskal
            columnsDict[reagent+'ToneSelectivityKstat'+tKey] = kStat
            columnsDict[reagent+'ToneFiringRateBestFreq'+tKey] = maxEvokedFiringRate
            columnsDict[reagent+'ToneAvgEvokedFiringRate'+tKey] = avgEvokedFiringRate
            columnsDict[reagent+'ToneBestFreq'+tKey] = possibleFreq[avgFiringRateEachStim.argmax()]
            columnsDict[reagent+'ToneGaussianA'+tKey] = fitParams[0]
            columnsDict[reagent+'ToneGaussianX0'+tKey] = fitParams[1]
            columnsDict[reagent+'ToneGaussianSigma'+tKey] = fitParams[2]
            columnsDict[reagent+'ToneGaussianY0'+tKey] = fitParams[3]
            columnsDict[reagent+'ToneGaussianRsquare'+tKey] = Rsquared
            columnsDict[reagent+'ToneFiringRateEachFreq'+tKey] = avgFiringRateEachStim
            columnsDict[reagent+'ToneFiringRateEachFreqSmoothed'+tKey] = smoothedFiringRates
            columnsDict[reagent+'ToneSigmaEachFreq'+tKey] = sigmaEachStim
            columnsDict[reagent+'ToneDiscrimEachFreq'+tKey] = dprimeEachFreq
            columnsDict[reagent+'ToneMeanDiscrim'+tKey] = np.mean(abs(dprimeEachFreq))
            columnsDict[reagent+'ToneMeanDiscrimRaw'+tKey] = np.mean(dprimeEachFreq)
            # columnsDict[reagent+'ToneSelectivityIndex'+tKey] = (maxEvokedFiringRate-(sum(avgFiringRateEachStim)-maxEvokedFiringRate)/15)/np.sqrt(np.mean(sigmaEachStim**2))
            columnsDict[reagent+'ToneSelectivityIndex'+tKey] = (maxEvokedFiringRate-avgEvokedFiringRate)/np.sqrt(np.mean(sigmaEachStim**2))
            columnsDict[reagent+'ToneDiscrimBestFreq'+tKey] = np.nanmax(abs(dprimeEachFreq))
            columnsDict[reagent+'ToneSigmaAvgFR'+tKey] = np.std(avgFiringRateEachStim)
            columnsDict[reagent+'ToneFanoFactor'+tKey] = (np.std(avgFiringRateEachStim)**2)/avgEvokedFiringRate
            columnsDict[reagent+'ToneFanoFactorSmoothed'+tKey] = (np.std(smoothedFiringRates)**2)/np.mean(smoothedFiringRates)
            columnsDict[reagent+'ToneFanoIndex'+tKey] = (np.std(avgFiringRateEachStim)**2)/np.sqrt(np.mean(sigmaEachStim**2))
            
            columnsDict[reagent+'ToneVariabilityIndex'+tKey] = (np.std(avgFiringRateEachStim)**2)/maxEvokedFiringRate
            columnsDict[reagent+'TonePooledSigma'+tKey] = pooledSigma
            
            # Analytical ClusteringIndex: pooledSigma / RMS(sigmaEachStim)
            rms_sigma = np.sqrt(np.mean(sigmaEachStim**2))
            if rms_sigma > 0 and not np.isnan(rms_sigma):
                clustering_index = pooledSigma / rms_sigma
                columnsDict[reagent+'ToneClusteringIndex'+tKey] = clustering_index
                columnsDict[reagent+'ToneClusteringIndexNorm'+tKey] = 1-1/(clustering_index**2)
                columnsDict[reagent+'ToneShuffledClusteringIndex'+tKey] = mean_shuffled_rms / rms_sigma
            else:
                clustering_index = 1.0
                columnsDict[reagent+'ToneClusteringIndex'+tKey] = clustering_index
                columnsDict[reagent+'ToneClusteringIndexNorm'+tKey] = 1-1/(clustering_index**2)
                columnsDict[reagent+'ToneShuffledClusteringIndex'+tKey] = 1.0

            
            
            avgFiringRateEachStimOff = columnsDict[reagentOff+'ToneFiringRateEachFreq'+tKey]
            bestFreqInd = np.nanargmax(avgFiringRateEachStim)
            centeringInd = nStim-1-bestFreqInd
            bestFreq = possibleStim[bestFreqInd]

            FREachOctave = np.full(2*nStim-1,np.nan)
            FREachOctave[centeringInd:centeringInd+nStim] = avgFiringRateEachStim
            normResponseEachOctave = FREachOctave/max(avgFiringRateEachStimOff)
            
            columnsDict[reagent+'ToneNormResponseEachOctave'+tKey] = normResponseEachOctave

            if bestFreqInd < nStim//2:
                columnsDict[reagent+'ToneFiringRateEachOctave'+tKey] = avgFiringRateEachStim[bestFreqInd:studyparams.N_FREQ//2+bestFreqInd]
            else:
                columnsDict[reagent+'ToneFiringRateEachOctave'+tKey] = avgFiringRateEachStim[bestFreqInd - studyparams.N_FREQ//2+1: bestFreqInd+1][::-1]

    return (indRow, columnsDict)


def process_database_parallel(sessionType, sessionPre, reagents, celldb, timeRange, 
                                timeRangeDuration, eventTimeKeys, measurements, studyparams, 
                                PLOT=False, TEST=False):
    columnsDict = {}
    for mod in reagents:
        reagent = sessionPre+str(mod)
        # print(reagent)
        for measurement in measurements[:6]:
            columnsDict[reagent+measurement] = np.full(len(celldb), np.nan)
        for tKey in eventTimeKeys:   
            for measurement in measurements[6:]:
                columnsDict[reagent+measurement+tKey] = np.full(len(celldb), np.nan)
            columnsDict[reagent+'ToneFiringRateEachFreq'+tKey] = np.full((len(celldb),studyparams.N_FREQ), np.nan)
            columnsDict[reagent+'ToneFiringRateEachFreqSmoothed'+tKey] = np.full((len(celldb),studyparams.N_FREQ), np.nan)
            columnsDict[reagent+'ToneSigmaEachFreq'+tKey] = np.full((len(celldb),studyparams.N_FREQ), np.nan)
            columnsDict[reagent+'ToneDiscrimEachFreq'+tKey] = np.full((len(celldb),studyparams.N_FREQ), np.nan)
            columnsDict[reagent+'ToneNormResponseEachOctave'+tKey] = np.full((len(celldb),2*studyparams.N_FREQ - 1), np.nan)
            columnsDict[reagent+'ToneFiringRateEachOctave'+tKey] = np.full((len(celldb),studyparams.N_FREQ//2), np.nan)
    
    if TEST:
        celldbToUse = celldb[(celldb['sessionType'].apply(lambda x: sessionType in x)) & \
                             (celldb['date'].apply(lambda x: celldb.iloc[-1]['date'] in x))]
        
    else:
        celldbToUse = celldb[(celldb['sessionType'].apply(lambda x: sessionType in x))]


    print(f"--- Processing {sessionType}, {len(celldbToUse)} cells ---")

    # Prepare task list
    tasks = []
    for indr, dbRow in celldbToUse.iterrows():
        tasks.append((
            sessionType, sessionPre, reagents, dbRow,
            timeRange, timeRangeDuration, eventTimeKeys,
            measurements, studyparams,PLOT, TEST
        ))

    # Configure parallel processing
    n_workers = -2  # Use all but one core
    # n_workers = -1  # Use all cores
    columnsDictEachRow = Parallel(n_jobs=n_workers,verbose=10)(
        delayed(process_cell)(*task) for task in tasks
    )

    
    for row in columnsDictEachRow:
        indRow, columnsDictThisRow = row
        for key in columnsDictThisRow:
            columnsDict[key][indRow] = columnsDictThisRow[key]

    return columnsDict
    

'''    
def combine_ephys_session(spikeTimesFromEventOnset1, spikeTimesFromEventOnset2,
                          indexLimitsEachTrial1, indexLimitsEachTrial2):
        """
        Combine the spikeTimesFromEventOnset and indexLimitsEachTrial from two ephys sessions.

        Args:
            spikeTimesFromEventOnset1, spikeTimesFromEventOnset2, indexLimitsEachTrial1, indexLimitsEachTrial2
        Returns:
            (SpikeTimes, IndexLimits)

        TO DO:
        Maybe specify TriaslEachCond, so we can concatenate session with more than 1 cond.
        """
        stfeo = np.concatenate((spikeTimesFromEventOnset1, spikeTimesFromEventOnset2))
        ilet = np.hstack((indexLimitsEachTrial1, indexLimitsEachTrial2 + len(spikeTimesFromEventOnset1)))
        nTrials1 = indexLimitsEachTrial1.shape[1]
        nTrials2 = indexLimitsEachTrial2.shape[1]
        tec1 = np.vstack((np.ones((nTrials1,1)), np.zeros((nTrials2,1))))
        tec2 = np.vstack((np.zeros((nTrials1,1)), np.ones((nTrials2,1))))
        tec = np.hstack((tec1, tec2))
        return (stfeo, ilet, tec)
'''

# def load_oddball_data_one_cell(oneCell, oddballToLoad, reagent, timeRange, nPreOdd=2):
#     """
#     Load the oddball data for one cell. 
#     It return arrays with 'standard' trials first and 'oddball' trials last.
    
#     Args:
#         oneCell (ephyscore.Cell): The cell to load.
#         oddballToLoad (str): Oddball stim for sessions to load (e.g, 'FM_Up' or 'LowFreq').
#                              This should match the names in studyparams.ODDBALL_SESSION_TYPES.
#         reagent (str): The reagent to load.
#         timeRange (np.array): The time range to load.
#         nPreOdd
#     Returns:
#         stfeo: Spike times from event onset. 
#         ilet: index limits for each trial.
#         tec: trials each condition.
#         condLabels: Labels for each condition (e.g., 'standard', 'oddball').
#         bdataList: list of bdata dicts.
#     """

#     N_PRE_ODDBALL = nPreOdd #2, 8, 4  # Analyze only the last N standard trials before oddball

#     if 'FM' in oddballToLoad:
#         sessionsToLoad = {k: studyparams.ODDBALL_SESSION_TYPES[k] for k in ('FM_Up', 'FM_Down')}
#     elif 'Freq'in oddballToLoad:
#         sessionsToLoad = {k: studyparams.ODDBALL_SESSION_TYPES[k] for k in ('LowFreq', 'HighFreq')}

#     stimConditions = ['oddball', 'standard']
#     stfeoEachSession = {'oddball':[], 'standard':[]}  # Spike times from event onset
#     iletEachSession = {'oddball':[], 'standard':[]} # Index limits for each trial
#     bdataList = []
    
#     for sessionType, sessionInfo in sessionsToLoad.items():
#         ephysData, bdata = oneCell.load(reagent+sessionType)
#         spikeTimes = ephysData['spikeTimes']
#         eventOnsetTimes = ephysData['events']['stimOn']

#         stimEachTrial = bdata['currentStartFreq']
#         nTrials = len(stimEachTrial)
#         bdataList.append(bdata)
        
#         # If the ephys data is 1 more than the bdata, delete the last ephys trial.
#         if len(stimEachTrial) == len(eventOnsetTimes)-1:
#             eventOnsetTimes = eventOnsetTimes[:len(stimEachTrial)]
#         assert len(stimEachTrial) == len(eventOnsetTimes), \
#             "Number of trials in behavior and ephys do not match for {oneCell}"

#         (spikeTimesFromEventOnset, trialIndexForEachSpike, indexLimitsEachTrial) = \
#             spikesanalysis.eventlocked_spiketimes(spikeTimes, eventOnsetTimes, timeRange)

#         possibleStim = np.unique(stimEachTrial)
#         trialsEachCond = behavioranalysis.find_trials_each_type(stimEachTrial, possibleStim)

#         # -- Get oddball and standard trials (checking things match ODDBALL_SESSION_TYPES) --
#         indOddball = np.argmin(trialsEachCond.sum(axis=0))
#         indEachCond = {'oddball': indOddball, 'standard': 1-indOddball}
#         # -- According to currentStartFreq, this is how the stim are ordered --
#         stimOrder = {'FM': ['FM_up', 'FM_down'],
#                      'Chord': ['low_freq', 'high_freq']}
#         # -- Sanity check --
#         oddballStim = bdata.labels['oddballStim'][bdata['oddballStim'][-1]]
#         stimType = bdata.labels['stimType'][bdata['stimType'][-1]]
#         assert oddballStim == stimOrder[stimType][indOddball], \
#             f"Oddball stim should be {stimOrder[stimType][indOddball]}"

#         # -- Include only the last N standard trials before oddball--
#         oddballInds = np.where(trialsEachCond[:,indOddball])[0]
#         zeroind, pre = np.meshgrid(oddballInds, np.arange(1, N_PRE_ODDBALL+1))
#         lastXinds = np.concatenate(zeroind-pre)
#         trialsEachCond[:, 1-indOddball] = False
#         trialsEachCond[lastXinds, 1-indOddball] = True

#         if sessionType == oddballToLoad:
#             stfeoEachSession['oddball'] = spikeTimesFromEventOnset
#             trialsThisCond = trialsEachCond[:, indEachCond['oddball']]
#             iletEachSession['oddball'] = indexLimitsEachTrial[:, trialsThisCond]
#         else:
#             stfeoEachSession['standard'] = spikeTimesFromEventOnset
#             trialsThisCond = trialsEachCond[:, indEachCond['standard']]
#             iletEachSession['standard'] = indexLimitsEachTrial[:, trialsThisCond]

#     stfeo, ilet, tec = combine_index_limits(stfeoEachSession['standard'],
#                                             stfeoEachSession['oddball'],
#                                             iletEachSession['standard'],
#                                             iletEachSession['oddball'])
#     condLabels = ['standard', 'oddball']
#     return (stfeo, ilet, tec, condLabels, bdataList)



    
        

