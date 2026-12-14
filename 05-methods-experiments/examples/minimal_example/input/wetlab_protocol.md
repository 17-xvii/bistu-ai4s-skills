# [ILLUSTRATIVE EXAMPLE ONLY] Wet-Lab Sample Preparation & Baseline Notes

## Sample Preparation
1. Dissolve 2.5 g of precursor salt in 50 mL of 0.5 M HCl aqueous solution.
2. Adjust solution to pH 7.2 using dilute NaOH under constant stirring.
3. Heat the mixture at reaction temperature: 80 °C for reaction time: 30 min.
4. Filter and dry the catalyst powder before spectroscopic feature extraction.

## Preprocessing & Baseline Comparison
- Raw spectra are baseline-corrected and min-max normalized prior to splitting into 80/10/10 train/validation/test sets.
- Baseline model: RF-Baseline-v1 (scikit-learn RandomForestRegressor, default hyperparameters) evaluated on the same SynthCat-v1.2 split using MAE; hyperparameter search budget parity with the neural model is unverified.
- Scope note: Catalysts tested only within 0.1-1.0 M acid concentration and temperatures below 100 °C; high-temperature sintering regimes were not sampled.
