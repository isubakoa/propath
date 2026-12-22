import sys
import time

import arbetsformedlingen
import browser
import find_a_job
import brainport
import gothenburg
import hire_helsinki
import job_bank
import jobs_ireland
import jobsplus
import make_it_in_germany
import make_it_in_munich
import make_it_in_the_north
import nav
import skane
import south_holland
import talent_berlin
import twente
import uxwork
import vdab
import welcome_to_nl
import work_in_austria
import work_in_estonia
import work_in_finland
import work_in_lithuania
import work_in_luxembourg
import workforce_australia
import workindenmark

HUBS = [
    {"id": "welcometonl", "name": "Welcome to NL", "country": "Netherlands",
     "url": "https://www.welcome-to-nl.nl/jobs/", "read": welcome_to_nl.read},
    {"id": "southholland", "name": "Work in South Holland", "country": "Netherlands",
     "url": "https://jobs.workinsouthholland.nl/jobs", "read": south_holland.read},
    {"id": "brainport", "name": "Brainport Eindhoven", "country": "Netherlands",
     "url": "https://brainporteindhoven.com/int/work/jobs", "read": brainport.read},
    {"id": "makeitinthenorth", "name": "Make it in the North", "country": "Netherlands",
     "url": "https://www.makeitinthenorth.nl/jobs/", "read": make_it_in_the_north.read},
    {"id": "twente", "name": "Twente Jobportal", "country": "Netherlands",
     "url": "https://twente.com/en/job-portal/", "read": twente.read},
    {"id": "uxwork", "name": "UX Work", "country": "Netherlands",
     "url": "https://uxwork.nl/en/jobs/", "read": uxwork.read},
    {"id": "talentberlin", "name": "Talent Berlin", "country": "Germany",
     "url": "https://talent.berlin/jobs", "read": talent_berlin.read},
    {"id": "makeitinmunich", "name": "Make it in Munich", "country": "Germany",
     "url": "https://www.make-it-in-munich.com/munich-job-board/", "read": make_it_in_munich.read},
    {"id": "makeitingermany", "name": "Make it in Germany", "country": "Germany",
     "url": "https://www.make-it-in-germany.com/en/working-in-germany/job-listings", "read": make_it_in_germany.read},
    {"id": "vdab", "name": "VDAB", "country": "Belgium",
     "url": "https://www.vdab.be/vindeenjob/jobs/jobs-in-belgium", "read": vdab.read},
    {"id": "workinluxembourg", "name": "Work in Luxembourg", "country": "Luxembourg",
     "url": "https://jobs.workinluxembourg.com/offers", "read": work_in_luxembourg.read},
    {"id": "workinaustria", "name": "Work in Austria", "country": "Austria",
     "url": "https://www.workinaustria.com/en/employees/jobs", "read": work_in_austria.read},
    {"id": "workindenmark", "name": "Workindenmark", "country": "Denmark",
     "url": "https://workindenmark.jobnet.dk/find-job", "read": workindenmark.read},
    {"id": "arbetsformedlingen", "name": "Arbetsförmedlingen", "country": "Sweden",
     "url": "https://arbetsformedlingen.se/platsbanken", "read": arbetsformedlingen.read},
    {"id": "skane", "name": "Skåne STEM jobs", "country": "Sweden",
     "url": "https://skane.com/live-work/international-house/stem-jobportal/", "read": skane.read},
    {"id": "gothenburg", "name": "Careers in Gothenburg", "country": "Sweden",
     "url": "https://careersingothenburg.com/", "read": gothenburg.read},
    {"id": "nav", "name": "NAV arbeidsplassen", "country": "Norway",
     "url": "https://arbeidsplassen.nav.no/stillinger?v=6&workLanguage=Engelsk", "read": nav.read},
    {"id": "hirehelsinki", "name": "Hire Helsinki", "country": "Finland",
     "url": "https://www.myhelsinki.fi/hire-helsinki/", "read": hire_helsinki.read},
    {"id": "workinfinland", "name": "Work in Finland", "country": "Finland",
     "url": "https://www.workinfinland.com/en/jobs", "read": work_in_finland.read},
    {"id": "workinestonia", "name": "Work in Estonia", "country": "Estonia",
     "url": "https://workinestonia.com/job/", "read": work_in_estonia.read},
    {"id": "workinlithuania", "name": "Work in Lithuania", "country": "Lithuania",
     "url": "https://jobs.workinlithuania.com/", "read": work_in_lithuania.read},
    {"id": "jobsplus", "name": "Jobsplus", "country": "Malta",
     "url": "https://jobsplus.gov.mt/vacancy", "read": jobsplus.read},
    {"id": "workforceaustralia", "name": "Workforce Australia", "country": "Australia",
     "url": "https://www.workforceaustralia.gov.au/individuals/jobs/search", "read": workforce_australia.read},
    {"id": "jobbank", "name": "Job Bank", "country": "Canada",
     "url": "https://www.jobbank.gc.ca/jobsearch/jobsearch", "read": job_bank.read},
    {"id": "jobsireland", "name": "JobsIreland", "country": "Ireland",
     "url": "https://jobsireland.ie/search-jobs", "read": jobs_ireland.read},
    {"id": "findajob", "name": "GOV.UK Find a job", "country": "United Kingdom",
     "url": "https://www.jobs.service.gov.uk/jobs", "read": find_a_job.read},
]
HUB_IDS = [h["id"] for h in HUBS]
assert len(set(HUB_IDS)) == len(HUB_IDS), "hub ids must be unique"


RETRY_PAUSE_SECONDS = 60
RETRY_LIMIT_SHARE = 0.5


def _read_hub(hub, terms):
    try:
        return hub["read"](terms=terms)
    except Exception as e:
        return [], {"rows": 0, "pages": 0, "total": None, "error": f"{type(e).__name__}: {e}"}


def _failed(health):
    return bool(health.get("error")) and not health.get("rows")


def run_talent_hubs(terms, debug=False, hubs=None, sleep=time.sleep):
    hubs = list(hubs if hubs is not None else HUBS)
    results = {hub["id"]: _read_hub(hub, terms) for hub in hubs}
    failed = [hub for hub in hubs if _failed(results[hub["id"]][1])]
    if failed and len(failed) <= len(hubs) * RETRY_LIMIT_SHARE:
        print(f"[talent-hubs] trying again, slower: {', '.join(h['id'] for h in failed)}", file=sys.stderr)
        sleep(RETRY_PAUSE_SECONDS)
        browser.slow_mode(True)
        try:
            for hub in failed:
                first_error = results[hub["id"]][1]["error"]
                hub_rows, health = _read_hub(hub, terms)
                if not _failed(health):
                    health = dict(health, retried=first_error)
                results[hub["id"]] = (hub_rows, health)
        finally:
            browser.slow_mode(False)
    elif failed:
        print(f"[talent-hubs] {len(failed)} of {len(hubs)} hubs failed (network down?); not trying again", file=sys.stderr)

    rows, report = [], []
    for hub in hubs:
        hub_rows, health = results[hub["id"]]
        entry = {k: hub[k] for k in ("id", "name", "country", "url")}
        rows.extend((hub["id"], row) for row in hub_rows)
        entry.update(**health)
        if debug or entry.get("error") or entry.get("retried"):
            note = (f", error: {entry['error']}" if entry.get("error") else "") + \
                   (f", worked on the second try (first: {entry['retried']})" if entry.get("retried") else "")
            print(f"[talent-hubs] {hub['id']}: {entry['rows']} rows, {entry['pages']} pages{note}", file=sys.stderr)
        report.append(entry)
    return rows, report
