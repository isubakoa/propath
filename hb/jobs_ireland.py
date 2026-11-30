import time

import requests

from common import Collector, clean, iso_date, make_row, place, request

SITE_URL = "https://jobsireland.ie"
API_URL = SITE_URL + "/api/jobs"
COMPANY_HIDDEN = "Company not shown on JobsIreland"
PAGE_SIZE = 1000
MAX_PAGES = 10
PAUSE_SECONDS = 1.0


def _city(location):
    if not isinstance(location, dict):
        return ""
    city = clean(location.get("CITY")).strip(" ,")
    if city and city.upper() != "N/A":
        return city
    county = clean(location.get("COUNTY"))
    return county[4:] if county.lower().startswith("co. ") else county


def _job_to_row(job):
    job_id = clean(job.get("id"))
    company = clean(job.get("companyName")) or COMPANY_HIDDEN
    return make_row(f"{SITE_URL}/search-jobs/description?jobId={job_id}" if job_id else "", company,
                    job.get("positionTitle"), place(_city(job.get("location")), "Ireland"), iso_date(job.get("datePosted")))


def read(http=requests, sleep=time.sleep, terms=()):
    c = Collector("jobsireland")

    def fetch(page):
        data = request(http, "get", API_URL, params={"limit": PAGE_SIZE, "offset": (page - 1) * PAGE_SIZE},
                       headers={"Referer": SITE_URL + "/search-jobs"})
        jobs = data.get("data") if isinstance(data, dict) else None
        if not isinstance(jobs, list):
            raise RuntimeError("unexpected answer")
        total = data.get("totalCount") if isinstance(data.get("totalCount"), int) else None
        more = bool(jobs) and (total is None or page * PAGE_SIZE < total)
        return [_job_to_row(j) for j in jobs if isinstance(j, dict) and j.get("active", True)], total, more

    c.run(fetch, sleep=sleep, pause=PAUSE_SECONDS, max_pages=MAX_PAGES)
    return c.rows, c.health()
