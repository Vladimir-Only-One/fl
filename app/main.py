import csv
import io
import os
import secrets
import time
from contextlib import asynccontextmanager
from collections import defaultdict, deque
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from fastapi import FastAPI, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select, delete, text
from sqlalchemy.exc import IntegrityError
from app import config
from app.db import db_session, now, engine, Session
from app.models import *
from app.security import *

@asynccontextmanager
async def lifespan(app):
    # Initialize the same database used by request handlers, regardless of launcher.
    from alembic import command
    from alembic.config import Config
    from app.seed import seed
    import logging

    if os.getenv("AUTO_INIT_DB", "1") == "1":
        migration = Config(str(config.ROOT / "alembic.ini"))
        migration.set_main_option("script_location", str(config.ROOT / "alembic"))
        command.upgrade(migration, "head")
        with Session() as db:
            seed(db)
    with Session() as db:
        db.execute(select(User.id).limit(1))
    logging.getLogger("uvicorn.error").info("Database initialized (%s)", engine.dialect.name)
    yield

app = FastAPI(title="Заказы FL", version="1.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=config.ROOT / "app/static"), name="static")
templates = Jinja2Templates(directory=config.ROOT / "app/templates")
attempts = defaultdict(deque)

def fail(code, message):
    raise HTTPException(code, message)

def limit(key, maximum=10, seconds=300):
    q = attempts[key]
    t = time.monotonic()
    while q and q[0] < t-seconds:
        q.popleft()
    if len(q) >= maximum:
        fail(429, "Слишком много попыток. Попробуйте позже.")
    q.append(t)

@app.middleware("http")
async def protect(request, call_next):
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        # A non-simple header requires a preflight for cross-origin browser requests.
        if request.headers.get("x-requested-with") != "XMLHttpRequest":
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail": "CSRF"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and origin.rstrip("/") != str(request.base_url).rstrip("/") and origin.rstrip("/") != config.PUBLIC_URL:
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail": "Недопустимый источник"}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    return response

def current(request: Request, db=Depends(db_session)):
    token = request.cookies.get("fl_session", "")
    session = db.get(LoginSession, digest(token)) if token else None
    if not session or session.revoked_at or session.expires_at <= now():
        fail(401, "Войдите в аккаунт")
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and not secrets.compare_digest(request.headers.get("x-csrf-token", ""), csrf_token(token)):
        fail(403, "Обновите страницу и повторите действие")
    return db.get(User, session.user_id)

class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=128)
    def normalized(self):
        value = self.email.strip().lower()
        if "@" not in value or "." not in value.rsplit("@", 1)[-1] or any(c.isspace() for c in value) or value.count("@") != 1:
            fail(422, "Некорректный email")
        return value

def login_response(response, token):
    response.set_cookie("fl_session", token, max_age=config.SESSION_SECONDS, httponly=True, secure=config.COOKIE_SECURE, samesite="lax", path="/")
    return {"csrf": csrf_token(token)}

@app.post("/api/register")
def register(data: Credentials, response: Response, request: Request, db=Depends(db_session)):
    limit(("register", request.client.host))
    user = User(email=data.normalized(), password_hash=hasher.hash(data.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        fail(409, "Email уже зарегистрирован")
    return login_response(response, create_session(db, user.id))

@app.post("/api/login")
def login(data: Credentials, response: Response, request: Request, db=Depends(db_session)):
    email = data.normalized()
    limit(("login", request.client.host))
    user = db.scalar(select(User).where(User.email == email))
    if not user or not verify_password(user.password_hash, data.password):
        fail(401, "Неверный email или пароль")
    return login_response(response, create_session(db, user.id))

@app.get("/api/me")
def me(request: Request, user=Depends(current)):
    return {"email": user.email, "timezone": user.timezone, "csrf": csrf_token(request.cookies["fl_session"])}

@app.post("/api/logout")
def logout(request: Request, response: Response, user=Depends(current), db=Depends(db_session)):
    session = db.get(LoginSession, digest(request.cookies["fl_session"]))
    session.revoked_at = now()
    db.commit()
    response.delete_cookie("fl_session")
    return {"ok": True}

class EmailInput(BaseModel):
    email: str = Field(max_length=254)

@app.post("/api/forgot")
def forgot(data: EmailInput, request: Request, db=Depends(db_session)):
    limit(("forgot", request.client.host), 5)
    if not config.SMTP_HOST or not config.SMTP_FROM:
        fail(503, "Отправка писем пока не настроена")
    user = db.scalar(select(User).where(User.email == data.email.strip().lower()))
    if user:
        token = secrets.token_urlsafe(32)
        db.add(PasswordReset(token_hash=digest(token), user_id=user.id, expires_at=now()+timedelta(minutes=30)))
        db.commit()
        try:
            send_reset(user.email, token)
        except Exception:
            # Do not reveal account existence or SMTP details.
            import logging
            logging.getLogger("fl").warning("Password reset delivery failed")
    return {"ok": True}

class ResetInput(BaseModel):
    token: str = Field(max_length=200)
    password: str = Field(min_length=8, max_length=128)

@app.post("/api/reset")
def reset(data: ResetInput, db=Depends(db_session)):
    row = db.scalar(select(PasswordReset).where(PasswordReset.token_hash == digest(data.token)).with_for_update())
    if not row or row.used_at or row.expires_at <= now():
        fail(422, "Ссылка недействительна или устарела")
    db.get(User, row.user_id).password_hash = hasher.hash(data.password)
    row.used_at = now()
    for session in db.scalars(select(LoginSession).where(LoginSession.user_id == row.user_id)):
        session.revoked_at = now()
    db.commit()
    return {"ok": True}

class ProfileInput(BaseModel):
    timezone: str = Field(max_length=80)
    old_password: str | None = None
    new_password: str | None = Field(default=None, min_length=8, max_length=128)

@app.put("/api/profile")
def profile(data: ProfileInput, request: Request, user=Depends(current), db=Depends(db_session)):
    try:
        ZoneInfo(data.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        fail(422, "Неизвестный часовой пояс")
    if data.new_password:
        if not data.old_password or not verify_password(user.password_hash, data.old_password):
            fail(422, "Неверный текущий пароль")
        user.password_hash = hasher.hash(data.new_password)
        for session in db.scalars(select(LoginSession).where(LoginSession.user_id == user.id)):
            if session.token_hash != digest(request.cookies["fl_session"]):
                session.revoked_at = now()
    user.timezone = data.timezone
    db.commit()
    return {"ok": True}

@app.get("/api/catalog")
def catalog(user=Depends(current), db=Depends(db_session)):
    subs = defaultdict(list)
    for s in db.scalars(select(Subcategory).where(Subcategory.active).order_by(Subcategory.name)):
        subs[s.category_id].append({"id": s.id, "name": s.name})
    return [{"id": c.id, "name": c.name, "subcategories": subs[c.id]} for c in db.scalars(select(Category).where(Category.active).order_by(Category.id))]

class SearchInput(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    categories: list[int] = Field(default_factory=list)
    subcategories: list[int] = Field(default_factory=list)
    budget_min: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    budget_max: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    include_unknown: bool = False
    @model_validator(mode="after")
    def valid(self):
        if not self.name.strip():
            raise ValueError("Введите название")
        if self.budget_min is not None and self.budget_max is not None and self.budget_min > self.budget_max:
            raise ValueError("От больше До")
        return self

def owned(db, sid, uid):
    row = db.scalar(select(Search).where(Search.id == sid, Search.user_id == uid))
    if not row:
        fail(404, "Поиск не найден")
    return row

def serialize_search(db, row):
    from app.search import criteria
    cats, subs = criteria(db, row)
    job = db.scalar(select(Job).where(Job.search_id == row.id).order_by(Job.id.desc()).limit(1))
    return {"id": row.id, "name": row.name, "categories": sorted(cats), "subcategories": sorted(subs),
            "budget_min": row.budget_min, "budget_max": row.budget_max, "include_unknown": row.include_unknown,
            "version": row.version, "updated_at": row.updated_at.isoformat(),
            "job": job.status if job else "none"}

def apply_search(db, row, data):
    cats, subs = set(data.categories), set(data.subcategories)
    valid = set(db.scalars(select(Category.id).where(Category.active)))
    if not cats <= valid:
        fail(422, "Неизвестный раздел")
    parents = dict(db.execute(select(Subcategory.id, Subcategory.category_id).where(Subcategory.active)).all())
    if any(s not in parents or parents[s] not in cats for s in subs):
        fail(422, "Подраздел не относится к выбранному разделу")
    row.name = data.name.strip()
    row.budget_min, row.budget_max, row.include_unknown = data.budget_min, data.budget_max, data.include_unknown
    row.updated_at = now()
    db.flush()
    db.execute(delete(SearchCategory).where(SearchCategory.search_id == row.id))
    db.execute(delete(SearchSubcategory).where(SearchSubcategory.search_id == row.id))
    db.add_all([SearchCategory(search_id=row.id, category_id=c) for c in cats])
    db.add_all([SearchSubcategory(search_id=row.id, subcategory_id=s) for s in subs])
    db.flush()
    from app.search import rebuild
    rebuild(db, row)

@app.get("/api/searches")
def searches(user=Depends(current), db=Depends(db_session)):
    return [serialize_search(db, r) for r in db.scalars(select(Search).where(Search.user_id == user.id).order_by(Search.id.desc()))]

@app.post("/api/searches")
def create_search(data: SearchInput, user=Depends(current), db=Depends(db_session)):
    row = Search(user_id=user.id, name=data.name)
    db.add(row)
    apply_search(db, row, data)
    db.commit()
    return serialize_search(db, row)

@app.put("/api/searches/{sid}")
def edit_search(sid: int, data: SearchInput, user=Depends(current), db=Depends(db_session)):
    row = owned(db, sid, user.id)
    row.version += 1
    apply_search(db, row, data)
    db.commit()
    return serialize_search(db, row)

@app.delete("/api/searches/{sid}")
def remove_search(sid: int, user=Depends(current), db=Depends(db_session)):
    row = owned(db, sid, user.id)
    db.delete(row)
    db.commit()
    return {"ok": True}

@app.post("/api/searches/{sid}/refresh")
def refresh(sid: int, user=Depends(current), db=Depends(db_session)):
    row = owned(db, sid, user.id)
    limit(("refresh", user.id, sid), 1, 15)
    pending = db.scalar(select(Job).where(Job.search_id == sid, Job.criteria_version == row.version, Job.status.in_(["pending", "running"])))
    if not pending:
        db.add(Job(search_id=sid, criteria_version=row.version))
    db.commit()
    return {"status": "pending", "source": "disabled"}

@app.post("/api/searches/{sid}/fetch")
def fetch_from_fl(sid: int, offset: int = 0, user=Depends(current), db=Depends(db_session)):
    from app.fl_search import fetch_search, SourceError
    if offset < 0 or offset > 25:
        fail(422, "Некорректное смещение")
    row = owned(db, sid, user.id)
    limit(("fl-fetch", user.id), 12, 60)
    try:
        return fetch_search(db, row, offset)
    except SourceError as exc:
        db.rollback()
        fail(502, str(exc))

@app.get("/api/searches/{sid}/status")
def status(sid: int, user=Depends(current), db=Depends(db_session)):
    row = owned(db, sid, user.id)
    return {"search": serialize_search(db, row), "source": "disabled"}

from fastapi import Query

def result_rows(db, search, uid, params, user_timezone="Europe/Moscow"):
    ids = select(SearchResult.order_id).where(SearchResult.search_id == search.id, SearchResult.criteria_version == search.version)
    orders = list(db.scalars(select(Order).where(Order.id.in_(ids))))
    flags = {f.order_id: f for f in db.scalars(select(Flag).where(Flag.user_id == uid))}
    cats, subs = defaultdict(list), defaultdict(list)
    for oid, cid in db.execute(select(OrderCategory.order_id, OrderCategory.category_id)):
        cats[oid].append(cid)
    for oid, sid in db.execute(select(OrderSubcategory.order_id, OrderSubcategory.subcategory_id)):
        subs[oid].append(sid)
    cn = dict(db.execute(select(Category.id, Category.name)).all())
    sn = dict(db.execute(select(Subcategory.id, Subcategory.name)).all())
    rows = []
    def local_date(value):
        try:
            return datetime.fromisoformat(value).date()
        except ValueError:
            fail(422, "Некорректная дата")
    min_date = local_date(params["date_min"]) if params.get("date_min") else None
    max_date = local_date(params["date_max"]) if params.get("date_max") else None
    zone = ZoneInfo(user_timezone)
    def number_filter(value, field):
        lo, hi = params.get(field+"_min"), params.get(field+"_max")
        return (lo is None or value is not None and value >= lo) and (hi is None or value is not None and value <= hi)
    for o in orders:
        f = flags.get(o.id)
        hidden, viewed, interesting, note = (f.hidden, f.viewed, f.interesting, f.note) if f else (False, False, False, "")
        if params.get("hidden") is None and hidden:
            continue
        if any(params.get(k) is not None and params[k] != v for k,v in [("hidden",hidden),("viewed",viewed),("interesting",interesting)]):
            continue
        if params.get("category") is not None and params["category"] not in cats[o.id]: continue
        if params.get("subcategory") is not None and params["subcategory"] not in subs[o.id]: continue
        if params.get("budget_type") and params["budget_type"] != o.budget_type: continue
        if params.get("availability") and params["availability"] != o.availability: continue
        if params.get("q") and params["q"].casefold() not in (o.title+" "+(o.description or "")).casefold(): continue
        if params.get("note") and params["note"].casefold() not in (note or "").casefold(): continue
        if not number_filter(o.views, "views") or not number_filter(o.responses, "responses"): continue
        if params.get("budget_min") is not None or params.get("budget_max") is not None:
            from app.search import budget_matches
            if not budget_matches(o, params.get("budget_min"), params.get("budget_max"), False): continue
        local_day = o.published_at.replace(tzinfo=ZoneInfo("UTC")).astimezone(zone).date() if o.published_at else None
        if min_date and (not local_day or local_day < min_date): continue
        if max_date and (not local_day or local_day > max_date): continue
        missing = params.get("missing")
        if missing:
            values = {"date":o.published_at,"budget":o.budget_min if o.budget_min is not None else o.budget_max,"views":o.views,"responses":o.responses,"description":o.description,"note":note}
            if missing not in values: fail(422,"Неизвестное поле")
            if values[missing] is not None and values[missing] != "": continue
        rows.append({"id":o.id,"title":o.title,"url":o.url,"description":o.description,"published_at":o.published_at.isoformat() if o.published_at else None,
            "date_precision":o.date_precision,"date_text":o.date_text,"observed_at":o.observed_at.isoformat() if o.observed_at else None,
            "categories":[cn.get(c,"") for c in cats[o.id]],"subcategories":[sn.get(s,"") for s in subs[o.id]],
            "budget_type":o.budget_type,"budget_min":o.budget_min,"budget_max":o.budget_max,"budget_text":o.budget_text,"currency":o.currency,
            "views":o.views,"responses":o.responses,"availability":o.availability,"fetched_at":o.fetched_at.isoformat(),
            "hidden":hidden,"viewed":viewed,"interesting":interesting,"note":note})
    sort = params.get("sort","published_at")
    if sort not in {"published_at","title","budget_min","views","responses","fetched_at"}: fail(422,"Неизвестная сортировка")
    present = [r for r in rows if r[sort] is not None]
    absent = [r for r in rows if r[sort] is None]
    present.sort(key=lambda r:(r[sort],r["id"]), reverse=params.get("direction","desc")=="desc")
    absent.sort(key=lambda r:r["id"],reverse=True)
    return present+absent

def filters(q: str | None=None, note: str | None=None, category: int | None=None, subcategory: int | None=None,
            budget_type: str | None=None, availability: str | None=None, budget_min: float | None=None, budget_max: float | None=None,
            views_min: int | None=None, views_max: int | None=None, responses_min: int | None=None, responses_max: int | None=None,
            date_min: str | None=None, date_max: str | None=None, interesting: bool | None=None, viewed: bool | None=None,
            hidden: bool | None=None, missing: str | None=None, sort: str="published_at", direction: str="desc"):
    return locals()

@app.get("/api/searches/{sid}/results")
def results(sid: int, page: int=Query(1,ge=1), size: int=Query(50,ge=1,le=200), params=Depends(filters), user=Depends(current), db=Depends(db_session)):
    search = owned(db,sid,user.id)
    rows = result_rows(db,search,user.id,params,user.timezone)
    return {"total":len(rows),"page":page,"size":size,"items":rows[(page-1)*size:page*size]}

def csv_cell(value):
    if isinstance(value,list): value = ", ".join(value)
    if isinstance(value,str) and value.lstrip().startswith(("=","+","-","@","\t","\r")):
        return "'" + value
    return value

@app.get("/api/searches/{sid}/export")
def export(sid: int, params=Depends(filters), user=Depends(current), db=Depends(db_session)):
    search = owned(db,sid,user.id)
    rows = result_rows(db,search,user.id,params,user.timezone)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    fields = ["title","url","published_at","categories","subcategories","budget_text","budget_min","budget_max","currency","description","views","responses","availability","interesting","viewed","hidden","note"]
    writer.writerow(fields)
    for row in rows:
        writer.writerow([csv_cell(row.get(k)) for k in fields])
    return Response("\ufeff"+output.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition":f'attachment; filename="search-{sid}.csv"'})

class FlagInput(BaseModel):
    interesting: bool = False
    viewed: bool = False
    hidden: bool = False
    note: str | None = Field(default=None,max_length=10000)

@app.put("/api/searches/{sid}/orders/{oid}/flags")
def flags(sid: int, oid: int, data: FlagInput, user=Depends(current), db=Depends(db_session)):
    search = owned(db,sid,user.id)
    match = db.get(SearchResult,(sid,oid,search.version))
    if not match: fail(404,"Заказ не найден")
    row = db.get(Flag,(user.id,oid)) or Flag(user_id=user.id,order_id=oid)
    for k,v in data.model_dump().items(): setattr(row,k,v)
    row.updated_at = now()
    db.add(row)
    db.commit()
    return {"ok":True}

@app.get("/health/live")
def live(): return {"status":"ok"}

@app.get("/health/ready")
def ready(db=Depends(db_session)):
    try:
        db.execute(select(User.id).limit(1))
        return {"status":"ok","source":"disabled"}
    except Exception:
        fail(503,"Database unavailable")

@app.get("/", response_class=HTMLResponse)
@app.get("/reset", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(request=request, name="index.html")
