"""
Incremental sync of Polymarket markets, paired with 01_historic_fetch.py:
fetches everything whose updatedAt changed since the last run, newest-updated
first, stopping once it crosses the cutoff.

Cutoff is the previous run's own start time, not its finish time - so each
run's window overlaps the entire duration the previous run was executing,
catching anything that changed mid-run. The first run ever for a status uses
01_historic_fetch.py's first_started_at the same way.

overshoot (default: one page) keeps fetching past the cutoff as a safety
margin. Markets can share the exact same updatedAt, and if a tied group
straddles a page boundary, keyset pagination is only gap-free if the API
breaks ties consistently - not documented, so overshoot re-fetches a page's
worth of already-seen markets to close that gap. Harmless, since storage
upserts by id. Also doubles as an ordering check: any overshot market that
turns out to be above the cutoff means the descending-updatedAt assumption
this whole approach relies on doesn't hold. Pass --overshoot 0 to disable it.

A run only gets checkpointed (state appended, output kept) once it completes
in full - a partial run must not advance the cutoff past ground it never
actually scanned.

CLI usage:
    python 02_update_fetch.py --status open
    python 02_update_fetch.py --status open --overshoot 0      # disable the safety margin
    python 02_update_fetch.py --status open --overshoot 1000   # heavier verification pass

Programmatic usage:
    from importlib import import_module
    update_fetch = import_module("02_update_fetch")
    update_fetch.fetch_updates(status="open")
"""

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
PROGRESS_EVERY = 1000
MAX_RETRIES = 3
OVERSHOOT_DEFAULT = LIMIT  # one page's worth of at/below-cutoff markets, re-fetched as a safety margin

DATA_DIR = os.path.join(REPO_ROOT, "data", "raw", "updates")
STATE_DIR = os.path.join(REPO_ROOT, "data", "states", "updates")
HISTORIC_STATE_DIR = os.path.join(REPO_ROOT, "data", "states", "historic_fetch")


# ---------- Path helpers ----------

def output_path(status, timestamp):
    return os.path.join(DATA_DIR, status, f"{status}_update_{timestamp}.jsonl")


def own_state_path(status):
    return os.path.join(STATE_DIR, f"{status}_updates_state.jsonl")


def historic_state_path(status):
    return os.path.join(HISTORIC_STATE_DIR, f"{status}_state.json")


def now_iso():
    """UTC ISO 8601, same clock basis as 01_historic_fetch.py."""
    return datetime.now(timezone.utc).isoformat()


def filename_timestamp():
    # ':' isn't legal in Windows filenames, so swap for '-'
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S.%f")


def parse_iso(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


# ---------- State I/O ----------

def load_last_jsonl_line(path):
    """Last valid line wins - a crash mid-write leaves a truncated last
    line, so fall back to the one before it."""
    if not os.path.exists(path):
        return None
    with open(path) as f:
        lines = [line for line in f if line.strip()]
    for line in reversed(lines):
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            continue
    return None


def load_historic_state(status):
    path = historic_state_path(status)
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)


def determine_cutoff(status):
    """Returns (cutoff_time, is_bootstrap)."""
    own_last = load_last_jsonl_line(own_state_path(status))
    if own_last:
        return own_last["run_started_at"], False

    historic_state = load_historic_state(status)
    if not historic_state or not historic_state.get("done"):
        raise SystemExit(
            f"historic fetch for '{status}' isn't complete yet -- "
            f"run 01_historic_fetch.py --status {status} first."
        )
    return historic_state["first_started_at"], True


def append_run_state(status, run_started_at, run_finished_at, is_bootstrap,
                      cutoff_time_used, total_fetched, overshoot_fetched,
                      ordering_violations, stop_reason, output_file):
    """Appended once, only on a fully completed run - run_started_at becomes
    the next run's cutoff, so checkpointing a partial run would silently
    skip whatever it didn't get to."""
    entry = {
        "status": status,
        "run_started_at": run_started_at,
        "run_finished_at": run_finished_at,
        "is_bootstrap": is_bootstrap,
        "cutoff_time_used": cutoff_time_used,
        "total_fetched": total_fetched,
        "overshoot_fetched": overshoot_fetched,
        "ordering_violations": ordering_violations,
        "stop_reason": stop_reason,
        "output_file": output_file,
    }
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(own_state_path(status), "a") as f:
        f.write(json.dumps(entry) + "\n")
        f.flush()
        os.fsync(f.fileno())


# ---------- Fetch ----------

def fetch_page(session, closed_str, after_cursor):
    params = {
        "limit": LIMIT,
        "order": "updatedAt",
        "ascending": "false",  # newest -> oldest, so the cutoff check can stop early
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


def fetch_updates(status, progress_every=PROGRESS_EVERY, overshoot=OVERSHOOT_DEFAULT):
    """Runs one full incremental sync for the given status. Returns a
    summary dict.

    overshoot=0 stops at the first market at/below cutoff with no safety
    margin; every overshot market is still checked against the ordering
    assumption the cutoff-stop strategy relies on."""
    closed_str = "true" if status == "closed" else "false"
    cutoff_time, is_bootstrap = determine_cutoff(status)
    cutoff_dt = parse_iso(cutoff_time)

    run_started_at = now_iso()  # recorded BEFORE fetching -> becomes next run's cutoff
    timestamp = filename_timestamp()
    os.makedirs(os.path.join(DATA_DIR, status), exist_ok=True)
    final_path = output_path(status, timestamp)
    tmp_path = final_path + ".tmp"

    print(f"Starting {status} update sync | bootstrap={is_bootstrap} | "
          f"cutoff={cutoff_time}" + (f" | overshoot={overshoot}" if overshoot else ""))

    session = requests.Session()
    start_time = time.time()
    after_cursor = None
    total_fetched = 0       # markets strictly newer than cutoff_time -- the real update set
    overshoot_fetched = 0   # extra at/below-cutoff markets kept for verification only
    ordering_violations = 0
    crossed_at = None       # index (within total_fetched) where we first saw updatedAt <= cutoff
    last_updated_at = None     # raw string, for print messages only
    last_updated_at_dt = None  # parsed datetime, for comparisons
    stop_reason = None

    try:
        with open(tmp_path, "w") as f:
            while True:
                markets, next_cursor = fetch_page(session, closed_str, after_cursor)
                if not markets:
                    stop_reason = "no more markets"
                    break

                hit_cutoff = False
                for m in markets:
                    updated_at = m.get("updatedAt")
                    updated_at_dt = parse_iso(updated_at)

                    # order=updatedAt descending should never increase - a violation means
                    # the cutoff-stop strategy isn't safe. Compared as datetimes, not raw strings.
                    if last_updated_at_dt is not None and updated_at_dt > last_updated_at_dt:
                        ordering_violations += 1
                        print(f"  !! ordering violation: market {m.get('id')} updatedAt={updated_at} "
                              f"came after updatedAt={last_updated_at} in the same page/run")
                    last_updated_at = updated_at
                    last_updated_at_dt = updated_at_dt

                    if updated_at_dt > cutoff_dt:
                        if crossed_at is not None:
                            # already crossed below cutoff, now back above it - makes stopping early unsafe
                            ordering_violations += 1
                            print(f"  !! ordering violation: market {m.get('id')} updatedAt={updated_at} "
                                  f"reappeared ABOVE cutoff after we'd already crossed it")
                        f.write(json.dumps(m) + "\n")
                        total_fetched += 1
                        continue

                    if crossed_at is None:
                        crossed_at = total_fetched
                    if overshoot_fetched >= overshoot:
                        hit_cutoff = True
                        break
                    f.write(json.dumps(m) + "\n")
                    overshoot_fetched += 1

                if total_fetched and total_fetched % progress_every < LIMIT:
                    print(f"  {total_fetched} markets fetched | {time.time() - start_time:.1f}s elapsed")

                if hit_cutoff:
                    stop_reason = "reached cutoff" if overshoot == 0 else \
                        f"reached cutoff + {overshoot_fetched} overshoot (crossed at index {crossed_at})"
                    break
                if not next_cursor:
                    stop_reason = "no next_cursor"
                    break
                after_cursor = next_cursor

    except (KeyboardInterrupt, requests.RequestException) as e:
        reason = "Interrupted" if isinstance(e, KeyboardInterrupt) else f"Network error: {e}"
        print(f"\n{reason} after {total_fetched} markets this run. "
              f"No checkpoint written -- rerun will retry the same cutoff window from scratch. "
              f"Partial output left at {tmp_path}.")
        return {"status": status, "total_fetched": total_fetched, "done": False, "stop_reason": "interrupted"}

    os.replace(tmp_path, final_path)
    run_finished_at = now_iso()
    append_run_state(status, run_started_at, run_finished_at, is_bootstrap,
                      cutoff_time, total_fetched, overshoot_fetched, ordering_violations,
                      stop_reason, final_path)

    print(f"Done. {total_fetched} markets synced ({stop_reason}) -> {final_path}")
    if overshoot:
        print(f"  ordering violations found: {ordering_violations} "
              f"(0 means it's safe to stop exactly at the cutoff)")

    return {
        "status": status, "total_fetched": total_fetched,
        "overshoot_fetched": overshoot_fetched, "ordering_violations": ordering_violations,
        "done": True, "stop_reason": stop_reason, "output_file": final_path,
    }


# ---------- Entry point ----------

def main():
    parser = argparse.ArgumentParser(description="Incremental sync of Polymarket markets, newest-updated first.")
    parser.add_argument("--status", choices=["open", "closed"], required=True)
    parser.add_argument("--overshoot", type=int, default=OVERSHOOT_DEFAULT,
                         help="re-fetch N markets past the cutoff as a safety margin against pagination "
                              f"edge cases (default {OVERSHOOT_DEFAULT} = one page; pass 0 to disable)")
    args = parser.parse_args()
    fetch_updates(status=args.status, overshoot=args.overshoot)


if __name__ == "__main__":
    main()
