"""Metric 3: China A-Share ERP (CSI 300 Earnings Yield - China 10Y Treasury Yield)."""

from __future__ import annotations

from typing import Any

from ..providers import (
    align_and_compute,
    build_metric_payload,
    fetch_csindex_pe,
    fetch_danjuan_latest_pe,
    fetch_danjuan_pe_history,
    fetch_eastmoney_treasury_10y,
    load_baseline_records,
)

CONFIG: dict[str, Any] = {
    "id": "erp_csi300",
    "name": "A 股 ERP（沪深 300）",
    "category": "股权风险溢价",
    "formula": "(1 ÷ 沪深300 PE-TTM) − 中国10年期国债收益率",
    "unit": "%",
    "decimals": 2,
    "zones": {
        "low": 3.0,
        "high": 6.0,
        "low_label": "偏低 · A股相对偏贵",
        "neutral_label": "中性常态区间",
        "high_label": "偏高 · A股性价比极高",
    },
    "guide": {
        "one_liner": "买沪深 300 比买中国 10 年期国债，每年大约多拿多少「风险补贴」。",
        "high": {
            "threshold_label": "数值偏高 (≥ 6.0%)",
            "meaning": "市场普遍很悲观，A 股相对于国债已经非常便宜。",
            "action": "坚持分批定投宽基或高股息红利，千万别在情绪冰点割肉。",
            "why": "历史高赔率区向下空间有限，只要熬过底部周期，中长期修复弹性很大。",
        },
        "low": {
            "threshold_label": "数值偏低 (≤ 3.0%)",
            "meaning": "市场情绪亢奋，A 股估值已经明显偏贵，风险补贴变薄。",
            "action": "分批止盈落袋，把部分高波动仓位切回短债、固收或货基。",
            "why": "估值透支后继续满仓死扛，一旦流动性退潮，回撤会非常痛。",
        },
        "neutral": {
            "threshold_label": "中性区间 (3.0% ~ 6.0%)",
            "meaning": "A 股股债性价比处于合理平衡区，既非极度便宜也非全面泡沫。",
            "action": "保持均衡底仓与节奏定投，重点看结构性景气和分红质量。",
            "why": "中性区间往往对应震荡分化市，单看整体 ERP 难以抓波段。",
        },
        "anti_thesis": [
            "高 ERP 很多时候是中债 10Y 收益率猛跌顶上去的，不代表企业盈利马上反转；如果经济名义增速与 ROE 持续承压，高 ERP 会在底部钝化很久（参考日本经验），切忌一把梭哈。",
            "沪深 300 里低 PE 的银行和央国企权重很大，会系统性抬高整体 ERP 读数，不能直接拿它去判断高估值科技/中小盘股贵不贵。",
        ],
        "companion_refs": ["社融与 M1-M2 剪刀差", "PPI 同比走势", "全 A 等权市盈率"],
    },
    "milestones": [
        {"date": "2014-05", "label": "2014大底"},
        {"date": "2015-06", "label": "15杠杆牛顶"},
        {"date": "2018-12", "label": "18熊市底"},
        {"date": "2021-02", "label": "21核心顶"},
    ],
}


def collect(context: dict[str, Any], backfill: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if "cn10y" not in context or "us10y" not in context:
        cn10y, us10y = fetch_eastmoney_treasury_10y(pages=8)
        context["cn10y"] = cn10y
        context["us10y"] = us10y
    cn10y_map = context["cn10y"]

    pe_map: dict[str, float] = {}
    try:
        csi_rows = fetch_csindex_pe("000300", start_date="20160101")
        pe_map = {d: v["pe"] for d, v in csi_rows.items() if v.get("pe", 0) > 0}
    except Exception:
        pe_map = {}

    if not pe_map:
        pe_map = fetch_danjuan_pe_history("SH000300")
        if "danjuan_latest" not in context:
            try:
                context["danjuan_latest"] = fetch_danjuan_latest_pe()
            except Exception:
                context["danjuan_latest"] = {}
        latest_300 = context["danjuan_latest"].get("SH000300")
        if latest_300:
            pe_map[latest_300[0]] = latest_300[1]

    def calc(d1: str, pe: float, d2: str, cn10y: float) -> tuple[float, dict[str, Any]] | None:
        if pe <= 0:
            return None
        ey = 100.0 / pe
        erp = ey - cn10y
        return erp, {
            "pe": round(pe, 2),
            "ey": round(ey, 2),
            "cn10y": round(cn10y, 2),
            "bond_date": d2,
        }

    records = align_and_compute(pe_map, cn10y_map, calc, max_ffill_days=7)
    baseline = load_baseline_records("erp_csi300_2011_2015.json")
    metric_obj, points = build_metric_payload(CONFIG, records, backfill=backfill, baseline_records=baseline)
    comp = metric_obj["latest"]["components"]
    comp["summary"] = f"PE {comp['pe']:.2f}x ({comp['ey']:.2f}%) · 中债10Y {comp['cn10y']:.2f}%"
    return metric_obj, points
