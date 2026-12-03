#!/usr/bin/env python3
"""Orchestrate macro indicator collection and push snapshot + history points to bin0sky.tech."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

# Ensure repo root or scripts/macro parent is importable when invoked as `python3 scripts/macro/sync.py`
CURRENT_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = CURRENT_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from macro.metrics import METRIC_MODULES  # noqa: E402

DEFAULT_INGEST_URL = "https://bin0sky.tech/api/macro/ingest"


def post_ingest(url: str, token: str, payload: dict[str, Any], timeout: int = 30) -> dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": f"Bearer {token}",
            "User-Agent": "bin0sky-macro-sync/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return json.loads(body)
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Ingest HTTP {exc.code}: {err_body}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect macro signals and sync to bin0sky.tech.")
    parser.add_argument("--backfill", action="store_true", help="Upload full 10Y historical points to D1.")
    parser.add_argument("--push", action="store_true", help="Push collected snapshot & points to Cloudflare Worker.")
    parser.add_argument("--out", type=str, default="", help="Optional path to write local JSON preview.")
    args = parser.parse_args()

    context: dict[str, Any] = {}
    metrics_out: list[dict[str, Any]] = []
    all_points: list[dict[str, Any]] = []
    ok_count = 0
    total_t0 = time.monotonic()

    for mod in METRIC_MODULES:
        cfg = mod.CONFIG
        metric_t0 = time.monotonic()
        try:
            metric_obj, points = mod.collect(context, backfill=args.backfill)
            elapsed = time.monotonic() - metric_t0
            metrics_out.append(metric_obj)
            all_points.extend(points)
            ok_count += 1
            lat = metric_obj["latest"]
            st = metric_obj["stats"]
            alert_tag = f" | alert={metric_obj['alert_level']}" if metric_obj.get("alert_level") else ""
            print(
                f"[OK] {metric_obj['id']:22s} | {lat['date']} | "
                f"val={lat['value']:.2f}{metric_obj['unit']} | "
                f"10Y_pct={st['pct_10y']:.1f}% | series={len(metric_obj['series'])} | db_pts={len(points)}{alert_tag} ({elapsed:.1f}s)",
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001
            elapsed = time.monotonic() - metric_t0
            print(f"[ERR] {cfg['id']} ({elapsed:.1f}s): {exc}", file=sys.stderr, flush=True)
            metrics_out.append(
                {
                    "id": cfg["id"],
                    "name": cfg["name"],
                    "category": cfg["category"],
                    "group": cfg.get("group", "valuation"),
                    "frequency": cfg.get("frequency", "日频"),
                    "formula": cfg["formula"],
                    "unit": cfg["unit"],
                    "decimals": cfg.get("decimals", 2),
                    "zones": cfg["zones"],
                    "milestones": cfg.get("milestones", []),
                    "guide": cfg["guide"],
                    "status": "error",
                    "error": str(exc),
                }
            )

    crisis_metrics = [m for m in metrics_out if m.get("group") == "crisis" and m.get("alert_level")]
    red_count = sum(1 for m in crisis_metrics if m.get("alert_level") == "red")
    yellow_count = sum(1 for m in crisis_metrics if m.get("alert_level") == "yellow")
    green_count = sum(1 for m in crisis_metrics if m.get("alert_level") == "green")
    if red_count >= 2:
        overall_level, overall_label = "red", "系统性危机预警"
    elif red_count == 1 or yellow_count >= 2:
        overall_level, overall_label = "yellow", "风险积聚期"
    else:
        overall_level, overall_label = "green", "平稳期"

    now_iso = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds")
    snapshot = {
        "version": 1,
        "updated_at": now_iso,
        "crisis_summary": {
            "level": overall_level,
            "label": overall_label,
            "red": red_count,
            "yellow": yellow_count,
            "green": green_count,
            "total": len(crisis_metrics),
        },
        "metrics": metrics_out,
    }

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps({"snapshot": snapshot, "points_count": len(all_points)}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Saved preview JSON to {out_path}", flush=True)

    if args.push:
        token = os.environ.get("MACRO_INGEST_TOKEN", "").strip()
        ingest_url = os.environ.get("MACRO_INGEST_URL", DEFAULT_INGEST_URL).strip() or DEFAULT_INGEST_URL
        if not token:
            print("ERROR: MACRO_INGEST_TOKEN environment variable is required with --push.", file=sys.stderr, flush=True)
            return 2

        chunk_size = 400
        if all_points:
            total_chunks = (len(all_points) + chunk_size - 1) // chunk_size
            for i in range(0, len(all_points), chunk_size):
                chunk = all_points[i : i + chunk_size]
                is_last = (i + chunk_size) >= len(all_points)
                payload: dict[str, Any] = {"points": chunk}
                if is_last:
                    payload["snapshot"] = snapshot
                    payload["mode"] = "replace"
                res = post_ingest(ingest_url, token, payload)
                print(
                    f"[PUSH chunk {i // chunk_size + 1}/{total_chunks}] "
                    f"upsertedPoints={res.get('upsertedPoints')} metricsCount={res.get('metricsCount')}",
                    flush=True,
                )
        else:
            res = post_ingest(ingest_url, token, {"snapshot": snapshot, "points": [], "mode": "replace"})
            print(f"[PUSH snapshot-only] metricsCount={res.get('metricsCount')}", flush=True)

    total_elapsed = time.monotonic() - total_t0
    print(f"Done: ok={ok_count}/{len(METRIC_MODULES)} points={len(all_points)} elapsed={total_elapsed:.1f}s", flush=True)
    if ok_count == 0:
        print("FATAL: All macro metrics failed to collect.", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
