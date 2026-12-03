# ---------- Description ----------

"""
Shared constants and cached data-loading helpers for the dashboard's pages.

Connects to the project's own Postgres (docker-compose.yml / db/init/), via
DATABASE_URL in .env locally or in Streamlit Cloud's secrets once deployed -
swap that one value to point the same app at a different database, no code
changes needed.
"""

# ---------- Imports ----------

import json
import math
import os

import psycopg2
import pandas as pd
import streamlit as st
from dotenv import load_dotenv

load_dotenv()  # picks up ../.env (DATABASE_URL) if present; no-op once deployed

# ---------- Base parameters ----------

# Fixed per-coin colors, matching each coin's real branding (bitcoin orange,
# ethereum blue, etc.) - not cycled/assigned dynamically, only ever these 7
# coins, so each gets a stable, memorable color across every chart and page.
COIN_COLORS = {
    "bitcoin": "#F7931A",
    "ethereum": "#647cf6",
    "binancecoin": "#F0B90B",
    "solana": "#9945FF",
    "hyperliquid": "#199e70",
    "ripple": "#919391",
    "dogecoin": "#635234",
}
BUCKET_COLOR = "#898781"  # muted gray for "No series" / "N more" / etc.

# Pages 1-2 share one date range, bounded to when the underlying markets data
# actually starts. Page 3 has its own, separate window (see calibration.py).
MIN_DATE = pd.Timestamp("2020-06-01").date()


def today():
    return pd.Timestamp.now().date()


# 90 days back, not since MIN_DATE/launch - the default load should be fast
# for a casual visit; widening the range is the user's own opt-in tradeoff
# against query time, not something the first paint should pay for.
DEFAULT_START = today() - pd.Timedelta(days=90)


# One market can have several snapshots over time (market_snapshot is
# append-only); every query in this dashboard needs "the latest known state"
# of each market, so this is shared everywhere that's needed rather than
# repeated ad hoc. Reads from latest_snapshot_mv (db/init/sql_schema.sql),
# refreshed once per pipeline run - recomputing DISTINCT ON live over the
# whole market_snapshot table took 20-40s per query once it grew past ~1M
# rows; the pre-computed view turns that into an indexed read.
LATEST_SNAPSHOT_CTE = """
WITH latest_snapshot AS (
    SELECT market_id, volume_num, liquidity_num, closed, best_bid, best_ask, last_trade_price
    FROM latest_snapshot_mv
)
"""

# Granularities a time-bucketed chart can fall back to, finest first, with
# their length in hours (5 minutes is the floor - it's the shortest cadence
# that actually exists in the data, no point going finer).
GRANULARITIES = [("5min", 1 / 12), ("hour", 1), ("day", 24), ("week", 168), ("month", 730)]
TARGET_BUCKETS = 20


# ---------- Connection ----------

def get_connection():
    # .env (DATABASE_URL) wins locally so there's one toggle point; falls
    # back to secrets.toml / Streamlit Cloud's secrets UI when no .env is
    # present (e.g. once deployed, since Cloud doesn't read .env files).
    url = os.environ.get("DATABASE_URL") or st.secrets["DATABASE_URL"]
    return psycopg2.connect(url)


# ---------- Data loading ----------

@st.cache_data
def load_coins() -> pd.DataFrame:
    """All 7 coins, ranked by all-time total volume (latest snapshot per market)."""
    conn = get_connection()
    query = LATEST_SNAPSHOT_CTE + """
    SELECT c.id, c.name, COALESCE(SUM(ls.volume_num), 0) AS total_volume
    FROM coins c
    LEFT JOIN markets m ON m.coin_id = c.id
    LEFT JOIN latest_snapshot ls ON ls.market_id = m.id
    GROUP BY c.id, c.name
    ORDER BY total_volume DESC
    """
    df = pd.read_sql(query, conn)
    conn.close()
    return df


# coin_prices has two known data-quality issues, both handled generically
# (never by hardcoding which coins/dates happen to be affected right now, so
# this keeps working if the underlying data changes):
#
# - volume_usd is corrupted for a handful of rows (up to quadrillions of
#   dollars - physically impossible). Caught by comparing each row's volume
#   to its own market_cap_usd: real daily trading volume is never a large
#   multiple of market cap, so anything past this multiple is excluded.
# - market_cap_usd is a hard -1 sentinel for a chunk of rows (missing data,
#   not a real negative market cap). Treated as invalid before the volume
#   check above ever runs, so a missing market cap can't itself trigger it.
#
# Shared as SQL fragments (not a Python post-processing step) since more
# than one query on the Normalized page needs the exact same rule pushed
# into an aggregate.
VALID_MARKET_CAP_SQL = "market_cap_usd > 0"
VOLUME_SANITY_MULTIPLE = 50
VALID_VOLUME_SQL = f"({VALID_MARKET_CAP_SQL} AND volume_usd <= market_cap_usd * {VOLUME_SANITY_MULTIPLE})"


# ---------- Shared filters ----------

def render_coin_checklist(coins_df: pd.DataFrame) -> tuple:
    """Lives in st.session_state under fixed keys, so every page reads/writes
    the same selection instead of resetting when you switch pages. The
    default is passed explicitly via value= (rather than pre-seeding
    session_state and relying on the widget to notice it's already there) -
    a page's checkboxes are being created for the first time on that page's
    first-ever render, and only reliably pick up a same-keyed value seeded
    by a *different* page's run once value= says so directly.

    persist_state="session" is required on top of that same-keyed value= -
    without it, Streamlit drops a widget's stored value as soon as it isn't
    rendered"""
    st.header("Cryptocurrencies")
    selected = []
    for i, row in enumerate(coins_df.itertuples(), start=1):
        key = f"coin_{row.id}"
        if st.checkbox(f"{i}. {row.name}", value=st.session_state.get(key, True), key=key,
                        persist_state="session"):
            selected.append(row.id)
    return tuple(selected)


def render_date_window(key_prefix: str = "", default_start=DEFAULT_START,
                        default_end=None, min_value=None, max_value=None) -> tuple:
    """Split out from the coin checklist so a page can use its own date range
    under its own session_state keys - Pages 1-2 share one range (default
    key_prefix), Page 3's only makes sense from late July 2026 on, so it
    keeps its own. Same value= reasoning, and same need for
    persist_state="session", as render_coin_checklist above."""
    st.header("Date window")
    default_end = default_end or today()
    start_key, end_key = f"{key_prefix}start_date", f"{key_prefix}end_date"
    start_date = st.date_input("Start date", value=st.session_state.get(start_key, default_start),
                                key=start_key, min_value=min_value, max_value=max_value,
                                persist_state="session")
    end_date = st.date_input("End date", value=st.session_state.get(end_key, default_end),
                              key=end_key, min_value=min_value, max_value=max_value,
                              persist_state="session")
    return start_date, end_date


def render_shared_filters(coins_df: pd.DataFrame) -> tuple:
    """Coin checklist + the Pages 1-2 date range, under the shared keys -
    kept as one call for the two pages that use both."""
    selected = render_coin_checklist(coins_df)
    start_date, end_date = render_date_window(min_value=MIN_DATE, max_value=today())
    return selected, start_date, end_date


def closed_filter_where(status: str) -> str:
    """SQL fragment for the Overview page's open/closed radio. `status` is
    one of "All" / "Open only" / "Closed only" - assumes `ls`
    (latest_snapshot) is already joined in."""
    if status == "Open only":
        return "AND ls.closed = false"
    if status == "Closed only":
        return "AND ls.closed = true"
    return ""


# ---------- Adaptive time bucket ----------

def pick_bucket(start, end) -> str:
    """Whichever granularity's resulting column count lands closest to
    TARGET_BUCKETS, on a log scale (column counts change geometrically
    between granularities, not linearly).

    `start`/`end` should be the actual span of data currently in view, not
    necessarily the sidebar date filter - once drilled into a series/event,
    that's usually a much narrower window.
    """
    total_hours = (pd.Timestamp(end) - pd.Timestamp(start)).total_seconds() / 3600
    total_hours = max(total_hours, 1e-9)
    return min(
        GRANULARITIES,
        key=lambda g: abs(math.log(max(total_hours / g[1], 1e-9)) - math.log(TARGET_BUCKETS)),
    )[0]


def bucket_sql(column: str, granularity: str) -> str:
    """date_trunc() doesn't know "5min" - give it its own expression."""
    if granularity == "5min":
        return f"to_timestamp(floor(extract(epoch from {column}) / 300) * 300)"
    return f"date_trunc('{granularity}', {column})"


# ---------- Treemap "N more" labeling ----------

def other_label(n_hidden: int, kind: str) -> str:
    return f"{n_hidden} more {kind} (not shown)"


# ---------- Market detail drill-down ----------
# Shared by the Overview page's treemap (market-level leaf clicks) and the
# Market efficiency page's liquidity/spread scatter - one component, two
# entry points.

@st.cache_data
def load_market_detail(market_id: str) -> tuple:
    """(info dict, snapshot history df) for one market, or (None, empty df)
    if the id doesn't exist. Includes series/event title, not just coin and
    cadence - the point of this panel is to be readable on its own, without
    having to remember what was clicked to get here."""
    conn = get_connection()
    info_query = """
    SELECT m.id, m.question, m.slug, m.outcomes, c.name AS coin_name,
           s.title AS series_title, e.title AS event_title,
           s.interval_from_slug, m.created_at, m.start_date, m.end_date
    FROM markets m
    JOIN coins c ON c.id = m.coin_id
    LEFT JOIN events e ON e.id = m.event_id
    LEFT JOIN series s ON s.id = e.series_id
    WHERE m.id = %s
    """
    info_df = pd.read_sql(info_query, conn, params=[market_id])
    history_query = """
    SELECT updated_at, volume_num, last_trade_price, liquidity_num, best_bid, best_ask,
           closed, closed_time, outcome_prices
    FROM market_snapshot WHERE market_id = %s ORDER BY updated_at
    """
    history_df = pd.read_sql(history_query, conn, params=[market_id])
    conn.close()
    if info_df.empty:
        return None, history_df
    return info_df.iloc[0].to_dict(), history_df


def render_market_detail_panel() -> None:
    """No-op if nothing's selected. Renders below whichever plot set
    st.session_state.selected_market_id. Text + table, not charts - simpler
    to read at a glance than a pair of small plots would be here."""
    market_id = st.session_state.get("selected_market_id")
    if not market_id:
        return

    info, history = load_market_detail(market_id)
    with st.container(border=True):
        if info is None:
            st.warning("Market not found.")
        else:
            title = info["question"] or info["slug"] or market_id
            st.markdown(f"**{title}**")
            st.caption(
                f"{info['coin_name']} · {info['series_title'] or 'no series'} · "
                f"{info['event_title'] or 'no event'} · {info['interval_from_slug'] or 'unknown cadence'}"
            )
            st.caption(
                f"Created at: {info['created_at']} · Duration: {info['start_date']} → {info['end_date']}"
            )

            try:
                outcomes = ", ".join(json.loads(info["outcomes"])) if info["outcomes"] else "n/a"
            except (json.JSONDecodeError, TypeError):
                outcomes = info["outcomes"] or "n/a"

            history = history.sort_values("updated_at", ascending=False).copy()
            history["spread"] = history["best_ask"] - history["best_bid"]
            history["outcomes"] = outcomes
            st.dataframe(
                history[["updated_at", "volume_num", "liquidity_num", "last_trade_price",
                         "spread", "closed", "outcomes"]]
                .rename(columns={"updated_at": "Updated", "volume_num": "Volume",
                                  "liquidity_num": "Liquidity", "last_trade_price": "Price",
                                  "spread": "Spread", "closed": "Closed", "outcomes": "Outcomes"}),
                width="stretch", hide_index=True,
            )

            last = history.iloc[0] if not history.empty else None
            if last is not None and last["closed"]:
                st.caption(f"Resolved: outcome_prices={last['outcome_prices']}, closed_time={last['closed_time']}")

        if st.button("Clear selection", key="clear_market_detail"):
            st.session_state.selected_market_id = None
            st.rerun()
