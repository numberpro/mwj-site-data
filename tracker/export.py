"""Build the Watchlist Tracker data files from the WatchCharts SQLite database.

Usage:
    python tracker/export.py --db "path/to/watch_market.db" [--out data/tracker]

Reads the database read-only. For each brand that has a curated list in
tracker/curated/<slug>.csv, writes data/tracker/<slug>.json, then writes
data/tracker/index.json listing those brands.

Curated list columns:
    ref       the reference the site shows and stores in member watchlists (never change it)
    model     display name for the site
    material  optional override, else taken from the database
    dial      optional override (one primary colour), else the first database dial colour
    db_ref    optional: the database reference_number when it differs from ref
"""
import argparse
import csv
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

BRANDS = [
    # slug, site name, brand as stored in the database
    ("rolex", "Rolex", "Rolex"),
    ("patek-philippe", "Patek Philippe", "Patek Philippe"),
    ("audemars-piguet", "Audemars Piguet", "Audemars Piguet"),
    ("vacheron-constantin", "Vacheron Constantin", "Vacheron Constantin"),
    ("a-lange-sohne", "A. Lange & Söhne", "A. Lange & Söhne"),
]

MATERIALS = {
    "steel": "Steel",
    "gold/steel": "Gold/Steel",
    "yellow gold": "Yellow Gold",
    "rose gold": "Rose Gold",
    "white gold": "White Gold",
    "platinum": "Platinum",
    "titanium": "Titanium",
    "ceramic": "Ceramic",
}


def norm_material(value):
    if not value:
        return None
    key = value.strip().lower()
    return MATERIALS.get(key, value.strip().title())


def split_dials(value):
    if not value:
        return []
    return [d.strip() for d in value.split(",") if d.strip()]


def num(value):
    if value is None:
        return None
    return int(value) if float(value).is_integer() else float(value)


def latest_rows(conn, brand):
    """Latest snapshot per reference for one brand, preferring the 'All' scope."""
    rows = conn.execute(
        """
        SELECT * FROM v_latest_watchcharts
        WHERE brand = ?
        ORDER BY CASE scope WHEN 'All' THEN 0 ELSE 1 END, pull_timestamp DESC
        """,
        (brand,),
    ).fetchall()
    by_ref = {}
    for r in rows:
        ref = (r["reference_number"] or "").strip().upper()
        if ref and ref not in by_ref:
            by_ref[ref] = r
    return by_ref


def build_brand(conn, slug, name, db_brand, curated_path):
    by_ref = latest_rows(conn, db_brand)
    out, missing = [], []
    pull_dates = set()
    with open(curated_path, newline="", encoding="utf-8") as f:
        for c in csv.DictReader(f):
            ref = c["ref"].strip()
            key = (c.get("db_ref") or ref).strip().upper()
            r = by_ref.get(key)
            if r is None:
                missing.append(ref)
            else:
                pull_dates.add(r["pull_date"])
            dials = split_dials(r["dial_color"]) if r else []
            out.append({
                "id": f"{slug}:{ref}",
                "ref": ref,
                "brand": name,
                "model": c["model"].strip(),
                "material": (c.get("material") or "").strip() or norm_material(r["case_material"] if r else None),
                "size_mm": num(r["case_diameter_mm"]) if r else None,
                "dial": (c.get("dial") or "").strip() or (dials[0] if dials else None),
                "dial_options": dials,
                "water_resistance": r["water_resistance"] if r else None,
                "retail": num(r["retail_price_usd"]) if r else None,
                "market": num(r["market_price_usd"]) if r else None,
                "risk_score": num(r["risk_score"]) if r else None,
                "trend_1y_pct": num(r["trend_1y_pct"]) if r else None,
            })
    pull_date = max(pull_dates) if pull_dates else None
    return {"brand": name, "slug": slug, "source": "WatchCharts", "pull_date": pull_date, "rows": out}, missing


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", default=str(ROOT / "data" / "tracker"))
    args = ap.parse_args()

    db_uri = Path(args.db).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(db_uri, uri=True)
    conn.row_factory = sqlite3.Row
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    index = []
    for slug, name, db_brand in BRANDS:
        curated = ROOT / "tracker" / "curated" / f"{slug}.csv"
        if not curated.exists():
            continue
        data, missing = build_brand(conn, slug, name, db_brand, curated)
        (out_dir / f"{slug}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        index.append({"slug": slug, "name": name, "file": f"{slug}.json", "pull_date": data["pull_date"]})
        print(f"{name}: {len(data['rows'])} rows, {len(missing)} not found in database {missing}")

    (out_dir / "index.json").write_text(json.dumps({"brands": index}, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
