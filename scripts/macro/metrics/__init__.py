"""Metric registry for bin0sky Macro Signal Monitor."""

from . import (
    cre_delinquency,
    dow_gold,
    erp_csi300,
    erp_sp500,
    fiscal_interest_ratio,
    hy_credit_spread,
    liquidity_spread,
    yield_curve_10y2y,
)

METRIC_MODULES = [
    dow_gold,
    erp_sp500,
    erp_csi300,
    liquidity_spread,
    hy_credit_spread,
    yield_curve_10y2y,
    fiscal_interest_ratio,
    cre_delinquency,
]
