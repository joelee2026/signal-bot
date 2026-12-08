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

## Feeder-input comparison: before grid vs after first grid

The target remains eventual master basket outcome: BLUE = MASTER_WIN, RED = MASTER_LOSS. Compare two independently trained datasets:

- Before grid: event timestamp = L1_open_time (master initial trade/fire).
- After first grid: event timestamp = first_grid_time (first additional grid order). The basket must still be open at the selected checkpoint.

Example commands (replace first_grid_time if the workbook uses another exact column name):

```powershell
py goldhunter_predictor.py --flow C:\GoldHunter\FBS_XAUUSD_M1_flow.csv --baskets C:\GoldHunter\MASTER_HISTORY_MAY_NOV_2026.xlsx --event-time-column L1_open_time --decision-minutes 0 --out results_before_grid
py goldhunter_predictor.py --flow C:\GoldHunter\FBS_XAUUSD_M1_flow.csv --baskets C:\GoldHunter\MASTER_HISTORY_MAY_NOV_2026.xlsx --event-time-column first_grid_time --decision-minutes 0 --out results_after_first_grid
```

Feature families: price momentum/trend, candle body/close-location/wick rejection, MT5 tick-activity bursts, uptick/downtick imbalance, volatility/range, and spread/liquidity proxies. These are not true order-book liquidity. The current M1 export has tick counts and average spread, but no verified exchange volume, aggressor-side volume, DOM depth, resting orders or liquidity heatmap. Do not call tick count real traded volume or spread order-book depth.

Run chronological walk-forward and held-out feature-group permutation comparisons separately for each event-time dataset. Report AUC, BLUE/RED precision, recall, coverage and calibration separately for each stage. The winning feeder is the one that improves out-of-sample prediction consistently, not the one with the best in-sample fit. Validate the first-grid timestamp against actual MT5 basket grouping before trusting post-grid results.

## Early-warning forecast ladder (multi-checkpoint)

The current model evaluates a basket at one fixed checkpoint. To forecast earlier, train a separate model at each checkpoint so that minute-1 predictions are not confused with minute-5 predictions. Each model forecasts the eventual master basket outcome (`MASTER_WIN` vs `MASTER_LOSS`), conditional on the basket still being open.

Recommended first experiment: L1 + 0, 1, 2, 3, 5 and 10 minutes. The zero-minute model uses only the last fully completed M1 candle available at L1 open; it never uses a forming candle. Baskets already closed before a checkpoint are excluded.

PowerShell example from `research/`:

```powershell
$checkpoints = 0,1,2,3,5,10
foreach ($m in $checkpoints) {
  py goldhunter_predictor.py --flow C:\GoldHunter\FBS_XAUUSD_M1_flow.csv --baskets C:\GoldHunter\MASTER_HISTORY_MAY_NOV_2026.xlsx --decision-minutes $m --out "results_m$m"
  py train_alert_model.py --dataset "results_m$m\features.csv" --model-out "models\goldhunter_m$m.joblib" --metadata-out "models\goldhunter_m$m.metadata.json"
}
```

Run one live alert process per checkpoint, each with its matching model and a separate sent-state file. Example for the one-minute forecast:

```powershell
py goldhunter_alert.py --flow C:\GoldHunter\live_flow.csv --open-baskets C:\GoldHunter\open_baskets.json --model models\goldhunter_m1.joblib --decision-minutes 1 --sent-state state_m1.json --dry-run
```

Repeat for the other checkpoints, changing both model and `--decision-minutes`. A model/checkpoint mismatch is invalid. The live runner accepts a zero-minute checkpoint. This produces a sequence of forecasts as the basket develops; it does not predict an exact future price path or guarantee a reversal. Validate each checkpoint separately on new forward paper data before any EA action.

## Five-minute Telegram research alert

This is a **local research alert runner**, not a GitHub Actions bot. GitHub Actions validates the code; it cannot read a private MT5 terminal or local market files. Run the alert process on the Windows VPS/PC where the MT5 exports are written.

### 1. Install and train a local model

From the `research/` directory:

```powershell
py -m pip install -r requirements-predictor.txt

py goldhunter_predictor.py --flow C:\GoldHunter\FBS_XAUUSD_M1_flow.csv --baskets C:\GoldHunter\MASTER_HISTORY_MAY_NOV_2026.xlsx --out results

py train_alert_model.py --dataset results\features.csv --model-out models\goldhunter_catboost.joblib
```

The model is retrained on the supplied historical feature dataset. Because November 2026 was part of model comparison, the resulting model is experimental and is not supported as a validated 90% predictor. The raw score displayed in the alert is **not calibrated probability**.

### 2. Supply the live MT5 basket snapshot

The MT5-side exporter must write `open_baskets.json` atomically at least once every 90 seconds. The root format is:

```json
{
  "generated_at": "2026-12-08 16:45:00",
  "baskets": [
    {
      "basket_id": "YOUR_REAL_MASTER_BASKET_ID",
      "direction": "buy",
      "L1_open_time": "2026-12-08 16:40:00",
      "is_open": true
    }
  ]
}
```

Use the example file as a template: [open_baskets.example.json](open_baskets.example.json). `generated_at`, `L1_open_time`, and the M1 CSV times must all use the **same timezone-naive broker/PC clock**. The exporter must set `is_open` from the real master basket state and keep the original basket ID stable across all grid legs.

**Important integration boundary:** the GoldHunter EA source was not available, so this repository does not know how that EA encodes its basket root, magic number, comments, or grid-leg relationship. Do not label each grid position as a separate basket. Before enabling live messages, adapt and verify the exporter against actual FBS master tickets and the historical basket grouping.

### 3. Configure Telegram without committing credentials

Copy `.env.example` to a local `.env` file, or set the environment variables in PowerShell:

```powershell
$env:TELEGRAM_BOT_TOKEN = "YOUR_NEW_TELEGRAM_BOT_TOKEN"
$env:TELEGRAM_CHAT_ID = "YOUR_CHAT_ID"
```

Use a **newly rotated bot token**; the older repository revision contains credentials that should be treated as exposed. Never commit real tokens or session strings.

### 4. Run a dry test first

```powershell
py goldhunter_alert.py --flow C:\GoldHunter\live_flow.csv --open-baskets C:\GoldHunter\open_baskets.json --model models\goldhunter_catboost.joblib --dry-run
```

After verifying broker-clock alignment, basket IDs, closed-bar timing and the alert destination, remove `--dry-run` to send Telegram messages. Omit `--once` to poll continuously (15-second interval by default).

### Alert rules

- Checks the basket at entry + five minutes and only while the basket remains open.
- Uses the last fully closed M1 candle based on the runner's clock, never the unfinished current candle.
- Rejects M1 flow files older than 120 seconds, MT5 basket snapshots older than 90 seconds, and checkpoints more than two minutes late.
- Sends one message per basket/checkpoint using a local sent-state file.
- A message says BLUE WATCH or RED WATCH based on the model's 0.50 class cutoff. This is not a calibrated probability, not a validated 90% signal, and not a trade instruction.
- Does not open, modify or close orders.

The GitHub branch contains alert code and CI tests, but **end-to-end live alert delivery has not been verified** until the MT5 basket exporter, live flow CSV, rotated Telegram credentials and dry-run are configured on the VPS/PC.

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


## External feeder adapter (experimental)

The optional `external_feeder.py` adapter performs a backward as-of join from predictor decision timestamps to pre-aggregated external market snapshots. It never selects a snapshot later than the decision time, and its default maximum age is 120 seconds. Missing or stale observations remain missing; they are not replaced with fabricated zero volume or liquidity.

Example:
```bash
python external_feeder.py --decisions features.csv --feeder gc_snapshots.csv --source gc --timestamp-column time --max-age-seconds 120 --out features_with_gc.csv
```

Accepted timestamped input fields:
- Dukascopy: `quote_count`, `spread`, `mid_return_1m`, `mid_range_1m`, `indicative_volume`, `quote_rate`. These are quote/activity indicators; `indicative_volume` is not consolidated exchange aggressor volume.
- COMEX GC: `trade_count`, `trade_volume`, `buy_volume`, `sell_volume`, `delta`, `bid_depth`, `ask_depth`, `microprice`, `book_spread`. Only populate trade-side and depth fields from a source that actually provides exchange trade and order-book data.

The adapter is intentionally separate from model training. Do not interpret the joined CSV as evidence of predictive uplift. Compare FBS-only and FBS-plus-feeder models on identical chronological folds and eligible baskets before considering the feeder useful.


## Independent XAUUSD market feed (Dukascopy)

An optional independent spot-gold quote feed can be downloaded for matched research against FBS. The downloader is `download_xauusd_dukascopy.py`; it requests finished M1 BID and ASK candle files, pairs matching UTC minute timestamps, and writes bid/ask OHLC, mid OHLC, close spread and tick-activity volume.

Install requirements from this directory, then run:

```bash
python download_xauusd_dukascopy.py \
  --start 2026-05-01 \
  --end 2026-12-01 \
  --out data/dukascopy_xauusd_m1.csv
```

The end date is exclusive. The raw CSV is local research data and should not be committed to GitHub. The public downloader rate-limits requests with a pause and retries transient failures. Missing hours/minutes are not filled with fabricated prices.

**Feed interpretation:** Dukascopy XAUUSD is an independent OTC/CFD quote source, not the user's FBS execution feed and not centralized COMEX futures data. BID/ASK spread and tick volume are quote/activity measures; tick volume is not consolidated traded volume or verified aggressor-side buy/sell flow. Use it as an independent price/quote-activity confirmation only.

Before merging with FBS features, normalize source timestamps to UTC and verify the FBS export timezone using known matching bars. Convert explicitly; do not simply relabel timezone-naive broker times as UTC. For each basket prediction, use only the latest fully completed Dukascopy M1 candle whose close time is at or before the decision timestamp. Any as-of join must be backward-only; never use a later candle.

The existing `compare_external_feeders.py` expects pre-aggregated timestamped feeder columns such as `quote_count`, `spread`, `mid_return_1m`, `mid_range_1m`, `indicative_volume`, and `quote_rate`. Convert the downloaded M1 feed into those columns using a separate causal aggregation step, then run:

```bash
python compare_external_feeders.py \
  --features results/features.csv \
  --dukascopy data/dukascopy_snapshots.csv \
  --timestamp-column time \
  --max-age-seconds 120 \
  --out results/dukascopy_comparison
```

The baseline and enhanced model are scored on the same matched baskets and chronological folds. This comparison has not been run until real FBS features and downloaded Dukascopy rows are available. A public spot feed cannot substitute for the private master basket outcome labels, and it cannot establish trade-by-trade 9/10 or 10/10 performance by itself.



## FBS MT5 history reconstruction — grid-linked baskets

Use `reconstruct_fbs_baskets.py` to rebuild parent/grid groups from an FBS MT5 Trade History workbook. It reads the Positions and Orders sections, recognizes only exact order comments of the form `grid_<parent_ticket>`, and verifies that both the parent and child tickets exist in the XAUUSD Positions section.

Example:

```powershell
py reconstruct_fbs_baskets.py --report "ReportHistory.xlsx" --out "reconstructed_baskets.xlsx"
```

The output workbook contains:
- `baskets`: non-flat, grid-linked baskets in the schema consumed by `goldhunter_predictor.py`, including `L1_open_time`, `first_grid_time`, `L1_close_time`, `basket_duration_min`, `direction`, and `basket_outcome`.
- `linked_basket_audit`: all reconstructed grid-linked baskets, including any flat outcomes.
- `unlinked_positions`: positions with no verified grid relationship.
- `summary`: reconstruction counts.

**Validation on the supplied FBS report (May 2026–7 December 2026):** 10,074 XAUUSD positions and 20,150 XAUUSD orders parsed; 4,836 grid child tickets were linked to 4,473 distinct parent tickets. All 4,473 parents and all 4,836 child tickets were present in Positions; there were no missing parent references or malformed `grid_` comments. This produced 4,473 grid-linked baskets covering 9,309 positions, plus 765 unlinked positions. Aggregated net outcome (position profit + swap + commission) was 431 MASTER_WIN and 4,042 MASTER_LOSS, with no zero-net baskets in this report.

**Scope warning:** the workbook does not expose the GoldHunter EA magic number. The explicit `grid_<parent_ticket>` relationships are verified from the report, but the report alone cannot prove that every unlinked single position belongs to GoldHunter. The model-ready `baskets` sheet therefore contains only grid-linked groups. This is a selected sample of baskets that had at least one grid leg, not a representative sample of all GoldHunter baskets. Do not compare its raw win rate directly with the previous 4,773-basket dataset or claim the new labels are fully reconciled until the magic number and basket inclusion rules are confirmed. The reported counts are a local validation of the supplied workbook; rerun the script on the exact report used for any future experiment.


## Low-latency alert runtime

The alert runner now keeps the trained model loaded in memory and caches the calculated M1 feature frame. It checks the flow file signature (modification time and size) and recalculates features only after the input file changes, rather than rereading and recalculating the full history on every polling cycle. Default Python polling is 1 second; the MT5 signal bridge also polls every 1 second. This reduces repeated work and file-to-alert polling delay, but actual end-to-end latency still depends on MT5 file publication, VPS scheduling, Telegram/network delivery and the age of the latest completed M1 candle.

The cache is invalidated when the file's modification time or size changes. The runner continues to fail closed on stale basket snapshots, stale M1 data, unfinished candles, missing features and checkpoint/model metadata mismatches. Use a compact append-only live M1 file on the VPS rather than repeatedly rewriting a large historical archive. A fresh candle is incorporated as soon as the feed file changes.

Latency is not prediction accuracy. Do not reduce freshness checks or use a forming candle to make alerts appear faster. Do not enable execution from this research alert bridge.
