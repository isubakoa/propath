import json
import time
from urllib.parse import quote

from browser import PAGE_TIMEOUT_MS, run_in_browser
from common import Collector, epoch_date, make_row, place

PORTAL_URL = "https://careersingothenburg.com/"
SEARCH_URL_PART = "tenfifty.io/multi-search"
FILTERS = {"english": True, "employment_type": [], "working_hours_type": [],
           "location.lvl0": [], "location.lvl1": [], "published": "any"}
QUERIES = ("product manager", "product owner", "designer", "ux")
PAGE_SIZE = 20
MAX_PAGES_PER_QUERY = 3
PAUSE_SECONDS = 1.0


def page_url(query, offset):
    return (f"{PORTAL_URL}?query={quote(query)}&offset={offset}"
            f"&filters={quote(json.dumps(FILTERS, separators=(',', ':')))}")


def browser_search(browser):
    def search(query, offset):
        bodies = browser.answers(
            lambda page: page.goto(page_url(query, offset), wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS),
            SEARCH_URL_PART,
            accept=lambda r: r.request.method == "POST" and f'"q":{json.dumps(query)}' in (r.request.post_data or ""))
        answers = [a for a in (search_answer(b) for b in bodies) if a is not None]
        if not answers:
            raise RuntimeError("no readable search answer")
        return answers[-1]
    return search


def search_answer(body):
    if not isinstance(body, dict):
        return None
    results = body.get("results")
    if not isinstance(results, list):
        return body if isinstance(body.get("hits"), list) else None
    return next((r for r in results if isinstance(r, dict) and isinstance(r.get("hits"), list) and r.get("limit") != 0), None)


def _hit_to_row(hit):
    area = str(hit.get("location.lvl1") or hit.get("location.lvl0") or "")
    city = area.split(">")[-1].strip()
    description = hit.get("description")
    return make_row(hit.get("url") or hit.get("employer_application_url"), hit.get("employer_name"),
                    hit.get("title"), place("" if city.lower().endswith("region") else city, "Sweden"),
                    epoch_date(hit.get("published")), description if isinstance(description, str) else "")


def _read_with(search, c, sleep):
    for query in QUERIES:
        def fetch(page, query=query):
            data = search(query, (page - 1) * PAGE_SIZE)
            hits = data.get("hits") if isinstance(data, dict) else None
            if not isinstance(hits, list):
                raise RuntimeError("unexpected answer")
            total = data.get("estimatedTotalHits") if isinstance(data.get("estimatedTotalHits"), int) else 0
            return [_hit_to_row(h) for h in hits if isinstance(h, dict)], None, bool(hits) and page * PAGE_SIZE < total
        if not c.run(fetch, sleep=sleep, pause=PAUSE_SECONDS, max_pages=MAX_PAGES_PER_QUERY, label=f"{query!r} "):
            break


def read(http=None, sleep=time.sleep, terms=(), search=None):
    c = Collector("gothenburg")
    if search is not None:
        _read_with(search, c, sleep)
    else:
        run_in_browser(c, lambda browser: _read_with(browser_search(browser), c, sleep))
    return c.rows, c.health()
