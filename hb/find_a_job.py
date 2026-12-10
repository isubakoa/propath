import re
import time

import requests
from bs4 import BeautifulSoup

from browser import page_timeout, run_in_browser
from common import Collector, clean, make_row, place, request

SITE_URL = "https://www.jobs.service.gov.uk"
START_PAGE = SITE_URL + "/jobs"
SEARCH_URL = SITE_URL + "/jobs/search"
QUERIES = ("ux designer", "product designer", "user experience", "service designer", "design lead",
           "head of design", "product owner")
PAGE_SIZE = 30
MAX_PAGES_PER_QUERY = 2
PAUSE_SECONDS = 1.0
FETCH_JS = "async (u) => { const r = await fetch(u); return {status: r.status, text: await r.text()}; }"


def _params(query, page):
    return {"keywords": query, "resultsPerPage": PAGE_SIZE, "pageNumber": page}


def http_search(http):
    def search(query, page):
        return request(http, "get", SEARCH_URL, expect="text", params=_params(query, page), headers={"Referer": START_PAGE})
    return search


def browser_search(browser):
    browser.page.goto(START_PAGE, wait_until="domcontentloaded", timeout=page_timeout())

    def search(query, page):
        url = requests.Request("GET", SEARCH_URL, params=_params(query, page)).prepare().url
        answer = browser.page.evaluate(FETCH_JS, url)
        if answer.get("status") != 200:
            raise RuntimeError(f"HTTP {answer.get('status')}")
        return answer.get("text") or ""
    return search


def _where(text):
    where = clean(text).lstrip("- ").strip()
    parts = [p.strip() for p in where.split(",") if p.strip() and p.strip().lower() != "none"]
    return ", ".join(parts)


def _card_to_row(card):
    link = card.select_one('a[href^="/jobs/"]')
    title = card.select_one("h2")
    employer = card.select_one('[data-testid="searchResultCardEmployer"]')
    spans = employer.select("span") if employer else []
    description = card.select_one('[data-testid="searchResultCardJobDescription"]')
    href = link.get("href", "") if link else ""
    return make_row(SITE_URL + href.split("?")[0] if href.startswith("/jobs/") else "",
                    spans[0].get_text(" ", strip=True) if spans else "",
                    title.get_text(" ", strip=True) if title else "",
                    place(_where(spans[1].get_text(" ", strip=True)) if len(spans) > 1 else "", "United Kingdom"),
                    None, description.get_text(" ", strip=True) if description else "")


def _read_with(search, c, sleep):
    for n, query in enumerate(QUERIES):
        if n:
            sleep(PAUSE_SECONDS)

        def fetch(page, query=query):
            soup = BeautifulSoup(search(query, page), "html.parser")
            cards = soup.select('[data-testid^="searchResultCard-"]')
            text = soup.get_text(" ", strip=True)
            if page == 1 and not cards and "No results found" not in text:
                raise RuntimeError("no result list in the page (changed or blocked)")
            total = re.search(r"Showing results\s+[\d,]+\s+to\s+[\d,]+\s+of\s+([\d,]+)", text)
            more = len(cards) >= PAGE_SIZE and (not total or page * PAGE_SIZE < int(total.group(1).replace(",", "")))
            return [_card_to_row(card) for card in cards], None, more
        if not c.run(fetch, sleep=sleep, pause=PAUSE_SECONDS, max_pages=MAX_PAGES_PER_QUERY, label=f"{query!r} "):
            break


def read(http=requests, sleep=time.sleep, terms=(), browser_runner=run_in_browser):
    c = Collector("findajob")
    direct = http_search(http)
    try:
        first = direct(QUERIES[0], 1)
    except RuntimeError as e:
        if "HTTP 403" in str(e):
            browser_runner(c, lambda browser: _read_with(browser_search(browser), c, sleep))
        else:
            c.fail(f"{QUERIES[0]!r} page 1: {e}")
        return c.rows, c.health()
    answers = {(QUERIES[0], 1): first}
    _read_with(lambda query, page: answers.pop((query, page), None) or direct(query, page), c, sleep)
    return c.rows, c.health()
