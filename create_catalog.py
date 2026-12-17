"""Recreate the supplied SQLite catalog from the JSON seed."""
import argparse
import json
import sqlite3
from pathlib import Path

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",default="fl_catalog_rebuilt.sqlite3")
    args=p.parse_args()
    target=Path(args.output)
    if target.exists():
        p.error("Output already exists; choose a new path")
    data=json.loads(Path(__file__).with_name("fl_catalog_seed.json").read_text(encoding="utf-8-sig"))
    with sqlite3.connect(target) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT NOT NULL, source_url TEXT NOT NULL, taxonomy_source_url TEXT NOT NULL)")
        db.execute("CREATE TABLE subcategories (id INTEGER PRIMARY KEY, category_id INTEGER NOT NULL REFERENCES categories(id), name TEXT NOT NULL, UNIQUE(category_id,name))")
        for c in data:
            db.execute("INSERT INTO categories VALUES (?,?,?,?)",(c["id"],c["name"],c["source_url"],c["taxonomy_source_url"]))
            db.executemany("INSERT INTO subcategories VALUES (?,?,?)",[(s["id"],c["id"],s["name"]) for s in c["subcategories"]])
    print(target)

if __name__=="__main__": main()
