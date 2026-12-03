"""Crisis Metric 1: Short-Term Interbank Liquidity Spread (CPF3M - DGS3MO, aux STLFSI4)."""

from __future__ import annotations

import bisect
import datetime as dt
from typing import Any

from ..providers import (
    align_and_compute,
    build_metric_payload,
    fetch_fred_csv,
)

CONFIG: dict[str, Any] = {
    "id": "liquidity_spread",
    "name": "银行间信任度",
    "category": "危机预警",
    "group": "crisis",
    "frequency": "日频",
    "formula": "3个月AA金融商票利率(DCPF3M) − 3个月美债(DGS3MO) · 辅以金融压力指数(STLFSI4)",
    "unit": "%",
    "decimals": 2,
    "zones": {
        "low": 0.35,
        "high": 0.80,
        "low_label": "平稳 · 互信良好",
        "neutral_label": "预警 · 资金趋紧",
        "high_label": "警报 · 流动性冻结风险",
    },
    "guide": {
        "one_liner": "银行之间互相借钱时，愿不愿意相信对方（比无风险美债多收多少“防违约加价”）。",
        "high": {
            "threshold_label": "数值偏大 (🔴 > 0.80% 或压力指数 > 1.5)",
            "meaning": "银行之间互相猜忌、捂紧钱包停止拆借，金融管道面临冻结前兆。",
            "action": "立刻降杠杆、留足现金或短债，千万别在流动性挤兑初期急着接飞刀。",
            "why": "借不到短钱时，机构会被迫把手里好资产一起打折甩卖换美元，好东西也会跟着泥沙俱下。",
        },
        "low": {
            "threshold_label": "数值偏小 (🟢 < 0.35%)",
            "meaning": "银行间资金充裕、互信正常，短期拆借几乎不需要额外防风险溢价。",
            "action": "金融体系管道通畅，按股票/黄金估值信号正常配置资产即可。",
            "why": "资金链没有系统性断流风险，市场波动多属于正常的估值与盈利消化。",
        },
        "neutral": {
            "threshold_label": "预警区间 (🟡 0.35% ~ 0.80%)",
            "meaning": "短期融资成本开始抬升，个别机构或季末流动性出现轻微紧张。",
            "action": "停止新加杠杆，观察接下来几周是否继续冲向 0.80% 红线。",
            "why": "通常反映季末结算或局部机构承压，尚未演变成全市场流动性危机。",
        },
        "anti_thesis": [
            "这是“急诊指标”而非“常规体检指标”：平时长期贴地安静运行，往往出事时才会突然垂直飙升。",
            "现代美联储救市工具（贴现窗口、互换额度）响应极快，一旦央行出手兜底，利差会迅速回落，不能只等它变红才做仓位风控。",
        ],
        "companion_refs": ["STLFSI4 金融压力指数", "隔夜逆回购 (ON RRP)", "美元流动性互换"],
    },
    "milestones": [
        {"date": "2008-09", "label": "08雷曼冻结"},
        {"date": "2020-03", "label": "2020美元荒"},
        {"date": "2023-03", "label": "23硅谷银行"},
    ],
}


def collect(context: dict[str, Any], backfill: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    cpf3m: dict[str, float] = {}
    try:
        cpf3m = fetch_fred_csv("DCPF3M", start_date="1997-01-01")
    except Exception:  # noqa: BLE001
        cpf3m = {}
    if not cpf3m:
        cpf3m = fetch_fred_csv("CPF3M", start_date="1997-01-01")
    dgs3mo = fetch_fred_csv("DGS3MO", start_date="1997-01-01")

    stlfsi_map: dict[str, float] = {}
    try:
        stlfsi_map = fetch_fred_csv("STLFSI4", start_date="1997-01-01")
    except Exception:
        stlfsi_map = {}

    st_dates = sorted(stlfsi_map.keys())
    st_ords = [dt.date.fromisoformat(d).toordinal() for d in st_dates]

    def lookup_stress(d_str: str) -> float | None:
        if not st_ords:
            return None
        ord_v = dt.date.fromisoformat(d_str).toordinal()
        idx = bisect.bisect_right(st_ords, ord_v) - 1
        if idx < 0 or ord_v - st_ords[idx] > 21:
            return None
        return stlfsi_map[st_dates[idx]]

    def calc(d1: str, cp: float, d2: str, tb: float) -> tuple[float, dict[str, Any]] | None:
        spread = cp - tb
        meta: dict[str, Any] = {
            "cpf3m": round(cp, 2),
            "dgs3mo": round(tb, 2),
        }
        st_val = lookup_stress(d1)
        if st_val is not None:
            meta["stlfsi4"] = round(st_val, 2)
        return spread, meta

    records = align_and_compute(cpf3m, dgs3mo, calc, max_ffill_days=7)
    if not records:
        raise RuntimeError("No aligned CPF3M/DGS3MO records")

    latest_val = records[-1][1]
    latest_meta = records[-1][2]
    latest_st = latest_meta.get("stlfsi4")

    if latest_val > 0.80 or (latest_st is not None and latest_st > 1.5):
        reason = "STLFSI4 金融压力指数 > 1.5" if (latest_val <= 0.80 and latest_st is not None and latest_st > 1.5) else "利差 > 0.80%"
        alert_info = {"level": "red", "label": "🔴 警报 · 流动性趋紧/冻结", "reason": reason}
    elif latest_val >= 0.35:
        alert_info = {"level": "yellow", "label": "🟡 预警 · 融资成本抬升", "reason": "利差处于 0.35% ~ 0.80%"}
    else:
        alert_info = {"level": "green", "label": "🟢 平稳 · 互信良好", "reason": "利差 < 0.35%"}

    metric_obj, points = build_metric_payload(CONFIG, records, backfill=backfill, alert_info=alert_info)
    comp = metric_obj["latest"]["components"]
    summary = f"商票 {comp['cpf3m']:.2f}% · 3M美债 {comp['dgs3mo']:.2f}%"
    if "stlfsi4" in comp:
        summary += f" · 压力指数 {comp['stlfsi4']:+.2f}"
    comp["summary"] = summary
    return metric_obj, points
