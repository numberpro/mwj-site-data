"""Build the Watchlist Tracker data files from the WatchCharts SQLite database.

Usage:
    python tracker/export.py --db "path/to/watch_market.db" [--out data/tracker]

Reads the database read-only. For each brand that has a curated list in
tracker/curated/<slug>.csv, writes data/tracker/<slug>.json, then writes
data/tracker/index.json listing those brands. Each brand file holds the
curated (featured) watches first, then every other reference that has a
market price, plus an 'unpriced' list of references without one.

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
import re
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


def clean_ref(ref):
    """WatchCharts sometimes glues the model onto the ref ("Daytona126515")."""
    fixed = re.sub(r"^[A-Za-z][A-Za-z\-]*(?=\d)", "", ref)
    return fixed or ref


def display_model(r, brand, ref):
    name = re.sub(r"\s*\(\d+ variations?\)", "", r["watch_name"] or "")
    if name.startswith(brand):
        name = name[len(brand):]
    name = name.replace(r["reference_number"] or "", "").strip(" -")
    return name or r["collection"] or ref


def row_for(slug, name, ref, model, r, featured, material=None, dial=None):
    dials = split_dials(r["dial_color"])
    return {
        "id": f"{slug}:{ref}",
        "ref": ref,
        "brand": name,
        "model": model,
        "featured": featured,
        "status": "current" if r["in_production"] == "Yes" else "discontinued",
        "material": material or norm_material(r["case_material"]),
        "size_mm": num(r["case_diameter_mm"]),
        "dial": dial or (dials[0] if dials else None),
        "dial_options": dials,
        "water_resistance": r["water_resistance"],
        "retail": num(r["retail_price_usd"]),
        "market": num(r["market_price_usd"]),
        "risk_score": num(r["risk_score"]),
        "dealer": num(r["dealer_price_usd"]),
        "trend_3m_pct": num(r["trend_3m_pct"]),
        "trend_6m_pct": num(r["trend_6m_pct"]),
        "trend_1y_pct": num(r["trend_1y_pct"]),
    }


def build_brand(conn, slug, name, db_brand, curated_path):
    """Featured rows come from the curated list (in its order); every other
    reference with a market price follows; references without one go in
    'unpriced' so the page can explain why they are missing."""
    by_ref = latest_rows(conn, db_brand)
    rows, missing, used_db, used_refs = [], [], set(), set()
    with open(curated_path, newline="", encoding="utf-8") as f:
        for c in csv.DictReader(f):
            ref = c["ref"].strip()
            key = (c.get("db_ref") or ref).strip().upper()
            r = by_ref.get(key)
            if r is None:
                missing.append(ref)
                continue
            used_db.add(key)
            used_refs.add(ref.upper())
            rows.append(row_for(slug, name, ref, c["model"].strip(), r, True,
                                (c.get("material") or "").strip() or None,
                                (c.get("dial") or "").strip() or None))
    unpriced = []
    for key, r in sorted(by_ref.items()):
        if key in used_db:
            continue
        ref = clean_ref(r["reference_number"].strip())
        if ref.upper() in used_refs:
            continue
        used_refs.add(ref.upper())
        model = display_model(r, db_brand, ref)
        if r["market_price_usd"] is None:
            unpriced.append({"id": f"{slug}:{ref}", "ref": ref, "model": model,
                             "status": "current" if r["in_production"] == "Yes" else "discontinued"})
        else:
            rows.append(row_for(slug, name, ref, model, r, False))
    pull_date = max(r["pull_date"] for r in by_ref.values()) if by_ref else None
    data = {"brand": name, "slug": slug, "source": "WatchCharts", "pull_date": pull_date,
            "rows": rows, "unpriced": unpriced}
    return data, missing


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
        featured = sum(r["featured"] for r in data["rows"])
        print(f"{name}: {len(data['rows'])} rows ({featured} featured), {len(data['unpriced'])} unpriced, "
              f"{len(missing)} curated refs not found {missing}")

    (out_dir / "index.json").write_text(json.dumps({"brands": index}, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
