# mwj-site-data
## Watchlist Tracker data

- `data/tracker/index.json` lists the brands; `data/tracker/<slug>.json` holds each brand's rows.
- Built by `tracker/export.py` from the WatchCharts SQLite database (read-only).
- `tracker/curated/<slug>.csv` is the list of watches each brand shows. Its `ref` column is what member watchlists store: never change an existing ref.
- Pens load: `https://raw.githubusercontent.com/numberpro/mwj-site-data/main/data/tracker/<file>` (cached up to 5 minutes).
