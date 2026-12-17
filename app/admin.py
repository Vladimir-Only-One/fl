import argparse
import json
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
from sqlalchemy import select, delete
from app.db import Session, now
from app.models import *
from app.seed import seed
from app.search import rebuild

def import_orders(db, path):
    """Import an explicitly supplied local JSON file. No network access."""
    from pathlib import Path
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(data,list):
        raise ValueError("Expected a JSON array")
    for item in data:
        if item.get("publication_type") != "order":
            continue
        url = urlparse(item["url"])
        if url.scheme != "https" or url.hostname not in {"fl.ru","www.fl.ru"}:
            raise ValueError("Only HTTPS FL.ru URLs are allowed")
        cats, subs = set(item.get("categories",[])), set(item.get("subcategories",[]))
        valid_c = set(db.scalars(select(Category.id)))
        parents = dict(db.execute(select(Subcategory.id,Subcategory.category_id)).all())
        if not cats <= valid_c or any(s not in parents or parents[s] not in cats for s in subs):
            raise ValueError("Invalid category or subcategory")
        kind = item.get("budget_type","unknown")
        if kind not in {"fixed","up_to","from","range","unknown"}:
            raise ValueError("Invalid budget type")
        lo,hi = item.get("budget_min"),item.get("budget_max")
        if any(v is not None and (not isinstance(v,(int,float)) or v < 0) for v in (lo,hi)) or lo is not None and hi is not None and lo>hi:
            raise ValueError("Invalid budget")
        row = db.scalar(select(Order).where(Order.fl_id==str(item["fl_id"]))) or Order(fl_id=str(item["fl_id"]))
        for key in ("title","url","description","budget_text","views","responses","date_text"):
            setattr(row,key,item.get(key))
        row.budget_type,row.budget_min,row.budget_max = kind,lo,hi
        row.currency = item.get("currency","RUB")
        row.availability = item.get("availability","available")
        date = item.get("published_at")
        dt = datetime.fromisoformat(date.replace("Z","+00:00")) if date else None
        if dt and dt.tzinfo: dt=dt.astimezone(timezone.utc).replace(tzinfo=None)
        row.published_at = dt
        row.date_precision = item.get("date_precision","exact" if dt else "unknown")
        row.observed_at = now()
        row.fetched_at = now()
        db.add(row)
        db.flush()
        db.execute(delete(OrderCategory).where(OrderCategory.order_id==row.id))
        db.execute(delete(OrderSubcategory).where(OrderSubcategory.order_id==row.id))
        db.add_all([OrderCategory(order_id=row.id,category_id=c) for c in cats])
        db.add_all([OrderSubcategory(order_id=row.id,subcategory_id=s) for s in subs])
    db.flush()
    for search in db.scalars(select(Search)):
        rebuild(db,search)
    db.commit()

def demo_data():
    return [
        {"publication_type":"order","fl_id":"demo-1","title":"Разработка лендинга для студии","url":"https://www.fl.ru/projects/","description":"Демонстрационная запись. Требуется адаптивный лендинг с формой заявки.","published_at":"2026-12-17T09:00:00Z","budget_type":"range","budget_min":30000,"budget_max":50000,"budget_text":"30 000–50 000 ₽","categories":[1],"subcategories":[1010],"views":82,"responses":7},
        {"publication_type":"order","fl_id":"demo-2","title":"Исправить ошибки на React-сайте","url":"https://www.fl.ru/projects/","description":"Демонстрационная запись. Проверить компоненты и исправить отображение формы.","published_at":"2026-12-16T12:30:00Z","budget_type":"fixed","budget_min":15000,"budget_max":15000,"budget_text":"15 000 ₽","categories":[1],"subcategories":[1011],"views":45,"responses":3},
        {"publication_type":"order","fl_id":"demo-3","title":"Интеграция по API","url":"https://www.fl.ru/projects/","description":"Демонстрационная запись. Настроить обмен данными.","published_at":"2026-12-15T08:00:00Z","budget_type":"unknown","budget_text":"По договорённости","categories":[1],"subcategories":[1005],"views":21,"responses":1}
    ]

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("command",choices=["seed","demo","import","status"])
    parser.add_argument("path",nargs="?")
    args=parser.parse_args()
    with Session() as db:
        if args.command=="seed": seed(db)
        elif args.command=="import":
            if not args.path: parser.error("Укажите JSON файл")
            import_orders(db,args.path)
        elif args.command=="demo":
            import tempfile
            with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",suffix=".json",delete=False) as f:
                json.dump(demo_data(),f,ensure_ascii=False)
                path=f.name
            try: import_orders(db,path)
            finally:
                from pathlib import Path
                Path(path).unlink(missing_ok=True)
        else:
            from sqlalchemy import func
            print("Источник: отключён")
            print("Заказов:",db.scalar(select(func.count()).select_from(Order)))
            print("Задания:",db.execute(select(Job.status,func.count()).group_by(Job.status)).all())

if __name__=="__main__": main()

