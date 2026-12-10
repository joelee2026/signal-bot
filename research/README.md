# GoldHunter BLUE/RED Predictor — Research Module

Research-only implementation for ranking GoldHunter master baskets as BLUE (`MASTER_WIN`) versus RED (`MASTER_LOSS`). No live orders are placed.

## Current December forward replay baseline (10 December 2026)

The latest replay of the December 9–10 labelled baskets produced 22 usable predictions from 35 baskets still open at L1+5. The remaining 13 eligible baskets lacked a fresh completed M1 feature row (12 stale/missing feed rows; 1 no completed bar). Of the 22 predictions, 8 were correct (36.4%); BLUE precision was 27.3% (3/11) and RED precision was 45.5% (5/11). The actual class mix was 9 BLUE / 13 RED, so a trivial always-RED classifier would have scored 59.1% on this small sample. This frozen test is a clear failure of the current deployment candidate; do not use it for trading or tune thresholds against it.

The training sample's BLUE rate was approximately 32.1% (3,200 flow-covered eligible L1+5 baskets from the reconstructed workbook), while the December usable replay sample's BLUE rate was 40.9%. This is a material class-prior/regime shift worth monitoring, but it does not by itself explain the poor ranking.

## New checkpoint/model sweep

`checkpoint_sweep.py` compares L1+5, L1+10 and L1+15 using the same feature-construction code in the local root `goldhunter_predictor.py`. It tests ExtraTrees, RandomForest, HistGradientBoosting, LogisticRegression and CatBoost (when installed), with chronological month folds and an outcome-resolution embargo. It writes per-checkpoint features, monthly metrics, out-of-sample scores and a summary.

Run from the project root on the Windows VPS:

```bat
python research\checkpoint_sweep.py --flow FBS_XAUUSD_M1_flow(2).csv --baskets GoldHunter_Reconstructed_Baskets_2026.xlsx --out checkpoint_sweep_results --checkpoints 5,10,15
```

An earlier May–July walk-forward study reported L1+10 AUC 0.755 versus L1+5 AUC 0.719, but those labels were provisional. Treat this as a hypothesis to retest on the full reconstructed history, not a result to assume. The L0 recovery-filter models are a separate prediction target and must not be mixed with the L1 BLUE/RED outcome classifier.

## Data and leakage controls

- Basket labels are `MASTER_WIN` (BLUE) and `MASTER_LOSS` (RED).
- Only baskets still open at the decision checkpoint are eligible.
- M1 timestamps mark candle open; use only completed candles and enforce a freshness limit.
- Training baskets must have closed before the test boundary minus the embargo.
- Do not use post-decision basket outcome, duration, final price, or MFE/MAE as model inputs.
- Tick imbalance is a price-tick proxy, not aggressor-side volume or DOM.
- Model scores are ranking scores, not calibrated probabilities.
- Do not claim 90% accuracy or precision unless a later untouched forward sample validates it with a meaningful signal count and uncertainty interval.

## Earlier historical research (context, not deployment validation)

The December 8 research comparison reported mean monthly AUC around 0.712 across June–November and top-decile precision 68.4%; no candidate met a 90% precision policy with at least 15 prior out-of-fold predictions. November was used during model comparison and is not an untouched holdout. The December 9–10 replay is the first later labelled test and failed as described above.

The older L0 alert models and L0 formula sweeps predict a different event (direct reverse L0 outcome). Their 84–100% small-subset results cannot be transferred to the L1+5 BLUE/RED task.

## Safety

Research only. The existing MT5 exporter, live alert bridge and reverse-copy EAs are separate; this module does not open, modify or close orders. Keep the existing live MT5 processes untouched during research.