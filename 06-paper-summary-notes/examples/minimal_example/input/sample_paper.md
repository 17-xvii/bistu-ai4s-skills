# [ILLUSTRATIVE EXAMPLE ONLY] Strain-Aware Graph Neural Networks for Sub-Ambient Thermal Conductivity Screening

## Abstract

Accurate screening of lattice thermal conductivity in layered chalcogenides remains computationally expensive when relying solely on ab initio Boltzmann transport calculations. We introduce a Strain-Aware Graph Neural Network (SA-GNN) trained on 1,240 equilibrium and biaxially strained crystal structures to predict room-temperature lattice thermal conductivity (κL). Across a held-out test set of 248 structures, SA-GNN achieves a mean absolute error (MAE) of 0.34 W m−1 K−1, reducing inference latency by 4.2 × 10^3 fold relative to density functional perturbation theory.

## 1. Introduction

High-throughput discovery of thermoelectric materials requires rapid identification of compounds with ultra-low lattice thermal conductivity (κL ≤ 1.5 W m−1 K−1). Conventional phonon transport pipelines demand third-order force constants that scale poorly with unit-cell size.

Recent crystal graph architectures capture unstrained bonding topology effectively, yet often degrade under epitaxial biaxial strain where anharmonic phonon scattering shifts markedly. This study investigates whether explicitly encoding local bond-length strain tensors improves κL prediction accuracy without sacrificing computational efficiency.

## 2. Dataset and Methods

Our dataset comprises 1,240 ternary layered chalcogenide configurations spanning 310 distinct compositions, each evaluated at 0%, ±1%, and ±2% biaxial strain using consistent PBEsol functionals. We partition data by composition (80% training, 20% test, yielding 248 test structures) to prevent compositional leakage.

The SA-GNN augments edge message passing with directional bond-strain invariants and trains with Huber loss for 300 epochs. Crucially, these predictive gains hold strictly under three preconditions: (i) dynamically stable phases with no imaginary phonon modes, (ii) biaxial strain magnitude within |ε| ≤ 2%, and (iii) temperatures restricted to 300 K where three-phonon scattering dominates.

## 3. Results and Discussion

On the 248 held-out structures, SA-GNN lowers test MAE to 0.34 W m−1 K−1 compared with 0.61 W m−1 K−1 for an unstrained crystal graph baseline (44.3% error reduction). Figure 1 illustrates the parity curve across strain regimes, while per-family breakdowns are deferred to Supplementary Table S1.

Out-of-distribution tests at ±4% strain reveal a sharp accuracy drop (MAE rises to 1.18 W m−1 K−1), confirming that bond-strain extrapolation beyond the ±2% training envelope breaks the model's local harmonic-to-anharmonic mapping.

## 4. Conclusion and Limitations

SA-GNN enables reliable room-temperature screening of strained layered chalcogenides inside the ±2% dynamically stable regime. However, the study does not report electronic thermal conductivity contributions, omits four-phonon scattering relevant above 600 K, and relies on DFT-computed reference values rather than experimental measurements.

## Acknowledgments and Funding

This illustrative text was authored solely for software interface demonstration; no external grants or competing financial interests apply.
