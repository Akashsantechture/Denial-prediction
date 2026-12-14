# CCSR Secondary-Diagnosis Experiments — UAE Denial Model

**Date:** 11 December 2026 · **Data:** `public.claim_activity_denial_model_v3_ccsr` (626,143 activities, 104,342 claims, 36.7% denied) · **Code:** `experiments/ccsr_secdiagnosis_exp.py`

## Question
Can the live UAE denial model (38 features) be improved by adding the prior-authorization flag (`pauth_present`), the high-cost flag (`highcost_flag`) and detailed CCSR secondary-diagnosis classifications (554 categories)?

## Setup
- Same XGBoost settings as the live model (1,000 trees, depth 8, learning rate 0.03, class-weighted), target-encoded categoricals.
- 80/20 train/test split **by claim**, so no claim appears in both. All experiments share the same split, so they compare fairly.
- **Exp 0** is the live model's 38 features retrained on that same split. It is the baseline that every gain below is measured against.

## Results (seed 42 split)

| Experiment | Features | ROC-AUC | PR-AUC | F1 | Precision | Recall |
|---|---|---|---|---|---|---|
| Live model (its own split) | 38 | 0.8753 | 0.8143 | 0.7334 | 0.6866 | 0.7871 |
| Exp 0 — baseline, same split | 38 | 0.8777 | 0.8155 | 0.7332 | 0.6839 | 0.7901 |
| Exp 1 — 38 + 2 flags + all 554 CCSR | 594 | 0.8790 | 0.8167 | 0.7349 | 0.6816 | 0.7972 |
| Exp 2 — 17 base (no high-level groups) + 2 flags + 554 CCSR | 573 | 0.8763 | 0.8134 | 0.7301 | 0.6772 | 0.7919 |
| **Exp 3 — 38 + 2 flags + top 100 CCSR** | **140** | **0.8840** | **0.8241** | **0.7401** | **0.6892** | **0.7992** |
| Exp 4 — 38 + 2 flags | 40 | 0.8800 | 0.8192 | 0.7359 | 0.6852 | 0.7947 |

## Stability check (three different claim splits: seeds 7, 42, 2024)
Mean gain over each split's own baseline (± spread). For seeds 7 and 2024, Exp 3's 100 codes were re-selected using only that split's training claims, so no selection bias is possible.

| Gain vs baseline | ROC-AUC | PR-AUC | F1 | Precision | Recall |
|---|---|---|---|---|---|
| Exp 4 — 2 flags | +0.0027 ± 0.0003 | +0.0036 ± 0.0002 | +0.0035 ± 0.0008 | +0.0025 ± 0.0011 | +0.0048 ± 0.0007 |
| Exp 3 — 2 flags + top 100 CCSR | +0.0068 ± 0.0009 | +0.0084 ± 0.0008 | +0.0085 ± 0.0013 | +0.0062 ± 0.0008 | +0.0115 ± 0.0021 |

Both gains were positive on every metric in every split.

## Findings
1. **All 554 CCSR categories add almost nothing** (Exp 1: +0.001 ROC-AUC). Most categories are rare, and the model spends splits on noise.
2. **The 100 most useful categories do help** (Exp 3: +0.007 ROC-AUC, +1.2 points recall, +0.6 points precision), mainly endocrine, musculoskeletal, infection, digestive and pregnancy codes. 61 of the 100 codes are chosen under every split.
3. **The 21 high-level secondary-diagnosis groups must stay.** Removing them (Exp 2) made the model worse than the baseline. The groups cover rare codes; the CCSR categories add the detail.
4. **The two flags give a small, consistent gain on their own** (Exp 4: +0.003 ROC-AUC). This is about 40% of Exp 3's improvement; prior authorization is present on only 3.9% of activities.

## Recommendation
1. **Short term — ship Exp 4.** It needs only `pauth_present` and `highcost_flag` added to the prediction API's claim input.
2. **Next — move to Exp 3** (140 features) once the prediction API can map each claim's secondary diagnoses to CCSR categories at prediction time. Freeze the CCSR list: the 61 codes chosen in every split are the safe core.
3. **Do not adopt Exp 1 or Exp 2.**

*Artifacts (models, encoders, metrics, feature lists, selected CCSR codes) are in `experiments/m3_outputs/`, with `seed_7/` and `seed_2024/` subfolders.*
