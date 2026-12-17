from sqlalchemy import select, delete
from app.models import *

def criteria(db, search):
    cats = set(db.scalars(select(SearchCategory.category_id).where(SearchCategory.search_id == search.id)))
    subs = set(db.scalars(select(SearchSubcategory.subcategory_id).where(SearchSubcategory.search_id == search.id)))
    return cats, subs

def budget_matches(order, low, high, include_unknown):
    if low is None and high is None:
        return True
    if order.budget_type == "unknown" or (order.budget_min is None and order.budget_max is None):
        return include_unknown
    if order.currency != "RUB":
        return False
    a, b = order.budget_min, order.budget_max
    if order.budget_type == "fixed":
        b = a if a is not None else b
        a = b
    if order.budget_type == "up_to":
        a = None
    if order.budget_type == "from":
        b = None
    return (high is None or a is None or a <= high) and (low is None or b is None or b >= low)

def rebuild(db, search):
    cats, subs = criteria(db, search)
    db.execute(delete(SearchResult).where(SearchResult.search_id == search.id, SearchResult.criteria_version == search.version))
    parents = dict(db.execute(select(Subcategory.id, Subcategory.category_id)).all())
    cat_orders, sub_orders = {}, {}
    for oid, cid in db.execute(select(OrderCategory.order_id, OrderCategory.category_id)):
        cat_orders.setdefault(oid, set()).add(cid)
    for oid, sid in db.execute(select(OrderSubcategory.order_id, OrderSubcategory.subcategory_id)):
        sub_orders.setdefault(oid, set()).add(sid)
    count = 0
    for order in db.scalars(select(Order)):
        oc, os = cat_orders.get(order.id, set()), sub_orders.get(order.id, set())
        if cats:
            matched = any(c in oc and (not (selected := {s for s in subs if parents.get(s) == c}) or bool(os & selected)) for c in cats)
            if not matched:
                continue
        if not budget_matches(order, search.budget_min, search.budget_max, search.include_unknown):
            continue
        db.add(SearchResult(search_id=search.id, order_id=order.id, criteria_version=search.version))
        count += 1
    return count
