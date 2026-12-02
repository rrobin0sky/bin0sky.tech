"""Crisis Metric 2: US High Yield Corporate Bond OAS Credit Spread (BAMLH0A0HYM2)."""

from __future__ import annotations

from typing import Any

from ..providers import build_metric_payload, fetch_fred_csv

CONFIG: dict[str, Any] = {
    "id": "hy_credit_spread",
    "name": "弱企业违约风险",
    "category": "危机预警",
    "group": "crisis",
    "frequency": "日频",
    "formula": "美股高收益债 / 垃圾债 OAS 信用利差 (BAMLH0A0HYM2)",
    "unit": "%",
    "decimals": 2,
    "zones": {
        "low": 4.0,
        "high": 6.0,
        "low_label": "平稳 · 违约风险低",
        "neutral_label": "预警 · 融资趋紧",
        "high_label": "警报 · 违约潮风险",
    },
    "guide": {
        "one_liner": "资质较弱的企业借钱，比美国国债多付多少利息，用来监测实体企业会不会爆发批量违约。",
        "high": {
            "threshold_label": "数值偏大 (🔴 > 6.0%)",
            "meaning": "弱企业融资成本飙升，债券市场正在为大规模企业违约和衰退定价。",
            "action": "远离高负债中小盘与高收益信用债，优先防守；但若飙到 8%~10% 后掉头向下，反而是极佳逆向买点。",
            "why": "借不到钱或利息翻倍会直接压垮现金流薄弱的企业，信用收缩会迅速传导至裁员和股市杀盈利。",
        },
        "low": {
            "threshold_label": "数值偏小 (🟢 < 4.0%)",
            "meaning": "实体企业再融资顺畅，市场认为短期违约风险很低。",
            "action": "信用管道整体温和；但如果利差压到 3% 以下，反而要警惕市场过度自满、别追高高风险资产。",
            "why": "利差极窄意味着市场几乎没给违约风险留任何安全垫，稍微遇到业绩不及预期就容易回吐。",
        },
        "neutral": {
            "threshold_label": "预警区间 (🟡 4.0% ~ 6.0%)",
            "meaning": "信用市场开始对弱资质企业要求更高风险补偿，融资条件由松转紧。",
            "action": "收缩高风险小盘与垃圾债敞口，观察利差是否继续向上突破 6.0%。",
            "why": "往往出现在经济放缓初期或高利率持续滞后发酵阶段。",
        },
        "anti_thesis": [
            "利差极低并不代表绝对安全：历史上大危机前夕（例如 2007 年中）垃圾债利差常常贴着地板走，因为大家最乐观时最容易忽视尾部风险。",
            "反向机会同样重要：当利差真正飙到 8%~10% 以上并开始从高位回落时，往往意味着恐慌已出清，是大周期极佳的左侧转右侧抄底窗口。",
        ],
        "companion_refs": ["高收益债 ETF (HYG)", "银行信贷收紧调查 (SLOOS)", "企业违约率"],
    },
    "milestones": [
        {"date": "2002-10", "label": "02科网违约"},
        {"date": "2008-12", "label": "08次贷峰值"},
        {"date": "2020-03", "label": "2020疫情"},
    ],
}


def collect(context: dict[str, Any], backfill: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    hy_map = fetch_fred_csv("BAMLH0A0HYM2", start_date="1996-12-01")
    if not hy_map:
        raise RuntimeError("BAMLH0A0HYM2 returned 0 records")

    records = [(d, v, {"hy_oas": round(v, 2)}) for d, v in sorted(hy_map.items())]
    latest_val = records[-1][1]

    if latest_val > 6.0:
        alert_info = {"level": "red", "label": "🔴 警报 · 违约风险飙升", "reason": "高收益债利差 > 6.0%"}
    elif latest_val >= 4.0:
        alert_info = {"level": "yellow", "label": "🟡 预警 · 信用趋紧", "reason": "利差处于 4.0% ~ 6.0%"}
    else:
        alert_info = {"level": "green", "label": "🟢 平稳 · 违约风险低", "reason": "利差 < 4.0%"}

    metric_obj, points = build_metric_payload(CONFIG, records, backfill=backfill, alert_info=alert_info)
    comp = metric_obj["latest"]["components"]
    comp["summary"] = f"垃圾债 OAS {comp['hy_oas']:.2f}% · 警戒线 6.00%"
    return metric_obj, points
