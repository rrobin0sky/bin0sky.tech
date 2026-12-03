"""Shared zero-dependency data providers and time-series utilities for bin0sky Macro Monitor."""

from __future__ import annotations

import bisect
import csv
import datetime as dt
import io
import json
import os
import shutil
import statistics
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

BASELINES_DIR = Path(__file__).resolve().parent / "baselines"

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
)


def http_get_json(url: str, timeout: int = 15, retries: int = 3, extra_headers: dict[str, str] | None = None) -> Any:
    """Fetch JSON over HTTPS with browser User-Agent and exponential backoff retries."""
    last_err: Exception | None = None
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json, text/plain, */*",
        "Connection": "close",
    }
    if extra_headers:
        headers.update(extra_headers)
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw)
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt < retries - 1:
                time.sleep(1.5 * (2**attempt))
    raise RuntimeError(f"GET failed for {url}: {last_err}") from last_err


def fetch_sina_us_index(symbol: str = ".DJI", min_date: str = "2016-01-01") -> dict[str, float]:
    """Fetch US index daily close prices from Sina Finance."""
    url = (
        "https://stock.finance.sina.com.cn/usstock/api/json_v2.php/"
        f"US_MinKService.getDailyK?symbol={urllib.parse.quote(symbol)}&___qn=3"
    )
    rows = http_get_json(url, extra_headers={"Referer": "https://finance.sina.com.cn/"}) or []
    out: dict[str, float] = {}
    for row in rows:
        d = str(row.get("d") or "").strip()
        if len(d) != 10 or d < min_date:
            continue
        try:
            c = float(row.get("c"))
        except (TypeError, ValueError):
            continue
        if c > 0:
            out[d] = c
    return out


def fetch_sina_global_futures(symbol: str = "XAU", min_date: str = "2016-01-01") -> dict[str, float]:
    """Fetch global spot/futures daily close prices (e.g. XAU) from Sina Finance."""
    url = (
        "https://stock2.finance.sina.com.cn/futures/api/json.php/"
        f"GlobalFuturesService.getGlobalFuturesDailyKLine?symbol={urllib.parse.quote(symbol)}"
    )
    rows = http_get_json(url, extra_headers={"Referer": "https://finance.sina.com.cn/"}) or []
    out: dict[str, float] = {}
    for row in rows:
        d = str(row.get("date") or "").strip()
        if len(d) != 10 or d < min_date:
            continue
        try:
            c = float(row.get("close"))
        except (TypeError, ValueError):
            continue
        if c > 0:
            out[d] = c
    return out


def fetch_eastmoney_kline(secid: str, beg: str = "20160101", end: str = "20991231") -> dict[str, float]:
    """Fetch daily close prices from Eastmoney push2his kline endpoint."""
    hosts = ("78.push2his.eastmoney.com", "18.push2his.eastmoney.com", "push2his.eastmoney.com")
    last_err: Exception | None = None
    payload = None
    for host in hosts:
        url = (
            f"https://{host}/api/qt/stock/kline/get"
            f"?secid={urllib.parse.quote(secid)}&fields1=f1,f2,f3"
            f"&fields2=f51,f52,f53&klt=101&fqt=0&beg={beg}&end={end}"
        )
        try:
            payload = http_get_json(url, retries=2, extra_headers={"Referer": "https://quote.eastmoney.com/"})
            if (payload.get("data") or {}).get("klines"):
                break
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            time.sleep(1.0)
    if payload is None:
        raise RuntimeError(f"Eastmoney kline failed for {secid}: {last_err}")
    klines = (payload.get("data") or {}).get("klines") or []
    out: dict[str, float] = {}
    for row in klines:
        parts = str(row).split(",")
        if len(parts) < 3:
            continue
        date_str = parts[0].strip()
        try:
            close = float(parts[2])
        except ValueError:
            continue
        if close > 0:
            out[date_str] = close
    return out


def fetch_yahoo_chart(symbol: str, range_str: str = "10y", interval: str = "1d") -> dict[str, float]:
    """Fallback daily close prices from Yahoo Finance chart API."""
    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}"
        f"?range={urllib.parse.quote(range_str)}&interval={urllib.parse.quote(interval)}"
    )
    payload = http_get_json(url)
    result = ((payload.get("chart") or {}).get("result") or [None])[0]
    if not result:
        return {}
    timestamps = result.get("timestamp") or []
    quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    closes = quote.get("close") or []
    out: dict[str, float] = {}
    for ts, close in zip(timestamps, closes):
        if close is None:
            continue
        try:
            val = float(close)
        except (TypeError, ValueError):
            continue
        if val <= 0:
            continue
        d = dt.datetime.fromtimestamp(int(ts), dt.timezone.utc).strftime("%Y-%m-%d")
        out[d] = val
    return out


def fetch_eastmoney_treasury_10y(
    pages: int = 8, min_date: str = "2016-01-01"
) -> tuple[dict[str, float], dict[str, float]]:
    """Fetch China & US 10Y government bond yields (%) from Eastmoney RPTA_WEB_TREASURYYIELD."""
    cn10y: dict[str, float] = {}
    us10y: dict[str, float] = {}

    for page in range(1, pages + 1):
        url = (
            "https://datacenter-web.eastmoney.com/api/data/v1/get"
            "?reportName=RPTA_WEB_TREASURYYIELD"
            "&columns=SOLAR_DATE,EMM00166466,EMG00001310"
            "&sortColumns=SOLAR_DATE&sortTypes=-1"
            f"&pageSize=500&pageNumber={page}"
        )
        payload = http_get_json(url)
        result = payload.get("result") or {}
        rows = result.get("data") or []
        if not rows:
            break

        oldest_on_page = None
        for row in rows:
            raw_date = str(row.get("SOLAR_DATE") or "")[:10]
            if len(raw_date) != 10:
                continue
            oldest_on_page = raw_date
            cn_val = row.get("EMM00166466")
            us_val = row.get("EMG00001310")
            if cn_val is not None:
                try:
                    cn10y[raw_date] = float(cn_val)
                except (TypeError, ValueError):
                    pass
            if us_val is not None:
                try:
                    us10y[raw_date] = float(us_val)
                except (TypeError, ValueError):
                    pass

        if oldest_on_page and oldest_on_page < min_date:
            break
        total_pages = int(result.get("pages") or 1)
        if page >= total_pages:
            break

    return cn10y, us10y


def fetch_eastmoney_us_10y2y_spread(
    pages: int = 12, min_date: str = "2002-01-01"
) -> dict[str, float]:
    """Fetch US 10Y-2Y Treasury spread (%) from Eastmoney RPTA_WEB_TREASURYYIELD (EMG01339436)."""
    spread_map: dict[str, float] = {}
    for page in range(1, pages + 1):
        url = (
            "https://datacenter-web.eastmoney.com/api/data/v1/get"
            "?reportName=RPTA_WEB_TREASURYYIELD"
            "&columns=SOLAR_DATE,EMG01339436"
            "&sortColumns=SOLAR_DATE&sortTypes=-1"
            f"&pageSize=500&pageNumber={page}"
        )
        payload = http_get_json(url)
        result = payload.get("result") or {}
        rows = result.get("data") or []
        if not rows:
            break
        oldest_on_page = None
        for row in rows:
            raw_date = str(row.get("SOLAR_DATE") or "")[:10]
            if len(raw_date) != 10:
                continue
            oldest_on_page = raw_date
            val = row.get("EMG01339436")
            if val is not None:
                try:
                    spread_map[raw_date] = float(val)
                except (TypeError, ValueError):
                    pass
        if oldest_on_page and oldest_on_page < min_date:
            break
        total_pages = int(result.get("pages") or 1)
        if page >= total_pages:
            break
    return spread_map


def fetch_fred_csv(
    series_id: str, start_date: str = "1986-01-01", timeout: int = 15, retries: int = 2
) -> dict[str, float]:
    """Fetch historical time series from FRED (API key if set, else HTTP/2 curl over fredgraph.csv)."""
    api_key = os.environ.get("FRED_API_KEY", "").strip()
    if api_key:
        api_url = (
            "https://api.stlouisfed.org/fred/series/observations"
            f"?series_id={urllib.parse.quote(series_id)}"
            f"&observation_start={urllib.parse.quote(start_date)}"
            f"&api_key={urllib.parse.quote(api_key)}&file_type=json"
        )
        try:
            payload = http_get_json(api_url, timeout=timeout, retries=retries)
            out_api: dict[str, float] = {}
            for row in payload.get("observations") or []:
                date_str = str(row.get("date") or "").strip()
                val_str = str(row.get("value") or "").strip()
                if len(date_str) != 10 or not val_str or val_str == ".":
                    continue
                try:
                    out_api[date_str] = float(val_str)
                except ValueError:
                    continue
            if out_api:
                return out_api
        except Exception:  # noqa: BLE001
            pass

    url = (
        "https://fred.stlouisfed.org/graph/fredgraph.csv"
        f"?id={urllib.parse.quote(series_id)}&cosd={urllib.parse.quote(start_date)}"
    )
    last_err: Exception | str | None = None
    raw_csv = ""
    curl_bin = shutil.which("curl")

    for attempt in range(retries):
        try:
            if curl_bin:
                # Native HTTP/2 + default curl UA avoids Akamai HTTP/1.1 browser-UA tarpitting.
                proc = subprocess.run(
                    [curl_bin, "-sS", "-f", "-m", str(timeout), url],
                    capture_output=True,
                    text=True,
                )
                candidate = proc.stdout if proc.returncode == 0 else ""
                if candidate and "," in candidate and not candidate.lstrip().startswith("<"):
                    raw_csv = candidate
                    break
                last_err = proc.stderr.strip() or f"curl rc={proc.returncode}"
            else:
                req = urllib.request.Request(
                    url,
                    headers={
                        "User-Agent": "curl/8.7.1",
                        "Accept": "text/csv,text/plain,*/*",
                    },
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    candidate = resp.read().decode("utf-8", errors="replace")
                    if candidate and "," in candidate and not candidate.lstrip().startswith("<"):
                        raw_csv = candidate
                        break
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        if attempt < retries - 1:
            time.sleep(1.5 * (2**attempt))

    if not raw_csv or "," not in raw_csv:
        raise RuntimeError(f"FRED CSV failed for {series_id}: {last_err}")

    out: dict[str, float] = {}
    reader = csv.reader(io.StringIO(raw_csv))
    header = next(reader, None)
    if not header:
        return out
    for row in reader:
        if len(row) < 2:
            continue
        date_str = row[0].strip()
        val_str = row[1].strip()
        if len(date_str) != 10 or not val_str or val_str == ".":
            continue
        try:
            out[date_str] = float(val_str)
        except ValueError:
            continue
    return out


def fetch_csindex_pe(index_code: str = "000300", start_date: str = "20160101") -> dict[str, dict[str, float]]:
    """Fetch official index PE-TTM ('peg') and close from China Securities Index (CSIndex)."""
    end_date = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y%m%d")
    url = (
        "https://www.csindex.com.cn/csindex-home/perf/index-perf"
        f"?indexCode={urllib.parse.quote(index_code)}&startDate={start_date}&endDate={end_date}"
    )
    payload = http_get_json(url, timeout=20)
    rows = payload.get("data") or []
    out: dict[str, dict[str, float]] = {}
    for row in rows:
        raw_td = str(row.get("tradeDate") or "").strip()
        if len(raw_td) != 8:
            continue
        date_str = f"{raw_td[:4]}-{raw_td[4:6]}-{raw_td[6:8]}"
        pe = row.get("peg")
        close = row.get("close")
        if pe is None:
            continue
        try:
            pe_f = float(pe)
            close_f = float(close) if close is not None else 0.0
        except (TypeError, ValueError):
            continue
        if pe_f > 0:
            out[date_str] = {"pe": pe_f, "close": close_f}
    return out


def fetch_danjuan_pe_history(index_code: str) -> dict[str, float]:
    """Fetch 10-year PE history from Danjuan index_eva API."""
    url = f"https://danjuanfunds.com/djapi/index_eva/pe_history/{urllib.parse.quote(index_code)}?day=all"
    payload = http_get_json(url)
    rows = ((payload.get("data") or {}).get("index_eva_pe_growths")) or []
    tz_cst = dt.timezone(dt.timedelta(hours=8))
    out: dict[str, float] = {}
    for row in rows:
        ts = row.get("ts")
        pe = row.get("pe")
        if ts is None or pe is None:
            continue
        try:
            pe_f = float(pe)
            d = dt.datetime.fromtimestamp(float(ts) / 1000.0, tz_cst).strftime("%Y-%m-%d")
        except (TypeError, ValueError):
            continue
        if pe_f > 0:
            out[d] = pe_f
    return out


def fetch_danjuan_latest_pe() -> dict[str, tuple[str, float]]:
    """Fetch latest daily PE snapshot map {index_code: (YYYY-MM-DD, pe)} from Danjuan."""
    url = "https://danjuanfunds.com/djapi/index_eva/dj"
    payload = http_get_json(url)
    items = ((payload.get("data") or {}).get("items")) or []
    tz_cst = dt.timezone(dt.timedelta(hours=8))
    out: dict[str, tuple[str, float]] = {}
    for item in items:
        code = str(item.get("index_code") or "").strip()
        ts = item.get("ts")
        pe = item.get("pe")
        if not code or ts is None or pe is None:
            continue
        try:
            pe_f = float(pe)
            d = dt.datetime.fromtimestamp(float(ts) / 1000.0, tz_cst).strftime("%Y-%m-%d")
        except (TypeError, ValueError):
            continue
        if pe_f > 0:
            out[code] = (d, pe_f)
    return out


def align_and_compute(
    primary_map: dict[str, Any],
    secondary_map: dict[str, Any],
    calc_fn: Callable[[str, Any, str, Any], tuple[float, dict[str, Any]] | None],
    max_ffill_days: int = 7,
) -> list[tuple[str, float, dict[str, Any]]]:
    """Align primary series dates against secondary series using bounded forward-fill."""
    if not primary_map or not secondary_map:
        return []

    sec_dates = sorted(secondary_map.keys())
    sec_ordinals = [dt.date.fromisoformat(d).toordinal() for d in sec_dates]
    records: list[tuple[str, float, dict[str, Any]]] = []

    for d1 in sorted(primary_map.keys()):
        try:
            ord1 = dt.date.fromisoformat(d1).toordinal()
        except ValueError:
            continue
        idx = bisect.bisect_right(sec_ordinals, ord1) - 1
        if idx < 0:
            continue
        if ord1 - sec_ordinals[idx] > max_ffill_days:
            continue
        d2 = sec_dates[idx]
        computed = calc_fn(d1, primary_map[d1], d2, secondary_map[d2])
        if computed is None:
            continue
        val, meta = computed
        records.append((d1, float(val), meta))

    return records


def _find_prev_value(records: list[tuple[str, float, dict[str, Any]]], target_date: dt.date, max_lookback_days: int) -> float | None:
    dates = [r[0] for r in records]
    idx = bisect.bisect_right(dates, target_date.isoformat()) - 1
    if idx < 0:
        return None
    found_date = dt.date.fromisoformat(dates[idx])
    if (target_date - found_date).days > max_lookback_days:
        return None
    return records[idx][1]


def load_baseline_records(filename: str) -> list[tuple[str, float, dict[str, Any]]]:
    """Load frozen historical monthly baseline records from scripts/macro/baselines/<filename>."""
    path = BASELINES_DIR / filename
    if not path.exists():
        return []
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []
    out: list[tuple[str, float, dict[str, Any]]] = []
    for row in rows:
        if not isinstance(row, list) or len(row) < 2:
            continue
        d = str(row[0])
        try:
            v = float(row[1])
        except (TypeError, ValueError):
            continue
        meta = row[2] if len(row) > 2 and isinstance(row[2], dict) else {}
        out.append((d, v, meta))
    return out


def build_metric_payload(
    config: dict[str, Any],
    records: list[tuple[str, float, dict[str, Any]]],
    backfill: bool = False,
    baseline_records: list[tuple[str, float, dict[str, Any]]] | None = None,
    alert_info: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Build compact dashboard metric object and D1 point rows from aligned historical records."""
    if not records:
        raise ValueError(f"Metric {config['id']} produced 0 records")

    records = sorted(records, key=lambda r: r[0])
    earliest_live_date = records[0][0]
    merged_by_date: dict[str, tuple[str, float, dict[str, Any]]] = {}
    for rec in baseline_records or []:
        if rec[0] < earliest_live_date:
            merged_by_date[rec[0]] = rec
    for rec in records:
        merged_by_date[rec[0]] = rec
    full_records = [merged_by_date[d] for d in sorted(merged_by_date.keys())]

    latest_date_str, latest_val, latest_meta = records[-1]
    latest_date = dt.date.fromisoformat(latest_date_str)
    decimals = int(config.get("decimals", 2))
    frequency = config.get("frequency", "日频")
    group = config.get("group", "valuation")

    val_1w = _find_prev_value(records, latest_date - dt.timedelta(days=7), max_lookback_days=10)
    val_1m = _find_prev_value(records, latest_date - dt.timedelta(days=30), max_lookback_days=14)
    val_prev = full_records[-2][1] if len(full_records) >= 2 else None

    chg_1w = round(latest_val - val_1w, 4) if val_1w is not None else None
    chg_1m = round(latest_val - val_1m, 4) if val_1m is not None else None
    chg_prev = round(latest_val - val_prev, 4) if val_prev is not None else None
    chg_label = "较上季" if frequency == "季频" else "周变动"

    cutoff_5y = (latest_date - dt.timedelta(days=1826)).isoformat()
    cutoff_10y = (latest_date - dt.timedelta(days=3652)).isoformat()
    vals_5y = [r[1] for r in records if r[0] >= cutoff_5y]
    vals_10y = [r[1] for r in records if r[0] >= cutoff_10y]
    if not vals_10y:
        vals_10y = [r[1] for r in records]
    if not vals_5y:
        vals_5y = vals_10y

    pct_5y = round(100.0 * sum(1 for v in vals_5y if v <= latest_val) / len(vals_5y), 1)
    pct_10y = round(100.0 * sum(1 for v in vals_10y if v <= latest_val) / len(vals_10y), 1)

    vals_max = [r[1] for r in full_records]
    pct_max = round(100.0 * sum(1 for v in vals_max if v <= latest_val) / len(vals_max), 1)

    zones = config["zones"]
    if latest_val >= float(zones["high"]):
        zone_state = "high"
    elif latest_val <= float(zones["low"]):
        zone_state = "low"
    else:
        zone_state = "neutral"

    # Multi-resolution series:
    # - Pre-10Y (< cutoff_10y): monthly (month-end)
    # - 10Y window [cutoff_10y, recent_cutoff): weekly (ISO week)
    # - Recent 35 days: daily
    recent_cutoff = (latest_date - dt.timedelta(days=35)).isoformat()
    monthly_map: dict[str, tuple[str, float, dict[str, Any]]] = {}
    weekly_map: dict[tuple[int, int], tuple[str, float, dict[str, Any]]] = {}
    recent_points: list[tuple[str, float, dict[str, Any]]] = []
    for rec in full_records:
        if rec[0] < cutoff_10y:
            monthly_map[rec[0][:7]] = rec
        elif rec[0] >= recent_cutoff:
            recent_points.append(rec)
        else:
            iso = dt.date.fromisoformat(rec[0]).isocalendar()
            weekly_map[(iso[0], iso[1])] = rec

    merged_series_map: dict[str, tuple[str, float, dict[str, Any]]] = {}
    for rec in monthly_map.values():
        merged_series_map[rec[0]] = rec
    for rec in weekly_map.values():
        merged_series_map[rec[0]] = rec
    for rec in recent_points:
        merged_series_map[rec[0]] = rec

    series = [
        [d, round(v, 4), m]
        for d, v, m in sorted(merged_series_map.values(), key=lambda x: x[0])
    ]

    if backfill:
        points_source = sorted(merged_series_map.values(), key=lambda x: x[0])
        db_cutoff = "0000-00-00"
    else:
        points_source = records
        db_cutoff = (latest_date - dt.timedelta(days=45)).isoformat()

    points_for_db = [
        {
            "metric_id": config["id"],
            "date": d,
            "value": round(v, 6),
            "meta": m,
        }
        for d, v, m in points_source
        if d >= db_cutoff
    ]

    metric_obj = {
        "id": config["id"],
        "name": config["name"],
        "category": config["category"],
        "group": group,
        "frequency": frequency,
        "formula": config["formula"],
        "unit": config["unit"],
        "decimals": decimals,
        "status": "ok",
        "latest": {
            "date": latest_date_str,
            "value": round(latest_val, 4),
            "chg_1w": chg_1w,
            "chg_1m": chg_1m,
            "chg_prev": chg_prev,
            "chg_label": chg_label,
            "components": latest_meta,
        },
        "stats": {
            "pct_5y": pct_5y,
            "pct_10y": pct_10y,
            "mean_10y": round(statistics.mean(vals_10y), 4),
            "median_10y": round(statistics.median(vals_10y), 4),
            "min_10y": round(min(vals_10y), 4),
            "max_10y": round(max(vals_10y), 4),
            "count_10y": len(vals_10y),
            "start_date": full_records[0][0],
            "pct_max": pct_max,
            "median_max": round(statistics.median(vals_max), 4),
            "min_max": round(min(vals_max), 4),
            "max_max": round(max(vals_max), 4),
            "count_max": len(vals_max),
        },
        "zones": zones,
        "zone_state": zone_state,
        "milestones": config.get("milestones", []),
        "guide": config["guide"],
        "series": series,
    }
    if alert_info:
        metric_obj["alert_level"] = alert_info.get("level")
        metric_obj["alert_label"] = alert_info.get("label")
        metric_obj["alert_reason"] = alert_info.get("reason")
    return metric_obj, points_for_db
