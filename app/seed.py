import json
from sqlalchemy import select
from app.config import ROOT
from app.models import Category, Subcategory

def seed(db):
    data = json.loads((ROOT / "fl_catalog_seed.json").read_text(encoding="utf-8-sig"))
    old_c = {x.id: x for x in db.scalars(select(Category))}
    old_s = {x.id: x for x in db.scalars(select(Subcategory))}
    for x in old_c.values():
        x.active = False
    for x in old_s.values():
        x.active = False
    for c in data:
        obj = old_c.get(c["id"]) or Category(id=c["id"])
        for key in ("name", "source_url", "taxonomy_source_url"):
            setattr(obj, key, c[key])
        obj.active = True
        db.add(obj)
        db.flush()
        for s in c["subcategories"]:
            sub = old_s.get(s["id"]) or Subcategory(id=s["id"])
            sub.category_id, sub.name, sub.active = c["id"], s["name"], True
            db.add(sub)
    db.commit()
