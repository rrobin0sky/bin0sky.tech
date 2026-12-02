# Macro Signal Monitor Collector

Zero-dependency Python 3 collector powering `bin0sky.tech/labs/macro_monitor.html`.

## Local Dry Run

```bash
python3 scripts/macro/sync.py --out /tmp/macro_preview.json
```

## Push / Backfill to Production

```bash
export MACRO_INGEST_TOKEN="<your-token>"
# Daily incremental update (last 45 days + full dashboard snapshot)
python3 scripts/macro/sync.py --push

# Full 10-year historical backfill to Cloudflare D1 + snapshot
python3 scripts/macro/sync.py --backfill --push
```

## Adding a New Metric

1. Create `scripts/macro/metrics/<new_metric>.py` defining `CONFIG` (id, name, category, formula, unit, decimals, zones, guide) and `collect(context, backfill=False)`.
2. Register the module in `METRIC_MODULES` inside `scripts/macro/metrics/__init__.py`.
3. Run `python3 scripts/macro/sync.py --backfill --push` (or trigger the GitHub Actions workflow). The frontend table, drawer, thresholds, and chart render automatically from the schema.
