"""Crisis Metric 3: US 10Y - 2Y Treasury Yield Curve Inversion & Un-inversion (T10Y2Y)."""

from __future__ import annotations

import datetime as dt
from typing import Any

from ..providers import (
    build_metric_payload,
    fetch_eastmoney_us_10y2y_spread,
    fetch_fred_csv,
)

CONFIG: dict[str, Any] = {
    "id": "yield_curve_10y2y",
    "name": "美债倒挂与解冻",
    "category": "危机预警",
    "group": "crisis",
    "frequency": "日频",
    "formula": "美国10年期国债 − 2年期国债收益率 (T10Y2Y)",
    "unit": "%",
    "decimals": 2,
    "zones": {
        "low": 0.0,
        "high": 0.20,
        "low_label": "倒挂 · 衰退预警",
        "neutral_label": "观察 · 曲线走平",
        "high_label": "正斜率 · 需看18月倒挂史",
    },
    "guide": {
        "one_liner": "10 年期美债利息减去 2 年期利息，用来看经济衰退倒计时走到「倒挂」还是「解冻落地」阶段。",
        "high": {
            "threshold_label": "数值转正 / 陡峭 (🟢 > +0.2% 或 🔴 深度倒挂后 > +0.1%)",
            "meaning": "如果近 18 个月没深倒挂过，代表经济正常扩张；但如果曾深度倒挂(< -0.2%)后快速转正，往往是央行被迫降息救衰退的落地确认。",
            "action": "若属于「深度倒挂后转正」红灯，保持防守并分批慢买优质宽基，切忌一次性满仓抄底；若无倒挂史则正常配置。",
            "why": "市场发现经济真的撑不住时，短端利率会随着降息预期暴跌，曲线瞬间变陡，往往同步伴随盈利下修与股市波动。",
        },
        "low": {
            "threshold_label": "数值为负 / 倒挂 (🟡 < 0%)",
            "meaning": "短期利息比长期还高，说明央行加息太狠、资金预期未来经济要降温或被迫降息。",
            "action": "进入警戒观察期，逐步减掉高估值纯题材仓位，但别因为刚倒挂就立刻清仓。",
            "why": "倒挂后股市常常还能再涨 1~2 年，真正最危险的时刻往往发生在倒挂结束、快速转正之后。",
        },
        "neutral": {
            "threshold_label": "走平过渡区 (0% ~ +0.20%)",
            "meaning": "长短端利率接近持平，处于正常化或即将倒挂/解除倒挂的临界带。",
            "action": "结合近 18 个月是否经历过深度倒挂，决定保持中性还是提高现金比例。",
            "why": "临界点对货币政策预期高度敏感，单日小幅波动意义不大。",
        },
        "anti_thesis": [
            "解除倒挂分两种：如果是经济过热推高 10Y 长端利率导致的转正（“熊陡”），未必立刻触发衰退；只有 2Y 短端暴跌带动的“牛陡”才最危险。",
            "从倒挂开始到衰退真正落地，滞后期可能长达 6~24 个月，过早空仓等待会承受很高的踏空成本。",
        ],
        "companion_refs": ["萨姆规则失业率", "2年期美债利率趋势", "ISM 制造业 PMI"],
    },
    "milestones": [
        {"date": "1989-06", "label": "89倒挂"},
        {"date": "2000-04", "label": "2000倒挂"},
        {"date": "2006-11", "label": "06倒挂"},
        {"date": "2023-07", "label": "23深度倒挂"},
    ],
}


def collect(context: dict[str, Any], backfill: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    spread_map: dict[str, float] = {}
    try:
        spread_map = fetch_fred_csv("T10Y2Y", start_date="1986-01-01")
    except Exception:
        spread_map = fetch_eastmoney_us_10y2y_spread(pages=14, min_date="2002-01-01")

    if not spread_map:
        raise RuntimeError("T10Y2Y returned 0 records")

    records = [(d, v, {"t10y2y": round(v, 2)}) for d, v in sorted(spread_map.items())]
    latest_date_str, latest_val, latest_meta = records[-1]
    latest_date = dt.date.fromisoformat(latest_date_str)
    cutoff_18m = (latest_date - dt.timedelta(days=548)).isoformat()
    vals_18m = [r[1] for r in records if r[0] >= cutoff_18m]
    min_18m = min(vals_18m) if vals_18m else latest_val
    latest_meta["min_18m"] = round(min_18m, 2)

    if min_18m < -0.20 and latest_val > 0.10:
        alert_info = {
            "level": "red",
            "label": "🔴 深度倒挂后转正 · 衰退确认",
            "reason": f"近18月曾达 {min_18m:+.2f}%，当前已转正至 {latest_val:+.2f}%",
        }
    elif latest_val < 0.0:
        alert_info = {
            "level": "yellow",
            "label": "🟡 曲线倒挂 · 衰退预警",
            "reason": f"当前利差 {latest_val:+.2f}% < 0%",
        }
    elif min_18m < -0.20 and latest_val <= 0.10:
        alert_info = {
            "level": "yellow",
            "label": "🟡 深度倒挂修复中 · 警惕转正",
            "reason": f"近18月曾达 {min_18m:+.2f}%，正逼近转正临界区",
        }
    elif latest_val <= 0.20:
        alert_info = {
            "level": "yellow",
            "label": "🟡 曲线偏平 · 留意走向",
            "reason": f"利差处于 0% ~ +0.20% 观察带",
        }
    else:
        alert_info = {
            "level": "green",
            "label": "🟢 曲线正常 · 无深度倒挂",
            "reason": f"当前 {latest_val:+.2f}% > +0.20% 且近18月未深倒挂",
        }

    metric_obj, points = build_metric_payload(CONFIG, records, backfill=backfill, alert_info=alert_info)
    comp = metric_obj["latest"]["components"]
    comp["summary"] = f"10Y-2Y {latest_val:+.2f}% · 近18月最低 {min_18m:+.2f}%"
    return metric_obj, points
