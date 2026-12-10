import time

import requests

from common import Collector, clean, make_row, place, request

SITE_URL = "https://twente.com"
API_URL = SITE_URL + "/api/vacancy/"
PAGE_SIZE = 96
MAX_PAGES = 60
PAUSE_SECONDS = 0.5


def _job_to_row(job):
    url = clean(job.get("absolute_url"))
    if not url and clean(job.get("page_url")).startswith("/"):
        url = SITE_URL + clean(job.get("page_url"))
    description = job.get("job_description_en") or job.get("job_description") or job.get("short_description") or ""
    return make_row(url, job.get("organisation_name"), job.get("title_en") or job.get("title"),
                    place(job.get("location"), "Netherlands"), None, description)


def read(http=requests, sleep=time.sleep, terms=()):
    c = Collector("twente")

    def fetch(page):
        data = request(http, "get", API_URL, params={"ordering": "-created_at", "limit": PAGE_SIZE, "offset": (page - 1) * PAGE_SIZE},
                       headers={"Referer": SITE_URL + "/en/job-portal/"})
        jobs = data.get("results") if isinstance(data, dict) else None
        if not isinstance(jobs, list):
            raise RuntimeError("unexpected answer")
        total = data.get("count") if isinstance(data.get("count"), int) else None
        more = bool(jobs) and bool(data.get("next")) and (total is None or page * PAGE_SIZE < total)
        return [_job_to_row(j) for j in jobs if isinstance(j, dict) and not j.get("deleted")], total, more

    c.run(fetch, sleep=sleep, pause=PAUSE_SECONDS, max_pages=MAX_PAGES)
    return c.rows, c.health()
