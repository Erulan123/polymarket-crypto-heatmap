# ---------- Description ----------

"""
Market efficiency -- are Polymarket's crypto odds actually predictive, and
what do liquidity, spread and volume actually do while a market is alive
rather than just at the end?

This page has its own date window, separate from the Overview/Normalized
pages' shared one. Snapshot polling only got dense enough to say anything
meaningful here starting late July 2026 - before that there just aren't
enough snapshots per market for a calibration curve or a lifecycle curve to
mean much, so the window starts there and isn't kept in sync with the rest
of the dashboard.

The two lifecycle charts pool every selected coin into a single curve
rather than splitting by coin - this page is about market microstructure in
general, not a per-coin comparison (that's what the other two pages are
for). Both are aligned by % of each market's own lifetime elapsed, not
calendar time or raw hours: this dataset mixes 5-minute markets with
monthly ones, and aligning by raw hours would let short-lived markets
dominate the low end of the x-axis purely through data density. Spread and
liquidity are restricted to open snapshots only (once a market closes, only
the winning side keeps trading, so spread goes one-sided and liquidity
drops towards zero - neither reflects the market's live behavior once
that's happened). Volume is left in unrestricted, closed snapshots
included, since it's cumulative and a market's final snapshot is exactly
the interesting number: how much volume it ended up with.
"""

# ---------- Imports ----------

from datetime import date

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from common import get_connection, load_coins, render_coin_checklist, render_date_window, today

WINDOW_FLOOR = date(2026, 7, 24)
LIFECYCLE_COLOR = "#3987e5"


# ---------- Data loading: calibration ----------

@st.cache_data
def load_calibration(coin_ids: tuple, start: str, end_exclusive: str) -> pd.DataFrame:
    """Implied probability vs. actual resolution frequency, by decile of
    last-traded price. Restricted to snapshots taken within 5 minutes of
    closed_time - anything older drifts toward whatever traded after
    resolution (only the winning side keeps trading), which badly miscalibrates
    the curve. Checked directly against the alternative (last open snapshot
    before close): that alternative leaves ~1,400 usable markets vs. ~125,000
    here, so this stays the one used."""
    if not coin_ids:
        return pd.DataFrame(columns=["bucket", "n", "avg_implied", "actual_freq"])
    conn = get_connection()
    query = """
    WITH closed AS (
        SELECT m.id, ms.last_trade_price, ms.outcome_prices
        FROM markets m
        JOIN market_snapshot ms ON ms.market_id = m.id
        WHERE m.coin_id = ANY(%s) AND m.start_date >= %s AND m.start_date < %s
          AND ms.closed = true AND ms.last_trade_price IS NOT NULL
          AND ms.outcome_prices IN ('["0", "1"]', '["1", "0"]')
          AND ms.closed_time IS NOT NULL
          AND ABS(EXTRACT(EPOCH FROM (ms.closed_time - ms.updated_at))) <= 300
    ),
    labeled AS (
        SELECT last_trade_price,
               CASE WHEN outcome_prices = '["1", "0"]' THEN 1 ELSE 0 END AS idx0_won
        FROM closed
        WHERE last_trade_price >= 0 AND last_trade_price <= 1
    )
    SELECT width_bucket(last_trade_price::numeric, 0, 1, 10) AS bucket,
           count(*) AS n, avg(last_trade_price) AS avg_implied, avg(idx0_won::numeric) AS actual_freq
    FROM labeled
    GROUP BY 1 ORDER BY 1
    """
    df = pd.read_sql(query, conn, params=[list(coin_ids), start, end_exclusive])
    conn.close()
    return df


# ---------- Data loading: lifecycle ----------

@st.cache_data
def load_freshness(start: str) -> tuple:
    """(span row, median inter-snapshot gap in minutes over the last 2 days) -
    the gap matters because fetch frequency has changed over time and is
    still settling, not a fixed constant worth hardcoding into the caption."""
    conn = get_connection()
    span = pd.read_sql(
        "SELECT MIN(updated_at) AS lo, MAX(updated_at) AS hi, COUNT(*) AS n, COUNT(DISTINCT market_id) AS n_markets "
        "FROM market_snapshot WHERE updated_at >= %s", conn, params=[start],
    ).iloc[0]
    gap = pd.read_sql(
        """
        WITH gaps AS (
            SELECT market_id, updated_at - LAG(updated_at) OVER (PARTITION BY market_id ORDER BY updated_at) AS gap
            FROM market_snapshot WHERE updated_at >= now() - interval '2 days'
        )
        SELECT PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM gap) / 60) AS median_gap_min
        FROM gaps WHERE gap IS NOT NULL
        """, conn,
    ).iloc[0, 0]
    conn.close()
    return span, gap


@st.cache_data
def load_lifecycle(coin_ids: tuple, start: str, end_exclusive: str, metric: str) -> pd.DataFrame:
    """Pooled snapshot values aligned to % of each market's own lifetime
    elapsed - see module docstring for why. metric is "spread", "liquidity"
    or "volume"."""
    if not coin_ids:
        return pd.DataFrame(columns=["elapsed_pct", "value"])
    conn = get_connection()
    if metric == "spread":
        value_expr = "(ms.best_ask - ms.best_bid)"
        value_where = "ms.best_bid IS NOT NULL AND ms.best_ask IS NOT NULL"
        status_where = "AND ms.closed = false"
    elif metric == "liquidity":
        value_expr, value_where, status_where = "ms.liquidity_num", "ms.liquidity_num IS NOT NULL", "AND ms.closed = false"
    else:
        value_expr, value_where, status_where = "ms.volume_num", "ms.volume_num IS NOT NULL", ""

    query = f"""
    SELECT LEAST(GREATEST(100 * EXTRACT(EPOCH FROM (ms.updated_at - m.start_date))
                 / EXTRACT(EPOCH FROM (m.end_date - m.start_date)), 0), 100) AS elapsed_pct,
           {value_expr} AS value
    FROM market_snapshot ms
    JOIN markets m ON m.id = ms.market_id
    WHERE m.coin_id = ANY(%s) AND ms.updated_at >= %s AND ms.updated_at < %s
      AND m.end_date > m.start_date AND {value_where} {status_where}
    """
    df = pd.read_sql(query, conn, params=[list(coin_ids), start, end_exclusive])
    conn.close()
    return df


def lifecycle_figure(df: pd.DataFrame, y_title: str) -> go.Figure:
    """Median + IQR band, plus a mean line, binned every 10% of lifetime
    elapsed. Bins under 5 snapshots get dropped - not enough to trust a
    median or mean from. Mean is shown alongside the median since the two
    can diverge a lot on these skewed value distributions (a few outlier
    snapshots can pull the mean well away from the typical case)."""
    df = df.copy()
    df["elapsed_bin"] = (df["elapsed_pct"] // 10 * 10).clip(0, 90)
    agg = df.groupby("elapsed_bin")["value"].agg(
        median="median", mean="mean", q25=lambda x: x.quantile(.25), q75=lambda x: x.quantile(.75), n="count",
    ).reset_index()
    agg = agg[agg["n"] >= 5].sort_values("elapsed_bin")

    fig = go.Figure()
    if not agg.empty:
        fig.add_trace(go.Scatter(x=agg["elapsed_bin"], y=agg["median"], mode="lines+markers",
                                  line=dict(color=LIFECYCLE_COLOR), name="median"))
        fig.add_trace(go.Scatter(x=agg["elapsed_bin"], y=agg["mean"], mode="lines+markers",
                                  line=dict(color=LIFECYCLE_COLOR, dash="dot"), marker=dict(symbol="diamond"),
                                  name="mean"))
        fig.add_trace(go.Scatter(
            x=pd.concat([agg["elapsed_bin"], agg["elapsed_bin"][::-1]]),
            y=pd.concat([agg["q75"], agg["q25"][::-1]]),
            fill="toself", fillcolor=LIFECYCLE_COLOR, opacity=0.15, line=dict(width=0),
            showlegend=False, hoverinfo="skip", name="IQR",
        ))
    fig.update_layout(xaxis_title="% of lifetime elapsed", yaxis_title=y_title, height=420, showlegend=True,
                       legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1))
    return fig


# ---------- Page ----------

st.title("Market efficiency")
st.caption(
    "Are Polymarket's implied probabilities for crypto markets actually predictive? Below that: what "
    "spread, liquidity and volume do over a market's life, pooled across every coin selected in the "
    "sidebar rather than split by coin - the other two pages already cover coin-by-coin comparison."
)

coins_df = load_coins()
with st.sidebar:
    selected_ids = render_coin_checklist(coins_df)
    start_date, end_date = render_date_window(
        key_prefix="p3_", default_start=WINDOW_FLOOR, min_value=WINDOW_FLOOR, max_value=today(),
    )
    st.caption(
        f"Not synced with the other pages' date range - snapshot polling only got dense enough to be "
        f"meaningful here from {WINDOW_FLOOR:%B %d, %Y} onward."
    )

if not selected_ids:
    st.warning("Select at least one cryptocurrency.")
    st.stop()
if start_date > end_date:
    st.warning("Start date is after end date.")
    st.stop()

start_str = str(start_date)
end_exclusive = (pd.Timestamp(end_date) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")

span, median_gap = load_freshness(str(WINDOW_FLOOR))
if pd.notna(span["lo"]):
    gap_text = f"{median_gap:.0f} min" if pd.notna(median_gap) else "n/a"
    st.caption(
        f"Data available: {span['lo']:%Y-%m-%d %H:%M} - {span['hi']:%Y-%m-%d %H:%M} UTC, "
        f"{span['n']:,} snapshots across {span['n_markets']:,} markets. Median gap between snapshots "
        f"for the same market, last 2 days: {gap_text}."
    )

# ---- calibration ----
st.subheader("Calibration: implied probability vs. actual outcome")
st.caption(
    "Each bubble is a decile of last-traded price (x) against how often that outcome actually "
    "happened (y), for snapshots taken within 5 minutes of the market closing. Bubble size = number "
    "of markets in that bucket. On the diagonal = well-calibrated."
)

calib = load_calibration(selected_ids, start_str, end_exclusive)
if calib.empty:
    st.warning("No resolved markets in this window for the current selection.")
else:
    fig_calib = go.Figure()
    fig_calib.add_trace(go.Scatter(x=[0, 1], y=[0, 1], mode="lines",
                                    line=dict(color="#898781", dash="dash"), name="Perfect calibration"))
    fig_calib.add_trace(go.Scatter(
        x=calib["avg_implied"], y=calib["actual_freq"], mode="markers",
        marker=dict(size=(calib["n"] ** 0.5) / 4, color=LIFECYCLE_COLOR, opacity=0.75,
                    line=dict(color="white", width=1)),
        text=calib["n"],
        hovertemplate="implied: %{x:.2f}<br>actual: %{y:.2f}<br>n=%{text}<extra></extra>",
        name="Observed",
    ))
    fig_calib.update_layout(
        xaxis_title="Implied probability (last trade price)",
        yaxis_title="Actual resolution frequency", height=460,
    )
    st.plotly_chart(fig_calib, width="stretch")

# ---- lifecycle, side by side ----
st.subheader("Lifecycle")

col_left, col_right = st.columns(2)

with col_left:
    st.caption("Spread")
    spread_df = load_lifecycle(selected_ids, start_str, end_exclusive, "spread")
    if spread_df.empty:
        st.warning("No open-market spread data in this window for the current selection.")
    else:
        st.plotly_chart(lifecycle_figure(spread_df, "Spread"), width="stretch")

with col_right:
    lifecycle_choice = st.radio("Show", ["Volume", "Liquidity"], horizontal=True, key="lifecycle_choice")
    metric = "volume" if lifecycle_choice == "Volume" else "liquidity"
    other_df = load_lifecycle(selected_ids, start_str, end_exclusive, metric)
    if other_df.empty:
        st.warning("No data in this window for the current selection.")
    else:
        y_title = "Volume ($)" if metric == "volume" else "Liquidity ($)"
        st.plotly_chart(lifecycle_figure(other_df, y_title), width="stretch")
