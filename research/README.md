# GoldHunter BLUE/RED Predictor — Research Module

Research-only implementation for the five-minute conditional basket predictor. No live orders are placed.

## GitHub research used
- [Fudge Filter](https://github.com/danerius/MetaTrader-FudgeIndicators): inspected its MIT-licensed MQL5 code and documented ER-adaptive smoothing. This module independently implements a causal Python feature calculation inspired by the published formula; it does not copy the MQL5 source.
- [OrderFlow Scalper](https://github.com/mahmoud20138/OrderFlow-Scalper): inspected its delta/footprint design. Its delta code expects actual tick buy/sell volume or footprint bars. The supplied FBS M1 file does not contain such data, so its apparent uptick/downtick values are kept as a proxy only, never called aggressor volume.

## Run
```bash
python -m pip install -r requirements-predictor.txt
python goldhunter_predictor.py \
  --flow FBS_XAUUSD_M1_flow.csv \
  --baskets MASTER_HISTORY_MAY_NOV_2026.xlsx \
  --out results
```

Outputs: feature dataset, monthly walk-forward metrics, group permutation ablation and out-of-sample basket probabilities.

## Method safeguards and remaining risks
- Candle features are read at the latest timestamp not later than the decision time.
- Model evaluation is chronological month-by-month, with a five-minute training embargo.
- No duration, final MFE/MAE, future closing data or post-decision variables are model features.
- Baskets may overlap in time and outcomes can therefore be statistically dependent. Use day/session-block bootstrap confidence intervals and an untouched future period before considering deployment.
- Check broker clock/timezone agreement before interpreting the model metrics.
- This is not a validated profitable trading strategy.
