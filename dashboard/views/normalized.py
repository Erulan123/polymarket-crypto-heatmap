# ---------- Description ----------

"""
Normalized comparison -- strips out the absolute-scale gap between coins
(Bitcoin's raw volume dwarfs everyone else's) to compare shape and structure
instead: growth trajectory, activity relative to each coin's own baseline,
and how Polymarket volume stacks up against the coin's real spot market.

Different filtering rule than the Overview page: a market only counts
toward a time bucket if its own lifetime (end_date - start_date) fits inside
that bucket's length, so a multi-week market's lifetime volume doesn't get
misattributed to a single narrow bucket it barely occupies. Bucket
granularity is adaptive to the selected date range (same logic as the
Overview page) and is shared by every chart on this page, so a market
counts - or doesn't - consistently across all of them.
"""

# ---------- Imports ----------

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from common import (
    COIN_COLORS, BUCKET_COLOR, LATEST_SNAPSHOT_CTE, GRANULARITIES, VALID_VOLUME_SQL,
    get_connection, load_coins, render_shared_filters, pick_bucket, bucket_sql,
)

BUCKET_HOURS = dict(GRANULARITIES)


# ---------- Data loading ----------

@st.cache_data
def load_bucketed_density(coin_ids: tuple, start: str, end_exclusive: str, granularity: str) -> pd.DataFrame:
    """Polymarket volume per (coin, bucket), restricted to markets whose full
    lifetime fits inside one bucket - see module docstring."""
    if not coin_ids:
        return pd.DataFrame(columns=["coin_id", "coin_name", "bucket", "volume", "n_markets"])
    conn = get_connection()
    bucket_expr = bucket_sql("m.start_date", granularity)
    query = LATEST_SNAPSHOT_CTE + f"""
    SELECT c.id AS coin_id, c.name AS coin_name, {bucket_expr} AS bucket,
           COALESCE(SUM(ls.volume_num), 0) AS volume, COUNT(*) AS n_markets
    FROM markets m
    JOIN coins c ON c.id = m.coin_id
    LEFT JOIN latest_snapshot ls ON ls.market_id = m.id
    WHERE c.id = ANY(%s) AND m.start_date >= %s AND m.start_date < %s
      AND m.end_date IS NOT NULL AND (m.end_date - m.start_date) <= interval '{BUCKET_HOURS[granularity]} hours'
    GROUP BY c.id, c.name, bucket ORDER BY bucket
    """
    df = pd.read_sql(query, conn, params=[list(coin_ids), start, end_exclusive])
    conn.close()
    return df


@st.cache_data
def load_bucketed_spot(coin_ids: tuple, start: str, end_exclusive: str, granularity: str) -> pd.DataFrame:
    """Real spot price/volume from CoinGecko, averaged into the exact same
    buckets as the Polymarket side (same bucket_sql expression, just applied
    to coin_prices.ts) so the two line up without a separate alignment step.
    Cleaning happens inline via the shared SQL guards - see common.py."""
    empty = pd.DataFrame(columns=["coin_id", "bucket", "price_usd", "volume_usd"])
    if not coin_ids:
        return empty
    conn = get_connection()
    bucket_expr = bucket_sql("ts", granularity)
    query = f"""
    SELECT coin_id, {bucket_expr} AS bucket,
           AVG(price_usd) AS price_usd,
           AVG(CASE WHEN {VALID_VOLUME_SQL} THEN volume_usd END) AS volume_usd
    FROM coin_prices
    WHERE coin_id = ANY(%s) AND granularity IN ('hourly', '5min') AND ts >= %s AND ts < %s
    GROUP BY coin_id, bucket ORDER BY bucket
    """
    df = pd.read_sql(query, conn, params=[list(coin_ids), start, end_exclusive])
    conn.close()
    return df


@st.cache_data
def load_series_bubble(coin_ids: tuple, start: str, end_exclusive: str, granularity: str) -> pd.DataFrame:
    """One row per (coin, series), same duration filter as everything else
    on this page so "which markets count" stays consistent across charts."""
    empty = pd.DataFrame(columns=["coin_id", "coin_name", "series_id", "series_title", "n_markets", "volume"])
    if not coin_ids:
        return empty
    conn = get_connection()
    query = LATEST_SNAPSHOT_CTE + f"""
    SELECT c.id AS coin_id, c.name AS coin_name, s.id AS series_id, s.title AS series_title,
           COUNT(*) AS n_markets, COALESCE(SUM(ls.volume_num), 0) AS volume
    FROM markets m
    JOIN coins c ON c.id = m.coin_id
    JOIN events e ON e.id = m.event_id
    JOIN series s ON s.id = e.series_id
    LEFT JOIN latest_snapshot ls ON ls.market_id = m.id
    WHERE c.id = ANY(%s) AND m.start_date >= %s AND m.start_date < %s
      AND m.end_date IS NOT NULL AND (m.end_date - m.start_date) <= interval '{BUCKET_HOURS[granularity]} hours'
    GROUP BY c.id, c.name, s.id, s.title
    """
    df = pd.read_sql(query, conn, params=[list(coin_ids), start, end_exclusive])
    conn.close()
    return df


def indexed(df: pd.DataFrame, value_col: str) -> pd.Series:
    """value_col rescaled so each coin's first available reading = 100 -
    puts every coin on the same trajectory scale regardless of its absolute
    size. Baseline is the first non-null value, not just the first row - a
    coin missing its earliest buckets (cleaned-out or before its own data
    starts) shouldn't index off of nothing."""
    def baseline(s):
        valid = s.dropna()
        return valid.iloc[0] if len(valid) else np.nan

    base = df.groupby("coin_id")[value_col].transform(baseline)
    return 100 * df[value_col] / base


# ---------- Page ----------

st.title("Normalized comparison")
st.caption(
    "Same underlying data as the Overview page, rescaled to compare shape instead of raw size - "
    "Bitcoin dominates every absolute chart, this page asks what's left once that's factored out. "
    "Markets only count toward a bucket here if their full lifetime fits inside it (see the note "
    "at the top of the page source for why), so totals below won't match the Overview page exactly."
)

coins_df = load_coins()
name_color_map = {row.name: COIN_COLORS.get(row.id, BUCKET_COLOR) for row in coins_df.itertuples()}

with st.sidebar:
    selected_ids, start_date, end_date = render_shared_filters(coins_df)

if not selected_ids:
    st.warning("Select at least one cryptocurrency.")
    st.stop()
if start_date > end_date:
    st.warning("Start date is after end date.")
    st.stop()

start_str = str(start_date)
end_exclusive = (pd.Timestamp(end_date) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
granularity = pick_bucket(start_date, end_date)

bucket_df = load_bucketed_density(selected_ids, start_str, end_exclusive, granularity)
name_by_id = dict(zip(coins_df["id"], coins_df["name"]))
bucket_df["coin_name"] = bucket_df["coin_id"].map(name_by_id)

if bucket_df.empty:
    st.warning("No markets in this window qualify under the duration filter for the current selection.")
    st.stop()

# ---- line chart ----
st.subheader("Trend")
line_option = st.radio(
    "Show",
    ["Polymarket volume", "Polymarket volume per market", "Real price (indexed)", "Real spot volume (indexed)"],
    key="normalized_line_option",
)

if line_option == "Polymarket volume":
    line_df, y_col, y_title = bucket_df, "volume", "Volume ($)"
    st.caption("Total Polymarket volume per coin, per bucket.")
elif line_option == "Polymarket volume per market":
    line_df = bucket_df.copy()
    line_df["density"] = line_df["volume"] / line_df["n_markets"]
    y_col, y_title = "density", "Volume per market ($)"
    st.caption("Same volume, divided by how many markets made it up - a coin with fewer, bigger-stakes "
               "markets looks different here than one with many small ones, even at equal total volume.")
else:
    spot_df = load_bucketed_spot(selected_ids, start_str, end_exclusive, granularity)
    spot_df["coin_name"] = spot_df["coin_id"].map(name_by_id)
    value_col = "price_usd" if line_option.startswith("Real price") else "volume_usd"
    line_df = spot_df.copy()
    line_df["indexed"] = indexed(line_df, value_col)
    y_col, y_title = "indexed", "Indexed to first available bucket = 100"
    st.caption(
        "Real-world CoinGecko data, indexed so each coin's first available reading in this window = "
        "100 - lets very differently-priced/traded coins be compared by trajectory rather than scale. "
        "Not the same data source as the rest of this dashboard, so gaps are possible where CoinGecko "
        "coverage doesn't reach."
    )

fig_line = px.line(line_df.sort_values("bucket"), x="bucket", y=y_col, color="coin_name",
                    color_discrete_map=name_color_map, markers=True)
if y_title.startswith("Indexed"):
    fig_line.add_hline(y=100, line_dash="dash", line_color=BUCKET_COLOR,
                        annotation_text="100 = first available reading", annotation_position="top left")
fig_line.update_layout(xaxis_title=f"Time ({granularity} buckets)", yaxis_title=y_title, hovermode="x unified")
st.plotly_chart(fig_line, width="stretch")

# ---- heatmap ----
st.subheader("Heatmap")
heat_option = st.radio(
    "Show",
    ["% deviation from own average", "% of own total", "Polymarket volume ÷ real spot volume"],
    key="normalized_heat_option",
)

coin_order = [c for c in coins_df["name"] if c in bucket_df["coin_name"].unique()]

if heat_option == "% deviation from own average":
    st.caption(
        "Each cell vs. that coin's own average across the window - a quiet week reads as negative, a "
        "busy one positive, regardless of the coin's absolute size. Fixed color scale, not rescaled to "
        "whatever this particular selection happens to span: 0% is always white, +100% and beyond is "
        "always full red, and -100% is the true floor (volume can't go negative, so a coin's very "
        "quietest possible bucket is exactly -100% below its own average) - without a fixed scale, a "
        "mild -5% could get rendered as if it were the most extreme value on the chart, just because "
        "the data in view happened to have a narrow range."
    )
    row_avg = bucket_df.groupby("coin_id")["volume"].transform("mean")
    bucket_df["deviation_pct"] = 100 * (bucket_df["volume"] - row_avg) / row_avg
    pivot = bucket_df.pivot(index="coin_name", columns="bucket", values="deviation_pct").reindex(coin_order)
    colorscale = [[0, "#2a78d6"], [0.5, "#f5f4f0"], [1, "#e34948"]]
    fig_heat = px.imshow(pivot, aspect="auto", color_continuous_scale=colorscale, zmin=-100, zmax=100,
                          labels=dict(x=f"Time ({granularity} buckets)", y="Coin", color="vs. own average (%)"))

elif heat_option == "% of own total":
    st.caption(
        "Each cell as a share of that coin's own total volume in this window - where a coin's activity "
        "actually concentrates over time, independent of how much bigger or smaller it is than the "
        "others (that cross-coin comparison is the Overview page's heatmap instead)."
    )
    coin_total = bucket_df.groupby("coin_id")["volume"].transform("sum").replace(0, pd.NA)
    bucket_df["share_pct"] = 100 * bucket_df["volume"] / coin_total
    pivot = bucket_df.pivot(index="coin_name", columns="bucket", values="share_pct").reindex(coin_order)
    zmax = pivot.max().max() if not pivot.empty else 100
    fig_heat = px.imshow(pivot, aspect="auto", color_continuous_scale=["#ffffff", "#1f8a4c"], zmin=0, zmax=zmax,
                          labels=dict(x=f"Time ({granularity} buckets)", y="Coin", color="share of own total (%)"))

else:
    st.caption(
        "Polymarket volume as a percentage of that coin's real spot trading volume in the same bucket - "
        "how much prediction-market attention a coin gets relative to its actual trading activity. Blank "
        "where CoinGecko spot data doesn't cover this bucket."
    )
    spot_df = load_bucketed_spot(selected_ids, start_str, end_exclusive, granularity)
    ratio_df = bucket_df.merge(spot_df[["coin_id", "bucket", "volume_usd"]], on=["coin_id", "bucket"], how="left")
    ratio_df["ratio_pct"] = 100 * ratio_df["volume"] / ratio_df["volume_usd"]
    pivot = ratio_df.pivot(index="coin_name", columns="bucket", values="ratio_pct").reindex(coin_order)
    finite = ratio_df["ratio_pct"].replace([np.inf, -np.inf], np.nan).dropna()
    zmax = finite.max() if not finite.empty else 100
    fig_heat = px.imshow(pivot, aspect="auto", color_continuous_scale=["#ffffff", "#1f8a4c"], zmin=0, zmax=zmax,
                          labels=dict(x=f"Time ({granularity} buckets)", y="Coin", color="Polymarket / spot (%)"))

fig_heat.update_coloraxes(colorbar_tickformat=".2f")
st.plotly_chart(fig_heat, width="stretch")

# ---- bubble chart ----
st.subheader("Market count vs. density, by series")
st.caption(
    "Each bubble is one series. x = how many markets it ran in this window, y = average volume per "
    "market (log scale - this spans a couple of orders of magnitude), bubble size = total volume. A "
    "high-frequency series (5-minute markets, say) sits far right but often low - lots of markets, "
    "thin volume each - while a slower series can sit far left but high, the opposite trade-off."
)
bubble_df = load_series_bubble(selected_ids, start_str, end_exclusive, granularity)
if bubble_df.empty:
    st.warning("No series-level markets in this window qualify under the duration filter.")
else:
    bubble_df["density"] = bubble_df["volume"] / bubble_df["n_markets"]
    fig_bubble = go.Figure()
    for coin_id, group in bubble_df.groupby("coin_id"):
        fig_bubble.add_trace(go.Scatter(
            x=group["n_markets"], y=group["density"], mode="markers", name=name_by_id.get(coin_id, coin_id),
            text=group["series_title"],
            marker=dict(size=group["volume"], sizemode="area",
                        sizeref=2 * bubble_df["volume"].max() / 60 ** 2,
                        color=COIN_COLORS.get(coin_id, BUCKET_COLOR), opacity=0.7,
                        line=dict(color="white", width=1)),
            hovertemplate="%{text}<br>markets: %{x}<br>volume/market: $%{y:,.0f}<extra></extra>",
        ))
    fig_bubble.update_layout(
        xaxis_title="Markets in window (log)", yaxis_title="Volume per market ($, log)",
        xaxis_type="log", yaxis_type="log", height=520,
    )
    st.plotly_chart(fig_bubble, width="stretch")
