#!/usr/bin/env python3
"""Convert the GoldHunter MT5 master exporter CSV into predictor open_baskets.json.

The exporter writes MT5 datetime values (TimeCurrent/POSITION_TIME) as epoch-like
seconds representing broker wall time. We decode those values as UTC and remove
the timezone without converting the clock, preserving the broker's displayed
wall-clock time expected by the existing M1 predictor pipeline.
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path


def broker_wall_time(value: str, local_minus_server_seconds: int = 0) -> str:
    """Align an MT5 server datetime to the terminal host's local clock."""
    stamp = int(value) + int(local_minus_server_seconds)
    if stamp <= 0:
        raise ValueError(f"Invalid MT5 timestamp: {value!r}")
    return datetime.fromtimestamp(stamp, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def parse_snapshot(path: str | Path, expected_symbol: str = "XAUUSD",
                   expected_magic: int = 1982) -> dict:
    lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    if not lines:
        raise ValueError("Exporter CSV is empty.")
    header = lines[0].split(";")
    if len(header) != 4 or header[0] != "SNAPSHOT":
        raise ValueError("Invalid snapshot header; expected SNAPSHOT;<server_time>;<count>;<local_time>.")
    server_time, expected_count, local_time = int(header[1]), int(header[2]), int(header[3])
    local_minus_server = local_time - server_time
    generated_at = broker_wall_time(server_time, local_minus_server)
    rows: dict[int, dict] = {}

    for line_number, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        fields = line.split(";")
        if len(fields) != 12:
            raise ValueError(f"Line {line_number}: expected 12 fields, got {len(fields)}.")
        (ticket_s, identifier_s, symbol, type_s, volume_s, price_s, magic_s,
         open_time_s, comment, is_grid_s, parent_s, root_s) = fields
        ticket = int(ticket_s)
        if ticket <= 0 or ticket in rows:
            raise ValueError(f"Line {line_number}: invalid or duplicate ticket {ticket}.")
        if symbol != expected_symbol:
            raise ValueError(f"Line {line_number}: unexpected symbol {symbol!r}.")
        magic = int(magic_s)
        if expected_magic >= 0 and magic != expected_magic:
            raise ValueError(f"Line {line_number}: unexpected magic {magic}.")
        position_type = int(type_s)
        if position_type not in (0, 1):
            raise ValueError(f"Line {line_number}: unsupported MT5 position type {position_type}.")
        is_grid = is_grid_s == "1"
        if is_grid_s not in ("0", "1"):
            raise ValueError(f"Line {line_number}: is_grid must be 0 or 1.")
        parent_ticket, root_ticket = int(parent_s), int(root_s)
        if is_grid and (parent_ticket <= 0 or root_ticket <= 0):
            raise ValueError(f"Line {line_number}: grid row has no valid parent/root.")
        if not is_grid and (parent_ticket != 0 or root_ticket != ticket):
            raise ValueError(f"Line {line_number}: root row has inconsistent parent/root fields.")
        rows[ticket] = {
            "ticket": ticket,
            "identifier": int(identifier_s),
            "symbol": symbol,
            "type": position_type,
            "direction": "buy" if position_type == 0 else "sell",
            "volume": float(volume_s),
            "open_price": float(price_s),
            "magic": magic,
            "open_time": broker_wall_time(open_time_s, local_minus_server),
            "comment": comment,
            "is_grid": is_grid,
            "parent_ticket": parent_ticket,
            "root_ticket": root_ticket,
        }

    if len(rows) != expected_count:
        raise ValueError(f"Snapshot count mismatch: header says {expected_count}, parsed {len(rows)}.")

    baskets = {}
    for row in rows.values():
        if row["is_grid"]:
            root = rows.get(row["root_ticket"])
            parent = rows.get(row["parent_ticket"])
            if root is None or root["is_grid"]:
                raise ValueError(
                    f"Grid ticket {row['ticket']} references missing/non-root root {row['root_ticket']}."
                )
            if parent is None:
                raise ValueError(
                    f"Grid ticket {row['ticket']} references parent {row['parent_ticket']} "
                    "that is absent from this snapshot; refusing ambiguous basket mapping."
                )
            if parent["direction"] != root["direction"] or row["direction"] != root["direction"]:
                raise ValueError(f"Grid ticket {row['ticket']} has a direction mismatch.")
            if parent["root_ticket"] != root["ticket"]:
                raise ValueError(f"Grid ticket {row['ticket']} parent does not belong to its declared root.")
            continue

        baskets[str(row["ticket"])] = {
            "basket_id": str(row["ticket"]),
            "direction": row["direction"],
            "L1_open_time": row["open_time"],
            "is_open": True,
            "symbol": row["symbol"],
            "master_ticket": row["ticket"],
            "master_identifier": row["identifier"],
            "master_magic": row["magic"],
            "open_position_count": 1,
            "grid_position_count": 0,
            "grid_tickets": [],
        }

    for row in rows.values():
        if row["is_grid"]:
            basket = baskets.get(str(row["root_ticket"]))
            if basket is None:
                raise ValueError(f"Grid ticket {row['ticket']} has no root basket.")
            basket["open_position_count"] += 1
            basket["grid_position_count"] += 1
            basket["grid_tickets"].append(str(row["ticket"]))

    return {
        "generated_at": generated_at,
        "source": "GOLDHUNTER_Predictor_Master.csv",
        "baskets": list(baskets.values()),
    }


def atomic_write(path: str | Path, payload: dict) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="GOLDHUNTER_Predictor_Master.csv",
                        help="MT5 Common\\Files exporter CSV")
    parser.add_argument("--output", default="open_baskets.json",
                        help="JSON path consumed by goldhunter_alert.py")
    parser.add_argument("--symbol", default="XAUUSD")
    parser.add_argument("--magic", type=int, default=1982,
                        help="Expected master magic; use -1 to disable magic validation")
    parser.add_argument("--poll-seconds", type=float, default=1.0)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if args.poll_seconds <= 0:
        parser.error("--poll-seconds must be positive")

    print("GoldHunter MT5 snapshot adapter started; research data only.")
    while True:
        try:
            payload = parse_snapshot(args.input, args.symbol, args.magic)
            atomic_write(args.output, payload)
            print(f"[OK] {payload['generated_at']} | {len(payload['baskets'])} open basket(s)")
        except (OSError, ValueError) as exc:
            print(f"[WAIT/ERROR] {exc}")
        if args.once:
            break
        time.sleep(args.poll_seconds)


if __name__ == "__main__":
    main()
