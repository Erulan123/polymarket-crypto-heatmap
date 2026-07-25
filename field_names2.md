Same shape as `field_names.md`, but populated with one real market pulled live from the Gamma
API on 2026-07-24 (`GET /markets?slug=will-bitcoin-reach-250000-by-december-31-2026-579-442`),
so it reads like an actual response instead of a schema stub. Fields the live API didn't return
for this market are left as the original `<string>` / `123` / `true` placeholders — nothing here
is invented. Every field now has a short `//` comment; the ones that actually carry analytical
signal are marked with ⭐ so they stand out from the purely cosmetic/plumbing fields.

```jsonc
{
  "markets": [
    {
      "id": "1057883",                         // ⭐ stable primary key for this market — use to join snapshots over time
      "question": "Will Bitcoin reach $250,000 by December 31, 2026?", // ⭐ the market's Yes/No question text — what you'd keyword/classify on
      "conditionId": "0x6fefc0438c7598b23531457c8c60541990d0786bd4bd9dfc3eabc8d95c291092", // ⭐ on-chain CTF condition ID — ground-truth key if cross-referencing the blockchain/CLOB directly
      "slug": "will-bitcoin-reach-250000-by-december-31-2026-579-442", // ⭐ URL-safe key; note the trailing "-579-442" — Polymarket appends numbers to dedupe slugs across recurring templates
      "twitterCardImage": "<string>",           // social-share preview image URL — cosmetic only
      "resolutionSource": "",                   // free-text resolution source; blank here because the exact rule lives in `description` instead
      "endDate": "2027-01-01T05:00:00Z",        // ⭐ scheduled resolution deadline
      "category": "<string>",                   // legacy coarse topic tag, superseded by the event/series category nesting below
      "ammType": "<string>",                    // which automated-market-maker variant backs this market, if any (legacy AMM markets only)
      "liquidity": "105507.63211",              // ⭐ USD resting in the order book right now — a snapshot, not cumulative; pairs with volume to separate "lots of trading" from "lots of resting capital"
      "sponsorName": "<string>",                // name of a paid sponsor for this market, if any — monetization only
      "sponsorImage": "<string>",               // sponsor logo URL — cosmetic
      "startDate": "2025-12-29T15:18:04.321Z",  // ⭐ when the market opened for trading
      "xAxisValue": "<string>",                 // custom chart x-axis label override — cosmetic
      "yAxisValue": "<string>",                 // custom chart y-axis label override — cosmetic
      "denominationToken": "<string>",          // which token the market is priced in (almost always USDC on Polymarket)
      "fee": "<string>",                        // legacy flat-fee field, superseded by feeSchedule / *BaseFee below
      "image": "https://polymarket-upload.s3.us-east-2.amazonaws.com/BTC+fullsize.png", // banner image URL — cosmetic
      "icon": "https://polymarket-upload.s3.us-east-2.amazonaws.com/BTC+fullsize.png",  // thumbnail icon URL — cosmetic
      "lowerBound": "<string>",                 // lower numeric bound, only used on scalar/range markets — not applicable to this binary Yes/No market
      "upperBound": "<string>",                 // upper numeric bound, only used on scalar/range markets
      "description": "This market will immediately resolve to \"Yes\" if any Binance 1 minute candle for Bitcoin (BTC/USDT) between November 24, 2025, 14:00 and December 31, 2026, 23:59 in the ET timezone has a final \"High\" price equal to or greater than the price specified in the title. Otherwise, this market will resolve to \"No.\"\n\nThe resolution source for this market is Binance, specifically the BTC/USDT \"High\" prices available at https://www.binance.com/en/trade/BTC_USDT, with the chart settings on \"1m\" for one-minute candles selected on the top bar.", // ⭐ defines resolution mechanics precisely — here it's a "touch" (any 1m candle high), not a "close above." Matters for interpreting price-target markets correctly
      "outcomes": "[\"Yes\", \"No\"]",          // ⭐ the two possible outcome labels for this binary market
      "outcomePrices": "[\"0.0145\", \"0.9855\"]", // ⭐ implied probability: crowd currently prices ~1.45% odds BTC touches $250k in 2026 — the core crowd-belief signal
      "volume": "5326531.369710014",            // ⭐ cumulative all-time volume (string form) — your primary "attention" metric, but a running total, not a time series
      "active": true,                           // ⭐ market is live, not yet resolved/archived
      "marketType": "<string>",                 // internal market-mechanism classification (e.g. binary vs. scalar)
      "formatType": "<string>",                 // display formatting hint for how the frontend renders this question
      "lowerBoundDate": "<string>",             // lower bound for date-range markets — not applicable here
      "upperBoundDate": "<string>",             // upper bound for date-range markets — not applicable here
      "closed": false,                          // ⭐ trading hasn't ended
      "marketMakerAddress": "",                 // on-chain AMM contract address — empty since this market trades on the CLOB, not an AMM
      "createdBy": 123,                         // internal account ID that created the market row — admin bookkeeping
      "updatedBy": 123,                         // internal account ID of the last editor — admin bookkeeping
      "createdAt": "2025-12-29T15:15:07.148218Z", // ⭐ when this market row was first created in Gamma's database
      "updatedAt": "2026-07-24T20:31:01.973529Z", // ⭐ last time ANY field changed — this is the cutoff your polling/snapshot logic keys off of
      "closedTime": "<string>",                 // actual timestamp trading closed, distinct from the scheduled endDate — unset while still active
      "wideFormat": true,                       // UI layout hint (wide vs. standard card) — cosmetic
      "new": false,                             // whether the frontend still flags this as a "new" market — a curation label, not organic
      "mailchimpTag": "<string>",               // internal marketing/email-campaign tag — irrelevant to analysis
      "featured": false,                        // whether Polymarket is featuring this market in its UI — curation, not organic attention
      "archived": false,                        // whether the market has been hidden from normal listings
      "resolvedBy": "0x65070BE91477460D8A7AeEb94ef92fe056C2f2A7", // address/entity authorized to resolve this market via the UMA oracle
      "restricted": true,                       // geo/regulatory trading restriction flag — doesn't change the data, just who could trade
      "marketGroup": 123,                       // ID of the parent market group, if any (distinct from groupItemTitle/threshold below)
      "groupItemTitle": "≥ $250,000",           // ⭐ this market is one line-item in a templated group of BTC price-threshold markets — relevant to the recurring-template inflation issue
      "groupItemThreshold": "2",                // ⭐ sort position of this threshold within its group
      "questionID": "0xd6de635be3a313437bdb936a7633aedfb84e580b8a3edb777ac2e42bfc3c5934", // UMA oracle question ID used to resolve this market — mostly relevant for tracing disputes
      "umaEndDate": "<string>",                 // raw UMA-oracle-side end date string (compare with endDate above)
      "enableOrderBook": true,                  // ⭐ uses the CLOB, not the older AMM — relevant if reconciling *Amm vs *Clob volume splits below
      "orderPriceMinTickSize": 0.001,           // smallest allowed price increment per order (0.001 = tenths of a cent) — affects how finely probability can move
      "orderMinSize": 5,                        // minimum order size allowed, in shares — market-microstructure detail
      "umaResolutionStatus": "<string>",        // current status of this market's UMA resolution process (e.g. proposed/disputed/resolved)
      "curationOrder": 123,                     // manual sort-order value used by Polymarket's curators — not organic
      "volumeNum": 5326531.369710014,           // ⭐ numeric twin of "volume" above — use this one for math/sorting
      "liquidityNum": 105507.63211,             // ⭐ numeric twin of "liquidity" above — use this one for math/sorting
      "endDateIso": "2027-01-01",               // endDate reformatted as a plain ISO date (no time) — convenience field
      "startDateIso": "2025-12-29",             // startDate reformatted as a plain ISO date — convenience field
      "umaEndDateIso": "<string>",              // umaEndDate reformatted as a plain ISO date — convenience field
      "hasReviewedDates": true,                 // internal QA flag: whether staff manually reviewed/confirmed the market's dates
      "readyForCron": true,                     // internal flag: whether scheduled automation jobs should pick this market up
      "commentsEnabled": true,                  // whether the comment section is enabled on this market's page
      "volume24hr": 3599.7637469999995,         // ⭐ trailing 24h volume — a free "recent attention" proxy, computed for you without needing your own snapshot history
      "volume1wk": 11793.316809000004,          // ⭐ trailing 7-day volume
      "volume1mo": 121387.65213000003,          // ⭐ trailing 30-day volume
      "volume1yr": 5326531.369710052,           // ⭐ trailing 1-year volume (≈ all-time here, market is only ~7 months old)
      "gameStartTime": "<string>",              // kickoff/start time for sports-event markets — not applicable here
      "secondsDelay": 123,                      // artificial delay (seconds) applied to odds/data, used on some live sports markets
      "clobTokenIds": "[\"13433573766910980267981622064090484781359464703732825845886677588040916221533\", \"68320692409850091190490975441025843632582876963922128660910974326175304515755\"]", // ⭐ Yes/No ERC1155 token IDs on the CLOB — only needed if pulling raw order-book/trade data directly instead of Gamma's rollups
      "disqusThread": "<string>",               // ID of the associated Disqus comment thread — irrelevant to analysis
      "shortOutcomes": "<string>",              // abbreviated outcome labels for tight UI spaces (e.g. "Y"/"N")
      "teamAID": "<string>",                    // identifier of "Team A" for sports markets — not applicable here
      "teamBID": "<string>",                    // identifier of "Team B" for sports markets — not applicable here
      "umaBond": "500",                         // USDC bond a proposer must post to resolve via UMA — oracle economics, not market data
      "umaReward": "5",                         // USDC reward paid to whoever correctly proposes the resolution — oracle economics
      "fpmmLive": true,                         // whether the legacy fixed-product-market-maker (AMM) contract is still live for this market
      "volume24hrAmm": 123,                     // 24h volume traded through the AMM side specifically — unused here, this market is CLOB-only
      "volume1wkAmm": 123,                      // 7-day AMM-side volume — unused here
      "volume1moAmm": 123,                      // 30-day AMM-side volume — unused here
      "volume1yrAmm": 123,                      // 1-year AMM-side volume — unused here
      "volume24hrClob": 3599.7637469999995,     // == volume24hr here since this market is CLOB-only (enableOrderBook: true, no AMM side)
      "volume1wkClob": 11793.316809000004,      // == volume1wk here, CLOB-only market
      "volume1moClob": 121387.65213000003,      // == volume1mo here, CLOB-only market
      "volume1yrClob": 5326531.369710052,       // == volume1yr here, CLOB-only market
      "volumeAmm": 123,                         // all-time AMM-side volume — unused here, this market never used an AMM
      "volumeClob": 5326531.369710014,          // all-time CLOB-side volume — equals total volume for this market
      "liquidityAmm": 123,                      // resting AMM-side liquidity — unused here
      "liquidityClob": 105507.63211,            // resting CLOB-side liquidity — equals total liquidity for this market
      "makerBaseFee": 1000,                     // base fee (bps) charged to market makers/liquidity providers
      "takerBaseFee": 1000,                     // base fee (bps) charged to takers — trading-cost detail, relevant only if modeling net returns
      "customLiveness": 0,                      // custom UMA oracle challenge/liveness window override, in seconds (0 = default)
      "acceptingOrders": true,                  // ⭐ currently accepting new orders (vs. paused) — filter on this + active/closed to get truly tradable markets
      "notificationsEnabled": true,             // whether users can subscribe to notifications for this market
      "score": 123,                             // internal relevance/ranking score used by Polymarket's own search or feed — not a market-derived metric
      "imageOptimized": {                       // CDN-optimized rendition of the banner image — purely a media-delivery concern, no analytical value
        "id": "<string>",                       // internal ID for this optimized-image record
        "imageUrlSource": "<string>",           // original source image URL before optimization
        "imageUrlOptimized": "<string>",        // CDN URL of the optimized/resized image
        "imageSizeKbSource": 123,               // file size of the original image, in KB
        "imageSizeKbOptimized": 123,            // file size after optimization, in KB
        "imageOptimizedComplete": true,         // whether the optimization job has finished
        "imageOptimizedLastUpdated": "<string>", // when the optimized image was last regenerated
        "relID": 123,                           // ID of the parent record this image belongs to
        "field": "<string>",                    // which field on the parent record this image is for (e.g. "image" vs "icon")
        "relname": "<string>"                   // name of the parent table/entity this image is attached to
      },
      "iconOptimized": {                        // same as imageOptimized above, but for the small icon/thumbnail asset
        "id": "<string>",
        "imageUrlSource": "<string>",
        "imageUrlOptimized": "<string>",
        "imageSizeKbSource": 123,
        "imageSizeKbOptimized": 123,
        "imageOptimizedComplete": true,
        "imageOptimizedLastUpdated": "<string>",
        "relID": 123,
        "field": "<string>",
        "relname": "<string>"
      },
      "events": [                               // ⭐ parent event(s) this market belongs to — each event groups several sibling threshold markets
        {
          "id": "89502",                        // internal ID of the event
          "ticker": "what-price-will-bitcoin-hit-before-2027", // short machine-readable code for the event
          "slug": "what-price-will-bitcoin-hit-before-2027",   // URL-safe key for the event
          "title": "What price will Bitcoin hit in 2026?",     // ⭐ the umbrella event grouping ALL "Will Bitcoin reach $X" threshold markets together
          "subtitle": "<string>",               // secondary headline shown under the event title — cosmetic
          "description": "What price will Bitcoin hit before 2027?  ", // longer description of the event
          "resolutionSource": "",               // free-text resolution source for the event as a whole — blank, detail lives on each market's description
          "startDate": "2025-11-24T19:07:12.848Z", // when this event (the umbrella) opened
          "creationDate": "2025-11-24T19:13:13.705687Z", // when the event record was created in Gamma's database, distinct from startDate
          "endDate": "2027-01-01T05:00:00Z",    // scheduled end of the event
          "image": "https://polymarket-upload.s3.us-east-2.amazonaws.com/BTC+fullsize.png", // banner image for the event — cosmetic
          "icon": "https://polymarket-upload.s3.us-east-2.amazonaws.com/BTC+fullsize.png",  // icon for the event — cosmetic
          "active": true,                       // whether the event is currently live
          "closed": false,                      // whether the event has finished
          "archived": false,                    // whether the event is hidden from normal listings
          "new": false,                         // whether the frontend still flags this event as "new"
          "featured": false,                    // whether Polymarket is featuring this event — curation, not organic
          "restricted": true,                   // geo/regulatory restriction flag for the event
          "liquidity": 2265190.39655,           // ⭐ liquidity summed across every threshold market in this event
          "volume": 49738820.94126788,          // ⭐ volume summed across EVERY threshold market in this event — this is why one popular topic (BTC price in 2026) dominates a naive per-market count; the market-level volume above is just one slice of this
          "openInterest": 9025620.671218,       // ⭐ total USD value of unresolved positions across the event — a stock-like complement to the flow-like volume figure
          "sortBy": "<string>",                 // which field the frontend should sort this event's markets by
          "category": "<string>",               // top-level topic category for the event (e.g. "Crypto") — not returned here
          "subcategory": "<string>",            // finer-grained topic tag under category — not returned here
          "isTemplate": true,                   // whether this event was spawned from a recurring template (see series below)
          "templateVariables": "<string>",      // the variable values (e.g. threshold price, month) substituted into the template to generate this event
          "published_at": "<string>",           // when the event was published/made publicly visible
          "createdBy": "<string>",              // account that created the event record
          "updatedBy": "<string>",              // account that last edited the event record
          "createdAt": "2025-11-24T18:55:05.597959Z", // when the event record was first created
          "updatedAt": "2026-07-24T20:31:14.513845Z", // last time any field on the event changed
          "commentsEnabled": true,              // whether comments are enabled on the event page
          "competitive": 0.9987764987889834,    // ⭐ Polymarket's own [0,1] "how contested is this order book" score — ready-made secondary attention proxy beyond raw volume
          "volume24hr": 126445.090496,          // ⭐ trailing 24h volume across the whole event
          "volume1wk": 2655693.4547550003,      // ⭐ trailing 7-day volume across the whole event
          "volume1mo": 7442912.079905998,       // ⭐ trailing 30-day volume across the whole event
          "volume1yr": 48768939.98846803,       // ⭐ trailing 1-year volume across the whole event
          "featuredImage": "<string>",          // alternate hero image used when the event is featured — cosmetic
          "disqusThread": "<string>",           // Disqus comment thread ID for the event — irrelevant to analysis
          "parentEvent": "<string>",            // ID of a broader parent event, if this one is itself nested — not applicable here
          "enableOrderBook": true,              // whether the event's markets trade on the CLOB
          "liquidityAmm": 123,                  // AMM-side liquidity summed across the event's markets — unused here
          "liquidityClob": 2265190.39655,       // CLOB-side liquidity summed across the event's markets
          "negRisk": false,                     // whether this event uses Polymarket's "negative risk" shared-collateral mechanism — false here, these are independent Yes/No markets
          "negRiskMarketID": "<string>",        // ID of the underlying neg-risk market group, if negRisk is true
          "negRiskFeeBips": 123,                // extra fee (bps) applied under the neg-risk mechanism
          "commentCount": 0,                    // number of comments posted on the event
          "imageOptimized": {                   // CDN-optimized banner image for the event — cosmetic, see top-level imageOptimized for field meanings
            "id": "<string>",
            "imageUrlSource": "<string>",
            "imageUrlOptimized": "<string>",
            "imageSizeKbSource": 123,
            "imageSizeKbOptimized": 123,
            "imageOptimizedComplete": true,
            "imageOptimizedLastUpdated": "<string>",
            "relID": 123,
            "field": "<string>",
            "relname": "<string>"
          },
          "iconOptimized": {                    // CDN-optimized icon for the event — cosmetic
            "id": "<string>",
            "imageUrlSource": "<string>",
            "imageUrlOptimized": "<string>",
            "imageSizeKbSource": 123,
            "imageSizeKbOptimized": 123,
            "imageOptimizedComplete": true,
            "imageOptimizedLastUpdated": "<string>",
            "relID": 123,
            "field": "<string>",
            "relname": "<string>"
          },
          "featuredImageOptimized": {           // CDN-optimized featured-hero image for the event — cosmetic
            "id": "<string>",
            "imageUrlSource": "<string>",
            "imageUrlOptimized": "<string>",
            "imageSizeKbSource": 123,
            "imageSizeKbOptimized": 123,
            "imageOptimizedComplete": true,
            "imageOptimizedLastUpdated": "<string>",
            "relID": 123,
            "field": "<string>",
            "relname": "<string>"
          },
          "subEvents": [                        // IDs of any child events nested under this one — not applicable here
            "<string>"
          ],
          "markets": "<array>",                 // ⭐ every sibling threshold market in this event ($15k dip, $55k dip, $100k, $250k, ... ) — the full template family
          "series": [                           // ⭐ the recurring template series this event belongs to
            {
              "id": "10016",                    // internal ID of the series
              "ticker": "bitcoin-hit-price-monthly", // short machine-readable code for the series
              "slug": "bitcoin-hit-price-monthly",   // URL-safe key for the series
              "title": "Bitcoin Hit Price Monthly",  // ⭐ one level higher still — the recurring monthly series this event belongs to
              "subtitle": "<string>",           // secondary headline for the series — cosmetic
              "seriesType": "single",           // how the series is structured ("single" = one market template repeated)
              "recurrence": "monthly",          // ⭐ confirms the templated/recurring structure — a new event spawned each month, same market shape
              "description": "<string>",        // longer description of the series — not returned here
              "image": "https://polymarket-upload.s3.us-east-2.amazonaws.com/bitcoin+colors.jpeg", // cosmetic
              "icon": "https://polymarket-upload.s3.us-east-2.amazonaws.com/bitcoin+colors.jpeg",   // cosmetic
              "layout": "<string>",             // UI layout hint for how the series page renders
              "active": true,                   // whether the series is currently live
              "closed": false,                  // whether the series has finished
              "archived": false,                // whether the series is hidden from normal listings
              "new": true,                      // whether the frontend flags the series as new
              "featured": false,                // curation flag, not organic
              "restricted": true,               // geo/regulatory restriction flag
              "isTemplate": true,                // whether this series itself is the recurring template definition
              "templateVariables": true,        // whether/which variables are templated across the series' events
              "publishedAt": "<string>",        // when the series was published
              "createdBy": "<string>",          // admin bookkeeping
              "updatedBy": "<string>",          // admin bookkeeping
              "createdAt": "2025-01-31T22:03:50.00441Z", // when the series was first created
              "updatedAt": "2026-07-24T20:29:31.678011Z", // last time any field on the series changed
              "commentsEnabled": true,          // whether comments are enabled on the series page
              "competitive": "<string>",        // series-level version of the contestedness score — not returned here
              "volume24hr": 1010455.4232459998, // ⭐ trailing 24h volume across the entire series (all months, all thresholds)
              "volume": 67285591.29674688,      // ⭐ rolled up across every monthly event in the series — the top of the market→event→series hierarchy for this BTC price-target family
              "liquidity": 3537130.21881,       // ⭐ liquidity summed across the entire series
              "startDate": "2023-11-07T05:31:56Z", // when the series itself began (its first event) — placeholder here, not returned for this series
              "pythTokenID": "<string>",        // Pyth Network price-feed ID linked to this series, if cross-referenced to an external oracle feed
              "cgAssetName": "<string>",        // CoinGecko asset name/slug linked to this series — useful if you want to join Polymarket data to CoinGecko price history directly
              "score": 123,                     // internal ranking score for the series
              "events": "<array>",              // every event (each month) belonging to this series — truncated here
              "collections": [                  // curated collections/playlists this series has been added to — editorial groupings, not organic
                {
                  "id": "<string>",             // internal ID of the collection
                  "ticker": "<string>",         // short machine-readable code for the collection
                  "slug": "<string>",           // URL-safe key for the collection
                  "title": "<string>",          // display title of the collection
                  "subtitle": "<string>",       // secondary headline — cosmetic
                  "collectionType": "<string>", // what kind of collection this is (e.g. curated list vs. auto-generated)
                  "description": "<string>",    // longer description of the collection
                  "tags": "<string>",           // freeform tags attached to the collection
                  "image": "<string>",          // cosmetic
                  "icon": "<string>",           // cosmetic
                  "headerImage": "<string>",    // cosmetic banner shown at the top of the collection page
                  "layout": "<string>",         // UI layout hint
                  "active": true,               // whether the collection is currently live
                  "closed": true,               // whether the collection has been closed
                  "archived": true,             // whether the collection is hidden from normal listings
                  "new": true,                  // whether flagged as new
                  "featured": true,             // curation flag
                  "restricted": true,           // geo/regulatory restriction flag
                  "isTemplate": true,           // whether this collection is itself a template definition
                  "templateVariables": "<string>", // templated variables, if any
                  "publishedAt": "<string>",    // when published
                  "createdBy": "<string>",      // admin bookkeeping
                  "updatedBy": "<string>",      // admin bookkeeping
                  "createdAt": "2023-11-07T05:31:56Z", // when created
                  "updatedAt": "2023-11-07T05:31:56Z", // when last updated
                  "commentsEnabled": true,      // whether comments are enabled
                  "imageOptimized": {           // CDN-optimized banner image — cosmetic
                    "id": "<string>",
                    "imageUrlSource": "<string>",
                    "imageUrlOptimized": "<string>",
                    "imageSizeKbSource": 123,
                    "imageSizeKbOptimized": 123,
                    "imageOptimizedComplete": true,
                    "imageOptimizedLastUpdated": "<string>",
                    "relID": 123,
                    "field": "<string>",
                    "relname": "<string>"
                  },
                  "iconOptimized": {             // CDN-optimized icon — cosmetic
                    "id": "<string>",
                    "imageUrlSource": "<string>",
                    "imageUrlOptimized": "<string>",
                    "imageSizeKbSource": 123,
                    "imageSizeKbOptimized": 123,
                    "imageOptimizedComplete": true,
                    "imageOptimizedLastUpdated": "<string>",
                    "relID": 123,
                    "field": "<string>",
                    "relname": "<string>"
                  },
                  "headerImageOptimized": {      // CDN-optimized header banner — cosmetic
                    "id": "<string>",
                    "imageUrlSource": "<string>",
                    "imageUrlOptimized": "<string>",
                    "imageSizeKbSource": 123,
                    "imageSizeKbOptimized": 123,
                    "imageOptimizedComplete": true,
                    "imageOptimizedLastUpdated": "<string>",
                    "relID": 123,
                    "field": "<string>",
                    "relname": "<string>"
                  }
                }
              ],
              "categories": [                    // topic categories attached to the series
                {
                  "id": "<string>",              // internal category ID
                  "label": "<string>",           // display label (e.g. "Crypto")
                  "parentCategory": "<string>",  // parent category ID, for nested taxonomies
                  "slug": "<string>",            // URL-safe key
                  "publishedAt": "<string>",     // when published
                  "createdBy": "<string>",       // admin bookkeeping
                  "updatedBy": "<string>",       // admin bookkeeping
                  "createdAt": "2023-11-07T05:31:56Z", // when created
                  "updatedAt": "2023-11-07T05:31:56Z"  // when last updated
                }
              ],
              "tags": [                          // freeform tags attached to the series, used for search/filtering
                {
                  "id": "<string>",              // internal tag ID
                  "label": "<string>",           // display label (e.g. "Bitcoin")
                  "slug": "<string>",            // URL-safe key
                  "forceShow": true,             // whether the tag is pinned to always display
                  "publishedAt": "<string>",     // when published
                  "createdBy": 123,              // admin bookkeeping
                  "updatedBy": 123,              // admin bookkeeping
                  "createdAt": "2023-11-07T05:31:56Z", // when created
                  "updatedAt": "2023-11-07T05:31:56Z", // when last updated
                  "forceHide": true,             // whether the tag is force-hidden despite matching
                  "isCarousel": true             // whether this tag drives a homepage carousel
                }
              ],
              "commentCount": 6293,              // total comments across the series — an out-of-band engagement signal distinct from trading volume
              "chats": [                         // live chat channels attached to the series
                {
                  "id": "<string>",              // internal chat ID
                  "channelId": "<string>",       // underlying chat-provider channel ID
                  "channelName": "<string>",     // display name of the channel
                  "channelImage": "<string>",    // cosmetic
                  "live": true,                  // whether the chat is currently live
                  "startTime": "2023-11-07T05:31:56Z", // when the chat started
                  "endTime": "2023-11-07T05:31:56Z"    // when the chat ended
                }
              ]
            }
          ],
          "categories": [                        // topic categories attached directly to the event
            {
              "id": "<string>",                  // internal category ID
              "label": "<string>",               // display label
              "parentCategory": "<string>",      // parent category ID
              "slug": "<string>",                // URL-safe key
              "publishedAt": "<string>",         // when published
              "createdBy": "<string>",           // admin bookkeeping
              "updatedBy": "<string>",           // admin bookkeeping
              "createdAt": "2023-11-07T05:31:56Z", // when created
              "updatedAt": "2023-11-07T05:31:56Z"  // when last updated
            }
          ],
          "collections": [                       // curated collections this event has been added to — editorial, not organic
            {
              "id": "<string>",                  // internal collection ID
              "ticker": "<string>",               // short machine-readable code
              "slug": "<string>",                // URL-safe key
              "title": "<string>",               // display title
              "subtitle": "<string>",            // cosmetic secondary headline
              "collectionType": "<string>",      // what kind of collection this is
              "description": "<string>",         // longer description
              "tags": "<string>",                // freeform tags on the collection
              "image": "<string>",               // cosmetic
              "icon": "<string>",                // cosmetic
              "headerImage": "<string>",         // cosmetic banner
              "layout": "<string>",              // UI layout hint
              "active": true,                    // whether live
              "closed": true,                    // whether closed
              "archived": true,                  // whether hidden
              "new": true,                       // whether flagged new
              "featured": true,                  // curation flag
              "restricted": true,                // geo/regulatory restriction
              "isTemplate": true,                // whether a template definition
              "templateVariables": "<string>",   // templated variables, if any
              "publishedAt": "<string>",         // when published
              "createdBy": "<string>",           // admin bookkeeping
              "updatedBy": "<string>",           // admin bookkeeping
              "createdAt": "2023-11-07T05:31:56Z", // when created
              "updatedAt": "2023-11-07T05:31:56Z", // when last updated
              "commentsEnabled": true,           // whether comments are enabled
              "imageOptimized": {                // cosmetic, see earlier imageOptimized description
                "id": "<string>",
                "imageUrlSource": "<string>",
                "imageUrlOptimized": "<string>",
                "imageSizeKbSource": 123,
                "imageSizeKbOptimized": 123,
                "imageOptimizedComplete": true,
                "imageOptimizedLastUpdated": "<string>",
                "relID": 123,
                "field": "<string>",
                "relname": "<string>"
              },
              "iconOptimized": {                 // cosmetic
                "id": "<string>",
                "imageUrlSource": "<string>",
                "imageUrlOptimized": "<string>",
                "imageSizeKbSource": 123,
                "imageSizeKbOptimized": 123,
                "imageOptimizedComplete": true,
                "imageOptimizedLastUpdated": "<string>",
                "relID": 123,
                "field": "<string>",
                "relname": "<string>"
              },
              "headerImageOptimized": {          // cosmetic
                "id": "<string>",
                "imageUrlSource": "<string>",
                "imageUrlOptimized": "<string>",
                "imageSizeKbSource": 123,
                "imageSizeKbOptimized": 123,
                "imageOptimizedComplete": true,
                "imageOptimizedLastUpdated": "<string>",
                "relID": 123,
                "field": "<string>",
                "relname": "<string>"
              }
            }
          ],
          "tags": [                              // freeform tags attached to the event
            {
              "id": "<string>",                  // internal tag ID
              "label": "<string>",               // display label
              "slug": "<string>",                // URL-safe key
              "forceShow": true,                 // whether pinned to always display
              "publishedAt": "<string>",         // when published
              "createdBy": 123,                  // admin bookkeeping
              "updatedBy": 123,                  // admin bookkeeping
              "createdAt": "2023-11-07T05:31:56Z", // when created
              "updatedAt": "2023-11-07T05:31:56Z", // when last updated
              "forceHide": true,                 // whether force-hidden despite matching
              "isCarousel": true                 // whether this tag drives a homepage carousel
            }
          ],
          "cyom": false,                          // "create your own market" flag — whether this event was user-submitted via Polymarket's CYOM tool
          "closedTime": "2023-11-07T05:31:56Z",   // actual timestamp the event closed, distinct from the scheduled endDate
          "showAllOutcomes": true,                // UI flag: whether to display every outcome/market in this event by default
          "showMarketImages": false,              // UI flag: whether to show each market's individual thumbnail image
          "automaticallyResolved": true,          // whether the event resolves automatically once the oracle reports, without manual review
          "enableNegRisk": false,                 // whether the neg-risk mechanism is enabled for this event
          "automaticallyActive": true,            // whether new markets in this event go live automatically without manual activation
          "eventDate": "<string>",                // the real-world date the event refers to — not applicable here
          "startTime": "2023-11-07T05:31:56Z",    // precise start time, distinct from startDate — used mainly for live/sports events
          "eventWeek": 123,                       // week number, for weekly recurring sports/news events — not applicable here
          "seriesSlug": "bitcoin-hit-price-monthly", // ⭐ links back to the parent series' slug
          "score": "<string>",                    // event-level ranking score — not returned here
          "elapsed": "<string>",                  // elapsed time/clock state, for live sports events — not applicable here
          "period": "<string>",                   // current period/quarter, for live sports events — not applicable here
          "live": true,                           // whether the event is "live" in the sports sense (in-progress) — not applicable here
          "ended": true,                          // whether the underlying real-world event has concluded — not applicable to a price-target market
          "finishedTimestamp": "2023-11-07T05:31:56Z", // when the underlying event finished — not applicable here
          "gmpChartMode": "default",              // which chart rendering mode the frontend uses for this event's price history
          "eventCreators": [                      // user profiles credited as creators of this event — social/attribution metadata
            {
              "id": "<string>",                   // internal creator ID
              "creatorName": "<string>",          // display name
              "creatorHandle": "<string>",        // social handle
              "creatorUrl": "<string>",           // link to the creator's profile
              "creatorImage": "<string>",         // cosmetic avatar
              "createdAt": "2023-11-07T05:31:56Z", // when the creator record was made
              "updatedAt": "2023-11-07T05:31:56Z"  // when last updated
            }
          ],
          "tweetCount": 123,                      // number of tweets referencing this event, if tracked — a potential external attention signal, though not populated here
          "chats": [                              // live chat channels attached to the event
            {
              "id": "<string>",                   // internal chat ID
              "channelId": "<string>",            // underlying chat-provider channel ID
              "channelName": "<string>",          // display name of the channel
              "channelImage": "<string>",         // cosmetic
              "live": true,                       // whether currently live
              "startTime": "2023-11-07T05:31:56Z", // when the chat started
              "endTime": "2023-11-07T05:31:56Z"    // when the chat ended
            }
          ],
          "featuredOrder": 123,                   // manual sort order among featured events — curation, not organic
          "estimateValue": true,                  // whether Polymarket shows an "estimated value" widget for this event
          "cantEstimate": false,                  // whether the estimate widget is disabled/unavailable
          "estimatedValue": "84174.311926605504585", // ⭐ Polymarket's own implied "expected BTC price" derived from the full ladder of threshold markets in this event — worth cross-checking against your own volume/liquidity-weighted estimate
          "templates": [                          // the template definition(s) used to generate this event's markets
            {
              "id": "<string>",                   // internal template ID
              "eventTitle": "<string>",           // templated event title pattern
              "eventSlug": "<string>",            // templated event slug pattern
              "eventImage": "<string>",           // cosmetic
              "marketTitle": "<string>",          // templated market title pattern (e.g. "Will Bitcoin reach {threshold}?")
              "description": "<string>",          // templated description pattern
              "resolutionSource": "<string>",     // templated resolution source pattern
              "negRisk": true,                    // whether markets generated from this template use neg-risk
              "sortBy": "<string>",               // default sort field for generated markets
              "showMarketImages": true,           // whether generated markets show individual images
              "seriesSlug": "<string>",           // which series this template feeds into
              "outcomes": "<string>"              // templated outcome labels
            }
          ],
          "spreadsMainLine": 123,                 // main betting line for spread-type sports markets — not applicable here
          "totalsMainLine": 123,                  // main betting line for totals/over-under sports markets — not applicable here
          "carouselMap": "<string>",              // configuration for how this event appears in homepage carousels — cosmetic
          "pendingDeployment": false,             // whether the event's on-chain contracts are still waiting to deploy
          "deploying": false,                     // whether contract deployment is currently in progress
          "deployingTimestamp": "2023-11-07T05:31:56Z", // when deployment started
          "scheduledDeploymentTimestamp": "2023-11-07T05:31:56Z", // when deployment is scheduled to start
          "gameStatus": "<string>"                // current status of the underlying game/match, for sports events — not applicable here
        }
      ],
      "categories": [                             // topic categories attached directly to this market
        {
          "id": "<string>",                       // internal category ID
          "label": "<string>",                    // display label
          "parentCategory": "<string>",           // parent category ID, for nested taxonomies
          "slug": "<string>",                     // URL-safe key
          "publishedAt": "<string>",              // when published
          "createdBy": "<string>",                // admin bookkeeping
          "updatedBy": "<string>",                // admin bookkeeping
          "createdAt": "2023-11-07T05:31:56Z",    // when created
          "updatedAt": "2023-11-07T05:31:56Z"     // when last updated
        }
      ],
      "tags": [                                   // freeform tags attached to this market, used for search/filtering
        {
          "id": "<string>",                       // internal tag ID
          "label": "<string>",                    // display label (e.g. "Bitcoin")
          "slug": "<string>",                     // URL-safe key
          "forceShow": true,                      // whether pinned to always display
          "publishedAt": "<string>",              // when published
          "createdBy": 123,                       // admin bookkeeping
          "updatedBy": 123,                       // admin bookkeeping
          "createdAt": "2023-11-07T05:31:56Z",    // when created
          "updatedAt": "2023-11-07T05:31:56Z",    // when last updated
          "forceHide": true,                      // whether force-hidden despite matching
          "isCarousel": true                      // whether this tag drives a homepage carousel
        }
      ],
      "creator": "<string>",                      // address/account that created this market
      "ready": false,                             // whether the market has finished setup and is ready to trade
      "funded": false,                            // whether the market maker/order book has been funded
      "pastSlugs": "<string>",                    // previous slugs this market was known by, kept for redirect purposes
      "readyTimestamp": "<string>",               // when the market became ready
      "fundedTimestamp": "<string>",              // when the market was funded
      "acceptingOrdersTimestamp": "2025-12-29T15:17:41Z", // when the market started accepting orders
      "competitive": 0.8092511978435074,          // ⭐ market-level version of the same "how contested" score
      "rewardsMinSize": 0,                        // minimum order size required to qualify for liquidity-mining rewards
      "rewardsMaxSpread": 0,                      // maximum spread allowed for an order to qualify for liquidity-mining rewards
      "spread": 0.001,                            // ⭐ bestAsk - bestBid. Tight here (0.1pp) = efficient/liquid pricing; wide spread = thin, low-confidence market
      "automaticallyResolved": true,              // whether this specific market resolves automatically once the oracle reports
      "oneDayPriceChange": 123,                   // ⭐ change in price/probability over the last 24h — a momentum/attention-shift signal
      "oneHourPriceChange": 123,                  // ⭐ change in price/probability over the last hour — short-term momentum signal
      "oneWeekPriceChange": 123,                  // ⭐ change in price/probability over the last 7 days
      "oneMonthPriceChange": 123,                 // ⭐ change in price/probability over the last 30 days
      "oneYearPriceChange": 123,                  // ⭐ change in price/probability over the last year
      "lastTradePrice": 0.015,                    // ⭐ price of the most recent executed trade
      "bestBid": 0.014,                           // ⭐ highest current buy offer
      "bestAsk": 0.015,                           // ⭐ lowest current sell offer
      "automaticallyActive": true,                // whether the market activates automatically once ready, without manual review
      "clearBookOnStart": true,                   // whether the order book is cleared/reset when the market starts trading
      "chartColor": "<string>",                   // color used to render this market's line on charts — cosmetic
      "seriesColor": "",                          // color used to render this market within its series' chart — cosmetic
      "showGmpSeries": false,                     // UI flag: whether to show the series-level chart view
      "showGmpOutcome": false,                    // UI flag: whether to show the outcome-level chart view
      "manualActivation": false,                  // whether the market requires a human to manually activate it
      "negRiskOther": false,                      // whether this market represents the "other/none of the above" bucket in a neg-risk group
      "gameId": "<string>",                       // ID of the associated sports game — not applicable here
      "groupItemRange": "<string>",               // numeric range this market covers within its group, if range-based
      "sportsMarketType": "<string>",             // type of sports bet (moneyline, spread, totals, ...) — not applicable here
      "line": 123,                                // numeric betting line for a spread/totals sports market — not applicable here
      "umaResolutionStatuses": "[]",              // list of resolution-status values across the market's possible UMA states — empty, nothing proposed/disputed yet
      "pendingDeployment": false,                 // whether the market's on-chain contracts are still waiting to deploy
      "deploying": false,                         // whether deployment is currently in progress
      "deployingTimestamp": "2025-12-29T15:17:11.631014Z", // when deployment started
      "scheduledDeploymentTimestamp": "<string>", // when deployment was scheduled to start
      "rfqEnabled": false,                        // whether "request for quote" (off-book negotiated trades) is enabled
      "eventStartTime": "<string>",               // start time inherited from the parent event — distinct from the market's own startDate
      "feesEnabled": true,                        // whether trading fees are actually charged on this market
      "feeSchedule": {                            // the fee curve applied to trades
        "exponent": 1,                            // exponent shaping how the fee scales with price (near 50/50 vs. near the extremes)
        "rate": 0.07,                             // base fee rate (0.07 = 7%) plugged into the fee curve
        "takerOnly": true,                        // whether the fee is charged only to takers (true) or also to makers
        "rebateRate": 0.2                         // fraction of the fee rebated back, e.g. to liquidity-mining participants
      }
    }
  ],
  "next_cursor": "<string>"                       // pagination cursor for fetching the next page of results from this endpoint — irrelevant once you've fetched a specific market
}
```

**Reading this specific market:** ~$5.3M has traded on "will BTC touch $250k by end of 2026," but
the crowd currently prices that at only ~1.5% (`outcomePrices`), with $105.5K resting in the book
and a tight 0.1pp spread — i.e. a lot of historical attention, low current belief, still fairly
liquid. It's also one line-item (`groupItemTitle`) in a monthly-recurring event/series
(`events[0].series[0]`) alongside every other "Will Bitcoin reach/dip to $X" market — a concrete
example of the template-inflation pattern worth flagging in the methodology section.
