# Title: **Functional asymmetry in the mouse interhemispheric auditory pathway**

\*\*\* For the analysis: run the analysis on each hemisphere separately so we can get a comparison between them for all the metrics and decide if we want to just show one, pool them together, or show cool results if they are interestingly distinct

# Figures

## Figure 1: Spontaneous and sound-evoked activity in AC is affected by contralateral silencing. 

- Maybe for this figure we try picking one of the hemispheres and one of the AM rates and just dive into that for showing “yes, contralateral silencing affects the frequency tuning”  
1. Recording setup (head-fixed mouse, neuropixels, laser, sound…)  
2. One cell raster plot with with and without laser \+ the curve  
3. Histogram showing effect on laser on average spontaneous firing rates for each neurons (e.g., modulation index)  
4. Histogram showing effect on laser on average evoked firing rates for each neurons (e.g., modulation index)

Associated text:

* To investigate whether the contralateral hemisphere influences spontaneous and sound-evoked firing, we measured spiking activity from AC neurons from the HHH hemisphere while inactivating neurons in the contralateral AC (via optogenetic PV excitation) during the presentation of amplitude modulated pure tones (Fig. 1A, one example each hemi).   
* We found that shutting down the contralateral AC affected both spontaneous firing and sound-evoked firing in a subset of neurons (Fig. 1B)  
* The effect on spontaneous firing was measured across the population, with XXX% of neurons having a reduction in firing rates, YYY% having an increase in firing rate, and ZZZ% having no change in firing rate (Fig. 1C)  
* The effect on average sound-evoked firing was measured across the population, with XXX% of neurons having a reduction in firing rates, YYY% having an increase in firing rate, and ZZZ% having no change in firing rate (Fig. 1D)  
  * Ideally, we want to have an interpretation/prediction of what we expect to happen when we shut down the contralateral AC, describe this in terms of number of cells and magnitude of change.  
  * As measured by the averaged evoked.  
  * As measured by the maximum evoked across stimuli.  
  * Can be barcharts/boxplots showing the on vs off for each hemisphere on same axes (for example)

## Figure 2: Frequency tuning to AM pure tones is affected by contralateral silencing (overall, not separating out the hemispheres). 

1. Experimental setup diagram  
2. Example raster plot(s) \+ tuning curve(s)  
3. Dot plot of selectivity index with/without contralateral silencing  
4. Bar charts of modulation indices (separate by flattened vs sharpened)

Associated Text:

* To investigate how the interhemispheric pathway influences encoding of acoustic features, we calculated frequency tuning curves from spiking activity of AC neurons while inactivating neurons in the contralateral AC during presentation of AM pure tones (Fig. 2A, one example each hemi)  
* We found that shutting down the contralateral AC significantly affected tuning curves in a subset of neurons (Fig 2B)  
* The effect on frequency tuning was measured across the population by comparing selectivity index (e.g., Fano Factor) between contra silencing vs no silencing, with XXX% neurons having their tuning sharpened by contralateral silencing, YYY% having the tuning flattened by contralateral silencing, and ZZZ% having no significant effect on frequency tuning (Fig 2C).   
* To quantify the degree to which contralateral silencing affects frequency tuning of AC neurons, we calculated a modulation index (diff(selectivity index)/sum(selectivity index)) for all neurons, which revealed … (Fig 2D)  
* 

## Figure 3: Neurons in AC show different freq tuning depending on amplitude modulation rate.

1. Recording setup (head-fixed mouse, neuropixels, sound…)  
2. Example histology of recording site target validation  
   1. Can do one example of actual histology image, then cartoons for showing left versus right configurations  
3. One cell raster plot (trials vs time) grouped by AM rate and tone freq. (without laser)  
   1. One raster plot \+ the curve  
4. Summary characterization of the responses to these sounds (for all neurons).   
   1. Either separate or not separate by hemisphere depending on if there is anything interesting to compare, if needed with can split into a second figure to show comparisons

Associated text:

* To characterize the changes in AC neuron responses by changing the temporal structure of sounds we recorded… (Fig3.A-B)  
* We found that a subset of cells show differences in frequency tuning depending on AM rate, expressed \[both\] in the average firing \[and the spike timing. Depending on how we want to interpret later, may leave out the “spike timing” part\]  (Fig.3C)  
* To characterize these effects across the population of recorded neurons, we measured the \[Fano Factor\] on the averaged firing rates (each sample Ri, is the average firing R for a given frequency i. FF \= std(Ri)/mean(Ri). We found that \[Fano factor\] for slow AM rate was significantly lower than fano factor of fast AM rate (p\<0.001, \[paired non-parametric\] test).

## Figure 4: Contrahemispheric modulation of frequency tuning is different between hemispheres. 

1. Experimental setup (left hemi)  
2. Experimental setup (right hemi)  
3. Example rasters/tuning curves \+ selectivity dot plots for fast and slow AM (left hemi)  
4. Example rasters/tuning curves \+ selectivity dot plots for fast and slow AM (right hemi)  
5. Dot plots of selectivity index with/without silencing for fast and slow AM for each hemi  
6. Dot plots of IMI for fast and slow AM for each hemi (fast and slow AM on same axes, each hemi on a different set of axes)  
7. Bar plots of IMI with 95% conf. Intervals for fast and slow AM for each hemi (fast and slow AM on different axes, comparing hemis on same axes)

Associated Text:

* To determine whether there are differences between how contralateral silencing influences acoustic representations in the left vs right AC (L-AC, R-AC, respectively), we recorded activity while silencing each hemisphere during presentation of AM pure tones (fig 4 A-B)  
  * Maybe we could rephrase this to make a stronger statement re: our hypothesis that silencing L-AC would specifically have a greater effect for fast AM compared to silencing R-AC  
    * “To test the distinct roles of left and right AC in encoding acoustic features of temporally complex stimuli (something specific about timing), we did….”  
      * **Need to improve on this ^**  
  * Should motivate it more around the scientific question (i.e., that the two hemispheres are playing distinct roles) as opposed to the techniques/metrics  
* We found that subsets of cells in each hemisphere were more greatly affected by contralateral silencing for fast or slow AM rates (fig 4 C-D)  
* XXX% of cells in the L-AC became more frequency-selective (contralateral inactivation) during presentation of slow AM rates (those with p\<0.05 in the modulation), YYY% became less frequency-selective. XXX% of cells in the R-AC became more frequency-selective (contralateral inactivation) during presentation of slow AM rates (those with p\<0.05 in the modulation), YYY% became less frequency-selective (fig 4 E).  
* For each cell, we calculated an inactivation modulation index (IMI \= (SIon-SIoff)/(SIon \+ SIoff)) to quantify how contralateral silencing affects tone frequency selectivity (SI) for each AM rate (fig 4 F).   
* The median IMI for neurons in the L-AC was XXX for slow AM, and YYY for fast AM. In the R-AC, the median IMI was XXX for slow AM and YYY for fast AM (fig 4 F).  
* Roughly equal numbers of cells in the L-AC were more greatly affected by contralateral silencing for fast versus slow AM, whereas a greater proportion of cells in the R-AC were more greatly affected by contralateral silencing for fast versus slow AM  
  * Should probably lead with the effect and just say “even though we found it here, we did not find it there”
