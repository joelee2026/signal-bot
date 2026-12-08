# GoldHunter BLUE/RED Predictor — Research Module

Research-only implementation for ranking GoldHunter master baskets as BLUE (`MASTER_WIN`) versus RED (`MASTER_LOSS`). **No live orders are placed.** The module is isolated under `research/`; it does not replace the existing Telegram signal matcher.

## GitHub indicator research

- [Fudge Filter](https://github.com/danerius/MetaTrader-FudgeIndicators): inspected `FudgeFilter.mq5` and its MIT license. Its key concepts are Efficiency Ratio (ER), ER-adaptive alpha, Trend Price and alpha-dependent slope correction. The predictor independently implements causal Python features inspired by those formulas; it does not copy the MQL5 source.
- [OrderFlow Scalper](https://github.com/mahmoud20138/OrderFlow-Scalper): inspected its delta and footprint architecture. Its delta logic requires actual tick-side buy/sell volume or footprint bars. The supplied FBS M1 CSV does **not** contain genuine aggressor-side volume or DOM depth. Uptick/downtick imbalance is used only as a price-tick proxy; `buyflag` and `sellflag` are excluded because they duplicate tick counts.

Third-party provenance and license details are in [THIRD_PARTY_NOTES.md](THIRD_PARTY_NOTES.md).

## Run

Python 3.10+:

```bash
python -m pip install -r requirements-predictor.txt

python goldhunter_predictor.py \
  --flow /path/to/FBS_XAUUSD_M1_flow.csv \
  --baskets /path/to/MASTER_HISTORY_MAY_NOV_2026.xlsx \
  --out results
```

The workbook must contain a `baskets` sheet with `L1_open_time`, `direction`, `basket_outcome`, and either `basket_duration_min` or `L1_close_time`. The supplied `basket_duration_min` values were cross-checked against the latest `positions.close_time` per `basket_id`; maximum discrepancy was about 0.2 seconds.

## Eligibility and leakage controls

1. A prediction is evaluated five minutes after L1 open by default. **Only baskets still open at that decision time are eligible.** This matches the live question: what is the eventual BLUE/RED outcome conditional on the basket still being active at minute five. Baskets already closed by then are excluded from both train and test.
2. M1 timestamps are assumed to mark candle **open** times. A candle is used only if `candle_open + 1 minute <= decision_time`; the latest fully completed candle is selected. If its close is more than two minutes old, the basket snapshot is excluded.
3. Labels must be exactly `MASTER_WIN` or `MASTER_LOSS`; directions must be `buy` or `sell`. Missing or unexpected values stop the run.
4. No final MFE/MAE, final closing price, basket duration or post-decision variables are model inputs. Duration/close time is used only for minute-five eligibility and to purge labels not yet resolved at the start of a test month.
5. Walk-forward folds are chronological by month. May is the initial training period; June–November are held-out test months. Training baskets are included only if their outcome closed before the test month, with an additional five-minute embargo.
6. Model scores are **ranking scores, not calibrated probabilities**. AUC evaluates ranking. The top-decile result is a retrospective within-month ranking diagnostic; it uses each test month's score distribution and is not an immediately deployable threshold.
7. Tick imbalance is not buyer/seller aggressor volume. No DOM/order-book edge is claimed.

## Corrected results — 8 December 2026

Inputs:
- `FBS_XAUUSD_M1_flow(2).csv`
- `MASTER_HISTORY_MAY_NOV_2026(1).xlsx`

After requiring the basket to remain open at minute five and applying the completed-candle rule, **2,981 baskets** were eligible from the 4,773-basket history. Mean monthly BLUE rate in the complete eligible set was 31.7%.

Expanding monthly walk-forward, with unresolved-label purge and five-minute embargo:

| Test month | Resolved prior training baskets | Eligible test baskets | Test BLUE rate | AUC | Monthly top 10% BLUE rate |
|---|---:|---:|---:|---:|---:|
| June | 327 | 476 | 33.4% | 0.698 | 70.8% |
| July | 803 | 532 | 33.5% | 0.724 | 59.3% |
| August | 1,335 | 484 | 33.5% | 0.694 | 73.5% |
| September | 1,819 | 502 | 33.3% | 0.696 | 70.6% |
| October | 2,321 | 465 | 26.5% | 0.716 | 63.8% |
| November | 2,786 | 195 | 35.4% | 0.746 | 80.0% |

Mean monthly AUC: **0.712** (test-size weighted AUC: **0.709**).

Across the six test folds, 2,654 eligible baskets had a 32.3% BLUE base rate (858 BLUE). The retrospective monthly top-decile selections contained **184 BLUE from 269 baskets (68.4%)**. The naive Wilson 95% interval is **62.6%–73.7%**; it assumes independent baskets and does not correct for overlapping trades or same-session clustering.

### Which features mattered

Held-out group permutation mean AUC drop:

| Feature group | Mean AUC drop |
|---|---:|
| Price momentum | 0.1027 |
| EMA/Fudge trend | 0.0172 |
| Volatility/range | 0.0078 |
| Efficiency Ratio | 0.0057 |
| Tick features | 0.0024 |
| Spread | -0.0021 |

Train-time ablation mean monthly AUC:

| Feature set | Mean AUC |
|---|---:|
| Momentum only | 0.7138 |
| All features | 0.7119 |
| Without tick features | 0.7103 |
| Without Efficiency Ratio | 0.7082 |
| Without EMA/Fudge trend | 0.7050 |
| Without momentum | 0.7028 |
| EMA/Fudge only | 0.6867 |

The corrected eligible-sample result changes the interpretation: **price momentum is the main signal**, with EMA/Fudge providing a smaller incremental contribution. The ER-adaptive filter is worth keeping as a research feature, but it does not dominate the model. The current tick proxy and spread contribute little.

## Iteration loop 1 — eight-model comparison and 90% target

A second experiment compared eight model configurations on the same eligible five-minute dataset. June–October were used as chronological development folds; November was then used as the latest labelled-month comparison. For each fold, training rows were restricted to baskets whose outcome had resolved before the fold, plus a five-minute embargo.

| Candidate | Mean development AUC | Mean development accuracy at 0.50 |
|---|---:|---:|
| ExtraTrees — momentum only | 0.7095 | 66.5% |
| ExtraTrees — all features | 0.7050 | 68.2% |
| CatBoost — all features | 0.7004 | 70.8% |
| Logistic Regression — all features | 0.6999 | 66.3% |
| GradientBoosting — all features | 0.6991 | 71.0% |
| LightGBM — all features | 0.6923 | 70.6% |
| Random Forest — all features | 0.6890 | 69.2% |
| HistGradientBoosting — all features | 0.6776 | 70.8% |

November results:

| Candidate | AUC | Accuracy at 0.50 |
|---|---:|---:|
| GradientBoosting — all features | 0.7432 | 71.3% |
| ExtraTrees — all features | 0.7426 | 70.8% |
| CatBoost — all features | 0.7389 | **72.8%** |
| LightGBM — all features | 0.7349 | 71.3% |
| Logistic Regression — all features | 0.7291 | 69.7% |
| ExtraTrees — momentum only | 0.7289 | 68.2% |
| Random Forest — all features | 0.7260 | 70.3% |
| HistGradientBoosting — all features | 0.7243 | 68.2% |

The simple majority baseline in November was 64.6% by predicting RED for every basket. CatBoost's 72.8% was higher, but still far below 90%.

### Did any model reach 90%?

No model achieved at least 90% precision on at least 15 development out-of-fold predictions for either BLUE or RED using a threshold chosen exclusively on June–October. Some tiny subsets appeared to exceed 90%, but they did not transfer: e.g. Logistic Regression's five development BLUE predictions at 100% precision became two November selections, only one of which was BLUE.

**Conclusion: the 90% target was not reached.** Do not continue tuning on November; that month has now been used in the candidate comparison and is no longer an untouched holdout. The next honest test is forward paper logging on new baskets with predictions captured before closure.

The full experiment is in [ITERATION_LOOP_1_REPORT.md](ITERATION_LOOP_1_REPORT.md). The reusable loop is [iterative_model_loop.py](iterative_model_loop.py).

## Outputs

The script writes:
- `features.csv` — eligible five-minute snapshots and outcomes
- `walkforward_metrics.csv` — monthly AUC and top-decile statistics with Wilson intervals
- `heldout_group_permutation.csv` — held-out feature-group permutation results
- `feature_ablation.csv` — train-time feature-set ablations
- `oos_ranking_scores.csv` — out-of-sample ranking scores per basket

## Limitations and next validation

- This is historical ranking performance, not evidence of positive net trading returns.
- Scores are not calibrated probabilities; the top-decile analysis is retrospective, not a live decision threshold.
- Baskets can overlap and share market paths. The Wilson interval above likely understates uncertainty. A day/session-block bootstrap is still required.
- A truly untouched later period is unavailable because the master workbook ends in November. December flow data has no matching December basket labels.
- The M1 timestamp convention and the clock/timezone match between CSV and workbook must be confirmed against broker exports.
- Before EA integration, calibrate scores using training data only, derive a fixed threshold from training only, estimate dependence-aware uncertainty, include actual spread/slippage/commission, and test on later labels.

I’m not a financial advisor. Do not use this research result alone to authorize live trading.
