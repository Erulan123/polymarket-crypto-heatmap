-- Reference: the 7 tracked coins.
CREATE TABLE coins (
    id     TEXT PRIMARY KEY,   -- CoinGecko id, e.g. "bitcoin"
    name   TEXT NOT NULL,
    symbol TEXT NOT NULL
);

-- Pure grouping table, no numeric or date columns. series.volume doesn't
-- reconstruct from summing its events' volumes (it's more like a live
-- snapshot), so it's not stored here - use markets/market_snapshot for totals.
CREATE TABLE series (
    id                 TEXT PRIMARY KEY,
    coin_id            TEXT NOT NULL REFERENCES coins(id),
    ticker             TEXT,
    slug               TEXT,
    title              TEXT,
    subtitle           TEXT,
    series_type        TEXT,
    recurrence_raw     TEXT,   -- Polymarket's own field, unreliable alone
    interval_from_slug TEXT,   -- real cadence, parsed from the series slug (e.g. "5m", "daily")
    cg_asset_name      TEXT,
    pyth_token_id      TEXT
);
CREATE INDEX idx_series_coin ON series (coin_id);

-- Also a pure grouping table, same reasoning as series.
CREATE TABLE events (
    id          TEXT PRIMARY KEY,
    coin_id     TEXT NOT NULL REFERENCES coins(id),
    series_id   TEXT REFERENCES series(id),   -- nullable, ~6.8% of events have no series
    ticker      TEXT,
    slug        TEXT,
    title       TEXT,
    description TEXT
);
CREATE INDEX idx_events_coin ON events (coin_id);
CREATE INDEX idx_events_series ON events (series_id);

-- Identity only - everything that changes over time lives in market_snapshot.
CREATE TABLE markets (
    id               TEXT PRIMARY KEY,
    coin_id          TEXT NOT NULL REFERENCES coins(id),
    event_id         TEXT REFERENCES events(id),
    slug             TEXT,
    question         TEXT,
    fee_type         TEXT,
    group_item_title TEXT,
    outcomes         TEXT,     -- JSON-string as fetched, e.g. '["Yes","No"]'
    created_at       TIMESTAMPTZ,
    start_date       TIMESTAMPTZ,
    end_date         TIMESTAMPTZ
);
CREATE INDEX idx_markets_coin ON markets (coin_id);
CREATE INDEX idx_markets_event ON markets (event_id);

-- One row per market per time it was fetched. coin_activity aggregates from
-- this; per-market analyses read it directly instead of local JSONL files.
CREATE TABLE market_snapshot (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    market_id        TEXT NOT NULL REFERENCES markets(id),
    updated_at       TIMESTAMPTZ NOT NULL,   -- Polymarket's own updatedAt (not our poll time)
    volume_num       NUMERIC,
    liquidity_num    NUMERIC,
    volume_24hr      NUMERIC,
    last_trade_price NUMERIC,
    best_bid         NUMERIC,
    best_ask         NUMERIC,
    spread           NUMERIC,
    closed           BOOLEAN,
    closed_time      TIMESTAMPTZ,
    outcome_prices   TEXT       -- JSON-string as fetched; near-final once closed=true
);
CREATE UNIQUE INDEX idx_market_snapshot_dedup ON market_snapshot (market_id, updated_at);

-- Latest snapshot per market, precomputed. The dashboard's LATEST_SNAPSHOT_CTE
-- (dashboard/common.py) used to run this same DISTINCT ON live against the
-- whole market_snapshot table on every query - fine at first, but 20-40s per
-- query once the table passed ~1M rows. Refreshed once per pipeline run
-- (scripts/04_sql_transform.py's refresh_latest_snapshot()), so it's never
-- more than one run stale. The unique index is required for
-- REFRESH MATERIALIZED VIEW CONCURRENTLY to not lock out readers mid-refresh.
CREATE MATERIALIZED VIEW latest_snapshot_mv AS
SELECT DISTINCT ON (market_id) market_id, volume_num, liquidity_num, closed,
       best_bid, best_ask, last_trade_price
FROM market_snapshot
ORDER BY market_id, updated_at DESC;
CREATE UNIQUE INDEX idx_latest_snapshot_mv_market ON latest_snapshot_mv (market_id);

-- Pre-aggregated fact table the dashboard reads from. Populated by a SQL
-- view/aggregation step on top of market_snapshot, not by 04_sql_transform.py.
CREATE TABLE coin_activity (
    id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    coin_id             TEXT NOT NULL REFERENCES coins(id),
    bucket_start        TIMESTAMPTZ NOT NULL,
    bucket_granularity  TEXT NOT NULL,   -- 'hour' / 'day'
    total_volume        NUMERIC,
    total_volume_24hr   NUMERIC,
    active_market_count INT,
    new_market_count    INT
);
CREATE UNIQUE INDEX idx_coin_activity_bucket ON coin_activity (coin_id, bucket_granularity, bucket_start);

-- Durable "what to fetch next" pointer for 02_update_fetch.py, readable
-- from GitHub Actions runner. Insert-only - a row is only
-- written once a fetch -> filter -> transform cycle fully completes, so a
-- crash never advances the cutoff past ground that wasn't actually loaded.
-- Both statuses share one row since there's exactly one current cutoff pair,
-- not a history fragmented across separate open/closed rows.
--
-- Written by two paths: 04_sql_transform.py (standalone or --target local)
-- refreshes both columns every run from data/states/filtered_files_state.jsonl;
-- scripts/05_run_pipeline.py --target remote carries forward whichever
-- status it didn't touch this run.
CREATE TABLE db_state (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    open_cutoff   TIMESTAMPTZ NOT NULL,
    closed_cutoff TIMESTAMPTZ NOT NULL,
    recorded_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 04_sql_transform.py's own load-progress log, living inside whichever
-- database DATABASE_URL points at - each database only reads/writes its own
-- rows, so switching targets can't desync it. Insert-only, one row per run,
-- written only after that run's upserts commit (a row's existence already
-- means success - no separate status column needed).
--
-- 'source' distinguishes what lines_start/lines_end mean, not environments:
--   'local'  - a real, resumable position in the shared, growing
--              filtered_crypto_markets.jsonl. Next run's start line =
--              MAX(lines_end) WHERE source = 'local'.
--   'remote' - a one-shot scratch fetch with no file to resume through -
--              these just describe that run's own delta size, kept for
--              history, never consulted for resuming.
CREATE TABLE transform_runs (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source           TEXT NOT NULL,   -- 'local' / 'remote'
    run_started_at   TIMESTAMPTZ NOT NULL,
    run_finished_at  TIMESTAMPTZ NOT NULL,
    lines_start      BIGINT,
    lines_end        BIGINT,
    markets_upserted INT
);
CREATE INDEX idx_transform_runs_source ON transform_runs (source, id DESC);

-- CoinGecko price/market-cap/volume history 
CREATE TABLE coin_prices (
    coin_id        TEXT NOT NULL REFERENCES coins(id),
    ts             TIMESTAMPTZ NOT NULL,
    granularity    TEXT NOT NULL,   -- '5min' / 'hourly' / 'daily'
    price_usd      NUMERIC,
    market_cap_usd NUMERIC,
    volume_usd     NUMERIC,
    PRIMARY KEY (coin_id, ts)
);
CREATE INDEX idx_coin_prices_coin ON coin_prices (coin_id, ts DESC);