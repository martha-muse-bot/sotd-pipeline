# Store feeds index: design

> **Stopped 2026-12-30.** Shopify's [API terms](https://www.shopify.com/legal/api-terms) prohibit
> systematic data collection and building a product index, and its staff say that covers these
> feeds. The nightly update, the snapshot copy and the refresh before lookups are removed; an
> existing index can still be searched. The rest of this document describes the original design.

## Why

Every month brings dozens of new soaps. Before one enters `soaps.yaml`, the operator confirms it
is real (a vendor page, a label photo). Many shaving stores publish their full product list at
`/products.json`. Indexing those lists turns most of that searching into a local lookup.

Measured 2026-12-29 over 116 stores with feeds: 27 of 47 December proposals had a matching
listing, against an average of 1 false match when scents were paired with the wrong brands.
Some web-search links in the same proposals already failed, so links need checking too.

## Goals

- `python run.py stores`: update a local SQLite index of every product in every known feed.
- `python -m sotd.store_feeds match|search|add-hosts`: query it, and grow the host list.
- The nightly supervisor updates the index; other machines copy its snapshot.
- Lookups make sure the index is under 24 hours old before answering.
- `propose-soaps` checks the index first and only searches the web for what is missing.
- `propose-soaps` works in a fresh clone with none of this set up.

## Non-goals

- No curation or dropping of stores: brand + scent matching does the filtering.
- No writes to `soaps.yaml` or `correct_matches`. The operator approves every addition.
- The `match` phase never touches the network or this index.
- No index data in git. This repo is public.

## Approaches considered

| Approach | Trade-off |
|---|---|
| **Nightly job + snapshot copy (chosen)** | Unbroken history; needs one local setting |
| Commit the index to git | About 49 MB rewritten nightly, public, needs push credentials |
| Update only on demand | Simplest, but misses short-lived releases between runs |

## Behaviour

**Private settings.** The snapshot location is private. It is read from `SOTD_STORE_FEEDS_REMOTE`
(environment first, then the gitignored `.env` in the repo root), as an rsync source.
No hostname, address, user or path for it appears in code, tests, docs, logs or commits; docs use
`user@host:/path/latest.db`. If it is unset, the copy step is skipped.

**Hosts.** `data/store_feed_hosts.txt`, tracked, one hostname per line. It is `.txt` on purpose:
`data/*.yaml` feeds the supervisor's catalog hash and would trigger an all-months catch-up.
`add-hosts --month` probes hosts found in that month's proposal links and appends those with a feed.

**Download.** Page until an *empty* page; short pages occur mid-feed. Retry failed pages three
times. One request at a time overall, never in parallel. A store that fails
or hits the page limit is recorded as incomplete, with the reason, and never as complete.

**Newest first.** Feeds list the most recently published products first (checked 2026-12-30 on
three pages of 56 stores). An update stops at the first page whose products are all known, which
is usually page 1. Such a read marks nothing as gone. Each store is still read to the end once a
week, on its own weekday, to notice dropped and renamed products. If a read fails after
saving some products, the next one goes to the end, because there may be a gap below them.
Products' `updated_at` is no help: it changes daily whether or not anything was added.

**History.** Each product has `first_seen` and `last_seen`. Listings are never deleted. A product
counts as gone only when a *complete* later download of that store did not include it.

The index is permanent proof: a dropped product still counts, with the dates it was seen. A copied
snapshot is merged with the local index, never swapped for it, so neither machine loses history.

**Throttling.** Stores share one limit and answer 429 with `Retry-After`. Wait that long, with no
other request in the meantime, and carry on. Requests go through the `curl` program: Python HTTP
clients are answered 429 at almost any speed, while macOS's curl with the same User-Agent is served
normally.

Shopify gives unsigned bots its strictest limits. In the supervisor's Debian image, one request at
a time with every wait respected got 2 pages in 15 minutes (measured 2026-12-30). The remedy is to
sign requests with [Web Bot Auth](https://shopify.dev/docs/api/usage/web-bot-auth). The public site
serves the public key (`webui/nginx/web-bot-keys.json`); the private key is never committed.

**Very large stores.** Shopify serves only a feed's first 25,000 products. For stores past that
(Pasteur, Country Club Prep) the weekly read to the end also reads every collection named after
shaving or soap. It is reported as incomplete, so their products are never marked gone.

**Continuing.** Each store commits on its own and records when it was last refreshed. A run takes
the longest-waiting stores first and stops after 6 hours; the next run carries on from there. A store
is left for the next run after 30 throttle waits in a row, or if it asks for a wait over 15 minutes.

**Freshness.** `run.py stores` skips when the last finished run is under 24 hours old. The nightly
job passes `--force`, since the previous night finished less than 24 hours before it starts.
Lookups on a stale index: copy the snapshot; if it is unavailable or stale, update locally; if that
fails, use the old index and print its age.

**Fresh clones.** The index only speeds up `propose-soaps`; it is never required. With no index and
no snapshot setting, `propose-soaps` prints one line saying that `python run.py stores` can speed it
up, then searches the web for every soap, as it does today. It never starts a first full download
by itself, because that is large and slow. Any index error has the same result: a one-line notice
and web search. Anyone can run `python run.py stores` to build their own index from the tracked host
list, with no credentials or private settings. After that, it stays fresh through local updates.

**Nightly.** Runs after the pipeline's own outcome is recorded. A failure sets the `stores` phase
status metric and logs, but never changes the pipeline run's outcome.

**Match output.** Per soap: best listing, URL, image URL, listing date, last seen, whether it is
explicitly a shaving soap, and whether the link opens now (`ok`, `gone`, `unknown`). A blocked or
failed request is `unknown`, never `gone`.

## Left to the builder

Table layout, worker count, output formatting.
