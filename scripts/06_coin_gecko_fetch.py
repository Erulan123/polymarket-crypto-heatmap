"""
Incremental fetch of CoinGecko price / market-cap / volume history into
Postgres `coin_prices` (see sql_schema.sql). Self-contained - no imports
from other project scripts.

CoinGecko's free/keyless tier auto-picks a response's granularity. Found by
testing directly against the live API, not just the docs:
  - request window <24h wide AND ending at ~now       -> 5-minutely
  - request window <=~90 days wide (any position)     -> hourly
  - request window >90 days wide                       -> daily
  - `from` more than ~365 days before now               -> HTTP 401, rejected
The 90-day hourly threshold is about the WIDTH of the request, not how far
back it is - a 90-day-wide window from a year ago still comes back hourly.
So the whole 365-day free-tier history is fetchable at hourly resolution by
chunking it into <=90-day windows; only the latest day can additionally get
5-minutely.

First run per coin (no rows yet) bootstraps: the full ~365 days at hourly
(chunked), then the last ~1 day at 5-min, which supersedes the hourly rows
covering that same window. Every later run is incremental: one call per
coin from its latest stored point to now, upserted by (coin_id, ts).

Resume position lives in the coin_prices table itself (MAX(ts) per coin) -
no separate state file needed, same idea as the rest of this project's
DB-resident checkpointing. A coin with no rows yet bootstraps from scratch;
this also doubles as the recovery path if coin_prices is ever rebuilt.

CLI usage:
    python 06_coin_gecko_fetch.py
"""

import os
import time
from datetime import datetime, timedelta, timezone

import psycopg2
import requests
from psycopg2.extras import execute_values
from dotenv import load_dotenv

COINS = ["bitcoin", "ethereum", "solana", "ripple", "hyperliquid", "binancecoin", "dogecoin"]
BASE_URL = "https://api.coingecko.com/api/v3/coins/{id}/market_chart/range"
MAX_RETRIES = 6
REQUEST_GAP_SECONDS = 15  # keyless CoinGecko's real limit is much stricter than the documented 100/min

HOURLY_CHUNK_DAYS = 85      # safety margin under the ~90-day hourly threshold
FULL_HISTORY_DAYS = 364     # safety margin under the 365-day free-tier cap
FIVE_MIN_TAIL_HOURS = 23    # safety margin under the <24h 5-min threshold
NO_OP_THRESHOLD = timedelta(minutes=5)  # skip a call if already this close to "now"


# ---------- Fetch ----------

def fetch_range(coin_id: str, from_dt: datetime, to_dt: datetime) -> dict:
    """One call to /market_chart/range. Granularity is whatever CoinGecko's
    auto-rule picks for this window - not chosen here, see module docstring."""
    params = {"vs_currency": "usd", "from": int(from_dt.timestamp()), "to": int(to_dt.timestamp())}
    for attempt in range(1, MAX_RETRIES + 1):
        resp = requests.get(
            BASE_URL.format(id=coin_id), params=params, timeout=30,
            headers={"User-Agent": "bachelor-project-research/1.0"},
        )
        if resp.status_code == 429 and attempt < MAX_RETRIES:
            wait = min(15 * attempt, 90)
            print(f"    rate limited, retrying in {wait}s ...")
            time.sleep(wait)
            continue
        if resp.status_code == 401:
            print(f"    401 (likely past the 365-day free-tier cap) for {from_dt.date()} -> {to_dt.date()}, skipping")
            return {}
        resp.raise_for_status()
        return resp.json()
    return {}


def infer_granularity(timestamps_ms: list, window_hours: float = None) -> str:
    """Labels rows by their actual observed spacing rather than trusting
    which tier was intended - robust if the API's behavior ever shifts.
    Falls back to the requested window's width when there aren't enough
    points to measure a gap from (e.g. a 1-point incremental fetch)."""
    if len(timestamps_ms) >= 2:
        gaps_min = sorted((timestamps_ms[i + 1] - timestamps_ms[i]) / 1000 / 60 for i in range(len(timestamps_ms) - 1))
        median_gap = gaps_min[len(gaps_min) // 2]
        if median_gap <= 10:
            return "5min"
        if median_gap <= 90:
            return "hourly"
        return "daily"
    if window_hours is None:
        return "unknown"
    if window_hours < 24:
        return "5min"
    if window_hours <= 90 * 24:
        return "hourly"
    return "daily"


def parse_rows(coin_id: str, data: dict, window_hours: float = None):
    prices = dict(data.get("prices", []))
    caps = dict(data.get("market_caps", []))
    vols = dict(data.get("total_volumes", []))
    ts_sorted = sorted(prices)
    granularity = infer_granularity(ts_sorted, window_hours)
    rows = []
    for ts_ms in ts_sorted:
        ts = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc)
        rows.append((coin_id, ts, granularity, prices.get(ts_ms), caps.get(ts_ms), vols.get(ts_ms)))
    return rows, granularity


# ---------- Storage: Postgres coin_prices ----------

def latest_ts(conn, coin_id: str):
    with conn.cursor() as cur:
        cur.execute("SELECT MAX(ts) FROM coin_prices WHERE coin_id = %s", (coin_id,))
        (val,) = cur.fetchone()
    return val


def upsert_rows(conn, rows: list) -> None:
    if not rows:
        return
    with conn.cursor() as cur:
        execute_values(cur, """
            INSERT INTO coin_prices (coin_id, ts, granularity, price_usd, market_cap_usd, volume_usd)
            VALUES %s
            ON CONFLICT (coin_id, ts) DO UPDATE SET
                granularity = EXCLUDED.granularity,
                price_usd = EXCLUDED.price_usd,
                market_cap_usd = EXCLUDED.market_cap_usd,
                volume_usd = EXCLUDED.volume_usd
        """, rows, page_size=5000)
    conn.commit()


def supersede_coarser(conn, coin_id: str, granularity: str, from_dt: datetime, to_dt: datetime) -> None:
    """Once finer-grained rows exist for a window, the coarser ones
    covering it are redundant, not additional signal."""
    rank = {"5min": 0, "hourly": 1, "daily": 2}
    if granularity not in rank:
        return
    coarser = [g for g, r in rank.items() if r > rank[granularity]]
    if not coarser:
        return
    with conn.cursor() as cur:
        cur.execute(
            "DELETE FROM coin_prices WHERE coin_id = %s AND granularity = ANY(%s) "
            "AND ts >= %s AND ts <= %s",
            (coin_id, coarser, from_dt, to_dt),
        )
    conn.commit()


# ---------- Per-coin sync ----------

def bootstrap_coin(conn, coin_id: str, now: datetime) -> None:
    print(f"{coin_id}: no data yet in coin_prices, bootstrapping "
          f"(hourly for {FULL_HISTORY_DAYS}d + 5min for last {FIVE_MIN_TAIL_HOURS}h)")

    chunk_start = now - timedelta(days=FULL_HISTORY_DAYS)
    while chunk_start < now:
        chunk_end = min(chunk_start + timedelta(days=HOURLY_CHUNK_DAYS), now)
        data = fetch_range(coin_id, chunk_start, chunk_end)
        rows, granularity = parse_rows(coin_id, data, (chunk_end - chunk_start).total_seconds() / 3600)
        upsert_rows(conn, rows)
        print(f"    hourly chunk {chunk_start.date()} -> {chunk_end.date()}: {len(rows)} points ({granularity})")
        time.sleep(REQUEST_GAP_SECONDS)
        chunk_start = chunk_end

    # fresh "now" for the tail - the hourly chunking loop above may have taken a while
    tail_now = datetime.now(timezone.utc)
    tail_start = tail_now - timedelta(hours=FIVE_MIN_TAIL_HOURS)
    data = fetch_range(coin_id, tail_start, tail_now)
    rows, granularity = parse_rows(coin_id, data, (tail_now - tail_start).total_seconds() / 3600)
    upsert_rows(conn, rows)
    supersede_coarser(conn, coin_id, granularity, tail_start, tail_now)
    print(f"    tail {tail_start} -> {tail_now}: {len(rows)} points ({granularity}), superseded coarser rows dropped")


def incremental_coin(conn, coin_id: str, last: datetime, now: datetime) -> bool:
    """Returns whether an API call was actually made."""
    if now - last <= NO_OP_THRESHOLD:
        print(f"{coin_id}: already up to date (latest={last})")
        return False

    data = fetch_range(coin_id, last, now)
    rows, granularity = parse_rows(coin_id, data, (now - last).total_seconds() / 3600)
    upsert_rows(conn, rows)
    supersede_coarser(conn, coin_id, granularity, last, now)
    print(f"{coin_id}: incremental, {len(rows)} new points ({granularity}) since {last}")
    return True


def sync_all(conn) -> None:
    """Bootstraps or incrementally syncs every tracked coin, in order,
    respecting the rate-limit gap between API calls."""
    now = datetime.now(timezone.utc)
    for coin_id in COINS:
        last = latest_ts(conn, coin_id)
        if last is None:
            bootstrap_coin(conn, coin_id, now)
            made_call = True
        else:
            made_call = incremental_coin(conn, coin_id, last, now)
        if made_call:
            time.sleep(REQUEST_GAP_SECONDS)


# ---------- Entry point ----------

def main():
    load_dotenv()
    database_url = os.environ["DATABASE_URL"]

    conn = psycopg2.connect(database_url)
    try:
        sync_all(conn)
    finally:
        conn.close()

    print("done")


if __name__ == "__main__":
    main()
