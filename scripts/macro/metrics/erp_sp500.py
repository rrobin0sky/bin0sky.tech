"""Metric 2: US Equity Risk Premium (S&P 500 Earnings Yield - US 10Y Treasury Yield)."""

from __future__ import annotations

from typing import Any

from ..providers import (
    align_and_compute,
    build_metric_payload,
    fetch_danjuan_latest_pe,
    fetch_danjuan_pe_history,
    fetch_eastmoney_treasury_10y,
    fetch_yahoo_chart,
    load_baseline_records,
)

CONFIG: dict[str, Any] = {
    "id": "erp_sp500",
    "name": "美股 ERP（标普 500）",
    "category": "股权风险溢价",
    "formula": "(1 ÷ 标普500 PE-TTM) − 美国10年期国债收益率",
    "unit": "%",
    "decimals": 2,
    "zones": {
        "low": 1.0,
        "high": 3.5,
        "low_label": "偏低 · 美股性价比薄",
        "neutral_label": "中性常态区间",
        "high_label": "偏高 · 美股补偿厚",
    },
    "guide": {
        "one_liner": "买标普 500 比躺平吃 10 年美债利息，每年大约多拿多少「风险补贴」。",
        "high": {
            "threshold_label": "数值偏高 (≥ 3.5%)",
            "meaning": "美股相对美债非常划算，承担股市波动给的补贴很厚。",
            "action": "逢低定投或逐步增配美股宽基（如标普 500）。",
            "why": "风险补偿足够厚时，拉长 3~5 年看胜率和赔率都明显站在股票这边。",
        },
        "low": {
            "threshold_label": "数值偏低 (≤ 1.0%)",
            "meaning": "补贴很薄甚至倒挂，买美股承担大波动却只赚到和无风险美债差不多的收益。",
            "action": "停止激进追高，新增资金优先买中短期美债吃确定利息，等回调再出手。",
            "why": "安全垫太薄时，只要盈利或利率有一点风吹草动，高估值板块就容易剧烈杀跌。",
        },
        "neutral": {
            "threshold_label": "中性区间 (1.0% ~ 3.5%)",
            "meaning": "美股与美债的相对性价比温和，风险补贴既不算暴利也不算极端透支。",
            "action": "维持核心底仓与正常定投节奏，不加杠杆即可。",
            "why": "中性位置更多由企业实际盈利增长驱动，适合拿住好资产慢慢滚。",
        },
        "anti_thesis": [
            "现在的标普 500 由轻资产、高 ROE、高回购的科技巨头主导，盈利质量高于几十年前的传统工业指数，所以低 ERP 不代表明天一定会立刻崩盘。",
            "PE 用的是向后看的过去 12 个月盈利（TTM）：如果企业利润正处于周期顶点，算出来的 ERP 会虚高；相反，股票名义盈利有一定抗通胀能力，固定票息美债没有。",
        ],
        "companion_refs": ["标普 500 远期 PE", "美债 10Y-2Y 利差", "企业净利润率"],
    },
    "milestones": [
        {"date": "1987-10", "label": "87高利率"},
        {"date": "2000-03", "label": "2000泡沫"},
        {"date": "2009-03", "label": "09次贷底"},
        {"date": "2020-03", "label": "2020零利率"},
    ],
}


def collect(context: dict[str, Any], backfill: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if "cn10y" not in context or "us10y" not in context:
        cn10y, us10y = fetch_eastmoney_treasury_10y(pages=8)
        context["cn10y"] = cn10y
        context["us10y"] = us10y
    us10y_map = context["us10y"]

    if not us10y_map:
        raw_tnx = fetch_yahoo_chart("^TNX", range_str="10y", interval="1d")
        us10y_map = {d: v for d, v in raw_tnx.items()}
        context["us10y"] = us10y_map

    sp_pe_map = fetch_danjuan_pe_history("SP500")
    if "danjuan_latest" not in context:
        try:
            context["danjuan_latest"] = fetch_danjuan_latest_pe()
        except Exception:
            context["danjuan_latest"] = {}
    latest_sp = context["danjuan_latest"].get("SP500")
    if latest_sp:
        sp_pe_map[latest_sp[0]] = latest_sp[1]

    def calc(d1: str, pe: float, d2: str, us10y: float) -> tuple[float, dict[str, Any]] | None:
        if pe <= 0:
            return None
        ey = 100.0 / pe
        erp = ey - us10y
        return erp, {
            "pe": round(pe, 2),
            "ey": round(ey, 2),
            "us10y": round(us10y, 2),
            "bond_date": d2,
        }

    records = align_and_compute(sp_pe_map, us10y_map, calc, max_ffill_days=7)
    baseline = load_baseline_records("erp_sp500_1986_2016.json")
    metric_obj, points = build_metric_payload(CONFIG, records, backfill=backfill, baseline_records=baseline)
    comp = metric_obj["latest"]["components"]
    comp["summary"] = f"PE {comp['pe']:.2f}x ({comp['ey']:.2f}%) · 美债10Y {comp['us10y']:.2f}%"
    return metric_obj, points
