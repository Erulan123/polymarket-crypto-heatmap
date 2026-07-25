# ---------- Description ----------

"""
Incremental sync of Polymarket markets, paired with 01_historic_fetch.py:
fetches everything whose updatedAt has changed since the last time this ran,
newest-updated first, stopping as soon as it reaches a market at or below the
cutoff.

Bootstrap rule (first update run ever for this status, no state of its own
yet): the cutoff is 01_historic_fetch.py's own first_started_at, not its
finish time. The historic crawl can, in theory, pass over a market that gets
updated while the crawl is still running (its updatedAt jumps to "now", which
can land in an id position the crawl has already scanned past). Using the
historic crawl's START time as this run's cutoff means its scan window fully
overlaps the entire duration that crawl was running, so anything that
changed mid-crawl -- caught by the crawl or not -- is guaranteed to be
re-swept here.

Every run after the first uses the previous run's own start time as its
cutoff, for the same reason: it guarantees each run's scan window overlaps
the entire duration the previous run was executing.

Every run starts fresh from cursor=None and pages backward until it crosses
the cutoff. A run's progress is only made durable (state appended, output
file kept) if it completes in full -- see the note above append_run_state
for why a partial run must not be checkpointed. Output is a single
(unchunked) file per run.

overshoot is a deliberate safety margin, on by default (one full page, see
OVERSHOOT_DEFAULT): instead of stopping at the first market at/below the
cutoff, it keeps collecting OVERSHOOT_DEFAULT more such markets. Markets with
many different ids can share the exact same updatedAt (Polymarket appears to
batch-stamp large groups of open markets together), and if such a tied group
straddles a page boundary, keyset pagination is only guaranteed gap-free
across it if the API breaks ties with a stable secondary key -- which isn't
documented, so it can't be assumed. Overshooting re-fetches a page's worth of
markets we already have, at/below the cutoff -- harmless, cheap, idempotent
duplicates as long as storage upserts by market id -- in exchange for closing
that gap if the assumption ever turns out to be wrong. It also doubles as an
ordering check: any overshot market that turns out to be unexpectedly back
above the cutoff means the "updatedAt descending" ordering isn't as strictly
monotonic as this whole cutoff-stop strategy assumes, and gets logged as an
ordering violation. Pass --overshoot 0 to disable it (e.g. for a quick,
minimal-duplicate test run).

CLI usage:
    python 02_update_fetch.py --status open
    python 02_update_fetch.py --status open --overshoot 0      # disable the safety margin
    python 02_update_fetch.py --status open --overshoot 1000   # heavier verification pass

Programmatic usage:
    from importlib import import_module
    update_fetch = import_module("02_update_fetch")
    update_fetch.fetch_updates(status="open")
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
    """UTC, timezone-aware ISO 8601 -- same clock basis as 01_historic_fetch.py,
    independent of the machine's local timezone or apparent location."""
    return datetime.now(timezone.utc).isoformat()


def filename_timestamp():
    # ':' isn't legal in Windows filenames, so this keeps the same
    # YYYY-MM-DDTHH-MM-SS.ffffff shape as isoformat() with colons swapped for hyphens.
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S.%f")


def parse_iso(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


# ---------- State I/O ----------

def load_last_jsonl_line(path):
    """"Last valid line wins" -- if a line is truncated mid-write by a
    crash, the one before it is still a fully-committed, trustworthy entry."""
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
    """Returns (cutoff_time, is_bootstrap). See module docstring for why the
    bootstrap cutoff is 01_historic_fetch.py's first_started_at rather than
    its finish time."""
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
    """Appended ONCE, only when a run completes in full. A run's
    run_started_at becomes the NEXT run's cutoff, so checkpointing a run that
    was interrupted partway through would advance the cutoff past ground that
    was never actually scanned -- permanently reopening the exact gap this
    script exists to close. Since every run starts fresh from cursor=None
    anyway, the only safe recovery from an interrupted run is to simply rerun
    it against the same old cutoff, which falls out for free as long as
    nothing gets appended here on failure."""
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
    """Runs one full incremental sync for the given status. Returns a small
    summary dict so callers don't have to parse stdout.

    overshoot=OVERSHOOT_DEFAULT (one page) is the production default: a
    cheap, idempotent safety margin against pagination edge cases at the
    cutoff -- see module docstring. overshoot=0 stops at the first market
    at/below cutoff_time with no safety margin. Either way, every overshot
    market is also checked against the ordering assumption the cutoff-stop
    strategy relies on.
    """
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

                    # Global monotonicity check: order=updatedAt&ascending=false should
                    # never show an increase. A violation here would mean the cutoff-stop
                    # strategy this whole script relies on isn't actually safe. Compared as
                    # parsed datetimes, not raw strings -- see parse_iso for why.
                    if last_updated_at_dt is not None and updated_at_dt > last_updated_at_dt:
                        ordering_violations += 1
                        print(f"  !! ordering violation: market {m.get('id')} updatedAt={updated_at} "
                              f"came after updatedAt={last_updated_at} in the same page/run")
                    last_updated_at = updated_at
                    last_updated_at_dt = updated_at_dt

                    if updated_at_dt > cutoff_dt:
                        if crossed_at is not None:
                            # we'd already crossed at/below cutoff and now we're back above it --
                            # exactly the reappearance case that would make stopping early unsafe.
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
