# ---------- Description ----------

"""
Overview -- a drillable coin > series > event > market treemap, a heatmap
showing where each coin's volume concentrates over time, and a per-coin
volume/market-count line chart at the bottom. All three share the same date
range, coin selection, and open/closed status; the heatmap and line chart
both scope to whatever the treemap is currently drilled into.

Volume is each market's latest known snapshot value (market_snapshot is
append-only, so "latest" = most recent updated_at per market) - a lifetime
total as of last update, not a sum strictly within the selected window.

Only the treemap is interactive:
- a coin box -> isolates the whole page to that one coin (clear with the
  button that appears).
- a series box -> drills the treemap into that series' events.
- an event box -> drills the treemap into that event's individual markets.
- a market box -> opens a detail panel below the treemap.

Every click that changes the treemap's node set also clears the "treemap"
widget's own selection state (st.session_state.pop) before rerunning.
Streamlit remembers a plotly selection by point *index*, not by id - without
this, a stale index from the old figure gets silently reinterpreted against
whatever ends up at that same index in the next figure (the old "back button
shows the wrong thing" bug). The one click that does NOT change the node set
- clicking a market leaf while staying at the same drill level - deliberately
skips st.rerun() instead: nothing about the treemap needs to change, so
forcing a rerun would just re-trigger the same stale-selection handling on
every future rerun.
"""

# ---------- Imports ----------

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import streamlit as st

from common import (
    COIN_COLORS, BUCKET_COLOR, LATEST_SNAPSHOT_CTE, get_connection, load_coins,
    render_shared_filters, closed_filter_where, pick_bucket, bucket_sql,
    other_label, render_market_detail_panel,
)

TOP_N = 300


# ---------- Color helpers ----------

def shade_hex(hex_color: str, index: int) -> str:
    """A handful of lightness variants of a base color, cycled - just enough
    to visually separate neighboring boxes in the same coin's group."""
    steps = [0, -14, 10, -24, 18, -32, 24]
    pct = steps[index % len(steps)]
    r, g, b = int(hex_color[1:3], 16), int(hex_color[3:5], 16), int(hex_color[5:7], 16)
    if pct >= 0:
        r += int((255 - r) * pct / 100)
        g += int((255 - g) * pct / 100)
        b += int((255 - b) * pct / 100)
    else:
        f = 1 + pct / 100
        r, g, b = int(r * f), int(g * f), int(b * f)
    return f"#{r:02x}{g:02x}{b:02x}"


# ---------- Data loading ----------

@st.cache_data
def load_coin_series(coin_ids: tuple, start: str, end_exclusive: str, status: str) -> pd.DataFrame:
    if not coin_ids:
        return pd.DataFrame(columns=["coin_id", "coin_name", "series_id", "series_title",
                                      "volume", "n_events", "n_markets"])
    conn = get_connection()
    query = LATEST_SNAPSHOT_CTE + f"""
    SELECT c.id AS coin_id, c.name AS coin_name,
           COALESCE(s.id, 'NONE') AS series_id, COALESCE(s.title, 'No series') AS series_title,
           COALESCE(SUM(ls.volume_num), 0) AS volume,
           COUNT(DISTINCT e.id) AS n_events,
           COUNT(DISTINCT m.id) AS n_markets
    FROM markets m
    JOIN coins c ON c.id = m.coin_id
    LEFT JOIN events e ON e.id = m.event_id
    LEFT JOIN series s ON s.id = e.series_id
    LEFT JOIN latest_snapshot ls ON ls.market_id = m.id
    WHERE c.id = ANY(%s) AND m.start_date >= %s AND m.start_date < %s
    {closed_filter_where(status)}
    GROUP BY c.id, c.name, s.id, s.title
    """
    df = pd.read_sql(query, conn, params=[list(coin_ids), start, end_exclusive])
    conn.close()
    return df


@st.cache_data
def load_series_events(coin_id: str, series_id: str, start: str, end_exclusive: str, status: str) -> pd.DataFrame:
    conn = get_connection()
    # "No series" markets have series_id IS NULL in the database - the 'NONE'
    # sentinel is only how the treemap labels that bucket, comparing e.series_id
    # to the literal string 'NONE' would never match anything. Unlike a real
    # series_id (globally unique, so implicitly already scoped to one coin),
    # NULL isn't coin-specific - several coins have their own "no series"
    # events, so this always filters on m.coin_id too, or "No series" would
    # mix in every other coin's series-less events as well.
    if series_id == "NONE":
        series_where, params = "e.series_id IS NULL", [coin_id, start, end_exclusive]
    else:
        series_where, params = "e.series_id = %s", [coin_id, series_id, start, end_exclusive]

    query = LATEST_SNAPSHOT_CTE + f"""
    SELECT e.id AS event_id, e.title AS event_title,
           COALESCE(SUM(ls.volume_num), 0) AS volume,
           COUNT(DISTINCT m.id) AS n_markets
    FROM markets m
    JOIN events e ON e.id = m.event_id
    LEFT JOIN latest_snapshot ls ON ls.market_id = m.id
    WHERE m.coin_id = %s AND {series_where} AND m.start_date >= %s AND m.start_date < %s
    {closed_filter_where(status)}
    GROUP BY e.id, e.title
    ORDER BY volume DESC
    """
    df = pd.read_sql(query, conn, params=params)
    conn.close()
    return df


@st.cache_data
def load_event_markets(event_id: str, start: str, end_exclusive: str, status: str) -> pd.DataFrame:
    conn = get_connection()
    query = LATEST_SNAPSHOT_CTE + f"""
    SELECT m.id AS market_id, COALESCE(m.question, m.slug, m.id) AS label,
           COALESCE(ls.volume_num, 0) AS volume
    FROM markets m
    LEFT JOIN latest_snapshot ls ON ls.market_id = m.id
    WHERE m.event_id = %s AND m.start_date >= %s AND m.start_date < %s
    {closed_filter_where(status)}
    ORDER BY volume DESC
    """
    df = pd.read_sql(query, conn, params=[event_id, start, end_exclusive])
    conn.close()
    return df


@st.cache_data
def load_bucketed_volume(coin_ids: tuple, start: str, end_exclusive: str, status: str,
                          series_id: str | None, event_id: str | None,
                          market_id: str | None = None, drill_coin_id: str | None = None) -> tuple[pd.DataFrame, str]:
    """Coin x time-bucket volume, scoped to whatever the treemap is drilled
    into (and further to a single market, if one was clicked). The bucket
    granularity adapts to the *actual* span of matching data, not the outer
    date filter - a drilled-into series confined to one afternoon gets fine
    buckets, not whatever the sidebar happens to say."""
    empty = pd.DataFrame(columns=["coin_id", "coin_name", "bucket", "volume", "n_markets"])
    if not coin_ids:
        return empty, "day"

    conn = get_connection()
    extra_join = ""
    extra_where = ""
    params = [list(coin_ids), start, end_exclusive]
    # most-specific-wins: series_id stays populated in the drill state even
    # after drilling further into one of its events, so event_id (and
    # market_id) must be checked first or the query never actually narrows
    # past the series level.
    if market_id:
        extra_where = "AND m.id = %s"
        params.append(market_id)
    elif event_id:
        extra_where = "AND m.event_id = %s"
        params.append(event_id)
    elif series_id:
        extra_join = "LEFT JOIN events e ON e.id = m.event_id"
        if series_id == "NONE":
            extra_where = "AND e.series_id IS NULL AND m.coin_id = %s"
            params.append(drill_coin_id)
        else:
            extra_where = "AND e.series_id = %s"
            params.append(series_id)

    span_query = LATEST_SNAPSHOT_CTE + f"""
    SELECT MIN(m.start_date), MAX(m.start_date)
    FROM markets m
    {extra_join}
    LEFT JOIN latest_snapshot ls ON ls.market_id = m.id
    WHERE m.coin_id = ANY(%s) AND m.start_date >= %s AND m.start_date < %s
    {extra_where}
    {closed_filter_where(status)}
    """
    span_start, span_end = pd.read_sql(span_query, conn, params=params).iloc[0]
    if pd.isna(span_start):
        conn.close()
        return empty, "day"

    granularity = pick_bucket(span_start, span_end)
    bucket_expr = bucket_sql("m.start_date", granularity)

    query = LATEST_SNAPSHOT_CTE + f"""
    SELECT c.id AS coin_id, c.name AS coin_name, {bucket_expr} AS bucket,
           COALESCE(SUM(ls.volume_num), 0) AS volume,
           COUNT(DISTINCT m.id) AS n_markets
    FROM markets m
    JOIN coins c ON c.id = m.coin_id
    {extra_join}
    LEFT JOIN latest_snapshot ls ON ls.market_id = m.id
    WHERE m.coin_id = ANY(%s) AND m.start_date >= %s AND m.start_date < %s
    {extra_where}
    {closed_filter_where(status)}
    GROUP BY c.id, c.name, bucket
    ORDER BY bucket
    """
    df = pd.read_sql(query, conn, params=params)

    # Complete calendar grid across the actual span (not the outer date
    # filter), so a bucket with no matching market counts as a real zero
    # instead of just being absent.
    step = {"5min": "5 minutes", "hour": "1 hour", "day": "1 day",
            "week": "7 days", "month": "1 month"}[granularity]
    trunc = bucket_sql("%s::timestamptz", granularity)
    grid_query = f"SELECT generate_series({trunc}, {trunc}, %s::interval) AS bucket"
    all_buckets = pd.read_sql(grid_query, conn, params=[span_start, span_end, step])
    conn.close()

    coins_present = df[["coin_id", "coin_name"]].drop_duplicates()
    grid = coins_present.merge(all_buckets, how="cross")
    df = grid.merge(df, on=["coin_id", "coin_name", "bucket"], how="left", indicator=True)
    # has_market distinguishes "no market at all in this bucket" (blank cell,
    # nothing to say) from "a market was here and recorded zero" (a real,
    # meaningful zero) - both fillna to 0, but only the latter should count
    # toward a share or average, or get colored in.
    df["has_market"] = df["_merge"] == "both"
    df["volume"] = df["volume"].fillna(0)
    df["n_markets"] = df["n_markets"].fillna(0)
    df = df.drop(columns="_merge")
    return df, granularity


# ---------- Treemap builders ----------

def build_coin_series_treemap(df: pd.DataFrame) -> go.Figure:
    coin_totals = df.groupby(["coin_id", "coin_name"], as_index=False).agg(
        volume=("volume", "sum"), n_events=("n_events", "sum"))

    ids, labels, parents, values, colors, counts = [], [], [], [], [], []
    for row in coin_totals.itertuples():
        ids.append(f"coin:{row.coin_id}")
        labels.append(row.coin_name)
        parents.append("")
        values.append(row.volume)
        colors.append(COIN_COLORS.get(row.coin_id, BUCKET_COLOR))
        counts.append(row.n_events)

    for coin_id, group in df.groupby("coin_id"):
        base = COIN_COLORS.get(coin_id, BUCKET_COLOR)
        group = group.sort_values("volume", ascending=False).reset_index(drop=True)
        for i, row in group.iterrows():
            ids.append(f"series:{coin_id}:{row.series_id}")
            labels.append(row.series_title)
            parents.append(f"coin:{coin_id}")
            values.append(row.volume)
            colors.append(BUCKET_COLOR if row.series_id == "NONE" else shade_hex(base, i))
            counts.append(row.n_events)

    fig = go.Figure(go.Treemap(
        ids=ids, labels=labels, parents=parents, values=values,
        branchvalues="total",
        marker=dict(colors=colors, line=dict(width=1, color="#fcfcfb")),
        texttemplate="<b>%{label}</b><br>$%{value:,.2f}",
        customdata=counts,
        hovertemplate="<b>%{label}</b><br>Volume: $%{value:,.2f}<br>Events: %{customdata}<extra></extra>",
    ))
    fig.update_layout(margin=dict(t=8, l=4, r=4, b=4), height=620)
    return fig


def build_flat_treemap(df: pd.DataFrame, label_col: str, id_col: str, base_color: str, node_kind: str,
                        top_n: int = TOP_N, offset: int = 0,
                        count_col: str | None = None, count_label: str = "Markets") -> go.Figure:
    df = df.sort_values("volume", ascending=False).reset_index(drop=True)
    # offset pages through the sorted list instead of always starting at 0 -
    # clicking "N more" advances it by top_n so that bucket drills into the
    # next slice rather than dead-ending.
    page = df.iloc[offset:offset + top_n]
    remaining = df.iloc[offset + top_n:]

    ids, labels, values, colors, counts = [], [], [], [], []
    for i, row in page.iterrows():
        ids.append(f"{node_kind}:{row[id_col]}")
        labels.append(row[label_col])
        values.append(row["volume"])
        colors.append(shade_hex(base_color, i))
        if count_col:
            counts.append(row[count_col])

    if len(remaining) > 0:
        ids.append(f"{node_kind}:other")
        labels.append(other_label(len(remaining), f"{node_kind}s"))
        values.append(remaining["volume"].sum())
        colors.append(BUCKET_COLOR)
        if count_col:
            counts.append(remaining[count_col].sum())

    hover = "<b>%{label}</b><br>Volume: $%{value:,.2f}"
    extra_kwargs = {}
    if count_col:
        hover += f"<br>{count_label}: %{{customdata}}"
        extra_kwargs["customdata"] = counts
    hover += "<extra></extra>"

    fig = go.Figure(go.Treemap(
        ids=ids, labels=labels, parents=[""] * len(ids), values=values,
        marker=dict(colors=colors, line=dict(width=1, color="#fcfcfb")),
        hovertemplate=hover, **extra_kwargs,
    ))
    fig.update_layout(margin=dict(t=8, l=4, r=4, b=4), height=620)
    return fig


# ---------- Page ----------

st.title("Crypto Markets Dashboard")
st.caption(
    "Treemap: volume by coin, drillable into series -> events -> markets. Heatmap and line chart "
    "below scope to whatever the treemap is currently drilled into."
)

coins_df = load_coins()
name_by_id = dict(zip(coins_df["id"], coins_df["name"]))
name_color_map = {row.name: COIN_COLORS.get(row.id, BUCKET_COLOR) for row in coins_df.itertuples()}

ROOT_DRILL = {"level": "coin", "coin_id": None, "coin_name": None,
              "series_id": None, "series_title": None,
              "event_id": None, "event_title": None, "offset": 0}

if "drill" not in st.session_state:
    st.session_state.drill = dict(ROOT_DRILL)
if "isolate_coin" not in st.session_state:
    st.session_state.isolate_coin = None
if "selected_market_id" not in st.session_state:
    st.session_state.selected_market_id = None


def goto(**updates) -> None:
    """Apply session_state updates and rerun, first dropping the treemap
    widget's own remembered selection - see the module docstring for why
    that's needed whenever the node set is about to change."""
    for key, value in updates.items():
        st.session_state[key] = value
    st.session_state.pop("treemap", None)
    st.rerun()


with st.sidebar:
    selected_ids, start_date, end_date = render_shared_filters(coins_df)
    st.header("Market status")
    show_open = st.checkbox("Open", value=True, key="status_open")
    show_closed = st.checkbox("Closed", value=True, key="status_closed")
    if show_open and show_closed:
        status = "All"
    elif show_open:
        status = "Open only"
    elif show_closed:
        status = "Closed only"
    else:
        status = "None"

if not selected_ids:
    st.warning("Select at least one cryptocurrency.")
    st.stop()
if status == "None":
    st.warning("Select at least one market status (Open or Closed).")
    st.stop()
if start_date > end_date:
    st.warning("Start date is after end date.")
    st.stop()

drill = st.session_state.drill
effective_coin_ids = (st.session_state.isolate_coin,) if st.session_state.isolate_coin else selected_ids
start_str = str(start_date)
end_exclusive = (pd.Timestamp(end_date) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")

# ---- breadcrumb / back navigation ----
crumbs = ["All coins"]
if drill["coin_name"]:
    crumbs.append(drill["coin_name"])
if drill["series_title"]:
    crumbs.append(drill["series_title"])
if drill["event_title"]:
    crumbs.append(drill["event_title"])

bc1, bc2 = st.columns([1, 8])
with bc1:
    if drill["level"] != "coin":
        if st.button("← Back"):
            if drill["level"] == "event":
                goto(drill={**drill, "level": "series", "event_id": None, "event_title": None, "offset": 0},
                     selected_market_id=None)
            else:
                goto(drill=dict(ROOT_DRILL), selected_market_id=None)
with bc2:
    st.caption(" › ".join(crumbs))

if st.session_state.isolate_coin:
    ic1, ic2 = st.columns([6, 1])
    ic1.info(f"Filtered to **{name_by_id.get(st.session_state.isolate_coin, st.session_state.isolate_coin)}** only (clicked).")
    if ic2.button("Clear filter"):
        goto(isolate_coin=None, selected_market_id=None)

if st.session_state.selected_market_id:
    im1, im2 = st.columns([6, 1])
    im1.info("Heatmap and line chart filtered to **1 market** only (clicked).")
    if im2.button("Clear market filter"):
        goto(selected_market_id=None)

# ---- main treemap ----
if drill["level"] == "coin":
    df = load_coin_series(effective_coin_ids, start_str, end_exclusive, status)
    if df.empty:
        st.warning("No data for this selection.")
        st.stop()
    total_volume, total_markets = df["volume"].sum(), df["n_markets"].sum()
elif drill["level"] == "series":
    df = load_series_events(drill["coin_id"], drill["series_id"], start_str, end_exclusive, status)
    if df.empty:
        st.warning("No events found for this series in this date window.")
        st.stop()
    total_volume, total_markets = df["volume"].sum(), df["n_markets"].sum()
else:
    df = load_event_markets(drill["event_id"], start_str, end_exclusive, status)
    if df.empty:
        st.warning("No markets found for this event in this date window.")
        st.stop()
    total_volume, total_markets = df["volume"].sum(), len(df)

m1, m2 = st.columns(2)
m1.metric("Total Volume", f"${total_volume:,.2f}")
m2.metric("Number of markets", f"{int(total_markets):,}")

if drill["level"] == "coin":
    st.subheader("Volume by coin → series")
    fig = build_coin_series_treemap(df)
elif drill["level"] == "series":
    st.subheader(f"Events in “{drill['series_title']}”")
    fig = build_flat_treemap(df, "event_title", "event_id", COIN_COLORS.get(drill["coin_id"], BUCKET_COLOR),
                              "event", offset=drill.get("offset", 0), count_col="n_markets", count_label="Markets")
else:
    st.subheader(f"Markets in “{drill['event_title']}”")
    fig = build_flat_treemap(df, "label", "market_id", COIN_COLORS.get(drill["coin_id"], BUCKET_COLOR),
                              "market", offset=drill.get("offset", 0))

tree_event = st.plotly_chart(fig, on_select="rerun", selection_mode=["points"], key="treemap")

if tree_event and tree_event.selection and tree_event.selection["points"]:
    pt = tree_event.selection["points"][0]
    # Streamlit's treemap selection doesn't surface `customdata`, only `id`/
    # `label` - so the node kind/ids are recovered by parsing the `id` string
    # we built the tree with ("coin:<id>", "series:<coin_id>:<series_id>", ...).
    node_id = pt.get("id", "")
    label = pt.get("label", "")
    parts = node_id.split(":")
    kind = parts[0] if parts else ""

    if kind == "coin":
        goto(isolate_coin=parts[1], selected_market_id=None)
    elif kind == "series" and len(parts) == 3:
        goto(drill={"level": "series", "coin_id": parts[1], "coin_name": name_by_id.get(parts[1], parts[1]),
                    "series_id": parts[2], "series_title": label,
                    "event_id": None, "event_title": None, "offset": 0},
             selected_market_id=None)
    elif kind == "event" and len(parts) == 2 and parts[1] == "other":
        # "N more" - page into the next slice of events instead of dead-ending.
        goto(drill={**drill, "offset": drill.get("offset", 0) + TOP_N})
    elif kind == "event" and len(parts) == 2:
        goto(drill={**drill, "level": "event", "event_id": parts[1], "event_title": label, "offset": 0},
             selected_market_id=None)
    elif kind == "market" and len(parts) == 2 and parts[1] == "other":
        # same idea, one level down - page into the next slice of markets.
        goto(drill={**drill, "offset": drill.get("offset", 0) + TOP_N})
    elif kind == "market" and len(parts) == 2:
        # Deliberately no goto()/rerun here - the drill level and node set
        # don't change, so the rest of this same script pass already reads
        # the updated selected_market_id a few lines down.
        st.session_state.selected_market_id = parts[1]

render_market_detail_panel()

# ---- heatmap + line chart ----
bucket_df, granularity = load_bucketed_volume(
    effective_coin_ids, start_str, end_exclusive, status,
    drill["series_id"] if drill["level"] in ("series", "event") else None,
    drill["event_id"] if drill["level"] == "event" else None,
    st.session_state.selected_market_id,
    drill["coin_id"],
)

st.subheader("Volume Share Heatmap")
st.caption(
    f"Each cell is that {granularity} bucket's share of the grand total across every coin currently "
    "shown - if the treemap is isolated to one coin, that's equivalent to a share of that coin's own "
    "total; with several coins shown it's a genuine cross-coin share. Blank cells had no market at "
    "all in that bucket (not a real zero)."
)

if bucket_df.empty:
    st.warning("No markets in this window for the current selection.")
else:
    grand_total = bucket_df.loc[bucket_df["has_market"], "volume"].sum()
    bucket_df["share_pct"] = 100 * bucket_df["volume"] / grand_total if grand_total else pd.NA
    bucket_df.loc[~bucket_df["has_market"], "share_pct"] = pd.NA

    coin_order = [c for c in coins_df["name"] if c in bucket_df["coin_name"].unique()]
    pivot = bucket_df.pivot(index="coin_name", columns="bucket", values="share_pct").reindex(coin_order)
    vol_pivot = bucket_df.pivot(index="coin_name", columns="bucket", values="volume").reindex(coin_order)

    # share is always >= 0 by construction, so a single white->green hue
    # (not a diverging blue/red one) reads more naturally than a deviation.
    finite = bucket_df["share_pct"].dropna()
    zmax = finite.max() if not finite.empty else 100

    fig_heat = px.imshow(
        pivot, aspect="auto", color_continuous_scale=["#ffffff", "#1f8a4c"], zmin=0, zmax=zmax,
        labels=dict(x=f"Time ({granularity} buckets)", y="Coin", color="share of grand total (%)"),
    )
    # Numeric format specs on hover tokens (%{z:.2f}, %{customdata:.2f},
    # zhoverformat) are unreliable in this Plotly build - confirmed via direct
    # JS inspection that the format spec gets silently dropped, and a 3-D
    # numeric customdata array crashes the renderer outright. Sidestepped by
    # formatting the text in Python and passing ready-made strings through
    # customdata instead.
    vol_text = vol_pivot.map(lambda v: "n/a" if pd.isna(v) else f"${v:,.2f}")
    share_text = pivot.map(lambda v: "no markets in this bucket" if pd.isna(v) else f"{v:.2f}% of grand total")
    customdata = np.dstack([vol_text.values, share_text.values])
    fig_heat.update_traces(
        customdata=customdata,
        hovertemplate="%{y}<br>%{x}<br>volume: %{customdata[0]}<br>%{customdata[1]}<extra></extra>",
    )
    fig_heat.update_coloraxes(colorbar_tickformat=".2f")
    st.plotly_chart(fig_heat, width="stretch")

st.subheader("Volume per coin, over time")
if bucket_df.empty:
    st.warning("No markets in this window for the current selection.")
else:
    chart_mode = st.radio("Show", ["Volume", "Market count"], horizontal=True, key="line_chart_mode")
    if chart_mode == "Volume":
        y_col, y_title = "volume", "Volume ($)"
    else:
        y_col, y_title = "n_markets", "Number of markets"

    fig_ts = px.line(bucket_df.sort_values("bucket"), x="bucket", y=y_col, color="coin_name",
                      color_discrete_map=name_color_map, markers=True)
    fig_ts.update_traces(hovertemplate="%{y:,.0f}<extra></extra>" if chart_mode == "Market count"
                          else "$%{y:,.2f}<extra></extra>")
    fig_ts.update_layout(xaxis_title=f"Time ({granularity} buckets)", yaxis_title=y_title,
                          hovermode="x unified")
    st.plotly_chart(fig_ts, width="stretch")
