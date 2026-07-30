"""
Filters every fetched market (historic backfill + all update runs) down to
the ones about the top 7 coins, using question/slug only. Appends matches to
data/raw/filtered_crypto_markets.jsonl exactly as fetched - no reshaping.

Rule: a market counts for a coin if id/name/symbol hits anywhere in its
question or slug. A single hit is enough - these 7 coins' terms don't
collide with ordinary words the way a broader dictionary would.

Source files are discovered from 01/02's own state files, sorted into real
chronological order (a market can move from open to closed between runs, so
later files need to overwrite earlier ones downstream). Already-processed
files are tracked in data/states/filtered_files_state.jsonl, so re-running
only filters what's new - each entry also carries its source run's own
cutoff metadata, which 04_sql_transform.py reads to know how fresh the
loaded data is.

Self-contained on purpose - no imports from crypto_filter.py.
"""
import json
import os
import re
from datetime import datetime, timezone

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DICT_PATH = os.path.join(REPO_ROOT, "assets", "crypto_dictionary_top7.jsonl")
STATES_DIR = os.path.join(REPO_ROOT, "data", "states")
OUT_PATH = os.path.join(REPO_ROOT, "data", "raw", "filtered_crypto_markets.jsonl")
FILTER_STATE_PATH = os.path.join(STATES_DIR, "filtered_files_state.jsonl")

SEP_RE = re.compile(r"[-_/]+")


def normalize(text):
    return SEP_RE.sub(" ", text.lower())


def load_dictionary():
    """term -> coin_id, built from id/name/symbol. A coin whose name and
    symbol match (e.g. XRP) only contributes one term - fine, not a bug."""
    terms = {}
    with open(DICT_PATH, encoding="utf-8") as f:
        for line in f:
            c = json.loads(line)
            for value in (c["id"], c["name"], c["symbol"]):
                term = normalize(value)
                if len(term) > 1:
                    terms[term] = c["id"]
    return terms


def matched_terms(text, terms):
    """{coin_id: set of distinct matched terms} for one text field, word-boundary checked."""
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
    """Returns the list of coin_ids this market qualifies for - any id/name/
    symbol hit in question or slug is enough."""
    hits = {}
    for text in (m.get("question") or "", m.get("slug") or ""):
        if not text:
            continue
        for coin_id, kws in matched_terms(text, terms).items():
            hits.setdefault(coin_id, set()).update(kws)
    return sorted(hits)


def historic_files_with_ts():
    entries = []
    for status in ("open", "closed"):
        with open(os.path.join(STATES_DIR, "historic_fetch", f"{status}_state.json"), encoding="utf-8") as f:
            state = json.load(f)
        ts = state["first_started_at"]
        meta = {
            "status": status,
            "first_started_at": state["first_started_at"],
            "checkpoint_written_at": state["checkpoint_written_at"],
            "done": state["done"],
        }
        for i in range(1, state["chunk_index"] + 1):
            path = os.path.join(REPO_ROOT, "data", "raw", "historic_fetch", status, f"{status}_{i:03d}.jsonl")
            entries.append((ts, path, meta))
    return entries


def update_files_with_ts():
    entries = []
    for status in ("open", "closed"):
        state_path = os.path.join(STATES_DIR, "updates", f"{status}_updates_state.jsonl")
        if not os.path.exists(state_path):
            continue
        with open(state_path, encoding="utf-8") as f:
            for line in f:
                rec = json.loads(line)
                path = os.path.join(REPO_ROOT, "data", "raw", "updates", status,
                                     os.path.basename(rec["output_file"]))
                meta = {
                    "status": status,
                    "run_started_at": rec["run_started_at"],
                    "run_finished_at": rec["run_finished_at"],
                    "cutoff_time_used": rec["cutoff_time_used"],
                    "overshoot_fetched": rec["overshoot_fetched"],
                }
                entries.append((rec["run_started_at"], path, meta))
    return entries


def discover_files_in_order():
    """[(path, meta), ...] in chronological order - meta carries that
    file's own fetch-run timing/cutoff fields."""
    entries = historic_files_with_ts() + update_files_with_ts()
    entries.sort(key=lambda e: e[0])
    return [(path, meta) for _, path, meta in entries]


def load_processed_files():
    if not os.path.exists(FILTER_STATE_PATH):
        return set()
    with open(FILTER_STATE_PATH, encoding="utf-8") as f:
        return {json.loads(line)["file"] for line in f}


def main():
    terms = load_dictionary()
    print(f"dictionary: {len(terms)} terms")

    files = discover_files_in_order()
    processed = load_processed_files()
    todo = [(path, meta) for path, meta in files if path not in processed]
    print(f"{len(files)} known source files, {len(todo)} new")

    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    for path, meta in todo:
        n_lines = n_matched = 0
        with open(path, encoding="utf-8") as fin, open(OUT_PATH, "a", encoding="utf-8") as fout:
            for line in fin:
                n_lines += 1
                m = json.loads(line)
                if not classify(m, terms):
                    continue
                n_matched += 1
                fout.write(line if line.endswith("\n") else line + "\n")

        with open(FILTER_STATE_PATH, "a", encoding="utf-8") as fstate:
            fstate.write(json.dumps({
                "file": path,
                "processed_at": datetime.now(timezone.utc).isoformat(),
                "lines_scanned": n_lines,
                "markets_matched": n_matched,
                **meta,
            }) + "\n")
        print(f"  {os.path.basename(path):55s} {n_lines:>9,} lines, {n_matched:>8,} markets matched")

    print("done")


if __name__ == "__main__":
    main()
