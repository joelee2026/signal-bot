# External Volume, Order-Flow and Liquidity Feeder Research

Status: research specification only. No live feed is connected and no predictor feature is enabled by this document.

## Objective

Test whether market data outside the current FBS XAUUSD M1 export improves prediction of the eventual GoldHunter master basket outcome at L1 + 0 minutes (and separately at later checkpoints).

The existing model's tick count, uptick/downtick imbalance and average spread are broker-feed proxies. They are not exchange-traded volume, aggressor-side volume or order-book depth. Keep these distinctions explicit.

## Candidate external feeders (priority order)

### 1. Dukascopy XAUUSD tick quotes — best first low-cost experiment

Repository/data lead: https://github.com/Touhid-HZ/xauusd-tick-data-2026

- OTC spot-gold quote/tick history with bid/ask and indicative per-side volume.
- Useful for independent-feed confirmation, quote-update intensity, spread behaviour, volatility bursts and indicative activity.
- The repository describes the volume as indicative OTC activity, not consolidated exchange-traded volume.
- Its feed will not exactly match FBS quotes or timestamps. Preserve source identity and measure price/basis differences before joining.
- Do not label its volume as true aggressor buy/sell volume or central-market liquidity.

### 2. COMEX Gold futures (GC) trades and order book — strongest institutional flow candidate

Research lead: https://github.com/Vrushabh43/GC-MBO-ML

- The project describes CME Globex Market-by-Order data via Databento (GLBX.MDP3, mbo, GC.FUT).
- This can support real futures trade volume, aggressor-side delta (subject to correct trade-side classification), depth imbalance, order additions/cancellations, queue depletion, absorption and liquidity withdrawal.
- It is a different instrument from FBS XAUUSD OTC spot. Build a timestamp-aligned GC-to-XAUUSD basis and use only information available by the decision timestamp.
- Full-depth historical MBO data is large and likely paid; do not assume the public repository contains a free reusable data archive. Confirm data entitlements and cost before implementation.

### 3. Existing FBS/MT5 tick stream — execution-specific baseline

- Retain FBS tick count, bid/ask spread and quote changes as broker-specific features.
- If raw ticks are available, derive quote update rate, spread percentiles, short-window realised volatility and quote-change direction.
- MT5 DOM may be unavailable or broker-specific for XAUUSD; never treat an empty/synthetic DOM as real liquidity.

## Candidate feature groups to test

1. External quote activity: tick/quote count, inter-arrival rate, spread median/p90, spread expansion and quote volatility.
2. Futures trade flow: traded volume, buy/sell aggressor volume, delta, cumulative delta slope and delta-price divergence.
3. Depth/liquidity: top-N bid/ask depth, weighted depth imbalance, microprice displacement, depth slope, spread, book replenishment/depletion.
4. Absorption/exhaustion: high aggressive volume with low price progress; repeated replenishment at a price; delta flip after a sweep.
5. Cross-market confirmation: GC return, GC-XAUUSD basis and basis change, aligned to the same UTC decision timestamp.
6. Liquidity events: sweep of prior session high/low, return inside the level, and post-sweep displacement. These must be algorithmically defined, not subjective chart labels.

## Join and leakage rules

- Normalize every feed to UTC first; retain original timestamp and source.
- Use an as-of join that selects only observations timestamped at or before the prediction decision time.
- For a zero-minute L1 prediction, do not use a forming M1 candle or any tick/order-book update after L1 open.
- For each source, record source_timestamp, received_timestamp (if available), max_source_age_ms, missingness and feed-health status.
- Never forward-fill stale depth across a disconnect or session break. Missing/stale external data must result in a missing feature / feeder-unavailable state, not fabricated liquidity.
- Keep futures and spot features separate before testing a combined model.
- Prevent duplicate-basket and overlapping-session leakage in chronological walk-forward folds. Purge unresolved basket labels and apply an embargo.
- Compare the same basket rows and same folds for baseline vs added feeder. Report coverage as well as metrics.

## Required experiment

Run four matched models on identical eligible baskets:

A. Current FBS-only baseline.
B. FBS + Dukascopy external quote/activity features.
C. FBS + GC futures trade-flow/depth features.
D. FBS + both external sources.

Report by checkpoint (0, 1, 2, 3, 5, 10 minutes):
- AUC and average precision;
- BLUE and RED precision/recall at thresholds fixed on development folds;
- coverage and number of signals;
- calibration/Brier score if probabilities are calibrated on separate chronological data;
- net outcome after the actual master/slave spread, commission, slippage and execution delay;
- month-by-month stability and confidence intervals.

Use grouped permutation importance and ablation on held-out folds. A feeder is useful only if it improves out-of-sample results consistently at acceptable coverage and after costs. Do not optimize thresholds on the final holdout.

## Go / no-go

- Start with Dukascopy quote/activity data because it is the simplest independent feeder to evaluate.
- Add GC futures only after confirming an affordable historical and live data entitlement.
- Do not add speculative SMC labels, estimated liquidation maps or unverified volume claims to the predictor.
- Keep the predictor research-only. No automatic orders and no 90% claim until forward paper predictions establish it.

## External GitHub research leads

- Dukascopy XAUUSD tick dataset: https://github.com/Touhid-HZ/xauusd-tick-data-2026
- COMEX GC MBO research pipeline: https://github.com/Vrushabh43/GC-MBO-ML
- CME futures order-flow architecture example (Rithmic/Level 2): https://github.com/akuchugur/order-flow-trading-system
- Footprint research pipeline and data schema: https://github.com/GhostFinancialLLC/gold-futures-orderflow

These are research leads, not endorsements or evidence that their strategies are profitable. Review licenses, data rights, dependencies and source quality before reusing code.
