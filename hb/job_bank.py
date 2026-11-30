import re
import time
from datetime import datetime

import requests
from bs4 import BeautifulSoup

from common import Collector, clean, make_row, place, request

SITE_URL = "https://www.jobbank.gc.ca"
SEARCH_URL = SITE_URL + "/jobsearch/jobsearch"
QUERIES = ("product manager", "product owner", "product designer", "ux designer", "ui designer",
           "user experience designer", "service designer", "design manager")
MAX_PAGES_PER_QUERY = 2
PAUSE_SECONDS = 1.0


def _date(text):
    try:
        return datetime.strptime(clean(text), "%B %d, %Y").strftime("%Y-%m-%d")
    except ValueError:
        return None


def _city(text):
    where = clean(text)
    where = re.sub(r"^Location\s*", "", where)
    return re.sub(r"\s*\([A-Z]{2}\)\s*$", "", where).strip()


def _article_to_row(article):
    link = article.select_one("a.resultJobItem")
    title = article.select_one(".noctitle")
    date = article.select_one(".date")
    business = article.select_one(".business")
    where = article.select_one(".location")
    href = link.get("href", "") if link else ""
    return make_row(SITE_URL + href.split("?")[0] if href.startswith("/") else "",
                    business.get_text(" ", strip=True) if business else "",
                    title.get_text(" ", strip=True) if title else "",
                    place(_city(where.get_text(" ", strip=True)) if where else "", "Canada"),
                    _date(date.get_text(" ", strip=True)) if date else None)


def read(http=requests, sleep=time.sleep, terms=()):
    c = Collector("jobbank")
    for n, query in enumerate(QUERIES):
        if n:
            sleep(PAUSE_SECONDS)

        def fetch(page, query=query):
            html = request(http, "get", SEARCH_URL, expect="text", params={"searchstring": query, "sort": "M", "page": page})
            soup = BeautifulSoup(html, "html.parser")
            articles = soup.select("article[id^=article-]")
            if page == 1 and not articles and not re.search(r"\b[\d,]+\s+results?\b", soup.get_text(" ", strip=True)):
                raise RuntimeError("no result list in the page (changed or blocked)")
            return [_article_to_row(a) for a in articles], None, len(articles) >= 25
        if not c.run(fetch, sleep=sleep, pause=PAUSE_SECONDS, max_pages=MAX_PAGES_PER_QUERY, label=f"{query!r} "):
            break
    return c.rows, c.health()
