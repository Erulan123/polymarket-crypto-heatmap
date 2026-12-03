"""
Sequences the existing scripts (02 -> 03 -> 04) into one command, in two modes:

--target local (default): runs each script's own entrypoint in order (fetch
open -> fetch closed -> filter -> transform) - same local files under
data/raw and data/states as running them by hand. Always writes to
DATABASE_URL (.env), whichever database that currently points at.

--target remote: what the GitHub Actions cron calls. Runs entirely off the
cutoff already sitting in db_state - no data/raw, no data/states, since a GH
runner's disk doesn't survive between scheduled runs:
  - fetch cutoff comes from db_state, not the local update-state files.
  - 02's fetch and 03's filtering run against a throwaway scratch directory,
    so testing --target remote locally can't touch your real local history.
  - no file-discovery/dedup tracking needed - each run has exactly one
    freshly-fetched file.
  - the transform runs once on that one scratch file, nothing to resume through.
  - still writes a transform_runs row and a refreshed db_state row, so the
    database's own history stays complete regardless of which mode touched it.

Bootstrap: the first --target remote run for a status needs a db_state row
to already exist - seed it manually once before turning the schedule on.

CLI usage:
    python scripts/05_run_pipeline.py                           # local, both statuses
    python scripts/05_run_pipeline.py --target local --status open
    python scripts/05_run_pipeline.py --target remote --status open
"""

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from importlib import import_module

import psycopg2
from dotenv import load_dotenv

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(REPO_ROOT, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

update_fetch = import_module("02_update_fetch")
crypto_filter = import_module("03_optimized_crypto_filter")
sql_transform = import_module("04_sql_transform")


# ---------- local mode ----------

def run_local(database_url, statuses, full=False):
    for status in statuses:
        result = update_fetch.fetch_updates(status=status)
        if not result["done"]:
            raise SystemExit(f"{status}: update fetch did not complete "
                              f"({result.get('stop_reason')}); aborting pipeline run.")
        print(f"  {status}: fetched {result['total_fetched']} updated markets")

    crypto_filter.main()

    conn = psycopg2.connect(database_url)
    try:
        sql_transform.run_transform(conn, full=full)
    finally:
        conn.close()


# ---------- remote mode ----------

def latest_db_state(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT open_cutoff, closed_cutoff FROM db_state ORDER BY id DESC LIMIT 1")
        return cur.fetchone()


def refresh_db_state_remote(conn, status, new_cutoff):
    """Carries the untouched status's cutoff forward from the latest row -
    only the status this run fetched actually changes."""
    row = latest_db_state(conn)
    open_cutoff = new_cutoff if status == "open" else (row[0] if row else None)
    closed_cutoff = new_cutoff if status == "closed" else (row[1] if row else None)
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO db_state (open_cutoff, closed_cutoff) VALUES (%s, %s)",
            (open_cutoff, closed_cutoff),
        )
    conn.commit()


def run_remote_status(conn, status, scratch_dir, cutoff):
    if cutoff is None:
        raise SystemExit(
            f"db_state has no cutoff for status={status!r} yet - remote mode has no local "
            f"historic-fetch state to fall back to on a fresh runner. Seed a db_state row "
            f"manually first; see the Reproducibility section in README.md."
        )

    # Redirect 02's file I/O into this run's scratch dir - never touches data/raw or data/states.
    update_fetch.DATA_DIR = os.path.join(scratch_dir, "raw", "updates")
    update_fetch.STATE_DIR = os.path.join(scratch_dir, "states", "updates")
    os.makedirs(update_fetch.STATE_DIR, exist_ok=True)
    with open(update_fetch.own_state_path(status), "w", encoding="utf-8") as f:
        f.write(json.dumps({"run_started_at": cutoff.isoformat()}) + "\n")

    run_started_at = datetime.now(timezone.utc)
    result = update_fetch.fetch_updates(status=status)
    if not result["done"]:
        raise SystemExit(f"{status}: update fetch did not complete "
                          f"({result.get('stop_reason')}); aborting, cutoff unchanged.")

    # filter this run's one fresh file directly - nothing else to compare it against
    terms = crypto_filter.load_dictionary()
    filtered_path = os.path.join(scratch_dir, f"{status}_filtered.jsonl")
    n_matched = 0
    with open(result["output_file"], encoding="utf-8") as fin, \
            open(filtered_path, "w", encoding="utf-8") as fout:
        for line in fin:
            m = json.loads(line)
            if not crypto_filter.classify(m, terms):
                continue
            n_matched += 1
            fout.write(line if line.endswith("\n") else line + "\n")

    # Transform this one-shot delta directly - fresh file, nothing to resume through.
    sql_transform.MARKETS_PATH = filtered_path
    coin_ref, series_rows, event_rows, market_rows, snapshot_rows, lines_read = sql_transform.transform(0)

    with conn.cursor() as cur:
        n_inserted = sql_transform.upsert_all(cur, coin_ref, series_rows, event_rows, market_rows, snapshot_rows)
    conn.commit()

    run_finished_at = datetime.now(timezone.utc)
    sql_transform.record_transform_run(conn, "remote", run_started_at, run_finished_at,
                                        0, lines_read, len(market_rows))
    refresh_db_state_remote(conn, status, run_started_at)
    sql_transform.refresh_latest_snapshot(conn)

    total_fetched = result["total_fetched"] + result["overshoot_fetched"]
    print(f"  {status}: {n_matched}/{total_fetched} fetched markets matched  "
          f"markets={len(market_rows):,}  new snapshots={len(snapshot_rows):,} "
          f"({n_inserted:,} inserted)")


def run_remote(database_url, statuses):
    conn = psycopg2.connect(database_url)
    try:
        row = latest_db_state(conn)
        cutoffs = {"open": row[0] if row else None, "closed": row[1] if row else None}
        with tempfile.TemporaryDirectory(prefix="run_pipeline_remote_") as scratch_dir:
            for status in statuses:
                run_remote_status(conn, status, scratch_dir, cutoffs[status])
    finally:
        conn.close()


# ---------- entry point ----------

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", choices=["local", "remote"], default="local")
    parser.add_argument("--status", choices=["open", "closed", "both"], default="both")
    parser.add_argument("--full", action="store_true",
                         help="local target only: ignore transform_runs, reprocess the whole file")
    args = parser.parse_args()

    load_dotenv()
    database_url = os.environ["DATABASE_URL"]
    statuses = ["open", "closed"] if args.status == "both" else [args.status]
    print(f"run_pipeline: target={args.target} statuses={statuses}")

    if args.target == "local":
        run_local(database_url, statuses, full=args.full)
    else:
        run_remote(database_url, statuses)

    print("done")


if __name__ == "__main__":
    main()
