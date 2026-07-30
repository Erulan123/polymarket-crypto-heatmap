"""
Pulls the top N coins from CoinGecko by market cap into a clean JSONL
dictionary - one line per coin. market_cap is kept even though it's not
used for matching, since it could be useful later (e.g. weighting, or
double-checking whether an "ambiguous" coin is even worth worrying about
given how small it actually is).

Run:
    python build_crypto_filter.py --top 300
"""
import argparse
import json
import os
import time

import requests

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ASSETS_DIR = os.path.join(REPO_ROOT, "assets")

MARKETS_URL = "https://api.coingecko.com/api/v3/coins/markets"


def fetch_top(n):
    coins, per_page, page = [], 250, 1
    while len(coins) < n:
        resp = requests.get(MARKETS_URL, params={
            "vs_currency": "usd", "order": "market_cap_desc",
            "per_page": per_page, "page": page, "sparkline": "false",
        }, timeout=30)
        resp.raise_for_status()
        batch = resp.json()
        if not batch:
            break
        coins.extend(batch)
        page += 1
        time.sleep(1.5)  # be gentle with the free tier
    return coins[:n]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--top", type=int, default=300)
    args = parser.parse_args()

    coins = fetch_top(args.top)
    os.makedirs(ASSETS_DIR, exist_ok=True)
    out_path = os.path.join(ASSETS_DIR, f"crypto_dictionary_top{args.top}.jsonl")

    with open(out_path, "w", encoding="utf-8") as f:
        for c in coins:
            row = {
                "market_cap_rank": c["market_cap_rank"],
                "id": c["id"],
                "name": c["name"],
                "symbol": c["symbol"].upper(),
                "market_cap": c["market_cap"],
            }
            f.write(json.dumps(row) + "\n")

    print(f"Wrote {len(coins)} coins -> {out_path}")


if __name__ == "__main__":
    main()
