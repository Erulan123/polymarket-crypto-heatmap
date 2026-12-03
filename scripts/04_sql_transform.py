"""
Transforms data/raw/filtered_crypto_markets.jsonl into the normalized SQL
schema (db/init/sql_schema.sql): coins, series, events, markets, and
market_snapshot.

Always writes to DATABASE_URL (.env) - local Docker or Supabase, whichever
that currently points at. No --target flag; that's purely a property of
.env, not something this script decides.

Resumable via the target database's own transform_runs table, not a local
file - the resume position lives inside the database being written to, so
switching DATABASE_URL can never desync it. --full ignores that and
reprocesses the whole file from line 0, useful for forcing a reload (e.g.
after a classify() fix) without wiping the target database first.

Also refreshes db_state (open_cutoff/closed_cutoff) every run, derived from
data/states/filtered_files_state.jsonl (03's own state file, which already
carries each source file's fetch-run metadata). This is what lets a database
loaded only through this script still hand off a correct cutoff to a later
remote run. Left untouched if either status's cutoff isn't known yet - its
columns are both NOT NULL, so a row is only written once both sides are known.

Coin attribution reuses 03's dictionary and matching rule. A market matching
more than one coin picks the first alphabetically - rare enough not to need
a proper many-to-many table.

coin_activity isn't populated here - it's a SQL aggregation on top of
market_snapshot, easier to iterate on as its own step.

CLI usage:
    python 04_sql_transform.py          # incremental, resumes from transform_runs
    python 04_sql_transform.py --full   # ignore transform_runs, reprocess the whole file
"""

import argparse
import json
import os
import re
from datetime import datetime, timezone

import psycopg2
from psycopg2.extras import execute_values
from dotenv import load_dotenv

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DICT_PATH = os.path.join(REPO_ROOT, "assets", "crypto_dictionary_top7.jsonl")
MARKETS_PATH = os.path.join(REPO_ROOT, "data", "raw", "filtered_crypto_markets.jsonl")
STATES_DIR = os.path.join(REPO_ROOT, "data", "states")

SEP_RE = re.compile(r"[-_/]+")
INTERVAL_RE = re.compile(r"-(5m|15m|4h|hourly|daily|weekly|monthly)$", re.IGNORECASE)


def normalize(text):
    return SEP_RE.sub(" ", text.lower())


def load_dictionary():
    """Same rule as 03_optimized_crypto_filter.py. Returns (terms, coin_reference)."""
    terms, coins = {}, {}
    with open(DICT_PATH, encoding="utf-8") as f:
        for line in f:
            c = json.loads(line)
            coins[c["id"]] = (c["name"], c["symbol"])
            for value in (c["id"], c["name"], c["symbol"]):
                term = normalize(value)
                if len(term) > 1:
                    terms[term] = c["id"]
    return terms, coins


def matched_terms(text, terms):
    low = normalize(text)
    hits = {}
    for term, coin_id in terms.items():
        start = low.find(term)
        while start != -1:
            end = start + len(term) - 1
            left_ok = start == 0 or not low[start - 1].isalnum()
            right_ok = end + 1 == len(low) or not low[end + 1].isalnum()
            if left_ok and right_ok:
                hits.setdefault(coin_id, set()).add(term)
                break
            start = low.find(term, start + 1)
    return hits


def classify(m, terms):
    """Returns the sorted list of matching coin_ids - same rule as 03."""
    hits = {}
    for text in (m.get("question") or "", m.get("slug") or ""):
        if not text:
            continue
        for coin_id, kws in matched_terms(text, terms).items():
            hits.setdefault(coin_id, set()).update(kws)
    return sorted(hits)


def parse_ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def slug_interval(slug):
    m = INTERVAL_RE.search(slug or "")
    return m.group(1) if m else None


# ---------- transform_runs (resume position) ----------

def get_resume_line(conn):
    """MAX(lines_end) among this database's own local-mode runs, 0 if none yet."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT lines_end FROM transform_runs "
            "WHERE source = 'local' ORDER BY id DESC LIMIT 1"
        )
        row = cur.fetchone()
    return row[0] if row else 0


def record_transform_run(conn, source, run_started_at, run_finished_at,
                          lines_start, lines_end, markets_upserted):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO transform_runs "
            "(source, run_started_at, run_finished_at, lines_start, lines_end, markets_upserted) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (source, run_started_at, run_finished_at, lines_start, lines_end, markets_upserted),
        )
    conn.commit()


# ---------- db_state (cutoff) ----------

def last_local_run_started_at(status):
    """The cutoff 02's own determine_cutoff() would return for this status,
    read from filtered_files_state.jsonl instead of 02's state files
    directly - 03 already copies that metadata in, tagged by status and in
    chronological order, so the last matching entry is the most recent
    cutoff. Returns None if this status hasn't been fetched yet."""
    path = os.path.join(STATES_DIR, "filtered_files_state.jsonl")
    if not os.path.exists(path):
        return None
    cutoff = None
    with open(path, encoding="utf-8") as f:
        for line in f:
            rec = json.loads(line)
            if rec.get("status") != status:
                continue
            cutoff = rec.get("run_started_at") or rec.get("first_started_at")
    return parse_ts(cutoff) if cutoff else None


def refresh_db_state(conn):
    open_cutoff = last_local_run_started_at("open")
    closed_cutoff = last_local_run_started_at("closed")
    if not open_cutoff or not closed_cutoff:
        print("no local fetch-state yet for one or both statuses - leaving db_state untouched")
        return
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO db_state (open_cutoff, closed_cutoff) VALUES (%s, %s)",
            (open_cutoff, closed_cutoff),
        )
    conn.commit()


def refresh_latest_snapshot(conn):
    """latest_snapshot_mv caches the DISTINCT ON (market_id) ... ORDER BY
    updated_at DESC query the dashboard used to recompute live on every page
    load - across the whole market_snapshot table, that took 20-40s per
    query. Refreshed here so it's never more than one pipeline run stale.
    CONCURRENTLY needs its own transaction and the unique index on
    (market_id) already created in db/init/sql_schema.sql.

    Takes ~35-40s at current table size - well past Supabase's pooled
    connection default of 10s, so statement_timeout is raised for just this
    one statement rather than for the whole connection."""
    with conn.cursor() as cur:
        cur.execute("SET statement_timeout = '5min'")
        cur.execute("REFRESH MATERIALIZED VIEW CONCURRENTLY latest_snapshot_mv")
        cur.execute("SET statement_timeout = DEFAULT")
    conn.commit()


def transform(start_line):
    terms, coin_ref = load_dictionary()
    series_rows, event_rows, market_rows = {}, {}, {}
    snapshot_rows = []
    lines_read = start_line

    with open(MARKETS_PATH, encoding="utf-8") as f:
        for i, line in enumerate(f):
            if i < start_line:
                continue
            lines_read = i + 1

            m = json.loads(line)
            coin_ids = classify(m, terms)
            if not coin_ids:
                continue
            coin_id = coin_ids[0]

            events = m.get("events") or []
            event = events[0] if events else None
            series_list = (event.get("series") or []) if event else []
            series = series_list[0] if series_list else None

            if series:
                series_rows[series["id"]] = (
                    series["id"], coin_id, series.get("ticker"), series.get("slug"),
                    series.get("title"), series.get("subtitle"), series.get("seriesType"),
                    series.get("recurrence"), slug_interval(series.get("slug")),
                    series.get("cgAssetName"), series.get("pythTokenID"),
                )
            if event:
                event_rows[event["id"]] = (
                    event["id"], coin_id, series["id"] if series else None,
                    event.get("ticker"), event.get("slug"), event.get("title"),
                    event.get("description"),
                )
            market_rows[m["id"]] = (
                m["id"], coin_id, event["id"] if event else None,
                m.get("slug"), m.get("question"), m.get("feeType"),
                m.get("groupItemTitle"), m.get("outcomes"),
                parse_ts(m.get("createdAt")), parse_ts(m.get("startDate")), parse_ts(m.get("endDate")),
            )
            snapshot_rows.append((
                m["id"], parse_ts(m.get("updatedAt")),
                m.get("volumeNum"), m.get("liquidityNum"), m.get("volume24hr"),
                m.get("lastTradePrice"), m.get("bestBid"), m.get("bestAsk"), m.get("spread"),
                m.get("closed"), parse_ts(m.get("closedTime")), m.get("outcomePrices"),
            ))

    return coin_ref, series_rows, event_rows, market_rows, snapshot_rows, lines_read


def upsert(cur, table, columns, rows, conflict_cols, update_cols=None, returning=None):
    if not rows:
        return [] if returning else None
    col_list = ", ".join(columns)
    conflict = ", ".join(conflict_cols)
    if update_cols:
        set_clause = ", ".join(f"{c} = EXCLUDED.{c}" for c in update_cols)
        suffix = f"ON CONFLICT ({conflict}) DO UPDATE SET {set_clause}"
    else:
        suffix = f"ON CONFLICT ({conflict}) DO NOTHING"
    sql = f"INSERT INTO {table} ({col_list}) VALUES %s {suffix}"
    if returning:
        sql += f" RETURNING {returning}"
        return execute_values(cur, sql, rows, page_size=1000, fetch=True)
    execute_values(cur, sql, rows, page_size=1000)
    return None


def upsert_all(cur, coin_ref, series_rows, event_rows, market_rows, snapshot_rows):
    """All table upserts for one batch, factored out so
    scripts/05_run_pipeline.py can reuse it. Returns how many
    market_snapshot rows were genuinely new."""
    coin_tuples = [(cid, name, symbol) for cid, (name, symbol) in coin_ref.items()]
    upsert(cur, "coins", ["id", "name", "symbol"], coin_tuples,
           ["id"], ["name", "symbol"])

    upsert(cur, "series",
           ["id", "coin_id", "ticker", "slug", "title", "subtitle", "series_type",
            "recurrence_raw", "interval_from_slug", "cg_asset_name", "pyth_token_id"],
           list(series_rows.values()), ["id"],
           ["coin_id", "ticker", "slug", "title", "subtitle", "series_type",
            "recurrence_raw", "interval_from_slug", "cg_asset_name", "pyth_token_id"])

    upsert(cur, "events",
           ["id", "coin_id", "series_id", "ticker", "slug", "title", "description"],
           list(event_rows.values()), ["id"],
           ["coin_id", "series_id", "ticker", "slug", "title", "description"])

    upsert(cur, "markets",
           ["id", "coin_id", "event_id", "slug", "question", "fee_type",
            "group_item_title", "outcomes", "created_at", "start_date", "end_date"],
           list(market_rows.values()), ["id"],
           ["coin_id", "event_id", "slug", "question", "fee_type",
            "group_item_title", "outcomes", "created_at", "start_date", "end_date"])

    inserted = upsert(cur, "market_snapshot",
           ["market_id", "updated_at", "volume_num", "liquidity_num", "volume_24hr",
            "last_trade_price", "best_bid", "best_ask", "spread", "closed",
            "closed_time", "outcome_prices"],
           snapshot_rows, ["market_id", "updated_at"], returning="id")
    return len(inserted) if inserted is not None else 0


def run_transform(conn, full=False):
    """Core entrypoint: resume from the DB (unless --full), transform,
    upsert, log the run, refresh db_state. Shared by this script's main()
    and scripts/05_run_pipeline.py --target local."""
    run_started_at = datetime.now(timezone.utc)

    start_line = 0 if full else get_resume_line(conn)
    print(f"starting from line {start_line:,}")

    coin_ref, series_rows, event_rows, market_rows, snapshot_rows, lines_read = transform(start_line)
    print(f"read up to line {lines_read:,}")
    print(f"coins={len(coin_ref)}  series={len(series_rows)}  events={len(event_rows):,}  "
          f"markets={len(market_rows):,}  new snapshots={len(snapshot_rows):,}")

    with conn.cursor() as cur:
        n_inserted = upsert_all(cur, coin_ref, series_rows, event_rows, market_rows, snapshot_rows)
    conn.commit()

    run_finished_at = datetime.now(timezone.utc)
    record_transform_run(conn, "local", run_started_at, run_finished_at,
                          start_line, lines_read, len(market_rows))
    refresh_db_state(conn)
    refresh_latest_snapshot(conn)

    print(f"snapshot rows: {n_inserted:,} inserted / {len(snapshot_rows):,} attempted "
          f"({len(snapshot_rows) - n_inserted:,} already present as exact duplicates)")
    print("done")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--full", action="store_true",
                         help="ignore transform_runs, reprocess the whole file from line 0")
    args = parser.parse_args()

    load_dotenv()
    database_url = os.environ["DATABASE_URL"]

    conn = psycopg2.connect(database_url)
    try:
        run_transform(conn, full=args.full)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
