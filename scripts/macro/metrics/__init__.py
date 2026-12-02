"""Metric registry for bin0sky Macro Signal Monitor."""

from . import dow_gold, erp_csi300, erp_sp500

METRIC_MODULES = [
    dow_gold,
    erp_sp500,
    erp_csi300,
]
