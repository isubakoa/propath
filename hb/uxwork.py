import json
import re
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

from browser import page_timeout, run_in_browser
from common import Collector, clean, make_row, place, request

SITE_URL = "https://uxwork.nl"
START_PAGE = SITE_URL + "/en/jobs/"
SEARCH_URL = SITE_URL + "/search.php"
MAX_PAGES = 30
PAUSE_SECONDS = 1.0
SKIP_TYPES = {"freelance"}
ENGLISH = {"english", "engels"}
FETCH_JS = "async (u) => { const r = await fetch(u, {headers: {Accept: 'application/json'}}); return {status: r.status, text: await r.text()}; }"


def _text(value):
    return clean(re.sub(r"<[^>]+>", " ", value or ""))


def _posted(age, today):
    age = _text(age).lower()
    if age == "new":
        return today.isoformat()
    m = re.fullmatch(r"(\d+)\s*d", age)
    return (today - timedelta(days=int(m.group(1)))).isoformat() if m else None


def _item_to_row(item, today):
    if not isinstance(item, dict) or item.get("ad") or _text(item.get("closed")) or _text(item.get("promoted")).lower() == "sponsored":
        return None
    parts = [p.strip() for p in _text(item.get("sec_text")).split("•")]
    if len(parts) < 3 or parts[1].lower() in SKIP_TYPES or parts[-1].lower() not in ENGLISH:
        return None
    where = _text(item.get("intro"))
    if not where or "remote" in where.lower():
        return None
    company = _text(item.get("bedrijfsnaam"))
    title = _text(item.get("titel"))
    suffix = " at " + company
    if company and title.lower().endswith(suffix.lower()):
        title = title[: -len(suffix)]
    city = where.split(",")[0].strip()
    return make_row(item.get("url"), company, title, place(city, "Netherlands"), _posted(item.get("new"), today))


def _parse(text):
    try:
        data = json.loads(text) if isinstance(text, str) else text
    except ValueError:
        raise RuntimeError("not JSON (blocked or changed)") from None
    if not isinstance(data, list):
        raise RuntimeError("unexpected answer")
    return data


def http_page(http):
    def page(n):
        return request(http, "get", SEARCH_URL, params={"lang": "en", "page": n}, headers={"Referer": START_PAGE})
    return page


def browser_page(browser):
    browser.page.goto(START_PAGE, wait_until="domcontentloaded", timeout=page_timeout())

    def page(n):
        url = requests.Request("GET", SEARCH_URL, params={"lang": "en", "page": n}).prepare().url
        answer = browser.page.evaluate(FETCH_JS, url)
        if answer.get("status") != 200:
            raise RuntimeError(f"HTTP {answer.get('status')}")
        return answer.get("text") or ""
    return page


def _read_with(get_page, c, sleep, today):
    def fetch(n):
        items = _parse(get_page(n))
        still_open = any(isinstance(i, dict) and not _text(i.get("closed")) and not i.get("ad") for i in items)
        return [_item_to_row(i, today) for i in items], None, still_open
    c.run(fetch, sleep=sleep, pause=PAUSE_SECONDS, max_pages=MAX_PAGES)


def read(http=requests, sleep=time.sleep, terms=(), browser_runner=run_in_browser, today=None):
    today = today or datetime.now(ZoneInfo("Europe/Amsterdam")).date()
    c = Collector("uxwork")
    direct = http_page(http)
    try:
        first = _parse(direct(1))
    except RuntimeError:
        browser_runner(c, lambda browser: _read_with(browser_page(browser), c, sleep, today))
        return c.rows, c.health()
    answers = {1: first}
    _read_with(lambda n: answers.pop(n, None) or direct(n), c, sleep, today)
    return c.rows, c.health()
