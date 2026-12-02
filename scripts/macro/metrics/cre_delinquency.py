"""Crisis Metric 5: US Commercial Real Estate Loan Delinquency Rate (DRCRELEXFACBS, aux KRE)."""

from __future__ import annotations

import datetime as dt
from typing import Any

from ..providers import (
    build_metric_payload,
    fetch_fred_csv,
    fetch_sina_us_index,
    fetch_yahoo_chart,
)

CONFIG: dict[str, Any] = {
    "id": "cre_delinquency",
    "name": "银行商业地产坏账",
    "category": "危机预警",
    "group": "crisis",
    "frequency": "季频",
    "formula": "商业银行商业地产贷款拖欠率(DRCRELEXFACBS) · 辅以区域银行ETF(KRE) 30日回撤",
    "unit": "%",
    "decimals": 2,
    "zones": {
        "low": 1.5,
        "high": 3.0,
        "low_label": "平稳 · 抵押品稳固",
        "neutral_label": "预警 · 违约抬头",
        "high_label": "警报 · 银行地基裂缝",
    },
    "guide": {
        "one_liner": "办公楼和商场老板还不上银行贷款的比例（看银行底层抵押品地基有没有出现裂缝）。",
        "high": {
            "threshold_label": "数值偏大 (🔴 > 3.0% 或 KRE 30日跌超 15%)",
            "meaning": "商业地产抵押品违约加速，或区域银行股正在遭遇剧烈抛售和挤兑预期。",
            "action": "避开美国中小区域银行和高杠杆商业地产，留足流动性防局部黑天鹅外溢。",
            "why": "中小银行商业地产贷款占比高，一旦集中坏账计提亏损，容易重演储户挤兑事件。",
        },
        "low": {
            "threshold_label": "数值偏小 (🟢 < 1.5%)",
            "meaning": "商业地产贷款还款整体正常，银行资产负债表底层抵押品稳固。",
            "action": "无需过度担忧美国银行业系统性挤兑风险，按既定大类资产配置即可。",
            "why": "拖欠率温和说明信用风险局限在个别物业，不足以冲击整个银行体系资本金。",
        },
        "neutral": {
            "threshold_label": "预警区间 (🟡 1.5% ~ 3.0%)",
            "meaning": "高利率叠加远程办公趋势，写字楼等商业地产再融资坏账开始慢速抬头。",
            "action": "盯紧右侧辅助的 KRE 区域银行近 30 日回撤，防止季度数据滞后掩盖突发冲击。",
            "why": "银行往往会先展期掩盖问题，只有展期失败时季度拖欠率才会跳升。",
        },
        "anti_thesis": [
            "拖欠率是季度滞后数据（通常晚 1~2 个月才公布），不能只靠季度报表做突发挤兑预警，必须结合高频的区域银行 ETF (KRE) 走势交叉验证。",
            "商业地产坏账高度集中在中小区域银行，美国大型系统重要性银行（G-SIBs）的敞口相对有限，未必直接演变成全市场次贷级崩盘。",
        ],
        "companion_refs": ["区域银行 ETF (KRE)", "CMBS 商业地产抵押债利差", "美联储贴现窗口用量"],
    },
    "milestones": [
        {"date": "1991-04", "label": "91储贷危机"},
        {"date": "2010-01", "label": "2010地产坏账顶"},
        {"date": "2023-04", "label": "23区域银行风波"},
    ],
}


def _calc_kre_30d_drawdown() -> tuple[float | None, str | None]:
    kre_map: dict[str, float] = {}
    for fn in (
        lambda: fetch_sina_us_index("KRE", min_date="2025-01-01"),
        lambda: fetch_yahoo_chart("KRE", range_str="6mo", interval="1d"),
    ):
        try:
            res = fn()
            if res:
                kre_map = res
                break
        except Exception:
            continue

    if not kre_map:
        return None, None

    sorted_dates = sorted(kre_map.keys())
    latest_d = sorted_dates[-1]
    cutoff_30d = (dt.date.fromisoformat(latest_d) - dt.timedelta(days=30)).isoformat()
    recent_vals = [kre_map[d] for d in sorted_dates if d >= cutoff_30d]
    if not recent_vals:
        return None, None
    peak = max(recent_vals)
    latest_p = recent_vals[-1]
    if peak <= 0:
        return None, None
    dd_pct = max(0.0, (peak - latest_p) / peak * 100.0)
    return round(dd_pct, 2), latest_d


def collect(context: dict[str, Any], backfill: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    cre_map = fetch_fred_csv("DRCRELEXFACBS", start_date="1991-01-01")
    if not cre_map:
        raise RuntimeError("DRCRELEXFACBS returned 0 records")

    kre_dd, kre_date = _calc_kre_30d_drawdown()
    records: list[tuple[str, float, dict[str, Any]]] = []
    sorted_dates = sorted(cre_map.keys())
    for i, d in enumerate(sorted_dates):
        v = cre_map[d]
        meta: dict[str, Any] = {"cre_rate": round(v, 2)}
        if i == len(sorted_dates) - 1 and kre_dd is not None:
            meta["kre_dd_30d"] = kre_dd
            meta["kre_date"] = kre_date
        records.append((d, v, meta))

    latest_val = records[-1][1]
    if latest_val > 3.0 or (kre_dd is not None and kre_dd > 15.0):
        reason = f"KRE 30日回撤 -{kre_dd:.1f}% (>15%)" if (latest_val <= 3.0 and kre_dd is not None and kre_dd > 15.0) else "商业地产拖欠率 > 3.0%"
        alert_info = {"level": "red", "label": "🔴 警报 · 银行地产承压", "reason": reason}
    elif latest_val >= 1.5:
        alert_info = {"level": "yellow", "label": "🟡 预警 · 违约抬头", "reason": "拖欠率处于 1.5% ~ 3.0%"}
    else:
        alert_info = {"level": "green", "label": "🟢 平稳 · 抵押品稳固", "reason": "拖欠率 < 1.5%"}

    metric_obj, points = build_metric_payload(CONFIG, records, backfill=backfill, alert_info=alert_info)
    comp = metric_obj["latest"]["components"]
    summary = f"拖欠率 {comp['cre_rate']:.2f}% (季频)"
    if "kre_dd_30d" in comp:
        summary += f" · KRE 30日回撤 -{comp['kre_dd_30d']:.1f}%"
    comp["summary"] = summary
    return metric_obj, points
