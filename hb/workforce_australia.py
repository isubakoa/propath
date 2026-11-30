import json
import time

import requests

from browser import PAGE_TIMEOUT_MS, run_in_browser
from common import Collector, iso_date, make_row, place, request, tidy_caps

SITE_URL = "https://www.workforceaustralia.gov.au"
SEARCH_PAGE = SITE_URL + "/individuals/jobs/search"
API_URL = SITE_URL + "/api/v1/global/vacancies/"
QUERIES = ("ux designer", "product designer", "product owner", "service designer", "digital product manager",
           "design lead", "head of product")
PAGE_SIZE = 100
MAX_PAGES_PER_QUERY = 2
PAUSE_SECONDS = 4.0
RATE_LIMIT_WAIT_SECONDS = 60
FETCH_JS = "async (u) => { const r = await fetch(u); return {status: r.status, text: await r.text()}; }"


def _params(query, page):
    return {"searchText": query, "pageSize": PAGE_SIZE, "pageNumber": page}


def http_search(http):
    def search(query, page):
        return request(http, "get", API_URL, params=_params(query, page), headers={"Referer": SEARCH_PAGE})
    return search


def browser_search(browser):
    browser.page.goto(SEARCH_PAGE, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)

    def search(query, page):
        url = requests.Request("GET", API_URL, params=_params(query, page)).prepare().url
        answer = browser.page.evaluate(FETCH_JS, url)
        if answer.get("status") != 200:
            raise RuntimeError(f"HTTP {answer.get('status')}")
        try:
            return json.loads(answer.get("text") or "")
        except ValueError:
            raise RuntimeError("not JSON (blocked or changed)") from None
    return search


def _vacancy_to_row(v):
    vacancy_id = str(v.get("vacancyId") or "")
    title = v.get("title") or ""
    if "test job" in title.lower():
        return None
    return make_row(f"{SITE_URL}/individuals/jobs/details/{vacancy_id}" if vacancy_id.isdigit() else "",
                    tidy_caps(v.get("employerName")), title, place(tidy_caps(v.get("suburb")), "Australia"),
                    iso_date(v.get("creationDate")), v.get("description") if isinstance(v.get("description"), str) else "")


def patient(search, sleep):
    def search_again_if_limited(query, page):
        try:
            return search(query, page)
        except RuntimeError as e:
            if "HTTP 429" not in str(e):
                raise
            sleep(RATE_LIMIT_WAIT_SECONDS)
            return search(query, page)
    return search_again_if_limited


def _read_with(search, c, sleep):
    for n, query in enumerate(QUERIES):
        if n:
            sleep(PAUSE_SECONDS)

        def fetch(page, query=query):
            data = search(query, page)
            results = data.get("results") if isinstance(data, dict) else None
            if not isinstance(results, list):
                raise RuntimeError("unexpected answer")
            total = data.get("totalCount") if isinstance(data.get("totalCount"), int) else 0
            rows = [_vacancy_to_row(r.get("result") or {}) for r in results if isinstance(r, dict)]
            return rows, None, bool(results) and page * PAGE_SIZE < total
        if not c.run(fetch, sleep=sleep, pause=PAUSE_SECONDS, max_pages=MAX_PAGES_PER_QUERY, label=f"{query!r} "):
            break


def _blocked(error):
    text = str(error)
    return "HTTP 403" in text or "not JSON" in text


def read(http=requests, sleep=time.sleep, terms=(), search=None, browser_runner=run_in_browser):
    c = Collector("workforceaustralia")
    if search is not None:
        _read_with(patient(search, sleep), c, sleep)
        return c.rows, c.health()
    direct = patient(http_search(http), sleep)
    try:
        first = direct(QUERIES[0], 1)
    except RuntimeError as e:
        if _blocked(e):
            browser_runner(c, lambda browser: _read_with(patient(browser_search(browser), sleep), c, sleep))
        else:
            c.fail(f"{QUERIES[0]!r} page 1: {e}")
        return c.rows, c.health()
    answers = {(QUERIES[0], 1): first}
    _read_with(lambda query, page: answers.pop((query, page), None) or direct(query, page), c, sleep)
    return c.rows, c.health()
