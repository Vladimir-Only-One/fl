"""On-demand retrieval of public FL.ru project listings."""
import re
import threading
import time
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select

from app.db import now
from app.models import Category, Subcategory, Order, OrderCategory, OrderSubcategory
from app.search import criteria, rebuild

FETCH_LOCK = threading.Lock()
CATEGORY_PATH = re.compile(r"/projects/category/[a-z0-9-]+/(?:[a-z0-9-]+/)?")
PROJECT_PATH = re.compile(r"/projects/(\d+)/[^/?#]+\.html")


class SourceError(Exception):
    pass


def category_url(value):
    parts = urlsplit(value)
    if (parts.scheme != "https" or parts.netloc != "www.fl.ru"
            or not CATEGORY_PATH.fullmatch(parts.path) or parts.query or parts.fragment):
        raise SourceError("Некорректный адрес раздела")
    return value


def read_page(client, url):
    return _read(client, category_url(url))


def read_project_page(client, url):
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.netloc != "www.fl.ru"
            or not PROJECT_PATH.fullmatch(parts.path) or parts.query or parts.fragment):
        raise SourceError("Некорректный адрес заказа")
    return _read(client, url)


def _read(client, url):
    try:
        with client.stream("GET", url) as response:
            if response.status_code != 200:
                raise SourceError(f"FL.ru вернул HTTP {response.status_code}. Попробуйте позже.")
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > 5_000_000:
                    raise SourceError("Страница FL.ru слишком большая")
            return BeautifulSoup(bytes(body), "html.parser")
    except httpx.HTTPError as exc:
        raise SourceError("Не удалось соединиться с FL.ru") from exc


def budget_info(text):
    normalized = text.lower().replace("\xa0", " ")
    if "₽" not in text and "руб" not in normalized:
        return "unknown", None, None
    amounts = re.findall(r"\d[\d ]*", normalized)
    values = [float(x.replace(" ", "")) for x in amounts if x.replace(" ", "")]
    if not values:
        return "unknown", None, None
    if len(values) >= 2:
        return "range", min(values[:2]), max(values[:2])
    if "до " in normalized:
        return "up_to", None, values[0]
    if "от " in normalized:
        return "from", values[0], None
    return "fixed", values[0], values[0]


def parse_cards(soup):
    cards = []
    for card in soup.select('[id^="project-item"][data-id="qa-lenta-1"]'):
        kind_node = card.select_one(".b-post__foot .b-post__bold")
        if not kind_node or kind_node.get_text(" ", strip=True).casefold() != "заказ":
            continue
        title = card.select_one('a[id^="prj_name_"]')
        if not title:
            continue
        url = urljoin("https://www.fl.ru", title.get("href", ""))
        parts = urlsplit(url)
        match = PROJECT_PATH.fullmatch(parts.path)
        if parts.scheme != "https" or parts.netloc != "www.fl.ru" or not match:
            continue
        def content(selector):
            node = card.select_one(selector)
            return node.get_text(" ", strip=True) if node else ""
        price = content(".b-post__price")
        kind, low, high = budget_info(price)
        cards.append(dict(fl_id=match.group(1), title=title.get_text(" ", strip=True),
                          url=url.split("?")[0], description=content(".b-post__body"),
                          budget_text=price, budget_type=kind, budget_min=low, budget_max=high,
                          date_text=content(".b-post__foot .b-post__txt_fontsize_11")))
    return cards


def project_subcategories(soup, allowed_urls):
    # FL places the project's category links in this block on its detail page.
    found = set()
    for link in soup.select(".col-12.pt-14 .mb-20 .text-13 a[href]"):
        url = urljoin("https://www.fl.ru", link["href"])
        if url in allowed_urls:
            found.add(allowed_urls[url])
    return found


def fetch_search(db, search, offset=0):
    cats, subs = criteria(db, search)
    if not cats:
        raise SourceError("Выберите хотя бы один раздел поиска")
    if not FETCH_LOCK.acquire(blocking=False):
        raise SourceError("Другой запрос к FL.ru уже выполняется. Попробуйте позже.")
    try:
        categories = list(db.scalars(select(Category).where(Category.id.in_(cats)).order_by(Category.id)))
        subrows = list(db.scalars(select(Subcategory).where(Subcategory.id.in_(subs))))
        if len(categories) + len(subrows) > 10:
            raise SourceError("Для одного запроса выберите не более 10 разделов и подразделов")
        collected = []
        checked = 0
        limited = False
        candidates = []
        next_offset = None
        requests = 0
        with httpx.Client(timeout=20, follow_redirects=False,
                          headers={"User-Agent": "FLOrders/1.0"}) as client:
            def page(url, project=False):
                nonlocal requests
                if requests:
                    time.sleep(1)
                requests += 1
                return read_project_page(client, url) if project else read_page(client, url)
            for cat in categories:
                url = category_url(cat.source_url)
                soup = page(url)
                selected = [s for s in subrows if s.category_id == cat.id]
                if selected:
                    links = {}
                    for a in soup.select('a[href]'):
                        href = urljoin(url, a.get("href", ""))
                        if href.startswith(url) and href != url:
                            try:
                                category_url(href)
                            except SourceError:
                                continue
                            links[a.get_text(" ", strip=True).casefold()] = href
                    allowed = {}
                    for sub in selected:
                        suburl = links.get(sub.name.casefold())
                        if not suburl:
                            raise SourceError("Не найдена публичная страница выбранного подраздела")
                        allowed[suburl] = sub.id
                    cards = parse_cards(soup)
                    if not cards:
                        raise SourceError("Не удалось разобрать страницу раздела FL.ru")
                    candidates.extend((card, cat.id, allowed) for card in cards)
                else:
                    cards = parse_cards(soup)
                    if not cards:
                        raise SourceError("Не удалось разобрать страницу раздела FL.ru")
                    collected.extend((card, cat.id, None) for card in cards)
            limited = len(candidates) > 25
            end = min(offset + 5, len(candidates), 25)
            for card, cid, allowed in candidates[offset:end]:
                detail = page(card["url"], project=True)
                checked += 1
                for subid in project_subcategories(detail, allowed):
                    collected.append((card, cid, subid))
            if end < min(len(candidates), 25):
                next_offset = end
        seen = set()
        for data, cid, sid in collected:
            order = db.scalar(select(Order).where(Order.fl_id == data["fl_id"]))
            if not order:
                order = Order(fl_id=data["fl_id"])
                db.add(order)
            for key, value in data.items():
                setattr(order, key, value)
            order.observed_at = order.fetched_at = now()
            order.currency = "RUB"
            order.availability = "available"
            if order.published_at is None:
                order.date_precision = "unknown"
            db.flush()
            if not db.get(OrderCategory, (order.id, cid)):
                db.add(OrderCategory(order_id=order.id, category_id=cid))
            if sid and not db.get(OrderSubcategory, (order.id, sid)):
                db.add(OrderSubcategory(order_id=order.id, subcategory_id=sid))
            seen.add(order.id)
        db.flush()
        count = rebuild(db, search)
        db.commit()
        return {"received": len(seen), "matched": count, "checked": checked,
                "limited": limited, "next_offset": next_offset}
    finally:
        FETCH_LOCK.release()
