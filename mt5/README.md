# GoldHunter MT5 Predictor Alert Bridge

This folder contains a signal-only MT5 bridge. It does not trade.

## Install
1. Download `mt5/GoldHunter_Predictor_Alert.mq5` from this repository.
2. In MT5, choose File -> Open Data Folder -> MQL5 -> Experts (or Indicators; this source uses timer events and chart objects, so Expert Advisor is appropriate).
3. Copy the file into `MQL5/Experts/`.
4. Open MetaEditor, compile the MQ5 file, and attach the resulting EA to an XAUUSD chart.
5. Enable Algo Trading only if required to load EAs; this EA contains no order functions and does not send trade requests. Enable push notifications in MT5 settings if you want phone notifications.

## Signal file
The Python predictor writes an atomic text file with one key=value field per line. Configure its path to a file visible to MT5. Easiest option is to use the terminal's `MQL5/Files` folder and pass that full local path to Python with `--mt5-signal-file`. The MT5 EA reads the file named `goldhunter_signal.txt` from that folder.

Example content:
```text
id=unique-basket-checkpoint-id
symbol=XAUUSD
basket_id=GH-12345
direction=BUY
checkpoint=5
signal=RED
blue_score=0.2314
red_threshold=0.2500
blue_threshold=0.7500
decision_time=2026-12-08 18:30:00
model=goldhunter_m5
status=EXPERIMENTAL_RESEARCH_ONLY
```

The EA sends one notification for each new signal ID. It ignores repeated IDs. Use a separate Python alert process and state file per checkpoint/model. To avoid file races, use a distinct signal file name per checkpoint and change `InpSignalFile` in each EA instance, or attach only the checkpoint process you intend to receive.

## Python command example
Train the matching model and metadata first. Then run this on the same PC/VPS:
```powershell
py goldhunter_alert.py --flow C:\GoldHunter\live_flow.csv --open-baskets C:\GoldHunter\open_baskets.json --model models\goldhunter_m5.joblib --metadata models\goldhunter_m5.metadata.json --decision-minutes 5 --red-threshold 0.25 --blue-threshold 0.75 --sent-state state_m5.json --mt5-signal-file "C:\FULL\PATH\TO\MT5\MQL5\Files\goldhunter_signal.txt" --dry-run
```
After checking the console, remove `--dry-run` to enable Telegram delivery; MT5 file output is written in either mode. The 0.25/0.75 cutoffs are illustrative placeholders, not validated settings. Select fixed thresholds on development data only.

This bridge uses the existing Python model's output. It is not a native reimplementation of the 32-feature ML model in MQL5. The MQ5 file must be compiled in MetaEditor to produce EX5; no compiled EX5 binary is committed. Never put broker credentials, Telegram tokens, or private trade-history data in GitHub.
