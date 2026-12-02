"""Crisis Metric 4: US Federal Interest Payments / Current Tax & Fiscal Receipts Ratio."""

from __future__ import annotations

from typing import Any

from ..providers import align_and_compute, build_metric_payload, fetch_fred_csv

CONFIG: dict[str, Any] = {
    "id": "fiscal_interest_ratio",
    "name": "美国政府还息压力",
    "category": "危机预警",
    "group": "crisis",
    "frequency": "季频",
    "formula": "联邦政府利息支出(A091RC1Q027SBEA) ÷ 财政收入(FGRECPT) × 100%",
    "unit": "%",
    "decimals": 2,
    "zones": {
        "low": 12.0,
        "high": 18.0,
        "low_label": "平稳 · 付息轻松",
        "neutral_label": "预警 · 利息攀升",
        "high_label": "警报 · 借新还旧压力",
    },
    "guide": {
        "one_liner": "美国政府每收到 100 块税收，有多少块刚到手就得拿去还国债利息（主权债务挤压警报）。",
        "high": {
            "threshold_label": "数值偏大 (🔴 > 18%)",
            "meaning": "利息吞噬接近五分之一财政收入，政府进入“借新还旧 + 长期通胀稀释债务”区间。",
            "action": "长周期适当保留黄金或抗通胀优质股权作为对冲，避免单一重仓超长久期名义美债。",
            "why": "利息负担过重会限制财政刺激空间，并迫使市场长期怀疑法币购买力与长端美债供给压力。",
        },
        "low": {
            "threshold_label": "数值偏小 (🟢 < 12%)",
            "meaning": "政府付息负担较轻，财政收支弹性与政策腾挪空间充裕。",
            "action": "主权信用与美债避险锚稳固，可正常用国债作为组合压舱石。",
            "why": "较低的利息支出占比意味着不需要通过高通胀来稀释存量债务。",
        },
        "neutral": {
            "threshold_label": "预警区间 (🟡 12% ~ 18%)",
            "meaning": "随着高息新债置换低息旧债，利息支出占税收比例稳步抬升。",
            "action": "持续关注美债长期收益率中枢，缩短部分美债持仓久期。",
            "why": "债务再融资具有滚动滞后性，哪怕停止加息，还息占比仍会惯性上移几个季度。",
        },
        "anti_thesis": [
            "这是季频超慢变量，绝不是短线做空美股或美债的择时开关。",
            "美国借的是本币债务（美元），超过 18% 不代表下个月就会技术性违约，它更多表现为长期温和通胀背景音与长端利率溢价。",
        ],
        "companion_refs": ["美国 10Y 实际利率", "美债总规模 / GDP", "现货黄金走势"],
    },
    "milestones": [
        {"date": "1991-01", "label": "90年代高息"},
        {"date": "2009-04", "label": "09危机税收跌"},
        {"date": "2023-10", "label": "23付息飙升"},
    ],
}


def collect(context: dict[str, Any], backfill: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    interest_map = fetch_fred_csv("A091RC1Q027SBEA", start_date="1986-01-01")
    receipts_map = fetch_fred_csv("FGRECPT", start_date="1986-01-01")

    def calc(d1: str, interest: float, d2: str, receipts: float) -> tuple[float, dict[str, Any]] | None:
        if receipts <= 0:
            return None
        ratio = (interest / receipts) * 100.0
        return ratio, {
            "interest_b": round(interest, 1),
            "receipts_b": round(receipts, 1),
        }

    records = align_and_compute(interest_map, receipts_map, calc, max_ffill_days=15)
    if not records:
        raise RuntimeError("No aligned A091RC1Q027SBEA/FGRECPT records")

    latest_val = records[-1][1]
    if latest_val > 18.0:
        alert_info = {"level": "red", "label": "🔴 警报 · 借新还旧压力", "reason": "利息/税收比 > 18%"}
    elif latest_val >= 12.0:
        alert_info = {"level": "yellow", "label": "🟡 预警 · 利息负担攀升", "reason": "占比处于 12% ~ 18%"}
    else:
        alert_info = {"level": "green", "label": "🟢 平稳 · 付息轻松", "reason": "占比 < 12%"}

    metric_obj, points = build_metric_payload(CONFIG, records, backfill=backfill, alert_info=alert_info)
    comp = metric_obj["latest"]["components"]
    comp["summary"] = f"年化利息 ${comp['interest_b']:,.0f}B · 税收 ${comp['receipts_b']:,.0f}B (季频)"
    return metric_obj, points
