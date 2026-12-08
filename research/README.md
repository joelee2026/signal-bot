# GoldHunter BLUE/RED Predictor — Research Module

Research-only implementation for predicting/ranking GoldHunter master baskets as BLUE (`MASTER_WIN`) versus RED (`MASTER_LOSS`). **No live orders are placed.** This module is isolated under `research/`; it does not replace the existing Telegram signal matcher.

## GitHub indicator/source inspection

- [Fudge Filter](https://github.com/danerius/MetaTrader-FudgeIndicators): inspected `FudgeFilter.mq5` and the repository's MIT license. Its documented concepts are Efficiency Ratio (ER), ER-adaptive alpha, Trend Price and alpha-dependent slope correction. This project independently calculates causal Python features inspired by those formulas; it does not copy the MQL5 source.
- [OrderFlow Scalper](https://github.com/mahmoud20138/OrderFlow-Scalper): inspected its delta and footprint architecture. Its delta logic requires actual tick-side buy/sell volume or footprint bars. The supplied FBS M1 CSV does **not** contain genuine aggressor-side volume or DOM depth, so uptick/downtick imbalance remains only a price-tick proxy. `buyflag` and `sellflag` are excluded because they duplicate tick counts.

See [THIRD_PARTY_NOTES.md](THIRD_PARTY_NOTES.md) for provenance and license notes.

## Run

Python 3.10+:

```bash
python -m pip install -r requirements-predictor.txt

python goldhunter_predictor.py \
  --flow /path/to/FBS_XAUUSD_M1_flow.csv \
  --baskets /path/to/MASTER_HISTORY_MAY_NOV_2026.xlsx \
  --out results
```

The workbook must contain a `baskets` sheet with `L1_open_time`, `direction`, `basket_outcome`, and either `basket_duration_min` or `L1_close_time`. The supplied `basket_duration_min` values were checked against the latest `positions.close_time` for each `basket_id`; maximum discrepancy was 0.2 seconds.

## Timing and validation rules

1. CSV timestamps are treated as M1 candle **open** times. A candle is usable only after `candle_open + 1 minute <= decision_time`. The latest fully closed candle is selected; data older than two minutes after candle close is rejected.
2. Feature snapshots are taken at five minutes after L1 open by default. No final MFE/MAE, final close, basket duration or post-decision variables are model features.
3. Labels must be exactly `MASTER_WIN` or `MASTER_LOSS`; direction must be `buy` or `sell`. Unexpected values stop the run.
4. Walk-forward folds are chronological by month. May is initial training; June–November are out-of-sample months.
5. Training samples are purged unless their basket outcome had already closed before the test month, with an additional five-minute embargo.
6. Model scores are **ranking scores, not calibrated probabilities**. AUC evaluates ranking. The top-decile metric is a retrospective within-month ranking diagnostic, not an immediately deployable fixed threshold.
7. No order-flow delta is inferred from duplicated flags. Tick imbalance is not buyer/seller aggressor volume.

## Reproduced run — 8 December 2026

Inputs:
- `FBS_XAUUSD_M1_flow(2).csv`
- `MASTER_HISTORY_MAY_NOV_2026(1).xlsx`

Five-minute decision point; monthly expanding walk-forward with label-resolution purge and completed-bar cutoff:

| Test month | Training baskets | Test baskets | BLUE base rate | AUC | Top 10% BLUE rate |
|---|---:|---:|---:|---:|---:|
| June | 511 | 890 | 20.2% | 0.846 | 66.3% |
| July | 1,401 | 784 | 24.1% | 0.824 | 59.5% |
| August | 2,185 | 804 | 22.9% | 0.832 | 72.8% |
| September | 2,989 | 788 | 23.0% | 0.813 | 67.1% |
| October | 3,777 | 681 | 19.2% | 0.805 | 62.3% |
| November | 4,458 | 310 | 23.5% | 0.842 | 77.4% |

Mean monthly AUC: **0.827**.

Across test months, 4,257 baskets had a 22.0% BLUE base rate (938 BLUE). Per-month top-decile selections contained 285 BLUE / 428 selected (**66.6%**, Wilson 95% interval **62.0%–70.9%**). Each monthly top-decile selection was ranked within that test month. This retrospective selection metric should not be interpreted as a live threshold or net trading return.

### Held-out feature-group permutation

| Feature group | Mean AUC drop when shuffled |
|---|---:|
| EMA/Fudge trend | 0.1288 |
| Price momentum | 0.0516 |
| Efficiency Ratio | 0.0097 |
| Volatility/range | 0.0036 |
| Tick features | 0.0002 |
| Spread | 0.0000 |

EMA/Fudge trend structure contributed the most; price momentum was second. ER added a smaller incremental contribution. The current tick proxy and spread features added effectively no measurable ranking information in this test.

## Outputs

- `features.csv` — joined feature snapshots, decision times and outcomes
- `walkforward_metrics.csv` — monthly AUC and top-decile statistics
- `permutation_ablation.csv` — held-out group permutation importance
- `oos_ranking_scores.csv` — out-of-sample basket ranking scores

## Limitations and next validation

- Historical ranking performance is not evidence of positive net trading returns.
- Scores are not calibrated probabilities.
- Baskets can overlap in time and share market paths. The Wilson interval above assumes independent selected baskets and therefore may be too narrow. A day/session-block bootstrap is still needed.
- October is weaker than several other months; regime robustness needs further investigation.
- The master workbook ends in November. December flow data has no matching December basket labels.
- Before considering EA integration, compare against a simpler EMA-only model, calibrate scores on past data only, use fixed thresholds derived from training data, estimate dependence-aware confidence intervals, and test execution costs on a truly untouched later sample.
