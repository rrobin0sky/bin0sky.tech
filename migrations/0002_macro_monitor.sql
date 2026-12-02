-- Migration: 0002_macro_monitor.sql
-- Purpose: Store historical macro indicator time series and latest computed dashboard snapshots.

CREATE TABLE IF NOT EXISTS macro_metric_points (
  metric_id TEXT NOT NULL,
  date TEXT NOT NULL,
  value REAL NOT NULL,
  meta_json TEXT NOT NULL DEFAULT '{}',
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (metric_id, date)
);

CREATE TABLE IF NOT EXISTS macro_snapshots (
  key TEXT PRIMARY KEY,
  payload_json TEXT NOT NULL,
  updated_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_macro_points_metric_date ON macro_metric_points(metric_id, date DESC);
