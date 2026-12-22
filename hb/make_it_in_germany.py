import time

import requests

from common import Collector, iso_date, make_row, place, request

SEARCH_URL = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs"
API_HEADERS = {"X-API-Key": "jobboerse-jobsuche"}
JOB_URL = "https://www.arbeitsagentur.de/jobsuche/jobdetail/"
QUERIES = ("product manager", "product owner", "product designer", "ux designer", "ui designer", "service designer",
           "design lead", "head of design")
PAGE_SIZE = 100
MAX_PAGES_PER_QUERY = 3
DAYS_OLD = 14
PAUSE_SECONDS = 1.0


def _job_to_row(job):
    ref = job.get("referenznummer")
    if not ref:
        return None
    places = job.get("stellenlokationen") if isinstance(job.get("stellenlokationen"), list) else []
    address = (places[0].get("adresse") if places and isinstance(places[0], dict) else None) or {}
    return make_row(JOB_URL + ref, job.get("firma"), job.get("stellenangebotsTitel"),
                    place(address.get("ort"), "Germany"), iso_date(job.get("datumErsteVeroeffentlichung")))


def read(http=requests, sleep=time.sleep, terms=()):
    c = Collector("makeitingermany")
    for query in QUERIES:
        def fetch(page, query=query):
            data = request(http, "get", SEARCH_URL, headers=API_HEADERS,
                           params={"was": query, "angebotsart": 1, "veroeffentlichtseit": DAYS_OLD,
                                   "size": PAGE_SIZE, "page": page})
            jobs = data.get("ergebnisliste") if isinstance(data, dict) else None
            if jobs is None and isinstance(data, dict) and "maxErgebnisse" in data:
                jobs = []
            if not isinstance(jobs, list):
                raise RuntimeError("unexpected answer")
            total = data.get("maxErgebnisse")
            total = int(total) if str(total).isdigit() else 0
            return [_job_to_row(j) for j in jobs if isinstance(j, dict)], None, bool(jobs) and page * PAGE_SIZE < total
        c.run(fetch, sleep=sleep, pause=PAUSE_SECONDS, max_pages=MAX_PAGES_PER_QUERY, label=f"{query!r} ")
        sleep(PAUSE_SECONDS)
    return c.rows, c.health()
