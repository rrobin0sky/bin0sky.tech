"""Metric 1: Dow Jones Industrial Average / Gold Price Ratio."""

from __future__ import annotations

from typing import Any

from ..providers import (
    align_and_compute,
    build_metric_payload,
    fetch_eastmoney_kline,
    fetch_sina_global_futures,
    fetch_sina_us_index,
    fetch_yahoo_chart,
    load_baseline_records,
)

CONFIG: dict[str, Any] = {
    "id": "dow_gold_ratio",
    "name": "道指 / 黄金比率",
    "category": "跨资产比率",
    "formula": "道琼斯工业指数 ÷ 现货黄金(美元/盎司)",
    "unit": "x",
    "decimals": 2,
    "zones": {
        "low": 10.0,
        "high": 20.0,
        "low_label": "偏低 · 股市相对便宜",
        "neutral_label": "中性常态区间",
        "high_label": "偏高 · 股市相对昂贵",
    },
    "guide": {
        "one_liner": "买 1 份道琼斯指数大约需要多少盎司黄金，用来衡量「美股风险资产 vs 黄金避险锚」谁更贵。",
        "high": {
            "threshold_label": "数值偏高 (≥ 20x)",
            "meaning": "市场极度乐观，大家疯狂追逐股票、冷落黄金。",
            "action": "别再盲目追高美股，可分批止盈，把一部分仓位换成黄金或现金。",
            "why": "情绪过热时股市安全垫很薄，一旦遇到衰退或滞胀，股票回撤大而黄金更抗跌。",
        },
        "low": {
            "threshold_label": "数值偏低 (≤ 10x)",
            "meaning": "市场非常恐慌，资金扎堆躲在黄金里避险，股票被严重贱卖。",
            "action": "别再去追高黄金，逐步把部分避险仓位换回优质股票或宽基指数。",
            "why": "恐慌砸出黄金坑后，好企业靠盈利修复带来的长期反弹空间远高于黄金。",
        },
        "neutral": {
            "threshold_label": "中性区间 (10x ~ 20x)",
            "meaning": "股票与黄金的相对定价处于温和常态区间，没有出现极端泡沫或恐慌。",
            "action": "按既定资产配置比例持有即可，不必因为这个比率单独做大仓位切换。",
            "why": "中间区间噪声较多，结合股债 ERP 和利率趋势一起看更稳妥。",
        },
        "anti_thesis": [
            "黄金是无息资产，本身不产生现金流；而指数里的企业持续盈利、分红并再投资，有息/复利资产在长周期里天然跑赢无息资产。",
            "道指本身还不算股息再投资（只是价格指数），且成分股会持续优胜劣汰，所以这个比率的长期中枢会慢慢抬高，不能机械拿几十年前的低位刻舟求剑。",
        ],
        "companion_refs": ["实际利率 (TIPS)", "标普 500 含息全收益", "美联储资产负债表"],
    },
    "milestones": [
        {"date": "1987-10", "label": "87股灾"},
        {"date": "1999-08", "label": "2000科网顶"},
        {"date": "2011-08", "label": "2011黄金顶"},
        {"date": "2020-03", "label": "2020疫情"},
    ],
}


def collect(context: dict[str, Any], backfill: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    dji_map = context.get("dji")
    if not dji_map:
        for fn in (
            lambda: fetch_sina_us_index(".DJI", min_date="2016-01-01"),
            lambda: fetch_eastmoney_kline("100.DJIA", beg="20160101"),
            lambda: fetch_yahoo_chart("^DJI", range_str="10y", interval="1d"),
        ):
            try:
                res = fn()
                if res:
                    dji_map = res
                    break
            except Exception:
                continue
        if not dji_map:
            raise RuntimeError("All DJI sources failed")
        context["dji"] = dji_map

    gold_map = context.get("gold")
    if not gold_map:
        for fn in (
            lambda: fetch_sina_global_futures("XAU", min_date="2016-01-01"),
            lambda: fetch_eastmoney_kline("122.XAU", beg="20160101"),
            lambda: fetch_eastmoney_kline("101.GC00Y", beg="20160101"),
            lambda: fetch_yahoo_chart("GC=F", range_str="10y", interval="1d"),
        ):
            try:
                res = fn()
                if res:
                    gold_map = res
                    break
            except Exception:
                continue
        if not gold_map:
            raise RuntimeError("All Gold XAU sources failed")
        context["gold"] = gold_map

    def calc(d1: str, dji: float, d2: str, gold: float) -> tuple[float, dict[str, Any]] | None:
        if gold <= 0:
            return None
        ratio = dji / gold
        return ratio, {
            "dji": round(dji, 2),
            "gold": round(gold, 2),
            "gold_date": d2,
        }

    records = align_and_compute(dji_map, gold_map, calc, max_ffill_days=5)
    baseline = load_baseline_records("dow_gold_1986_2015.json")
    metric_obj, points = build_metric_payload(CONFIG, records, backfill=backfill, baseline_records=baseline)
    comp = metric_obj["latest"]["components"]
    comp["summary"] = f"道指 {comp['dji']:,.0f} · 黄金 ${comp['gold']:,.1f}"
    return metric_obj, points
