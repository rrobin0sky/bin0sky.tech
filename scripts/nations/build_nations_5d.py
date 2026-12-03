#!/usr/bin/env python3
"""Zero-dependency Phase 1 pipeline for '全球国运五维观察台' (bin0sky LABS).

Fetches live World Bank API v2 (WDI + WGI), OEC Economic Complexity Index (ECI),
and Our World in Data (OWID) Mean Years of Schooling, applies pooled global
standardization (2005-2024, P02/P98 Winsorized -> [5, 100]), and outputs a
compact static JSON payload for pure client-side multi-country & weight analysis.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import datetime as dt
import io
import json
import math
import shutil
import statistics
import subprocess
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

YEARS = list(range(2005, 2025))
RAW_START_YEAR = 2000
RAW_END_YEAR = 2025

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_OUT_PATHS = [
    ROOT_DIR / "labs" / "nations_5d_data.json",
    ROOT_DIR / "public" / "labs" / "nations_5d_data.json",
]

DIMENSIONS = [
    {
        "id": "vitality",
        "name": "社会与思想活力",
        "short": "思想活力",
        "en": "Social & Intellectual Vitality",
        "desc": "以女性劳动/高教参与、人均科研论文密度与互联网普及度，刻画社会开放思考与个体潜能释放程度。",
    },
    {
        "id": "institution",
        "name": "治理与制度效能",
        "short": "制度效能",
        "en": "Governance & Institutional Efficacy",
        "desc": "以世界银行 WGI 政府效能、法治水平、监管质量及新企业注册密度，衡量规则可预期性与营商创造活力。",
    },
    {
        "id": "technology",
        "name": "科技与产业复杂度",
        "short": "科技复杂度",
        "en": "Tech & Industrial Complexity",
        "desc": "以哈佛/OEC 经济复杂度 ECI、R&D 研发强度、人均居民专利与高科技制造出口占比，反映技术护城河。",
    },
    {
        "id": "education",
        "name": "人力资本厚度",
        "short": "教育人力",
        "en": "Human Capital Depth",
        "desc": "以平均受教育年限、高等教育毛入学率与公共教育投入占比，刻画劳动力知识存量与迭代基础。",
    },
    {
        "id": "openness",
        "name": "开放度与要素吸引",
        "short": "开放吸引",
        "en": "Openness & Factor Attraction",
        "desc": "以贸易开放度、5 年滚动 FDI 净流入中位数与 5 年净移民率，衡量全球资本与人才用脚投票的结果。",
    },
]

INDICATORS_META = [
    {"id": "SL.TLF.CACT.FE.ZS", "dim": "vitality", "name": "女性劳动参与率 (%)", "source": "World Bank WDI", "transform": "linear"},
    {"id": "SE.TER.ENRR.FE", "dim": "vitality", "name": "女性高等教育毛入学率 (%)", "source": "World Bank WDI", "transform": "linear"},
    {"id": "IP.JRN.ARTC.SC", "dim": "vitality", "name": "每百万人科研论文发表数 (log1p)", "source": "World Bank / NSF", "transform": "per_million_log1p"},
    {"id": "IT.NET.USER.ZS", "dim": "vitality", "name": "互联网普及率 (%)", "source": "World Bank / ITU", "transform": "linear"},
    {"id": "GOV_WGI_GE.EST", "dim": "institution", "name": "WGI 政府效能指数 (-2.5~+2.5)", "source": "World Bank WGI", "transform": "linear"},
    {"id": "GOV_WGI_RL.EST", "dim": "institution", "name": "WGI 法治水平指数 (-2.5~+2.5)", "source": "World Bank WGI", "transform": "linear"},
    {"id": "GOV_WGI_RQ.EST", "dim": "institution", "name": "WGI 监管质量指数 (-2.5~+2.5)", "source": "World Bank WGI", "transform": "linear"},
    {"id": "IC.BUS.NDNS.ZS", "dim": "institution", "name": "每千名适龄人口新注册企业密度 (log1p)", "source": "World Bank Entrepreneurship", "transform": "log1p"},
    {"id": "OEC_ECI", "dim": "technology", "name": "经济复杂度指数 (ECI HS92)", "source": "OEC / Growth Lab", "transform": "linear"},
    {"id": "GB.XPD.RSDV.GD.ZS", "dim": "technology", "name": "R&D 研发支出占 GDP 比重 (%)", "source": "World Bank / UNESCO", "transform": "linear"},
    {"id": "IP.PAT.RESD", "dim": "technology", "name": "每百万人居民专利申请数 (log1p)", "source": "World Bank / WIPO", "transform": "per_million_log1p"},
    {"id": "TX.VAL.TECH.MF.ZS", "dim": "technology", "name": "高科技出口占制成品出口比重 (%)", "source": "World Bank / UN Comtrade", "transform": "linear"},
    {"id": "OWID_SCHOOL", "dim": "education", "name": "15-64岁人口平均受教育年限 (年)", "source": "OWID / Barro-Lee & HDR", "transform": "linear"},
    {"id": "SE.TER.ENRR", "dim": "education", "name": "高等教育总毛入学率 (%)", "source": "World Bank / UNESCO", "transform": "linear"},
    {"id": "SE.XPD.TOTL.GD.ZS", "dim": "education", "name": "公共教育支出占 GDP 比重 (%)", "source": "World Bank / UNESCO", "transform": "linear"},
    {"id": "NE.TRD.GNFS.ZS", "dim": "openness", "name": "商品与服务贸易开放度 (人口规模修正残差)", "source": "World Bank WDI", "transform": "size_adjusted_log1p"},
    {"id": "BX.KLT.DINV.WD.GD.ZS", "dim": "openness", "name": "5年滚动 FDI 净流入中位数 (% GDP)", "source": "World Bank WDI", "transform": "rolling_median_5y_clipped"},
    {"id": "SM.POP.NETM", "dim": "openness", "name": "5年滚动每千人净移民率 (‰)", "source": "World Bank / UN Pop", "transform": "net_migration_5y_clipped"},
    {"id": "OWID_INTL_STU", "dim": "openness", "name": "高等教育国际留学生占比 (%, log1p)", "source": "OWID / UNESCO UIS", "transform": "log1p"},
]

WB_INDICATORS = [
    ("SP.POP.TOTL", ""),
    ("NY.GDP.MKTP.CD", ""),
    ("SP.DYN.TFRT.IN", ""),
    ("SP.POP.65UP.TO.ZS", ""),
    ("SL.TLF.CACT.FE.ZS", ""),
    ("SE.TER.ENRR.FE", ""),
    ("IP.JRN.ARTC.SC", ""),
    ("IT.NET.USER.ZS", ""),
    ("GOV_WGI_GE.EST", "&source=3"),
    ("GOV_WGI_RL.EST", "&source=3"),
    ("GOV_WGI_RQ.EST", "&source=3"),
    ("IC.BUS.NDNS.ZS", ""),
    ("GB.XPD.RSDV.GD.ZS", ""),
    ("IP.PAT.RESD", ""),
    ("TX.VAL.TECH.MF.ZS", ""),
    ("SE.TER.ENRR", ""),
    ("SE.XPD.TOTL.GD.ZS", ""),
    ("NE.TRD.GNFS.ZS", ""),
    ("BX.KLT.DINV.WD.GD.ZS", ""),
    ("SM.POP.NETM", ""),
]

ZH_NAMES: dict[str, str] = {
    "USA": "美国", "CHN": "中国", "JPN": "日本", "DEU": "德国", "GBR": "英国",
    "FRA": "法国", "IND": "印度", "ITA": "意大利", "CAN": "加拿大", "BRA": "巴西",
    "RUS": "俄罗斯", "KOR": "韩国", "AUS": "澳大利亚", "MEX": "墨西哥", "ESP": "西班牙",
    "IDN": "印度尼西亚", "NLD": "荷兰", "TUR": "土耳其", "SAU": "沙特阿拉伯", "CHE": "瑞士",
    "POL": "波兰", "SWE": "瑞典", "BEL": "比利时", "ARG": "阿根廷", "NOR": "挪威",
    "AUT": "奥地利", "IRL": "爱尔兰", "ISR": "以色列", "THA": "泰国", "ARE": "阿联酋",
    "SGP": "新加坡", "VNM": "越南", "MYS": "马来西亚", "PHL": "菲律宾", "BGD": "孟加拉国",
    "ZAF": "南非", "EGY": "埃及", "NGA": "尼日利亚", "DNK": "丹麦", "FIN": "芬兰",
    "CZE": "捷克", "PRT": "葡萄牙", "GRC": "希腊", "ROU": "罗马尼亚", "HUN": "匈牙利",
    "NZL": "新西兰", "CHL": "智利", "COL": "哥伦比亚", "PER": "秘鲁", "PAK": "巴基斯坦",
    "KAZ": "哈萨克斯坦", "UKR": "乌克兰", "QAT": "卡塔尔", "KWT": "科威特", "MAR": "摩洛哥",
    "KEN": "肯尼亚", "ETH": "埃塞俄比亚", "EST": "爱沙尼亚", "LTU": "立陶宛", "LVA": "拉脱维亚",
    "SVK": "斯洛伐克", "SVN": "斯洛文尼亚", "HRV": "克罗地亚", "LUX": "卢森堡", "ISL": "冰岛",
    "HKG": "中国香港", "MAC": "中国澳门", "KHM": "柬埔寨", "LAO": "老挝", "MMR": "缅甸",
    "LKA": "斯里兰卡", "NPL": "尼泊尔", "UZB": "乌兹别克斯坦", "AZE": "阿塞拜疆", "GEO": "格鲁吉亚",
    "SRB": "塞尔维亚", "BGR": "保加利亚", "BLR": "白俄罗斯", "URY": "乌拉圭", "ECU": "厄瓜多尔",
    "CRI": "哥斯达黎加", "PAN": "巴拿马", "DOM": "多米尼加", "GHA": "加纳", "TZA": "坦桑尼亚",
    "DZA": "阿尔及利亚", "TUN": "突尼斯", "JOR": "约旦", "OMN": "阿曼", "BHR": "巴林",
    "IRN": "伊朗", "IRQ": "伊拉克", "PRY": "巴拉圭", "BOL": "玻利维亚", "AGO": "安哥拉",
    "CIV": "科特迪瓦", "SEN": "塞内加尔", "RWA": "卢旺达", "MNG": "蒙古", "ARM": "亚美尼亚",
}

REGION_ZH: dict[str, str] = {
    "EAS": "东亚与太平洋",
    "ECS": "欧洲与中亚",
    "NAC": "北美",
    "LCN": "拉美与加勒比",
    "MEA": "中东与北非",
    "SAS": "南亚",
    "SSF": "撒哈拉以南非洲",
}

FEATURED_ISO3 = {
    "USA", "CHN", "JPN", "DEU", "GBR", "FRA", "KOR", "SGP", "IRL", "CHE",
    "NLD", "SWE", "ISR", "CAN", "AUS", "IND", "VNM", "IDN", "MYS", "THA",
    "POL", "MEX", "BRA", "ARG", "TUR", "SAU", "ARE", "ZAF", "RUS", "EST",
}

PROFILES_PATH = Path(__file__).resolve().parent / "profiles.json"


def load_profiles() -> dict[str, dict[str, Any]]:
    """Load externalized 30-nation qualitative profiles and verify required schema."""
    data = json.loads(PROFILES_PATH.read_text(encoding="utf-8"))
    required = {"group", "archetype", "tag", "summary", "drivers", "blindspot", "watch"}
    missing_iso = sorted(FEATURED_ISO3 - set(data.keys()))
    if missing_iso:
        raise RuntimeError(f"profiles.json missing FEATURED_ISO3 entries: {missing_iso}")
    for iso3, prof in data.items():
        missing_keys = sorted(required - set(prof.keys()))
        if missing_keys:
            raise RuntimeError(f"profiles.json [{iso3}] missing keys: {missing_keys}")
    return data


def http_get_text(url: str, timeout: int = 25, retries: int = 2) -> str:
    """Fetch remote URL via HTTP/2 curl first (with urllib fallback)."""
    curl_bin = shutil.which("curl")
    last_err: Exception | str | None = None
    for attempt in range(retries):
        try:
            if curl_bin:
                proc = subprocess.run(
                    [curl_bin, "-sS", "-L", "-f", "-m", str(timeout), url],
                    capture_output=True,
                )
                if proc.returncode == 0 and proc.stdout:
                    return proc.stdout.decode("utf-8", errors="replace")
                last_err = proc.stderr.decode("utf-8", errors="replace").strip() or f"curl rc={proc.returncode}"
            else:
                req = urllib.request.Request(
                    url,
                    headers={"User-Agent": "curl/8.7.1", "Accept": "*/*"},
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return resp.read().decode("utf-8", errors="replace")
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        if attempt < retries - 1:
            time.sleep(1.5 * (2**attempt))
    raise RuntimeError(f"GET failed for {url}: {last_err}")


def fetch_wb_countries() -> dict[str, dict[str, str]]:
    """Fetch World Bank country registry excluding aggregate regions."""
    url = "https://api.worldbank.org/v2/country?format=json&per_page=400"
    payload = json.loads(http_get_text(url, timeout=20))
    rows = payload[1] if isinstance(payload, list) and len(payload) > 1 else []
    out: dict[str, dict[str, str]] = {}
    for row in rows:
        iso3 = str(row.get("id") or "").strip().upper()
        region = row.get("region") or {}
        region_id = str(region.get("id") or "").strip().upper()
        if len(iso3) != 3 or region_id == "NA" or region.get("value") == "Aggregates":
            continue
        income = (row.get("incomeLevel") or {}).get("id") or ""
        out[iso3] = {
            "iso3": iso3,
            "en": str(row.get("name") or iso3).strip(),
            "zh": ZH_NAMES.get(iso3) or str(row.get("name") or iso3).strip(),
            "region": REGION_ZH.get(region_id, str(region.get("value") or region_id)),
            "region_id": region_id,
            "income": str(income),
        }
    return out


def fetch_wb_indicator(code: str, extra_query: str = "") -> tuple[str, dict[str, dict[int, float]]]:
    """Fetch full multi-country World Bank series across 2000..2025."""
    out: dict[str, dict[int, float]] = {}
    page = 1
    total_pages = 1
    while page <= total_pages:
        url = (
            f"https://api.worldbank.org/v2/country/all/indicator/{urllib.parse.quote(code)}"
            f"?date={RAW_START_YEAR}:{RAW_END_YEAR}&format=json&per_page=10000&page={page}{extra_query}"
        )
        payload = json.loads(http_get_text(url, timeout=28))
        if not isinstance(payload, list) or len(payload) < 2:
            break
        meta = payload[0] or {}
        total_pages = int(meta.get("pages") or 1)
        for row in payload[1] or []:
            iso3 = str(row.get("countryiso3code") or "").strip().upper()
            val = row.get("value")
            year_s = str(row.get("date") or "").strip()
            if len(iso3) != 3 or val is None or not year_s.isdigit():
                continue
            yr = int(year_s)
            if yr < RAW_START_YEAR or yr > RAW_END_YEAR:
                continue
            try:
                fval = float(val)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(fval):
                continue
            out.setdefault(iso3, {})[yr] = fval
        page += 1
    return code, out


def fetch_oec_eci() -> dict[str, dict[int, float]]:
    """Fetch OEC HS92 Economic Complexity Index (1995..2024)."""
    url = "https://api-v2.oec.world/tesseract/data.jsonrecords?cube=complexity_eci_a_hs92_hs4&drilldowns=Country,Year&measures=ECI"
    payload = json.loads(http_get_text(url, timeout=25))
    rows = payload.get("data") or []
    out: dict[str, dict[int, float]] = {}
    for row in rows:
        cid = str(row.get("Country ID") or "").strip()
        yr = row.get("Year")
        eci = row.get("ECI")
        if len(cid) < 3 or yr is None or eci is None:
            continue
        iso3 = cid[-3:].upper()
        try:
            yr_i = int(yr)
            eci_f = float(eci)
        except (TypeError, ValueError):
            continue
        if RAW_START_YEAR - 5 <= yr_i <= RAW_END_YEAR and math.isfinite(eci_f):
            out.setdefault(iso3, {})[yr_i] = eci_f
    return out


def fetch_owid_schooling() -> dict[str, dict[int, float]]:
    """Fetch OWID Mean Years of Schooling CSV and linearly interpolate + LOCF across 2000..2025."""
    url = "https://ourworldindata.org/grapher/mean-years-of-schooling.csv?v=1&csvType=full&useColumnShortNames=true"
    raw_csv = http_get_text(url, timeout=25)
    reader = csv.reader(io.StringIO(raw_csv))
    header = next(reader, None)
    if not header or len(header) < 4:
        raise RuntimeError("Unexpected OWID schooling CSV header")

    by_iso: dict[str, dict[int, float]] = {}
    for row in reader:
        if len(row) < 4:
            continue
        iso3 = row[1].strip().upper()
        yr_s = row[2].strip()
        val_s = row[3].strip()
        if len(iso3) != 3 or not yr_s.isdigit() or not val_s:
            continue
        try:
            yr = int(yr_s)
            val = float(val_s)
        except ValueError:
            continue
        if 1990 <= yr <= RAW_END_YEAR and math.isfinite(val):
            by_iso.setdefault(iso3, {})[yr] = val

    interpolated: dict[str, dict[int, float]] = {}
    for iso3, pts in by_iso.items():
        if not pts:
            continue
        ks = sorted(pts.keys())
        ymap: dict[int, float] = {}
        for y in range(RAW_START_YEAR, RAW_END_YEAR + 1):
            if y in pts:
                ymap[y] = pts[y]
                continue
            pos = bisect.bisect_right(ks, y)
            if pos == 0:
                continue
            y0 = ks[pos - 1]
            v0 = pts[y0]
            if pos < len(ks):
                y1 = ks[pos]
                v1 = pts[y1]
                frac = (y - y0) / (y1 - y0)
                ymap[y] = v0 + (v1 - v0) * frac
            elif y - y0 <= 6:
                ymap[y] = v0
        if ymap:
            interpolated[iso3] = ymap
    return interpolated


def fetch_owid_annual_csv(url: str, min_year: int = 1998) -> dict[str, dict[int, float]]:
    """Fetch generic OWID grapher CSV (entity,code,year,value) into {iso3: {year: float}}."""
    raw_csv = http_get_text(url, timeout=25)
    reader = csv.reader(io.StringIO(raw_csv))
    header = next(reader, None)
    if not header or len(header) < 4:
        raise RuntimeError(f"Unexpected OWID CSV header from {url}")
    out: dict[str, dict[int, float]] = {}
    for row in reader:
        if len(row) < 4:
            continue
        iso3 = row[1].strip().upper()
        yr_s = row[2].strip()
        val_s = row[3].strip()
        if len(iso3) != 3 or not yr_s.isdigit() or not val_s:
            continue
        try:
            yr = int(yr_s)
            val = float(val_s)
        except ValueError:
            continue
        if min_year <= yr <= RAW_END_YEAR and math.isfinite(val):
            out.setdefault(iso3, {})[yr] = val
    return out


def fetch_owid_intl_students() -> dict[str, dict[int, float]]:
    return fetch_owid_annual_csv(
        "https://ourworldindata.org/grapher/share-of-students-from-abroad.csv?v=1&csvType=full&useColumnShortNames=true"
    )


def fetch_owid_pisa_math() -> dict[str, dict[int, float]]:
    return fetch_owid_annual_csv(
        "https://ourworldindata.org/grapher/pisa-test-score-mean-performance-on-the-mathematics-scale.csv?v=1&csvType=full&useColumnShortNames=true"
    )


def fetch_owid_pisa_read() -> dict[str, dict[int, float]]:
    return fetch_owid_annual_csv(
        "https://ourworldindata.org/grapher/pisa-test-score-mean-performance-on-the-reading-scale.csv?v=1&csvType=full&useColumnShortNames=true"
    )


def clip(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def build_transformed_series(
    countries: dict[str, dict[str, str]],
    raw_wb: dict[str, dict[str, dict[int, float]]],
    eci_map: dict[str, dict[int, float]],
    school_map: dict[str, dict[int, float]],
    intl_stu_map: dict[str, dict[int, float]],
) -> tuple[dict[str, dict[str, dict[int, float]]], dict[str, tuple[float, float]]]:
    """Compute annual transformed values (with bounded LOCF) and latest scale metadata."""
    pop_map = raw_wb["SP.POP.TOTL"]
    gdp_map = raw_wb["NY.GDP.MKTP.CD"]

    def locf_value(src: dict[str, dict[int, float]], iso3: str, year: int, max_lag: int = 5) -> float | None:
        ymap = src.get(iso3)
        if not ymap:
            return None
        for lag in range(max_lag + 1):
            v = ymap.get(year - lag)
            if v is not None:
                return v
        return None

    scale_meta: dict[str, tuple[float, float]] = {}
    for iso3 in countries:
        pop = locf_value(pop_map, iso3, 2024, max_lag=6) or 0.0
        gdp = locf_value(gdp_map, iso3, 2024, max_lag=6) or 0.0
        scale_meta[iso3] = (pop, gdp)

    all_raw: dict[str, dict[str, dict[int, float]]] = dict(raw_wb)
    all_raw["OEC_ECI"] = eci_map
    all_raw["OWID_SCHOOL"] = school_map
    all_raw["OWID_INTL_STU"] = intl_stu_map

    transformed: dict[str, dict[str, dict[int, float]]] = {}
    for meta in INDICATORS_META:
        ind_id = meta["id"]
        tmode = meta["transform"]
        src = all_raw.get(ind_id, {})
        ind_out: dict[str, dict[int, float]] = {}

        ols_a, ols_b = 0.0, 0.0
        if tmode == "size_adjusted_log1p":
            ols_pts: list[tuple[float, float]] = []
            for iso3 in countries:
                if scale_meta[iso3][0] < 1_000_000:
                    continue
                for y in YEARS:
                    v = locf_value(src, iso3, y, max_lag=5)
                    pop = locf_value(pop_map, iso3, y, max_lag=5)
                    if v is not None and v > 0 and pop is not None and pop >= 1_000_000:
                        ols_pts.append((math.log(pop / 1_000_000.0), math.log1p(v)))
            if len(ols_pts) >= 20:
                mx = sum(p[0] for p in ols_pts) / len(ols_pts)
                my = sum(p[1] for p in ols_pts) / len(ols_pts)
                denom = sum((p[0] - mx) ** 2 for p in ols_pts)
                ols_b = sum((p[0] - mx) * (p[1] - my) for p in ols_pts) / denom if denom > 0 else 0.0
                ols_a = my - ols_b * mx
                print(
                    f"      OLS size-adj {ind_id}: log1p(x) = {ols_a:.3f} + ({ols_b:.3f}) * log(pop_m) (n={len(ols_pts)})",
                    flush=True,
                )

        for iso3 in countries:
            ymap_out: dict[int, float] = {}
            for y in YEARS:
                if tmode == "linear":
                    v = locf_value(src, iso3, y, max_lag=5)
                    if v is not None:
                        ymap_out[y] = v
                elif tmode == "log1p":
                    v = locf_value(src, iso3, y, max_lag=5)
                    if v is not None and v >= 0:
                        ymap_out[y] = math.log1p(v)
                elif tmode == "size_adjusted_log1p":
                    v = locf_value(src, iso3, y, max_lag=5)
                    pop = locf_value(pop_map, iso3, y, max_lag=5)
                    if v is not None and v > 0 and pop is not None and pop > 0:
                        pop_m = max(0.3, pop / 1_000_000.0)
                        ymap_out[y] = math.log1p(v) - (ols_a + ols_b * math.log(pop_m))
                elif tmode == "per_million_log1p":
                    v = locf_value(src, iso3, y, max_lag=5)
                    pop = locf_value(pop_map, iso3, y, max_lag=5)
                    if v is not None and pop is not None and pop > 0 and v >= 0:
                        per_m = v / (pop / 1_000_000.0)
                        ymap_out[y] = math.log1p(per_m)
                elif tmode == "rolling_median_5y_clipped":
                    raw_ym = src.get(iso3) or {}
                    vals = [raw_ym[yy] for yy in range(y - 4, y + 1) if yy in raw_ym]
                    if vals:
                        ymap_out[y] = clip(statistics.median(vals), -2.0, 15.0)
                elif tmode == "net_migration_5y_clipped":
                    raw_ym = src.get(iso3) or {}
                    rates: list[float] = []
                    for yy in range(y - 4, y + 1):
                        if yy in raw_ym:
                            pop = locf_value(pop_map, iso3, yy, max_lag=5)
                            if pop and pop > 0:
                                rates.append((raw_ym[yy] / pop) * 1000.0)
                    if rates:
                        ymap_out[y] = clip(statistics.mean(rates), -10.0, 15.0)
            if ymap_out:
                ind_out[iso3] = ymap_out
        transformed[ind_id] = ind_out

    return transformed, scale_meta


def quantile_sorted(sorted_vals: list[float], q: float) -> float:
    n = len(sorted_vals)
    if n == 1:
        return sorted_vals[0]
    pos = clip(q, 0.0, 1.0) * (n - 1)
    lo = int(math.floor(pos))
    hi = min(n - 1, lo + 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def standardize_pooled(
    transformed: dict[str, dict[str, dict[int, float]]],
    scale_meta: dict[str, tuple[float, float]],
) -> dict[str, dict[str, dict[int, float]]]:
    """Pool (iso3, year in 2005..2024) for economies >=1M pop, P02/P98 Winsorize -> [5, 100]."""
    eligible_pool_isos = {iso3 for iso3, (pop, _) in scale_meta.items() if pop >= 1_000_000}
    scores: dict[str, dict[str, dict[int, float]]] = {}

    for meta in INDICATORS_META:
        ind_id = meta["id"]
        ind_data = transformed[ind_id]
        pool_vals: list[float] = []
        for iso3 in eligible_pool_isos:
            for v in (ind_data.get(iso3) or {}).values():
                pool_vals.append(v)
        if len(pool_vals) < 10:
            pool_vals = [v for ym in ind_data.values() for v in ym.values()]
        pool_vals.sort()
        if not pool_vals:
            scores[ind_id] = {}
            continue

        p02 = quantile_sorted(pool_vals, 0.02)
        p98 = quantile_sorted(pool_vals, 0.98)
        wins_pool = [clip(v, p02, p98) for v in pool_vals]
        wins_pool.sort()
        n = len(wins_pool)

        ind_scores: dict[str, dict[int, float]] = {}
        for iso3, ymap in ind_data.items():
            sc_map: dict[int, float] = {}
            for y, val in ymap.items():
                wval = clip(val, p02, p98)
                rank_hi = bisect.bisect_right(wins_pool, wval)
                rank_lo = bisect.bisect_left(wins_pool, wval)
                pct = ((rank_lo + rank_hi) * 0.5) / n
                sc_map[y] = round(5.0 + 95.0 * pct, 2)
            ind_scores[iso3] = sc_map
        scores[ind_id] = ind_scores

    return scores


def build_country_records(
    countries: dict[str, dict[str, str]],
    raw_wb: dict[str, dict[str, dict[int, float]]],
    eci_map: dict[str, dict[int, float]],
    school_map: dict[str, dict[int, float]],
    intl_stu_map: dict[str, dict[int, float]],
    pisa_math_map: dict[str, dict[int, float]],
    pisa_read_map: dict[str, dict[int, float]],
    transformed: dict[str, dict[str, dict[int, float]]],
    ind_scores: dict[str, dict[str, dict[int, float]]],
    scale_meta: dict[str, tuple[float, float]],
    profiles: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    dim_ids = [d["id"] for d in DIMENSIONS]
    dim_to_inds: dict[str, list[str]] = {d_id: [] for d_id in dim_ids}
    for m in INDICATORS_META:
        dim_to_inds[m["dim"]].append(m["id"])

    def latest_raw(src: dict[str, dict[int, float]], iso3: str, target_y: int = 2024, max_lag: int = 5) -> float | None:
        ymap = src.get(iso3)
        if not ymap:
            return None
        for lag in range(max_lag + 1):
            v = ymap.get(target_y - lag)
            if v is not None:
                return v
        return None

    out_countries: list[dict[str, Any]] = []
    for iso3, cinfo in countries.items():
        pop, gdp = scale_meta.get(iso3, (0.0, 0.0))
        if pop < 300_000 and iso3 not in FEATURED_ISO3:
            continue

        # Compute raw per-(year, dim) score
        dim_series: dict[str, dict[int, float]] = {d_id: {} for d_id in dim_ids}
        for d_id in dim_ids:
            for y in YEARS:
                vals = [
                    ind_scores[ind_id][iso3][y]
                    for ind_id in dim_to_inds[d_id]
                    if iso3 in ind_scores[ind_id] and y in ind_scores[ind_id][iso3]
                ]
                if vals:
                    dim_series[d_id][y] = round(statistics.mean(vals), 1)

        # Require all 5 dimensions present at 2024 (latest year)
        if any(YEARS[-1] not in dim_series[d_id] for d_id in dim_ids):
            continue

        # Smooth missing earlier years within dimension using nearest neighbor (up to 6y)
        series_rows: list[list[float]] = []
        valid_timeline = True
        for y in YEARS:
            row_vals: list[float] = []
            for d_id in dim_ids:
                v = dim_series[d_id].get(y)
                if v is None:
                    # Prefer backward fill, then nearest forward fill (wider window for featured set)
                    max_fill = 11 if iso3 in FEATURED_ISO3 else 7
                    cand = None
                    for dist in range(1, max_fill):
                        if (y - dist) in dim_series[d_id]:
                            cand = dim_series[d_id][y - dist]
                            break
                        if (y + dist) in dim_series[d_id]:
                            cand = dim_series[d_id][y + dist]
                            break
                    v = cand
                if v is None:
                    valid_timeline = False
                    break
                row_vals.append(round(v, 1))
            if not valid_timeline:
                break
            series_rows.append(row_vals)

        if not valid_timeline or len(series_rows) != len(YEARS):
            continue

        cov = sum(
            1
            for m in INDICATORS_META
            if iso3 in ind_scores[m["id"]] and YEARS[-1] in ind_scores[m["id"]][iso3]
        )
        if cov < 11 and iso3 not in FEATURED_ISO3:
            continue

        # Key raw hard indicators snapshot for PK diagnostic cards & Phase 3 calibration/risk layer
        pat_raw = latest_raw(raw_wb["IP.PAT.RESD"], iso3)
        art_raw = latest_raw(raw_wb["IP.JRN.ARTC.SC"], iso3)
        pop_m = pop / 1_000_000.0 if pop > 0 else 0.0
        fdi_t = latest_raw(transformed["BX.KLT.DINV.WD.GD.ZS"], iso3, max_lag=0)
        mig_t = latest_raw(transformed["SM.POP.NETM"], iso3, max_lag=0)
        intl_stu_val = latest_raw(intl_stu_map, iso3, target_y=2024, max_lag=6)
        tfr_val = latest_raw(raw_wb["SP.DYN.TFRT.IN"], iso3, target_y=2024, max_lag=4)
        age65_val = latest_raw(raw_wb["SP.POP.65UP.TO.ZS"], iso3, target_y=2024, max_lag=4)

        demo_flag: str | None = None
        if tfr_val is not None or age65_val is not None:
            if (tfr_val is not None and tfr_val < 1.30) or (age65_val is not None and age65_val >= 21.0):
                demo_flag = "red"
            elif (tfr_val is not None and tfr_val < 1.80) or (age65_val is not None and age65_val >= 14.0):
                demo_flag = "amber"
            else:
                demo_flag = "green"

        pisa_avg: int | None = None
        pisa_yr: int | None = None
        pm_y = pisa_math_map.get(iso3) or {}
        pr_y = pisa_read_map.get(iso3) or {}
        for py in range(2024, 2014, -1):
            vals_p = [v for v in (pm_y.get(py), pr_y.get(py)) if v is not None]
            if vals_p:
                pisa_avg = int(round(statistics.mean(vals_p)))
                pisa_yr = py
                break

        raw_snapshot: dict[str, Any] = {
            "eci": _r(latest_raw(eci_map, iso3), 2),
            "rd": _r(latest_raw(raw_wb["GB.XPD.RSDV.GD.ZS"], iso3), 2),
            "pat_pm": _r(pat_raw / pop_m, 1) if (pat_raw is not None and pop_m > 0) else None,
            "wgi_ge": _r(latest_raw(raw_wb["GOV_WGI_GE.EST"], iso3), 2),
            "wgi_rl": _r(latest_raw(raw_wb["GOV_WGI_RL.EST"], iso3), 2),
            "school": _r(latest_raw(school_map, iso3), 1),
            "ter": _r(latest_raw(raw_wb["SE.TER.ENRR"], iso3), 1),
            "fdi_5y": _r(fdi_t, 2),
            "mig_5y": _r(mig_t, 2),
            "trade": _r(latest_raw(raw_wb["NE.TRD.GNFS.ZS"], iso3), 1),
            "fem_lfp": _r(latest_raw(raw_wb["SL.TLF.CACT.FE.ZS"], iso3), 1),
            "art_pm": _r(art_raw / pop_m, 1) if (art_raw is not None and pop_m > 0) else None,
            "intl_stu": _r(intl_stu_val, 1),
            "pisa": pisa_avg,
            "pisa_yr": pisa_yr,
            "tfr": _r(tfr_val, 2),
            "age65": _r(age65_val, 1),
            "demo_flag": demo_flag,
        }

        is_featured = iso3 in FEATURED_ISO3
        is_major = is_featured or pop >= 10_000_000 or gdp >= 100_000_000_000
        rec: dict[str, Any] = {
            "iso3": iso3,
            "zh": cinfo["zh"],
            "en": cinfo["en"],
            "region": cinfo["region"],
            "income": cinfo["income"],
            "pop_m": round(pop_m, 2),
            "gdp_b": round(gdp / 1_000_000_000.0, 1) if gdp > 0 else 0.0,
            "major": is_major,
            "featured": is_featured,
            "cov": cov,
            "series": series_rows,
            "raw": raw_snapshot,
        }
        if iso3 in profiles:
            rec["profile"] = profiles[iso3]
        out_countries.append(rec)

    # Sort descending by default equal-weight geometric 2024 score
    out_countries.sort(key=lambda c: _geo_mean(c["series"][-1]), reverse=True)
    return out_countries


def _r(val: float | None, digits: int) -> float | None:
    return round(val, digits) if val is not None and math.isfinite(val) else None


def _geo_mean(vals: list[float]) -> float:
    return math.exp(sum(math.log(max(5.0, v)) for v in vals) / len(vals))


def main() -> int:
    parser = argparse.ArgumentParser(description="Build nations 5D JSON dataset from live World Bank / OEC / OWID feeds.")
    parser.add_argument("--out", type=str, default="", help="Optional single JSON output path instead of default labs/ and public/labs/.")
    args = parser.parse_args()

    t0 = time.monotonic()
    print("[1/4] Fetching World Bank country registry...", flush=True)
    countries = fetch_wb_countries()
    print(f"      Loaded {len(countries)} sovereign/territory entries.", flush=True)

    print("[2/4] Fetching 20 World Bank + OEC ECI + 4 OWID feeds concurrently...", flush=True)
    raw_wb: dict[str, dict[str, dict[int, float]]] = {}
    eci_map: dict[str, dict[int, float]] = {}
    school_map: dict[str, dict[int, float]] = {}
    intl_stu_map: dict[str, dict[int, float]] = {}
    pisa_math_map: dict[str, dict[int, float]] = {}
    pisa_read_map: dict[str, dict[int, float]] = {}

    with ThreadPoolExecutor(max_workers=6) as pool:
        futs: dict[Any, str] = {}
        for code, extra in WB_INDICATORS:
            futs[pool.submit(fetch_wb_indicator, code, extra)] = f"WB:{code}"
        futs[pool.submit(fetch_oec_eci)] = "OEC:ECI"
        futs[pool.submit(fetch_owid_schooling)] = "OWID:SCHOOL"
        futs[pool.submit(fetch_owid_intl_students)] = "OWID:INTL_STU"
        futs[pool.submit(fetch_owid_pisa_math)] = "OWID:PISA_MATH"
        futs[pool.submit(fetch_owid_pisa_read)] = "OWID:PISA_READ"

        for fut in as_completed(futs):
            label = futs[fut]
            res = fut.result()
            if label == "OEC:ECI":
                eci_map = res
                print(f"      [OK] {label:24s} countries={len(eci_map)}", flush=True)
            elif label == "OWID:SCHOOL":
                school_map = res
                print(f"      [OK] {label:24s} countries={len(school_map)}", flush=True)
            elif label == "OWID:INTL_STU":
                intl_stu_map = res
                print(f"      [OK] {label:24s} countries={len(intl_stu_map)}", flush=True)
            elif label == "OWID:PISA_MATH":
                pisa_math_map = res
                print(f"      [OK] {label:24s} countries={len(pisa_math_map)}", flush=True)
            elif label == "OWID:PISA_READ":
                pisa_read_map = res
                print(f"      [OK] {label:24s} countries={len(pisa_read_map)}", flush=True)
            else:
                code, dmap = res
                raw_wb[code] = dmap
                print(f"      [OK] {label:24s} countries={len(dmap)}", flush=True)

    print("[3/4] Applying pooled global standardization (2005-2024, P02/P98 -> [5, 100])...", flush=True)
    profiles = load_profiles()
    transformed, scale_meta = build_transformed_series(countries, raw_wb, eci_map, school_map, intl_stu_map)
    ind_scores = standardize_pooled(transformed, scale_meta)
    records = build_country_records(
        countries,
        raw_wb,
        eci_map,
        school_map,
        intl_stu_map,
        pisa_math_map,
        pisa_read_map,
        transformed,
        ind_scores,
        scale_meta,
        profiles,
    )

    payload = {
        "version": 1,
        "updated_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds"),
        "years": YEARS,
        "dimensions": DIMENSIONS,
        "indicators": INDICATORS_META,
        "countries": records,
    }

    serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    out_paths = [Path(args.out)] if args.out else DEFAULT_OUT_PATHS
    for p in out_paths:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(serialized, encoding="utf-8")
        print(f"[4/4] Wrote {p} ({len(serialized) / 1024:.1f} KB, {len(records)} economies)", flush=True)

    print("\n--- Anchor Economies Sanity Check (2024 vs 2014 / 2005) ---", flush=True)
    dim_names = [d["short"] for d in DIMENSIONS]
    by_iso = {c["iso3"]: c for c in records}
    anchors = ["SGP", "CHE", "USA", "DEU", "KOR", "JPN", "IRL", "CHN", "POL", "EST", "VNM", "IND", "TUR", "BRA", "ARG"]
    print(f"{'ISO3':4s} {'国家':8s} {'综合(2024)':>10s} {'10YΔ':>7s} {'20YΔ':>7s} | {'活力':>5s} {'制度':>5s} {'科技':>5s} {'教育':>5s} {'开放':>5s} | {'PISA':>4s} {'留学%':>5s} {'TFR':>4s} {'65+%':>5s} {'风险':>5s}")
    for idx, iso in enumerate(anchors, 1):
        c = by_iso.get(iso)
        if not c:
            print(f"{iso:4s} MISSING")
            continue
        s24 = c["series"][-1]
        s14 = c["series"][YEARS.index(2014)]
        s05 = c["series"][0]
        g24, g14, g05 = _geo_mean(s24), _geo_mean(s14), _geo_mean(s05)
        raw = c["raw"]
        pisa_s = str(raw["pisa"]) if raw.get("pisa") is not None else "—"
        stu_s = f"{raw['intl_stu']:.1f}" if raw.get("intl_stu") is not None else "—"
        tfr_s = f"{raw['tfr']:.2f}" if raw.get("tfr") is not None else "—"
        a65_s = f"{raw['age65']:.1f}" if raw.get("age65") is not None else "—"
        dflg = raw.get("demo_flag") or "—"
        print(
            f"{iso:4s} {c['zh']:8s} {g24:10.1f} {g24-g14:+7.1f} {g24-g05:+7.1f} | "
            f"{s24[0]:5.1f} {s24[1]:5.1f} {s24[2]:5.1f} {s24[3]:5.1f} {s24[4]:5.1f} | "
            f"{pisa_s:>4s} {stu_s:>5s} {tfr_s:>4s} {a65_s:>5s} {dflg:>5s}"
        )

    print(f"\nCompleted in {time.monotonic() - t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
