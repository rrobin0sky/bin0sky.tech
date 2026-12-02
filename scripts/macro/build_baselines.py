#!/usr/bin/env python3
"""One-time generator for frozen monthly historical baselines (1986-2015 / 2011-2015)."""

from __future__ import annotations

import csv
import io
import json
import sys
import urllib.request
from pathlib import Path

CURRENT_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = CURRENT_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from macro.providers import (  # noqa: E402
    USER_AGENT,
    align_and_compute,
    fetch_csindex_pe,
    fetch_eastmoney_treasury_10y,
)

BASELINES_DIR = CURRENT_DIR / "baselines"


def fetch_text(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Connection": "close"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def build_dow_gold_baseline() -> list[list]:
    dja_csv = fetch_text("https://raw.githubusercontent.com/fja05680/dow-sp500-100-years/master/DJA.csv")
    gold_csv = fetch_text("https://raw.githubusercontent.com/datasets/gold-prices/main/data/monthly.csv")

    # Aggregate daily DJIA to month-end close for 1986-01 .. 2015-12
    dji_monthly: dict[str, tuple[str, float]] = {}
    reader = csv.reader(io.StringIO(dja_csv))
    header = next(reader, [])
    close_idx = header.index("Close") if "Close" in header else 4
    for row in reader:
        if len(row) <= close_idx:
            continue
        date_str = row[0].strip()
        if len(date_str) != 10 or not ("1986-01-01" <= date_str <= "2015-12-31"):
            continue
        try:
            close_val = float(row[close_idx])
        except ValueError:
            continue
        if close_val <= 0:
            continue
        ym = date_str[:7]
        prev = dji_monthly.get(ym)
        if prev is None or date_str > prev[0]:
            dji_monthly[ym] = (date_str, close_val)

    gold_monthly: dict[str, float] = {}
    g_reader = csv.DictReader(io.StringIO(gold_csv))
    for row in g_reader:
        ym = (row.get("Date") or "").strip()[:7]
        if not ("1986-01" <= ym <= "2015-12"):
            continue
        try:
            price = float(row.get("Price") or "")
        except ValueError:
            continue
        if price > 0:
            gold_monthly[ym] = price

    out: list[list] = []
    for ym in sorted(set(dji_monthly.keys()) & set(gold_monthly.keys())):
        full_date, dji_val = dji_monthly[ym]
        gold_val = gold_monthly[ym]
        ratio = dji_val / gold_val
        out.append([full_date, round(ratio, 4), {"dji": round(dji_val, 2), "gold": round(gold_val, 2)}])
    return out


def build_erp_sp500_baseline() -> list[list]:
    shiller_csv = fetch_text("https://raw.githubusercontent.com/datasets/s-and-p-500/main/data/data.csv")
    reader = csv.DictReader(io.StringIO(shiller_csv))
    out: list[list] = []
    for row in reader:
        date_str = (row.get("Date") or "").strip()
        if len(date_str) != 10 or not ("1986-01-01" <= date_str <= "2016-11-30"):
            continue
        try:
            sp500 = float(row.get("SP500") or "")
            earnings = float(row.get("Earnings") or "")
            us10y = float(row.get("Long Interest Rate") or "")
        except ValueError:
            continue
        if sp500 <= 0 or earnings <= 0:
            continue
        pe = sp500 / earnings
        ey = 100.0 / pe
        erp = ey - us10y
        out.append([date_str, round(erp, 4), {"pe": round(pe, 2), "ey": round(ey, 2), "us10y": round(us10y, 2)}])
    out.sort(key=lambda x: x[0])
    return out


def build_erp_csi300_baseline() -> list[list]:
    csi_rows = fetch_csindex_pe("000300", start_date="20110628")
    pe_map = {
        d: v["pe"]
        for d, v in csi_rows.items()
        if "2011-06-01" <= d <= "2015-12-31" and v.get("pe", 0) > 0
    }
    cn10y_map, _ = fetch_eastmoney_treasury_10y(pages=15, min_date="2011-06-01")

    def calc(d1: str, pe: float, d2: str, cn10y: float):
        if pe <= 0:
            return None
        ey = 100.0 / pe
        erp = ey - cn10y
        return erp, {"pe": round(pe, 2), "ey": round(ey, 2), "cn10y": round(cn10y, 2)}

    aligned = align_and_compute(pe_map, cn10y_map, calc, max_ffill_days=7)

    # Aggregate to month-end points
    monthly: dict[str, list] = {}
    for d, val, meta in aligned:
        ym = d[:7]
        prev = monthly.get(ym)
        if prev is None or d > prev[0]:
            monthly[ym] = [d, round(val, 4), meta]
    return [monthly[ym] for ym in sorted(monthly.keys())]


def main() -> int:
    BASELINES_DIR.mkdir(parents=True, exist_ok=True)

    tasks = [
        ("dow_gold_1986_2015.json", build_dow_gold_baseline),
        ("erp_sp500_1986_2016.json", build_erp_sp500_baseline),
        ("erp_csi300_2011_2015.json", build_erp_csi300_baseline),
    ]

    for fname, builder in tasks:
        rows = builder()
        path = BASELINES_DIR / fname
        path.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        vals = [r[1] for r in rows]
        min_r = min(rows, key=lambda r: r[1])
        max_r = max(rows, key=lambda r: r[1])
        print(
            f"[OK] {fname}: {len(rows)} pts | {rows[0][0]} -> {rows[-1][0]} | "
            f"min={min_r[1]} ({min_r[0]}) | max={max_r[1]} ({max_r[0]})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
