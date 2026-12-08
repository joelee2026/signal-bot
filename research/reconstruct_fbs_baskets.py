#!/usr/bin/env python3
"""Reconstruct grid-linked GoldHunter candidate baskets from an MT5 Excel history report.

Research-only. This does not infer the EA magic number and does not place trades.
Only baskets with an explicit order comment of the form grid_<parent_ticket> are
written to the model-ready 'baskets' sheet. Unlinked single positions are kept
separately for audit because the report does not prove they belong to GoldHunter.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

import pandas as pd

SECTIONS = ("Positions", "Orders", "Deals")
GRID_COMMENT = re.compile(r"^grid_(\d+)$")


def _section_rows(raw: pd.DataFrame) -> dict[str, int]:
    found: dict[str, int] = {}
    for i, value in raw.iloc[:, 0].items():
        if pd.notna(value) and str(value).strip() in SECTIONS:
            found[str(value).strip()] = int(i)
    missing = set(SECTIONS[:2]) - set(found)
    if missing:
        raise ValueError(f"Missing report sections: {sorted(missing)}")
    return found


def _ticket(value: object) -> str:
    if pd.isna(value):
        return ""
    try:
        return str(int(float(value)))
    except (TypeError, ValueError, OverflowError):
        return str(value).strip()


def _read_sections(path: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    raw = pd.read_excel(path, header=None, dtype=object)
    sections = _section_rows(raw)
    pos_header = sections["Positions"] + 1
    order_header = sections["Orders"] + 1
    pos_end = sections.get("Orders", len(raw))
    order_end = sections.get("Deals", len(raw))

    positions = raw.iloc[pos_header + 1 : pos_end, :13].copy()
    positions.columns = [
        "open_time", "ticket", "symbol", "direction", "volume",
        "open_price", "sl", "tp", "close_time", "close_price",
        "commission", "swap", "profit",
    ]
    orders = raw.iloc[order_header + 1 : order_end, :12].copy()
    orders.columns = [
        "open_time", "order", "symbol", "type", "volume", "price",
        "sl", "tp", "time", "state", "blank", "comment",
    ]

    positions = positions.dropna(subset=["ticket"]).copy()
    orders = orders.dropna(subset=["order"]).copy()
    positions["ticket"] = positions["ticket"].map(_ticket)
    orders["order"] = orders["order"].map(_ticket)
    positions = positions[(positions["ticket"] != "") & (positions["symbol"] == "XAUUSD")]
    orders = orders[(orders["order"] != "") & (orders["symbol"] == "XAUUSD")]

    for col in ("open_time", "close_time"):
        positions[col] = pd.to_datetime(positions[col], errors="coerce")
    for col in ("profit", "swap", "commission", "volume", "open_price", "close_price"):
        positions[col] = pd.to_numeric(positions[col], errors="coerce")
    positions = positions.dropna(subset=["open_time", "close_time", "profit"])
    return positions, orders


def reconstruct(positions: pd.DataFrame, orders: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    ticket_set = set(positions["ticket"])
    order_parent: dict[str, str] = {}
    missing_parent_refs: set[str] = set()
    malformed_grid_comments = 0

    for row in orders.itertuples(index=False):
        comment = "" if pd.isna(row.comment) else str(row.comment).strip()
        if comment.startswith("grid_"):
            match = GRID_COMMENT.fullmatch(comment)
            if not match:
                malformed_grid_comments += 1
                continue
            parent = match.group(1)
            child = row.order
            if parent not in ticket_set:
                missing_parent_refs.add(parent)
                continue
            previous = order_parent.get(child)
            if previous is not None and previous != parent:
                raise ValueError(f"Child order {child} references multiple parents: {previous}, {parent}")
            order_parent[child] = parent

    # Keep only child tickets which also appear as closed positions in this report.
    child_parent = {child: parent for child, parent in order_parent.items() if child in ticket_set}
    position_by_ticket = positions.set_index("ticket", drop=False)
    parent_to_children: dict[str, list[str]] = {}
    for child, parent in child_parent.items():
        parent_to_children.setdefault(parent, []).append(child)

    rows: list[dict[str, object]] = []
    linked_tickets: set[str] = set()
    for parent, children in parent_to_children.items():
        members = [parent, *sorted(set(children))]
        group = position_by_ticket.loc[members]
        if isinstance(group, pd.Series):
            group = group.to_frame().T
        directions = set(group["direction"].astype(str).str.lower())
        if len(directions) != 1 or not directions.issubset({"buy", "sell"}):
            raise ValueError(f"Basket {parent} has inconsistent directions: {sorted(directions)}")
        root = position_by_ticket.loc[parent]
        if isinstance(root, pd.DataFrame):
            raise ValueError(f"Duplicate root ticket in Positions: {parent}")
        first_grid = group[group["ticket"].isin(children)]["open_time"].min()
        net = float((group["profit"] + group["swap"].fillna(0) + group["commission"].fillna(0)).sum())
        close_time = group["close_time"].max()
        duration = max(0.0, (close_time - root["open_time"]).total_seconds() / 60.0)
        outcome = "MASTER_WIN" if net > 0 else ("MASTER_LOSS" if net < 0 else "FLAT")
        rows.append({
            "basket_id": parent,
            "L1_open_time": root["open_time"],
            "first_grid_time": first_grid,
            "L1_close_time": close_time,
            "basket_duration_min": duration,
            "direction": str(root["direction"]).lower(),
            "basket_outcome": outcome,
            "net_profit": net,
            "position_count": len(members),
            "grid_count": len(set(children)),
            "root_ticket": parent,
            "position_tickets": ",".join(members),
            "linkage_status": "GRID_LINKED_COMMENT_VERIFIED",
        })
        linked_tickets.update(members)

    baskets_all = pd.DataFrame(rows)
    if baskets_all.empty:
        baskets_all = pd.DataFrame(columns=[
            "basket_id", "L1_open_time", "first_grid_time", "L1_close_time",
            "basket_duration_min", "direction", "basket_outcome", "net_profit",
            "position_count", "grid_count", "root_ticket", "position_tickets",
            "linkage_status",
        ])
    # The current training pipeline accepts only MASTER_WIN / MASTER_LOSS.
    model_baskets = baskets_all[baskets_all["basket_outcome"].isin(["MASTER_WIN", "MASTER_LOSS"])].copy()
    standalone = positions[~positions["ticket"].isin(linked_tickets)].copy()
    standalone["linkage_status"] = "UNLINKED_SINGLE_POSITION_NOT_PROVEN_GOLDHUNTER"
    return model_baskets.sort_values("L1_open_time"), baskets_all, standalone


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, help="FBS MT5 Trade History .xlsx report")
    parser.add_argument("--out", default="goldhunter_reconstructed_baskets.xlsx")
    args = parser.parse_args()

    positions, orders = _read_sections(Path(args.report))
    model_baskets, all_linked, standalone = reconstruct(positions, orders)
    summary = pd.DataFrame([
        ("XAUUSD positions parsed", len(positions)),
        ("XAUUSD orders parsed", len(orders)),
        ("Grid-linked baskets", len(all_linked)),
        ("Model-ready non-flat grid-linked baskets", len(model_baskets)),
        ("Flat grid-linked baskets excluded from model sheet", int((all_linked["basket_outcome"] == "FLAT").sum()) if not all_linked.empty else 0),
        ("Unlinked positions (EA membership unverified)", len(standalone)),
        ("Unique parent tickets referenced by grid comments", all_linked["basket_id"].nunique() if not all_linked.empty else 0),
    ], columns=["metric", "value"])

    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        model_baskets.to_excel(writer, sheet_name="baskets", index=False)
        all_linked.to_excel(writer, sheet_name="linked_basket_audit", index=False)
        standalone.to_excel(writer, sheet_name="unlinked_positions", index=False)
        summary.to_excel(writer, sheet_name="summary", index=False)

    print(summary.to_string(index=False))
    print(f"\nWrote model-ready workbook: {output}")


if __name__ == "__main__":
    main()
