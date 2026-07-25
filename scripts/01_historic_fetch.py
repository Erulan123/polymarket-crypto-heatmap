# ---------- Description ----------

"""
One-time (but resumable) historic crawl of Polymarket markets via the gamma
keyset API, ordered by id from highest to lowest (newest to oldest).

There is exactly one crawl per status ("open" / "closed"). Rerunning the
script resumes automatically from the last saved checkpoint; --fresh wipes
that status's data and state so it starts over from scratch.

Data is written in CHUNK_SIZE-sized files (open_001.jsonl, open_002.jsonl,
...) instead of one giant growing file, so only the chunk currently being
written can ever need trimming on restart -- every earlier chunk already has
exactly CHUNK_SIZE confirmed lines and is never touched again.

The state file holds exactly one checkpoint: the current cursor, chunk
position, and totals. Every page fetched (LIMIT markets) is written to the
chunk file, fsynced, and the state file is atomically rewritten (temp file +
rename) to match -- so the two are always in sync, and a crash can only ever
cost you the one page in flight. Safe to interrupt and rerun any time.

first_started_at is recorded the moment the run begins -- before the first
request is even sent, not after it succeeds. update_fetch.py's first (bootstrap)
run uses this timestamp as its cutoff and re-sweeps everything with
updatedAt > first_started_at. Recording it before the crawl makes any request
guarantees that window covers every market that could have changed while the
crawl was in flight, even one that changes mid-crawl and gets passed over by
the id-ordered pagination.

CLI usage:
    python 01_historic_fetch.py --status open
    python 01_historic_fetch.py --status closed
    python 01_historic_fetch.py --status open --fresh

Programmatic usage:
    from importlib import import_module
    historic_fetch = import_module("01_historic_fetch")
    historic_fetch.fetch_historic_markets(status="open")
"""

# ---------- Imports ----------

import argparse
import json
import os
import time
import requests
from datetime import datetime, timezone

# ---------- Base parameters ----------

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GAMMA_URL = "https://gamma-api.polymarket.com/markets/keyset"
LIMIT = 100
CHUNK_SIZE = 100_000   # markets per data file
PROGRESS_EVERY = 1000  # print a progress line roughly every N markets
MAX_RETRIES = 3        # retries for a transient network error before giving up on this run

DATA_DIR = os.path.join(REPO_ROOT, "data", "raw", "historic_fetch")
STATE_DIR = os.path.join(REPO_ROOT, "data", "states", "historic_fetch")


# ---------- Path helpers ----------

def chunk_path(status, chunk_index):
    return os.path.join(DATA_DIR, status, f"{status}_{chunk_index:03d}.jsonl")


def state_path(status):
    return os.path.join(STATE_DIR, f"{status}_state.json")


def now_iso():
    """UTC, timezone-aware ISO 8601 -- independent of the machine's local
    clock/timezone setting or apparent location (VPN etc.). Every timestamp
    in this pipeline is anchored to UTC so comparisons stay correct no matter
    where the script runs."""
    return datetime.now(timezone.utc).isoformat()


# ---------- State I/O ----------

def load_state(status):
    path = state_path(status)
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)


def save_state(state):
    """Atomically overwrites the state file with this one checkpoint (temp
    file + rename) -- the file never grows, so checkpointing after every
    single page costs one small write, not an ever-growing log. Windows can
    momentarily lock the destination during the rename, so retry briefly."""
    os.makedirs(STATE_DIR, exist_ok=True)
    path = state_path(state["status"])
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
        f.flush()
        os.fsync(f.fileno())
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.2)
    os.replace(tmp, path)  # last attempt: let it raise if still locked


def checkpoint(out, status, first_started_at, chunk_index, lines_in_chunk,
               next_cursor, total_fetched, done):
    """The single save point: fsyncs the chunk file currently being written
    (without closing it, so the crawl can keep appending) and atomically
    rewrites the state file to match. Called after every page, and again
    whenever the run pauses (chunk boundary, completion, interruption, or a
    network error) -- there's only ever this one checkpoint path."""
    out.flush()
    os.fsync(out.fileno())
    save_state({
        "status": status,
        "first_started_at": first_started_at,
        "checkpoint_written_at": now_iso(),
        "chunk_index": chunk_index,
        "lines_in_chunk": lines_in_chunk,
        "next_cursor": next_cursor,
        "total_fetched": total_fetched,
        "done": done,
    })


# ---------- Chunk file helpers ----------

def count_lines(path):
    if not os.path.exists(path):
        return 0
    with open(path) as f:
        return sum(1 for _ in f)


def trim_chunk_file(path, expected_lines):
    """Trim the chunk file we're resuming into back to exactly the number of
    lines the last checkpoint confirmed, discarding any unconfirmed tail left
    by a previous interrupted run. Done atomically so a crash mid-trim can't
    corrupt the file."""
    lines_present = count_lines(path)
    if lines_present == expected_lines:
        return
    if lines_present < expected_lines:
        print(f"!! {path} has {lines_present} lines but state expects {expected_lines}. Stopping -- investigate.")
        raise SystemExit(1)

    with open(path) as f:
        lines = f.readlines()
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.writelines(lines[:expected_lines])
    os.replace(tmp, path)
    print(f"Trimmed {path}: discarded {lines_present - expected_lines} unconfirmed line(s) from a previous interrupted run.")


def clean_run(status):
    """Deletes every data chunk and the state file for this status, so the
    next call starts from scratch instead of resuming."""
    removed = []
    data_dir = os.path.join(DATA_DIR, status)
    prefix = f"{status}_"
    if os.path.isdir(data_dir):
        for name in os.listdir(data_dir):
            if name.startswith(prefix) and name.endswith(".jsonl"):
                path = os.path.join(data_dir, name)
                os.remove(path)
                removed.append(path)

    sp = state_path(status)
    if os.path.exists(sp):
        os.remove(sp)
        removed.append(sp)

    if removed:
        print(f"--fresh: removed {len(removed)} file(s) for {status}:")
        for p in removed:
            print(f"  {p}")
    else:
        print(f"--fresh: nothing to remove for {status} (already clean).")


# ---------- Fetch ----------

def fetch_page(session, closed_str, after_cursor=None):
    """Fetches one page of markets, newest-by-id first."""
    params = {
        "limit": LIMIT,
        "order": "id",
        "ascending": "false",  # newest -> oldest
        "closed": closed_str,
    }
    if after_cursor:
        params["after_cursor"] = after_cursor

    for attempt in range(MAX_RETRIES):
        try:
            resp = session.get(GAMMA_URL, params=params, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            return data.get("markets", []), data.get("next_cursor")
        except requests.RequestException:
            if attempt == MAX_RETRIES - 1:
                raise
            time.sleep(2 ** attempt)


def fetch_historic_markets(status, chunk_size=CHUNK_SIZE, progress_every=PROGRESS_EVERY, fresh=False):
    """Crawls every market of the given status, newest-by-id first, picking
    up wherever this status last left off (or starting over if fresh=True).
    Returns a small summary dict so callers don't have to parse stdout."""
    closed_str = "true" if status == "closed" else "false"
    os.makedirs(os.path.join(DATA_DIR, status), exist_ok=True)

    if fresh:
        clean_run(status)

    state = load_state(status)
    if state and state["done"]:
        print(f"{status}: already fully fetched ({state['total_fetched']} markets). Nothing to do.")
        return {"status": status, "total_fetched": state["total_fetched"], "done": True}

    # Recorded now, before the first request goes out -- see module docstring.
    first_started_at = state["first_started_at"] if state else now_iso()
    after_cursor = state["next_cursor"] if state else None
    total_fetched = state["total_fetched"] if state else 0
    chunk_index = state["chunk_index"] if state else 1
    lines_in_chunk = state["lines_in_chunk"] if state else 0

    # Trim the chunk we're resuming into back to exactly what the last
    # checkpoint confirmed, then roll over to a fresh chunk if that one was full.
    trim_chunk_file(chunk_path(status, chunk_index), lines_in_chunk)
    if lines_in_chunk >= chunk_size:
        chunk_index += 1
        lines_in_chunk = 0

    print(f"Starting {status} historic fetch | {total_fetched} markets already saved "
          f"(chunk {chunk_index:03d}) | first_started_at={first_started_at} | resuming from cursor={after_cursor}")

    session = requests.Session()
    start_time = time.time()
    fetched_this_run = 0
    out = open(chunk_path(status, chunk_index), "a")

    try:
        while True:
            markets, next_cursor = fetch_page(session, closed_str, after_cursor)
            if not markets:
                break

            for m in markets:
                out.write(json.dumps(m) + "\n")

            total_fetched += len(markets)
            fetched_this_run += len(markets)
            lines_in_chunk += len(markets)
            after_cursor = next_cursor
            last_market = markets[-1]

            checkpoint(out, status, first_started_at, chunk_index, lines_in_chunk, after_cursor, total_fetched, False)

            if total_fetched % progress_every < LIMIT:
                elapsed = time.time() - start_time
                rate = fetched_this_run / elapsed if elapsed > 0 else 0
                print(f"  {total_fetched} markets total ({fetched_this_run} this run) | "
                      f"{elapsed:.1f}s elapsed | {rate:.1f} markets/sec | "
                      f"last id={last_market.get('id')} createdAt={last_market.get('createdAt')}")

            if not next_cursor:
                break

            # crossed a chunk boundary -> seal this chunk, start a fresh one
            if lines_in_chunk >= chunk_size:
                out.close()
                print(f"  chunk {chunk_index:03d} sealed at {lines_in_chunk} markets")
                chunk_index += 1
                lines_in_chunk = 0
                out = open(chunk_path(status, chunk_index), "a")

    except KeyboardInterrupt:
        checkpoint(out, status, first_started_at, chunk_index, lines_in_chunk, after_cursor, total_fetched, False)
        out.close()
        print(f"\nInterrupted at {total_fetched} markets ({fetched_this_run} fetched this run). "
              f"Progress saved -- rerun the same command to resume.")
        return {"status": status, "total_fetched": total_fetched, "done": False}
    except requests.RequestException as e:
        checkpoint(out, status, first_started_at, chunk_index, lines_in_chunk, after_cursor, total_fetched, False)
        out.close()
        print(f"\nNetwork error after {total_fetched} markets: {e}. Progress saved -- rerun to resume.")
        return {"status": status, "total_fetched": total_fetched, "done": False}

    checkpoint(out, status, first_started_at, chunk_index, lines_in_chunk, after_cursor, total_fetched, True)
    out.close()
    print(f"Done. {total_fetched} total {status} markets saved across {chunk_index} file(s).")
    return {"status": status, "total_fetched": total_fetched, "done": True}


# ---------- Entry point ----------

def main():
    parser = argparse.ArgumentParser(description="Historic crawl of Polymarket markets, newest-by-id first.")
    parser.add_argument("--status", choices=["open", "closed"], required=True)
    parser.add_argument("--chunk-size", type=int, default=CHUNK_SIZE)
    parser.add_argument("--fresh", action="store_true")
    args = parser.parse_args()
    fetch_historic_markets(status=args.status, chunk_size=args.chunk_size, fresh=args.fresh)


if __name__ == "__main__":
    main()
