"""
Scans Polymarket markets for crypto-coin mentions using the pure
CoinGecko-derived dictionary from build_crypto_dictionary.py. Every hit is
logged neutrally - no ambiguous/safe judgment is made here. That's
deliberate: deciding which terms are trustworthy is meant to come from
measured precision against feeType (a later step, computed from this log),
not from a hand-picked list at scan time.

For every market, logs one row per:
- dictionary term (id/name/symbol) matched, and which Polymarket field it
  matched in (question/slug/description at market, event, and series level)
- feeType == "crypto" (its own signal, not a keyword match)
- series[].cgAssetName populated (its own signal too - a direct CoinGecko
  link, ground truth when present)

group_item_title is carried on every row as metadata (not used for
matching) - flags recurring price-threshold template markets.

Runs across every file under data/raw/historic_fetch/{open,closed}/ by
default - every market ever fetched, not just one chunk.

Usage:
    python crypto_filter.py
    python crypto_filter.py --in some_single_chunk.jsonl   # override, e.g. for a quick test
"""
import argparse
import csv
import glob
import json
import os
import re
import time

import ahocorasick

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ASSETS_DIR = os.path.join(REPO_ROOT, "assets")
HISTORIC_DIR = os.path.join(REPO_ROOT, "data", "raw", "historic_fetch")
EXPLORATION_DATA_DIR = os.path.join(REPO_ROOT, "data", "exploration")

CRYPTO_FEE_TYPE_KEYWORD = "crypto"  # feeType counts as crypto if it CONTAINS this, not an exact match - Polymarket has 3 crypto-flavored feeType values (crypto_fees_v2, crypto_fees, crypto_15_min)
SEP_RE = re.compile(r"[-_/]+")

POLYMARKET_FIELDS = [
    "m.question", "m.slug", "m.description",
    "e.slug", "e.ticker", "e.title", "e.description",
    "s.slug", "s.ticker", "s.title",
]


def normalize(text):
    return SEP_RE.sub(" ", text.lower())


def extract_fields(m):
    events = m.get("events") or []
    ev = events[0] if events else {}
    series = ev.get("series") or []
    se = series[0] if series else {}
    return {
        "m.question": m.get("question", ""),
        "m.slug": m.get("slug", ""),
        "m.description": m.get("description", ""),
        "e.slug": ev.get("slug", ""),
        "e.ticker": ev.get("ticker", ""),
        "e.title": ev.get("title", ""),
        "e.description": ev.get("description", ""),
        "s.slug": se.get("slug", ""),
        "s.ticker": se.get("ticker", ""),
        "s.title": se.get("title", ""),
        "_feeType": m.get("feeType", ""),
        "_cgAssetName": se.get("cgAssetName", ""),
        "_groupItemTitle": m.get("groupItemTitle", ""),
    }


def load_dictionary(path):
    coins = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            coins.append(json.loads(line))
    return coins


def build_automaton(coins):
    """One combined automaton. Each normalized term maps to a list of
    (dict_field, coin_id) - a term can legitimately belong to more than one
    entry (e.g. id and name coincide for many coins), and each is kept as
    its own provenance record rather than collapsed."""
    grouped = {}
    for c in coins:
        for dict_field, value in (("id", c["id"]), ("name", c["name"]), ("symbol", c["symbol"])):
            term = normalize(value)
            if not term or len(term) <= 1:
                # A single character can never be distinguished from ordinary
                # text regardless of which coin it belongs to - objective
                # exclusion, not a per-term judgment call. Measured impact:
                # just 5 such terms (a/s/u/b/m) accounted for ~25% of all
                # rows on a 100k-market test chunk, almost entirely because
                # they're common in ordinary prose (description/question),
                # not because they were real coin mentions - tested keeping
                # them in slug/ticker fields specifically and it only added
                # back 678 rows out of ~1.45M, so there's negligible real
                # signal being lost here either way.
                continue
            grouped.setdefault(term, []).append((dict_field, c["id"]))

    automaton = ahocorasick.Automaton()
    for term, hits in grouped.items():
        automaton.add_word(term, (term, hits))
    automaton.make_automaton()
    return automaton, len(grouped)


def word_bounded_matches(automaton, text):
    low = normalize(text)
    for end, (term, hits) in automaton.iter(low):
        start = end - len(term) + 1
        left_ok = start == 0 or not low[start - 1].isalnum()
        right_ok = end + 1 == len(low) or not low[end + 1].isalnum()
        if left_ok and right_ok:
            for dict_field, coin_id in hits:
                yield dict_field, coin_id, term


def discover_input_files():
    patterns = [
        os.path.join(HISTORIC_DIR, "open", "*.jsonl"),
        os.path.join(HISTORIC_DIR, "closed", "*.jsonl"),
    ]
    files = []
    for pattern in patterns:
        files.extend(sorted(glob.glob(pattern)))
    return files


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--in", dest="infiles", action="append", default=None,
                         help="override: scan only this file (repeatable). Default: every file "
                              "under data/raw/historic_fetch/{open,closed}/")
    parser.add_argument("--dict", dest="dictfile",
                         default=os.path.join(ASSETS_DIR, "crypto_dictionary_top300.jsonl"))
    parser.add_argument("--out", dest="outfile",
                         default=os.path.join(EXPLORATION_DATA_DIR, "crypto_matches.csv"))
    args = parser.parse_args()

    infiles = args.infiles if args.infiles else discover_input_files()
    if not infiles:
        raise SystemExit(f"No input files found under {HISTORIC_DIR}")

    coins = load_dictionary(args.dictfile)
    automaton, n_terms = build_automaton(coins)
    print(f"Dictionary: {len(coins)} coins, {n_terms} distinct terms")
    print(f"Input files: {len(infiles)}")

    os.makedirs(os.path.dirname(args.outfile), exist_ok=True)

    t0 = time.time()
    n_lines = n_rows = 0

    with open(args.outfile, "w", newline="", encoding="utf-8") as fcsv:
        writer = csv.writer(fcsv)
        writer.writerow(["market_id", "slug", "question", "dict_field", "keyword",
                         "coin_id", "polymarket_field", "feeType", "group_item_title"])

        for path in infiles:
            file_lines = 0
            with open(path, encoding="utf-8") as fin:
                for line in fin:
                    n_lines += 1
                    file_lines += 1
                    try:
                        m = json.loads(line)
                    except json.JSONDecodeError:
                        continue

                    fields = extract_fields(m)
                    mid = m.get("id", "")
                    slug = fields["m.slug"]
                    question = fields["m.question"]
                    fee_type = fields["_feeType"]
                    git = fields["_groupItemTitle"]
                    cg_asset = fields["_cgAssetName"]

                    for pm_field in POLYMARKET_FIELDS:
                        raw = fields.get(pm_field, "")
                        if not raw:
                            continue
                        for dict_field, coin_id, keyword in word_bounded_matches(automaton, raw):
                            writer.writerow([mid, slug, question, dict_field, keyword,
                                             coin_id, pm_field, fee_type, git])
                            n_rows += 1

                    if CRYPTO_FEE_TYPE_KEYWORD in (fee_type or "").lower():
                        writer.writerow([mid, slug, question, "feeType", fee_type,
                                         "", "m.feeType", fee_type, git])
                        n_rows += 1

                    if cg_asset:
                        writer.writerow([mid, slug, question, "cgAssetName", cg_asset,
                                         cg_asset, "s.cgAssetName", fee_type, git])
                        n_rows += 1
            print(f"  {os.path.basename(path):40s} {file_lines:>9,} lines | "
                  f"running total {n_lines:,} lines, {n_rows:,} rows")

    dt = time.time() - t0
    print(f"Lines scanned : {n_lines:,}")
    print(f"Rows written  : {n_rows:,} -> {args.outfile}")
    print(f"Elapsed       : {dt:.1f}s  ({n_lines/max(dt,1e-9):,.0f} lines/s)")


if __name__ == "__main__":
    main()
