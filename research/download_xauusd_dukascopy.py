#!/usr/bin/env python3
"""Download Dukascopy XAUUSD M1 BID/ASK candles and build an external feeder CSV.

This is an independent OTC/CFD quote feed, not consolidated exchange volume or
COMEX aggressor-side order flow. All exported timestamps are UTC.

Usage:
  python download_xauusd_dukascopy.py --start 2026-05-01 --end 2026-12-01 --out data/dukascopy_xauusd_m1.csv

The end date is exclusive. Raw market data is written locally; do not commit it.
"""
from __future__ import annotations

import argparse
import datetime as dt
import lzma
import struct
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import pandas as pd

BASE = "https://datafeed.dukascopy.com/datafeed"
RECORD = struct.Struct(">IIIIIf")  # seconds, open, close, low, high, volume
SCALE = 1000.0  # XAUUSD Dukascopy price scale


def fetch_hour(symbol: str, day: dt.date, hour: int, side: str,
               retries: int = 4) -> list[tuple]:
    url = (f"{BASE}/{symbol}/{day.year}/{day.month - 1:02d}/{day.day:02d}/"
           f"{side}_candles_min_1.bi5")
    for attempt in range(retries):
        try:
            req = Request(url, headers={"User-Agent": "GoldHunter-research/1.0"})
            with urlopen(req, timeout=30) as response:
                raw = response.read()
            if not raw:
                return []
            payload = lzma.decompress(raw, format=lzma.FORMAT_ALONE)
            if len(payload) % RECORD.size:
                raise ValueError(f"Unexpected Dukascopy payload size: {len(payload)}")
            start = dt.datetime(day.year, day.month, day.day, hour, tzinfo=dt.timezone.utc)
            rows = []
            for offset in range(0, len(payload), RECORD.size):
                seconds, op, close, low, high, volume = RECORD.unpack_from(payload, offset)
                stamp = start + dt.timedelta(seconds=seconds)
                rows.append((stamp, op/SCALE, high/SCALE, low/SCALE,
                             close/SCALE, float(volume)))
            return rows
        except HTTPError as exc:
            if exc.code == 404:
                return []
            if attempt == retries - 1:
                raise
        except (URLError, TimeoutError, lzma.LZMAError):
            if attempt == retries - 1:
                raise
        time.sleep(min(2 ** attempt, 15))
    return []


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True, help="UTC start date YYYY-MM-DD")
    parser.add_argument("--end", required=True, help="UTC end date YYYY-MM-DD (exclusive)")
    parser.add_argument("--out", default="data/dukascopy_xauusd_m1.csv")
    parser.add_argument("--pause", type=float, default=0.15, help="Pause between HTTP requests")
    args = parser.parse_args()
    start, end = dt.date.fromisoformat(args.start), dt.date.fromisoformat(args.end)
    if end <= start:
        parser.error("--end must be later than --start")
    if args.pause < 0.1:
        parser.error("--pause must be at least 0.1 seconds to avoid hammering the public feed")

    rows: list[tuple] = []
    day = start
    while day < end:
        for hour in range(24):
            bid = fetch_hour("XAUUSD", day, hour, "BID")
            ask = fetch_hour("XAUUSD", day, hour, "ASK")
            bid_by_time = {r[0]: r for r in bid}
            ask_by_time = {r[0]: r for r in ask}
            for stamp in sorted(bid_by_time.keys() & ask_by_time.keys()):
                b, a = bid_by_time[stamp], ask_by_time[stamp]
                mid_o = (b[1] + a[1]) / 2
                mid_h = (b[2] + a[2]) / 2
                mid_l = (b[3] + a[3]) / 2
                mid_c = (b[4] + a[4]) / 2
                rows.append((stamp, b[1], b[2], b[3], b[4], a[1], a[2], a[3], a[4],
                             mid_o, mid_h, mid_l, mid_c, a[4]-b[4],
                             b[5], a[5], int(b[5] + a[5])))
            time.sleep(args.pause)
        print(f"Fetched {day.isoformat()}: paired minutes total={len(rows)}")
        day += dt.timedelta(days=1)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    columns = ["time", "bid_open", "bid_high", "bid_low", "bid_close",
               "ask_open", "ask_high", "ask_low", "ask_close",
               "mid_open", "mid_high", "mid_low", "mid_close",
               "close_spread", "bid_tick_volume", "ask_tick_volume", "tick_volume"]
    df = pd.DataFrame(rows, columns=columns)
    if not df.empty:
        df = df.sort_values("time").drop_duplicates("time")
        df["time"] = pd.to_datetime(df["time"], utc=True).dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    df.to_csv(out, index=False)
    print(f"Wrote {len(df)} paired M1 rows to {out}")
    print("NOTE: Dukascopy tick_volume is quote/tick activity, not centralized traded volume.")


if __name__ == "__main__":
    main()
