-- Dimension table: one row per market, relatively static metadata
CREATE TABLE markets (
    condition_id   TEXT PRIMARY KEY,       -- Gamma API conditionId
    question       TEXT NOT NULL,
    slug           TEXT,
    clob_token_ids TEXT,                   -- JSON string, e.g. '["123...", "456..."]'
    coin_symbol    TEXT,                   -- which coin this market is about (set by the filter/tagging step)
    end_date       TIMESTAMPTZ,            -- resolution date
    closed         BOOLEAN DEFAULT FALSE,
    first_seen_at  TIMESTAMPTZ NOT NULL,   -- when the pipeline first saw it
    last_seen_at   TIMESTAMPTZ NOT NULL    -- when metadata was last refreshed
);

-- Append-only: one row per (market, point in time) - only inserted when values changed
CREATE TABLE market_snapshots (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    condition_id TEXT NOT NULL REFERENCES markets(condition_id),
    snapshot_at  TIMESTAMPTZ NOT NULL,
    volume       NUMERIC,
    volume_24hr  NUMERIC,
    liquidity    NUMERIC,
    price_yes    NUMERIC                    -- implied probability at this point in time
);
CREATE INDEX idx_market_snapshots_lookup ON market_snapshots (condition_id, snapshot_at);

-- Append-only: actual bids, from Data API /trades. No natural unique id in the
-- API response (confirmed empirically), so this uses a generated surrogate key.
CREATE TABLE trades (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    condition_id TEXT NOT NULL REFERENCES markets(condition_id),
    side         TEXT,                      -- BUY / SELL
    size         NUMERIC,
    price        NUMERIC,
    outcome      TEXT,
    trader       TEXT,                      -- proxyWallet
    traded_at    TIMESTAMPTZ NOT NULL
);
CREATE INDEX idx_trades_lookup ON trades (condition_id, traded_at);

-- External ground truth, from CoinGecko
CREATE TABLE coin_prices (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    coin_id     TEXT NOT NULL,              -- e.g. "bitcoin"
    price_usd   NUMERIC,
    recorded_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX idx_coin_prices_lookup ON coin_prices (coin_id, recorded_at);

-- Bookkeeping: one row per fetch source, tracks where each one left off
CREATE TABLE sync_state (
    source          TEXT PRIMARY KEY,       -- 'gamma_markets' / 'data_api_trades' / 'coingecko'
    last_synced_at  TIMESTAMPTZ NOT NULL
);
