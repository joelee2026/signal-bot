# Third-party source notes

## FudgeFilter

Repository: https://github.com/danerius/MetaTrader-FudgeIndicators

The repository contains `FudgeFilter.mq5` and an MIT license (copyright 2026 Bo Danerius). This project does not copy that source file. The Python predictor independently calculates causal features inspired by the documented Efficiency Ratio (ER), adaptive alpha, Trend Price and alpha-dependent slope-gain concepts. If MQL5 source is copied in a later change, preserve the original MIT copyright and permission notice.

## OrderFlow Scalper

Repository: https://github.com/mahmoud20138/OrderFlow-Scalper

Inspected for architecture and feature concepts only. No code from this repository is copied. Its delta implementation expects tick-level buy/sell volume or footprint bars. The current M1 summary CSV does not provide genuine aggressor-side volume or DOM depth. Uptick/downtick data remains a price-tick proxy and is not called order-flow delta.
