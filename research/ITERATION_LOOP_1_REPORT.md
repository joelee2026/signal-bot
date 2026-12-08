# GoldHunter Predictor — Iteration Loop 1

**Run date:** 8 December 2026  
**Scope:** five-minute BLUE/RED prediction, only while the master basket remains open  
**Status:** 90% precision target not achieved with a minimum 15-signal validation sample

## Experimental setup

- Input feature dataset: `results_still_open/dataset_features.csv` (2,981 eligible baskets; five-minute decision snapshots; only fully completed M1 candles)
- Label: `MASTER_WIN` = BLUE; `MASTER_LOSS` = RED
- Development folds: June–October 2026, monthly expanding-window out-of-fold predictions
- Final labelled month: November 2026 (195 eligible baskets)
- Training label purge: only baskets already closed before each test month, with a five-minute embargo
- Features: 25 price/trend, momentum, volatility, efficiency-ratio, spread and tick-summary features
- Candidate models: ExtraTrees (all features), Random Forest, HistGradientBoosting, GradientBoosting, LightGBM, CatBoost, Logistic Regression, and ExtraTrees using only price-momentum features
- Threshold selection: performed on June–October OOF scores only. BLUE and RED decisions were assessed separately. A 90% threshold was considered viable only with at least 15 development predictions.

No raw master history, row-level features or basket predictions are included in this report or pushed to GitHub.

## Development model ranking

| Model | Mean development AUC | AUC standard deviation | Mean development accuracy at 0.50 |
|---|---:|---:|---:|
| ExtraTrees — momentum only | 0.7095 | 0.0222 | 66.5% |
| ExtraTrees — all features | 0.7050 | 0.0132 | 68.2% |
| CatBoost — all features | 0.7004 | 0.0183 | 70.8% |
| Logistic Regression — all features | 0.6999 | 0.0215 | 66.3% |
| GradientBoosting — all features | 0.6991 | 0.0230 | 71.0% |
| LightGBM — all features | 0.6923 | 0.0161 | 70.6% |
| Random Forest — all features | 0.6890 | 0.0162 | 69.2% |
| HistGradientBoosting — all features | 0.6776 | 0.0245 | 70.8% |

The strongest development AUC belonged to the momentum-only ExtraTrees model. The highest mean 0.50-threshold accuracy belonged to GradientBoosting, but was only about 71%.

## November comparison

| Model | AUC | Accuracy at 0.50 | BLUE precision at 0.50 |
|---|---:|---:|---:|
| GradientBoosting — all features | 0.7432 | 71.3% | 66.7% |
| ExtraTrees — all features | 0.7426 | 70.8% | 57.7% |
| CatBoost — all features | 0.7389 | **72.8%** | 71.1% |
| LightGBM — all features | 0.7349 | 71.3% | 66.7% |
| Logistic Regression — all features | 0.7291 | 69.7% | 55.8% |
| ExtraTrees — momentum only | 0.7289 | 68.2% | 53.8% |
| Random Forest — all features | 0.7260 | 70.3% | 58.0% |
| HistGradientBoosting — all features | 0.7243 | 68.2% | 58.5% |

Best standard classification accuracy was 142/195 (72.8%) from CatBoost. Predicting RED for every basket would have reached 64.6% because November's BLUE rate was 35.4%. The model therefore beats that simple majority baseline, but remains far below 90%.

## 90% selective precision test

The goal was not to force every basket into a prediction. The threshold was selected on development-only chronological OOF scores to accept only high-confidence BLUE or RED predictions.

**No model generated a frozen threshold with at least 90% development precision and at least 15 development signals.** Consequently, no qualifying frozen threshold could be tested on November.

There were a few apparent 90%+ pockets using fewer than 15 development examples:

- ExtraTrees RED: 13/14 (92.9%) in development; the frozen threshold selected zero November baskets.
- CatBoost RED: 5–7/5–7 in development; zero November baskets passed the threshold.
- Logistic Regression BLUE: 5/5 in development; two November baskets passed, only one was BLUE (50%).

These are classic small-sample overfitting symptoms, not valid 90% predictions.

## Decision

**The 90% target was not reached.** The best observed conventional November accuracy was 72.8%; the best AUC was 0.7432. Do not deploy this as a live EA filter.

The November month was used for this multi-model comparison and is no longer an untouched final holdout. The next valid confirmation must come from a genuinely new forward sample, with predictions timestamped before basket closure.

## Next research work

1. Freeze the current models and feature calculation. Do not search thresholds against November again.
2. Log real-time five-minute decisions on new baskets, including abstentions.
3. After enough new baskets accumulate, score BLUE precision, RED precision, coverage, calibration, and day/session-block confidence intervals.
4. Revisit the model only if the new sample shows where the errors cluster; seek genuine tick-side volume/DOM only if it can be obtained from the actual broker feed.

A 90% target cannot be guaranteed by repeated training loops. Repeatedly tuning on the same historical months would manufacture an apparent result rather than establish predictive reliability.