import json
from datetime import date
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "li"))

import match

match.use_default_role_settings()
import arbetsformedlingen
import brainport
import browser
import common
import find_a_job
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
import registry
from registry import HUB_IDS, HUBS, run_talent_hubs
from roles import (CANONICAL_MARKETS, SEARCHED_MARKETS, SOURCE_PRECEDENCE, build_fresh_roles,
                   market_for_location, merge_and_prune, set_hub_order)
from companies import ALIASES, COMPANIES
from match import build_index

set_hub_order(HUB_IDS)

failures = 0
NO_SLEEP = lambda s: None


class HideReaderNotes:
    def __init__(self, real):
        self.real, self.skipping = real, False

    def write(self, text):
        if text.startswith("["):
            self.skipping = True
            return len(text)
        if self.skipping and text == "\n":
            self.skipping = False
            return len(text)
        self.skipping = False
        return self.real.write(text)

    def flush(self):
        self.real.flush()


sys.stderr = HideReaderNotes(sys.stderr)


def check(name, got, want):
    global failures
    ok = got == want
    if not ok:
        failures += 1
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"\n   got:  {got!r}\n   want: {want!r}"))


class Resp:
    def __init__(self, status=200, payload=None, text=None):
        self.status_code, self._payload, self.text = status, payload, text if text is not None else ""

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeHttp:

    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def _call(self, method, url, **kw):
        self.calls.append((method, url, kw))
        return self.answer(method, url, kw)

    def get(self, url, **kw):
        return self._call("get", url, **kw)

    def post(self, url, **kw):
        return self._call("post", url, **kw)


print("-- common --")
check("place: city + country", common.place("Tallinn", "Estonia"), "Tallinn, Estonia")
check("place: city repeats the country", common.place("Estonia", "Estonia"), "Estonia")
check("place: blank filler", common.place("ㅤ", "Estonia"), "Estonia")
check("strip utm", common.strip_tracking("https://cv.ee/vacancy/1?utm_source=x&id=2&utm_medium=y"),
      "https://cv.ee/vacancy/1?id=2")
check("epoch date", common.epoch_date(1795132800), "2026-11-20")
check("iso date", common.iso_date("2026-11-26T00:00:00+01:00"), "2026-11-26")
check("row needs a title and link", (common.make_row("x", "A", "T", "L"), common.make_row("https://a", "A", "", "L")),
      (None, None))
check("description loses HTML", common.make_row("https://a", "A", "T", "L", None, "<p>Visa&nbsp;sponsorship</p>")["description"],
      "Visa sponsorship")

print("-- Hire Helsinki --")


def helsinki_answer(pages):
    def answer(method, url, kw):
        p = kw["params"]["page"]
        return pages[p - 1] if p <= len(pages) else Resp(200, {"totalJobs": 0, "totalPages": len(pages), "jobs": []})
    return answer


def hh_job(i, title="UX Designer", name="Nomentia", city="Espoo"):
    return {"title": title, "employer": {"name": name, "city": city},
            "externalUrl": f"https://tyomarkkinatori.fi/en/vacancies/{i}"}


http = FakeHttp(helsinki_answer([
    Resp(200, {"totalJobs": 3, "totalPages": 2, "jobs": [hh_job(1), hh_job(2, "Brand Designer &amp; Illustrator", "Zero", "Helsinki")]}),
    Resp(200, {"totalJobs": 3, "totalPages": 2, "jobs": [hh_job(3, "Product Manager", "Smartly", "")]})]))
rows, health = hire_helsinki.read(http=http, sleep=NO_SLEEP)
check("2 pages, cities sent", ([c[2]["params"]["page"] for c in http.calls], http.calls[0][2]["params"]["city"]),
      ([1, 2], "helsinki,espoo,vantaa"))
check("title unescaped, location", (rows[1]["title"], rows[1]["location"]), ("Brand Designer & Illustrator", "Helsinki, Finland"))
check("no city -> Finland", rows[2]["location"], "Finland")
check("health", health, {"rows": 3, "pages": 2, "total": 3, "error": None})
http = FakeHttp(helsinki_answer([Resp(200, {"totalJobs": 100, "totalPages": 2, "jobs": [hh_job(1)]}), Resp(403)]))
rows, health = hire_helsinki.read(http=http, sleep=NO_SLEEP)
check("refused page 2: row kept, error", (len(rows), health["error"]), (1, "page 2: HTTP 403"))
rows, health = hire_helsinki.read(http=FakeHttp(lambda m, u, k: Resp(200, text="<html>Just a moment</html>")), sleep=NO_SLEEP)
check("challenge page reported", health["error"], "page 1: not JSON (blocked or changed)")


def boom(*a, **k):
    raise ConnectionError("down")


rows, health = hire_helsinki.read(http=FakeHttp(boom), sleep=NO_SLEEP)
check("network failure reported", health["error"], "page 1: down")

print("-- Work in Finland --")
http = FakeHttp(helsinki_answer([
    Resp(200, {"totalJobs": 101, "totalPages": 2, "jobs": [hh_job(1, "Staff Product Designer", "ICEYE", "Espoo")]}),
    Resp(200, {"totalJobs": 101, "totalPages": 2, "jobs": [hh_job(2, "Product Owner", "Wolt", "")]})]))
rows, health = work_in_finland.read(http=http, sleep=NO_SLEEP)
check("whole country (no city filter), 100 a page", ([c[2]["params"] for c in http.calls]),
      ([{"limit": 100, "page": 1}, {"limit": 100, "page": 2}]))
check("rows", [(r["company"], r["location"]) for r in rows], [("ICEYE", "Espoo, Finland"), ("Wolt", "Finland")])
check("health", health, {"rows": 2, "pages": 2, "total": 101, "error": None})
rows, health = work_in_finland.read(http=FakeHttp(lambda m, u, k: Resp(200, {"oops": 1})), sleep=NO_SLEEP)
check("unexpected answer reported", health["error"], "page 1: unexpected answer")

print("-- Make it in the North --")


def north_card(n, href=None):
    href = href or f"https://www.makeitinthenorth.nl/jobs/acme/product-designer-{n}/"
    return (f'<article class="card-vacancy-labels"><section><h3>Product Designer {n}</h3><div class="hstack stack-labels">'
            f'<div class="badge"><i class="fa-regular fa-house fa-lg"></i>Acme</div>'
            f'<div class="badge"><i class="fa-regular fa-location-dot fa-lg"></i>Leeuwarden</div></div></section>'
            f'<div class="btn-wrapper"><a href="{href}" class="btn btn-primary">View job</a>'
            f'<a href="https://www.makeitinthenorth.nl/companies/acme/" class="btn">View company</a></div></article>')


def north_answer(method, url, kw):
    pages = {"https://www.makeitinthenorth.nl/jobs/": [north_card(1), north_card(2, "https://careers.acme.test/2")],
             "https://www.makeitinthenorth.nl/jobs/page/2/": [north_card(3)]}
    cards = pages.get(url, [])
    return Resp(200, text='<article class="offcanvas-search"><a href="https://www.makeitinthenorth.nl/jobs/">All</a></article>' + "".join(cards))


http = FakeHttp(north_answer)
rows, health = make_it_in_the_north.read(http=http, sleep=NO_SLEEP)
check("pages until one has no cards", [c[1] for c in http.calls],
      ["https://www.makeitinthenorth.nl/jobs/", "https://www.makeitinthenorth.nl/jobs/page/2/", "https://www.makeitinthenorth.nl/jobs/page/3/"])
check("row (employer's own link kept)", (rows[1]["title"], rows[1]["company"], rows[1]["location"], rows[1]["job_url"]),
      ("Product Designer 2", "Acme", "Leeuwarden, Netherlands", "https://careers.acme.test/2"))
check("health (no reliable total)", health, {"rows": 3, "pages": 3, "total": None, "error": None})
rows, health = make_it_in_the_north.read(http=FakeHttp(lambda m, u, k: Resp(200, text="<html>Blocked</html>")), sleep=NO_SLEEP)
check("page without a job list reported", health["error"], "page 1: no job list on the page (changed or blocked)")

print("-- Welcome to NL --")
wn_result = {"title": {"raw": "Senior UX Designer"}, "url": {"raw": "https://emp.test/1"},
             "company_name": {"raw": "Adyen"}, "locations": {"raw": ["Amsterdam"]},
             "created_at": {"raw": "2026-11-20T10:00:00.000Z"}}
http = FakeHttp(lambda m, u, k: Resp(200, {"results": [wn_result]}))
rows, health = welcome_to_nl.read(http=http, sleep=NO_SLEEP, terms=["UX Designer", "Product Manager"])
check("one call per term (short page ends it)", len(http.calls), 2)
check("auth header and query", (http.calls[0][2]["headers"]["Authorization"].startswith("Bearer search-"),
                                http.calls[1][2]["json"]["query"]), (True, "Product Manager"))
check("row", (rows[0]["company"], rows[0]["location"], rows[0]["date_posted"]), ("Adyen", "Amsterdam", "2026-11-20"))
check("duplicate across terms dropped", health["rows"], 1)
http = FakeHttp(lambda m, u, k: Resp(500) if k["json"]["query"] == "A" else Resp(200, {"results": [wn_result]}))
rows, health = welcome_to_nl.read(http=http, sleep=NO_SLEEP, terms=["A", "B"])
check("a failed term doesn't stop the others", (len(rows), health["error"]), (1, "'A' page 1: HTTP 500"))

print("-- Work in South Holland (Getro) --")


def getro_answer(method, url, kw):
    body = kw["json"]
    if body["query"] != "designer":
        return Resp(200, {"results": {"jobs": [], "count": 0}})
    jobs = [{"title": f"Product Designer {body['page']}-{i}", "organization": {"name": "Mendix", "slug": "mendix"},
             "locations": ["Rotterdam, Netherlands"], "created_at": 1795132800, "slug": f"{body['page']}{i}-x",
             "url": None if i == 0 else f"https://careers.mendix.test/{body['page']}-{i}"} for i in range(20)]
    return Resp(200, {"results": {"jobs": jobs if body["page"] < 2 else jobs[:5], "count": 45}})


http = FakeHttp(getro_answer)
rows, health = south_holland.read(http=http, sleep=NO_SLEEP)
designer_calls = [c for c in http.calls if c[2]["json"]["query"] == "designer"]
check("pages 0-2 for 45 hits", [c[2]["json"]["page"] for c in designer_calls], [0, 1, 2])
check("every query searched", [c[2]["json"]["query"] for c in http.calls if c[2]["json"]["page"] == 0], list(south_holland.QUERIES))
check("rows, location, date", (len(rows), rows[1]["location"], rows[1]["date_posted"]), (45, "Rotterdam, Netherlands", "2026-11-20"))
check("no employer url -> board link", rows[0]["job_url"], "https://jobs.workinsouthholland.nl/companies/mendix/jobs/00-x")

print("-- Work in Estonia --")


def estonia_answer(method, url, kw):
    page = kw["data"]["paged"]
    if page > 2:
        return Resp(200, {"status": "success", "html": '<div class="filtered-jobs__empty">No jobs</div>'})
    cards = "".join(
        f'<div class="card-job"><a class="card-job__link" href="https://cv.ee/vacancy/{page}{i}?utm_source=workinestonia"></a>'
        f'<div class="card-job__city">{"Tallinn" if i else "Estonia"}</div><div class="card-job__slide-title">Product Designer {page}{i}</div>'
        f'<div class="card-job__company">Bolt</div></div>' for i in range(12))
    return Resp(200, {"status": "success", "html": cards})


http = FakeHttp(estonia_answer)
rows, health = work_in_estonia.read(http=http, sleep=NO_SLEEP)
check("POST action, pages until empty", ([c[2]["data"]["action"] for c in http.calls][0], len(http.calls)), ("filter_job_offers", 3))
check("rows, utm stripped, city", (len(rows), rows[1]["job_url"], rows[1]["location"], rows[0]["location"]),
      (24, "https://cv.ee/vacancy/11", "Tallinn, Estonia", "Estonia"))
rows, health = work_in_estonia.read(http=FakeHttp(lambda m, u, k: Resp(200, {"status": "error"})), sleep=NO_SLEEP)
check("unexpected answer reported", health["error"], "page 1: unexpected answer")

print("-- Work in Austria --")


def austria_answer(method, url, kw):
    page = kw["params"]["tx_solr[page]"]
    docs = [{"title": f"Senior UX/UI Specialist {page}-{i}", "businessCompanyName_textS": "Dynatrace",
             "cities_stringM": ["Linz"] if i else None, "businessCity_stringS": "Wien", "published_stringS": "2026-11-26",
             "content": "We offer relocation support", "url": f"/en/employees/jobs/jobdetail/{page}{i}/x"} for i in range(100)]
    return Resp(200, {"searchResults": docs if page < 2 else docs[:50], "allResultCount": 150})


http = FakeHttp(austria_answer)
rows, health = work_in_austria.read(http=http, sleep=NO_SLEEP)
check("2 pages for 150", [c[2]["params"]["tx_solr[page]"] for c in http.calls], [1, 2])
check("row", (rows[1]["job_url"], rows[1]["location"], rows[0]["location"], rows[1]["date_posted"], rows[1]["description"]),
      ("https://www.workinaustria.com/en/employees/jobs/jobdetail/11/x", "Linz, Austria", "Wien, Austria", "2026-11-26",
       "We offer relocation support"))
check("health total", (health["rows"], health["total"]), (150, 150))

print("-- Workindenmark --")


def denmark_answer(method, url, kw):
    page = kw["params"]["pageNumber"]
    ads = [{"title": f"Founding Product Designer {page}-{i}", "hiringOrgName": "Milestone Systems",
            "municipality": "Gentofte" if i else None, "jobAdId": f"id-{page}-{i}",
            "jobAdUrl": None if i == 0 else f"https://emp.test/{page}-{i}", "publicationDate": "2026-11-26T00:00:00+01:00",
            "description": "<p>Visa sponsorship available</p>"} for i in range(100)]
    return Resp(200, {"jobAds": ads if page == 1 else ads[:30], "totalJobAdCount": 130})


http = FakeHttp(denmark_answer)
rows, health = workindenmark.read(http=http, sleep=NO_SLEEP)
check("x-csrf header sent", http.calls[0][2]["headers"]["x-csrf"], "1")
check("pages", [c[2]["params"]["pageNumber"] for c in http.calls], [1, 2])
check("Jobnet ad without a link -> Jobnet page", rows[0]["job_url"], "https://workindenmark.jobnet.dk/find-job/id-1-0")
check("row", (rows[1]["location"], rows[0]["location"], rows[1]["date_posted"], rows[1]["description"]),
      ("Gentofte, Denmark", "Denmark", "2026-11-26", "Visa sponsorship available"))
rows, health = workindenmark.read(http=FakeHttp(lambda m, u, k: Resp(401)), sleep=NO_SLEEP)
check("401 reported", health["error"], "page 1: HTTP 401")

print("-- Skåne STEM jobs --")


def skane_card(n):
    return (f'<div class="pej-job-card"><h3 class="pej-job-title">UI/UX Designer {n}</h3>'
            f'<span class="pej-badge pej-badge-location"><svg></svg> Lund </span>'
            f'<div class="pej-job-employer">Axis AB</div><div class="pej-job-description">About us...</div>'
            f'<div class="pej-job-meta"><span>Published: 2026-11-23</span><span>Last application date: 2026-12-23</span></div>'
            f'<a href="https://arbetsformedlingen.se/platsbanken/annonser/{n}" class="pej-apply-button">APPLY TO JOB</a></div>')


def skane_answer(method, url, kw):
    page = kw["params"].get("pej_page", 1)
    cards = "".join(skane_card(page * 100 + i) for i in range(10 if page < 3 else 3))
    return Resp(200, text=f"<p>23 job ads are listed</p>{cards}")


http = FakeHttp(skane_answer)
rows, health = skane.read(http=http, sleep=NO_SLEEP)
check("3 pages for 23, first page without options", [c[2]["params"] for c in http.calls], [{}, {"pej_page": 2}, {"pej_page": 3}])
check("row", (rows[0]["title"], rows[0]["company"], rows[0]["location"], rows[0]["date_posted"], rows[0]["job_url"]),
      ("UI/UX Designer 100", "Axis AB", "Lund, Sweden", "2026-11-23", "https://arbetsformedlingen.se/platsbanken/annonser/100"))
check("health", (health["rows"], health["total"]), (23, 23))
rows, health = skane.read(http=FakeHttp(lambda m, u, k: Resp(200, text="<html>Page not found</html>")), sleep=NO_SLEEP)
check("page without a job list reported", health["error"], "page 1: no job list on the page (changed or blocked)")

print("-- Careers in Gothenburg --")
searches = []


def fake_search(query, offset):
    searches.append((query, offset))
    if query != "designer":
        return {"hits": [], "estimatedTotalHits": 0}
    hits = [{"title": f"Service Designer {offset + i}", "employer_name": "Volvo Cars",
             "location.lvl1": "Gothenburg Region > Gothenburg" if i else "Gothenburg Region", "published": 1795132800,
             "description": "", "url": f"https://jobs.volvo.test/{offset + i}"} for i in range(20 if offset == 0 else 5)]
    return {"hits": hits, "estimatedTotalHits": 25}


rows, health = gothenburg.read(sleep=NO_SLEEP, search=fake_search)
check("designer paged by offset", [o for q, o in searches if q == "designer"], [0, 20])
check("each query searched", [q for q, o in searches if o == 0], list(gothenburg.QUERIES))
check("row", (len(rows), rows[1]["location"], rows[0]["location"], rows[1]["date_posted"]),
      (25, "Gothenburg, Sweden", "Sweden", "2026-11-20"))
check("page url carries the English-only filter", "%22english%22%3Atrue" in gothenburg.page_url("ux", 20)
      and "offset=20" in gothenburg.page_url("ux", 20), True)


multi = {"results": [{"indexUid": "jobs", "hits": [{"title": "UX Designer"}], "limit": 20, "offset": 0, "estimatedTotalHits": 1},
                     {"indexUid": "jobs", "hits": [], "limit": 0, "estimatedTotalHits": 900}]}
check("multi-search answer: the hits query is picked, not the facet-only one", gothenburg.search_answer(multi)["hits"], [{"title": "UX Designer"}])
check("old single-index answer still read", gothenburg.search_answer({"hits": [], "estimatedTotalHits": 0})["hits"], [])
check("answer without hits ignored", gothenburg.search_answer({"results": [{"limit": 0, "hits": []}]}), None)
check("listens for the multi-search endpoint", gothenburg.SEARCH_URL_PART, "tenfifty.io/multi-search")


def no_answer(query, offset):
    raise TimeoutError("Timeout 30000ms exceeded")


rows, health = gothenburg.read(sleep=NO_SLEEP, search=no_answer)
check("missing search answer reported", health["error"], "'product manager' page 1: Timeout 30000ms exceeded")

print("-- registry, switches, markets --")
check("26 hubs", len(HUB_IDS), 26)
check("every hub's country is a market", all(h["country"] in CANONICAL_MARKETS for h in HUBS), True)
HUB_ONLY = ("Finland", "Estonia", "Austria", "Denmark", "Sweden", "Norway", "Belgium", "Luxembourg", "Lithuania", "Malta",
            "France", "Spain", "Portugal", "Switzerland", "Cyprus", "Latvia", "Hungary", "Bulgaria")
check("hub-only countries aren't searched", [c for c in HUB_ONLY if c in SEARCHED_MARKETS], [])
check("hub-only countries are accepted", [c for c in HUB_ONLY if c not in CANONICAL_MARKETS], [])
check("hubs rank after LI/Indeed", all(SOURCE_PRECEDENCE[h] > SOURCE_PRECEDENCE["indeed"] for h in HUB_IDS), True)
for raw, want in [("Tallinn, Estonia", "Estonia"), ("Linz, Austria", "Austria"), ("Gentofte, Denmark", "Denmark"),
                  ("Lund, Sweden", "Sweden"), ("Melbourne, Australia", "Australia"), ("Oslo", "Norway"),
                  ("Antwerpen, Belgium", "Belgium"), ("Kaunas, Lithuania", "Lithuania"), ("Tas-Sliema, Malta", "Malta"),
                  ("Luxembourg", "Luxembourg"), ("Paris, Île-de-France, France", "France"), ("Madrid", "Spain"),
                  ("Lisboa, PT", "Portugal"), ("Zürich, Schweiz", "Switzerland"), ("Limassol", "Cyprus"),
                  ("Riga, Latvia", "Latvia"), ("Budapest", "Hungary"), ("Sofia, BG", "Bulgaria"),
                  ("San Francisco, CA", None), ("Buenos Aires, Argentina", None), ("Bergen op Zoom", None)]:
    check(f"market {raw}", market_for_location(raw), want)

calls = []
fake_hubs = [
    {"id": "a", "name": "A", "country": "Estonia", "url": "https://a.test", "read":
        lambda terms: (calls.append("a") or [common.make_row("https://a.test/1", "X", "UX Designer", "Estonia")],
                       {"rows": 1, "pages": 1, "total": 1, "error": None})},
    {"id": "b", "name": "B", "country": "Sweden", "url": "https://b.test", "read":
        lambda terms: (calls.append("b") or [], {"rows": 0, "pages": 1, "total": 0, "error": None})},
    {"id": "c", "name": "C", "country": "Denmark", "url": "https://c.test", "read": lambda terms: 1 / 0},
]
pauses = []
rows, report = run_talent_hubs(["UX"], hubs=fake_hubs, sleep=pauses.append)
check("every hub read", calls, ["a", "b"])
check("a failed hub is tried again after a pause", pauses, [registry.RETRY_PAUSE_SECONDS])
check("rows tagged with hub id", [s for s, _ in rows], ["a"])
check("report", [(r["id"], r["rows"]) for r in report], [("a", 1), ("b", 0), ("c", 0)])
check("a reader bug is reported, not raised", report[2]["error"], "ZeroDivisionError: division by zero")
check("report carries name/country/url, not the reader", sorted(report[0]),
      ["country", "error", "id", "name", "pages", "rows", "total", "url"])

tries = []


def flaky_read(terms):
    tries.append(browser.page_timeout())
    if len(tries) == 1:
        return [], {"rows": 0, "pages": 0, "total": None, "error": "page 1: Page.goto: Timeout 30000ms exceeded."}
    return [common.make_row("https://f.test/1", "X", "UX Designer", "Malta")], {"rows": 1, "pages": 1, "total": 1, "error": None}


ok_hub = {"id": "ok", "name": "OK", "country": "Malta", "url": "https://ok.test",
          "read": lambda terms: ([], {"rows": 0, "pages": 1, "total": 0, "error": None})}
flaky = {"id": "f", "name": "F", "country": "Malta", "url": "https://f.test", "read": flaky_read}
rows, report = run_talent_hubs(["UX"], hubs=[ok_hub, flaky], sleep=NO_SLEEP)
check("second try uses the slower page timeout", tries, [browser.PAGE_TIMEOUT_MS, browser.SLOW_PAGE_TIMEOUT_MS])
check("second try's rows kept, no error", ([s for s, _ in rows], report[1]["error"]), (["f"], None))
check("first error noted", report[1]["retried"], "page 1: Page.goto: Timeout 30000ms exceeded.")
check("slow mode off again", browser.page_timeout(), browser.PAGE_TIMEOUT_MS)

down = []
offline = [{"id": f"d{i}", "name": "D", "country": "Malta", "url": "https://d.test",
            "read": lambda terms: (down.append(1) or [], {"rows": 0, "pages": 0, "total": None, "error": "DNS"})} for i in range(3)]
run_talent_hubs(["UX"], hubs=[ok_hub] + offline, sleep=NO_SLEEP)
check("most hubs down (network) -> no second try", len(down), 3)

print("-- Arbetsförmedlingen --")
EN = "We are looking for a designer to join our team and you will work with the product"
SV = "Vi söker en designer som vill arbeta med oss och du är"


def af_answer(method, url, kw):
    q, off = kw["params"]["q"], kw["params"]["offset"]
    if q != "product designer":
        return Resp(200, {"total": {"value": 0}, "hits": []})
    hits = [{"headline": f"Staff Product Designer {off + i}", "employer": {"name": "Legora AB"},
             "workplace_address": {"city": "Stockholm" if i else None, "municipality": "Solna"},
             "publication_date": "2026-11-25T10:00:00", "webpage_url": f"https://arbetsformedlingen.se/platsbanken/annonser/{off + i}",
             "description": {"text": EN if i % 2 == 0 else SV}} for i in range(100 if off == 0 else 20)]
    return Resp(200, {"total": {"value": 120}, "hits": hits})


http = FakeHttp(af_answer)
rows, health = arbetsformedlingen.read(http=http, sleep=NO_SLEEP)
check("offset paging", [c[2]["params"]["offset"] for c in http.calls if c[2]["params"]["q"] == "product designer"], [0, 100])
check("only English ads kept", len(rows), 60)
check("row", (rows[0]["location"], rows[1]["location"], rows[0]["date_posted"], rows[0]["company"]),
      ("Solna, Sweden", "Stockholm, Sweden", "2026-11-25", "Legora AB"))

print("-- Make it in Germany (BA job board) --")


def ba_answer(method, url, kw):
    p = kw["params"]
    if p["was"] == "blocked":
        return Resp(403)
    if p["was"] != "ux designer":
        return Resp(200, {"maxErgebnisse": 0, "page": 1, "size": 100})
    jobs = [{"stellenangebotsTitel": f"UI / UX Designer (m/w/d) {(p['page'] - 1) * 100 + i}", "firma": "Celonis SE",
             "referenznummer": f"10000-{(p['page'] - 1) * 100 + i}-S", "datumErsteVeroeffentlichung": "2026-12-15",
             "stellenlokationen": [{"adresse": {"ort": "München" if i else None, "land": "DEUTSCHLAND"}}]}
            for i in range(100 if p["page"] == 1 else 7)] + [{"stellenangebotsTitel": "No ref"}]
    return Resp(200, {"ergebnisliste": jobs, "maxErgebnisse": 107, "page": p["page"], "size": 100})


http = FakeHttp(ba_answer)
rows, health = make_it_in_germany.read(http=http, sleep=NO_SLEEP)
ux_calls = [c[2] for c in http.calls if c[2]["params"]["was"] == "ux designer"]
check("pages until the total", [c["params"]["page"] for c in ux_calls], [1, 2])
check("API key, work offers, last 14 days", (ux_calls[0]["headers"]["X-API-Key"], ux_calls[0]["params"]["angebotsart"],
                                              ux_calls[0]["params"]["veroeffentlichtseit"]), ("jobboerse-jobsuche", 1, 14))
check("rows without a reference number skipped", len(rows), 107)
check("row", (rows[1]["job_url"], rows[1]["company"], rows[1]["location"], rows[0]["location"], rows[1]["date_posted"]),
      ("https://www.arbeitsagentur.de/jobsuche/jobdetail/10000-1-S", "Celonis SE", "München, Germany", "Germany", "2026-12-15"))
check("an empty search is not an error", health["error"], None)
rows, health = make_it_in_germany.read(http=FakeHttp(lambda m, u, kw: Resp(403)), sleep=NO_SLEEP)
check("a refused search is reported", health["error"], "'product manager' page 1: HTTP 403")

print("-- NAV arbeidsplassen --")


def nav_article(n):
    return (f'<article aria-label="x"><p>21. november 2026</p><h2><a href="/stillinger/stilling/id-{n}">UX Designer {n}</a></h2>'
            f'<p>Arbeidsgiver</p><p>Nofence</p><p>Sted</p><p>Oslo</p><p>Søk snarest mulig</p></article>')


def nav_answer(method, url, kw):
    p = kw["params"]
    if p["q"] != "ux":
        return Resp(200, text="<p>0 treff</p>")
    n = 25 if p["from"] == 0 else 5
    return Resp(200, text="<p>30 treff</p>" + "".join(nav_article(p["from"] + i) for i in range(n)))


http = FakeHttp(nav_answer)
rows, health = nav.read(http=http, sleep=NO_SLEEP)
check("English filter sent, paged by 25", ([c[2]["params"]["workLanguage"] for c in http.calls][0],
                                          [c[2]["params"]["from"] for c in http.calls if c[2]["params"]["q"] == "ux"]),
      ("Engelsk", [0, 25]))
check("row", (len(rows), rows[0]["job_url"], rows[0]["company"], rows[0]["location"], rows[0]["date_posted"]),
      (30, "https://arbeidsplassen.nav.no/stillinger/stilling/id-0", "Nofence", "Oslo, Norway", "2026-11-21"))
check("Norwegian date", (nav.norwegian_date("5. desember 2026"), nav.norwegian_date("snarest")), ("2026-12-05", None))

print("-- Work in Lithuania --")


def lt_answer(method, url, kw):
    page = kw["params"]["page"]
    offers = [{"name": f"Product Manager {page}-{i}", "company": {"name": "UAB Teltonika"},
               "location": "Kaunas, Remote job" if i else "Other", "slug": f"https://www.cvbankas.lt/x-{page}-{i}"} for i in range(12)]
    return Resp(200, {"data": offers if page < 2 else offers[:3], "meta": {"total": 15, "last_page": 2}})


rows, health = work_in_lithuania.read(http=FakeHttp(lt_answer), sleep=NO_SLEEP)
check("rows and places", (len(rows), rows[1]["location"], rows[0]["location"], health["total"]),
      (15, "Kaunas, Lithuania", "Lithuania", 15))

print("-- Work in Luxembourg --")


def lu_answer(method, url, kw):
    page = kw["params"]["page"]
    content = [{"id": f"id-{page}-{i}", "titles": {"en": f"Product Manager Digital Assets {page}{i}"},
                "exhibitorName": "LUXEMBOURG STOCK EXCHANGE", "publishedAt": "2026-11-19T00:00:00Z", "expired": i == 9}
               for i in range(10)]
    return Resp(200, {"content": content, "totalElements": 20, "totalPages": 2})


http = FakeHttp(lu_answer)
rows, health = work_in_luxembourg.read(http=http, sleep=NO_SLEEP)
check("board id header, 0-based pages", (http.calls[0][2]["headers"]["JobBoard-Id"] == work_in_luxembourg.BOARD_ID,
                                        [c[2]["params"]["page"] for c in http.calls]), (True, [0, 1]))
check("expired skipped, row", (len(rows), rows[0]["job_url"], rows[0]["location"], rows[0]["date_posted"]),
      (18, "https://jobs.workinluxembourg.com/offers/id-0-0", "Luxembourg", "2026-11-19"))

print("-- Talent Berlin --")


def berlin_answer(method, url, kw):
    if "q=product%20manager" not in url:
        return Resp(200, {"template": "", "nextSearchPageCount": 0})
    page = int(url.split("/page/")[1].split("/")[0])
    cards = "".join(f'<div class="c-joblist__item"><a href="/jobs/search-results/job-offer/job/ext/pm-{page}-{i}">'
                    f'<p class="c-joblist__date"> 11/25/2026 </p><h3>Senior Product Manager (m/w/d)</h3>'
                    f'<p class="c-joblist__company">Studyflix GmbH {i}</p></a></div>' for i in range(12 if page == 1 else 4))
    return Resp(200, {"template": cards, "nextSearchPageCount": 4 if page == 1 else 0})


rows, health = talent_berlin.read(http=FakeHttp(berlin_answer), sleep=NO_SLEEP)
check("pages until none left", (len(rows), health["pages"]), (16, 2 + len(talent_berlin.QUERIES) - 1))
check("row", (rows[0]["job_url"], rows[0]["location"], rows[0]["date_posted"]),
      ("https://talent.berlin/jobs/search-results/job-offer/job/ext/pm-1-0", "Berlin, Germany", "2026-11-25"))

print("-- Make it in Munich --")


def munich_answer(method, url, kw):
    p = kw["params"]
    if p["job_title"] != "Product Owner":
        return Resp(200, {"total": 0, "total_pages": 0, "jobs": []})
    jobs = [{"job_title": "Product Owner SAP (m/w/d)", "company_name": f"BVK {i}", "postal_code": "81541.0" if i else "85521.0",
             "created_at": "2026-11-26 05:01:12", "url": f"https://jobs.test/{p['page']}-{i}"} for i in range(3)]
    return Resp(200, {"total": 3, "total_pages": 1, "jobs": jobs})


rows, health = make_it_in_munich.read(http=FakeHttp(munich_answer), sleep=NO_SLEEP)
check("Munich vs Bavaria", (rows[1]["location"], rows[0]["location"], rows[0]["date_posted"]),
      ("Munich, Germany", "Bavaria, Germany", "2026-11-26"))

print("-- Jobsplus --")


jp_calls = []


def jp_fragment(query, page):
    jp_calls.append((query, page))
    if query != "ux":
        return "<ul><li><strong>0 Job(s)</strong></li></ul><ul class='list-d'></ul>"
    items = "".join(f'<li id="45{page}{i}"><a href="#"><h3>FRONT-END / UI-UX DESIGNER</h3>'
                    f'<ul><li><span><i class="fad fa-map-pin"></i> TAS-SLIEMA, MALTA</span></li></ul>'
                    f'<p> (Please log in to view Company Name) </p><p>MedTrips is seeking a designer.</p></a></li>'
                    for i in range(10 if page == 1 else 2))
    return f"<ul><li><strong>12 Job(s)</strong></li></ul><ul class='list-d'>{items}</ul>"


rows, health = jobsplus.read(sleep=NO_SLEEP, fragment=jp_fragment)
check("pages through the next arrow", [p for q, p in jp_calls if q == "ux"], [1, 2])
check("row", (len(rows), rows[0]["title"], rows[0]["location"], rows[0]["company"], rows[0]["job_url"], rows[0]["description"]),
      (12, "Front-End / UI-UX Designer", "Tas-Sliema, Malta", jobsplus.COMPANY_HIDDEN,
       "https://jobsplus.gov.mt/vacancy/vacancy-details?id=4510", "MedTrips is seeking a designer."))

jp_calls = []


def jp_one_page(query, page):
    jp_calls.append((query, page))
    items = "".join(f'<li id="46{i:02d}"><a href="#"><h3>UX DESIGNER</h3><p>Design role.</p></a></li>' for i in range(12))
    return f"<ul><li><strong>12 Job(s)</strong></li></ul><ul class='list-d'>{items}</ul>" if query == "design" else \
        "<ul><li><strong>0 Job(s)</strong></li></ul><ul class='list-d'></ul>"


rows, health = jobsplus.read(sleep=NO_SLEEP, fragment=jp_one_page)
check("all 12 on page 1 -> no click for a page 2 that doesn't exist", [p for q, p in jp_calls if q == "design"], [1])
check("...and no error", (len(rows), health["error"]), (12, None))


def jp_none_found(query, page):
    if query == "ux":
        return "<div>No vacancies have been found.</div><script>$('.list-d li').click(function () {});</script>"
    return "<ul><li><strong>0 Job(s)</strong></li></ul><ul class='list-d'></ul>"


rows, health = jobsplus.read(sleep=NO_SLEEP, fragment=jp_none_found)
check("'No vacancies have been found' -> no rows, no error", (len(rows), health["error"]), (0, None))

print("-- Workforce Australia --")


def wa_vacancy(i, title="Senior UX Designer", suburb="SYDNEY"):
    return {"result": {"vacancyId": 2355000000 + i, "title": title, "employerName": "ACME DIGITAL PTY LTD",
                       "suburb": suburb, "creationDate": "2026-11-29T10:00:00.12", "description": "Design our app."}}


def wa_answer(script):
    def answer(method, url, kw):
        step = script.pop(0)
        return step(kw["params"]) if callable(step) else step
    return answer


http = FakeHttp(wa_answer([lambda p: Resp(200, {"totalCount": 150, "results": [wa_vacancy(i) for i in range(100)]}),
                           lambda p: Resp(200, {"totalCount": 150, "results": [wa_vacancy(100 + i) for i in range(50)]})]
                          + [Resp(200, {"totalCount": 0, "results": []})] * len(workforce_australia.QUERIES)))
waits = []
rows, health = workforce_australia.read(http=http, sleep=waits.append)
check("first query paged to 150, then one page per other query",
      [(c[2]["params"]["searchText"], c[2]["params"]["pageNumber"]) for c in http.calls][:3],
      [("ux designer", 1), ("ux designer", 2), ("product designer", 1)])
check("row", (len(rows), rows[0]["job_url"], rows[0]["company"], rows[0]["location"], rows[0]["date_posted"]),
      (150, "https://www.workforceaustralia.gov.au/individuals/jobs/details/2355000000", "Acme Digital Pty Ltd",
       "Sydney, Australia", "2026-11-29"))
check("paced between queries", waits.count(workforce_australia.PAUSE_SECONDS) >= len(workforce_australia.QUERIES) - 1, True)

http = FakeHttp(wa_answer([Resp(200, {"totalCount": 2, "results": [wa_vacancy(1, "UX Designer - Remote (TEST Job)"),
                                                                    wa_vacancy(2, "Product Owner", "")]})]
                          + [Resp(429), Resp(200, {"totalCount": 0, "results": []})]
                          + [Resp(200, {"totalCount": 0, "results": []})] * len(workforce_australia.QUERIES)))
waits = []
rows, health = workforce_australia.read(http=http, sleep=waits.append)
check("test ads skipped; no suburb -> Australia", [(r["title"], r["location"]) for r in rows], [("Product Owner", "Australia")])
check("rate limit: waits, asks again, no error", (workforce_australia.RATE_LIMIT_WAIT_SECONDS in waits, health["error"]), (True, None))


class FakePage:
    def __init__(self):
        self.visited, self.fetched = [], []

    def goto(self, url, **kw):
        self.visited.append(url)

    def evaluate(self, js, url):
        self.fetched.append(url)
        return {"status": 200, "text": json.dumps({"totalCount": 1, "results": [wa_vacancy(len(self.fetched))]})}


fake_page = FakePage()


def fake_browser_runner(collector, read_with):
    read_with(type("B", (), {"page": fake_page})())


rows, health = workforce_australia.read(http=FakeHttp(lambda m, u, k: Resp(403)), sleep=NO_SLEEP,
                                        browser_runner=fake_browser_runner)
check("refused directly -> read through the browser on the search page",
      (fake_page.visited, len(fake_page.fetched), "searchText=ux+designer" in fake_page.fetched[0], len(rows), health["error"]),
      ([workforce_australia.SEARCH_PAGE], len(workforce_australia.QUERIES), True, len(workforce_australia.QUERIES), None))
rows, health = workforce_australia.read(http=FakeHttp(lambda m, u, k: Resp(500)), sleep=NO_SLEEP)
check("other failure reported", health["error"], "'ux designer' page 1: HTTP 500")

print("-- Job Bank --")


def jb_article(i, title="product manager", where="London (ON)"):
    return (f'<article id="article-5075{i:04d}" class="action-buttons"><a href="/jobsearch/jobposting/5075{i:04d}?source=searchresults" '
            f'class="resultJobItem"><h3 class="title"><span class="flag"> </span><span class="noctitle"> {title} </span></h3>'
            f'<ul class="list-unstyled"><li class="date">November 18, 2026 </li><li class="business">LYNKED Inc.</li>'
            f'<li class="location"><span class="wb-inv">Location</span> {where} </li></ul></a></article>')


def jb_answer(method, url, kw):
    p = kw["params"]
    if p["searchstring"] == "product manager":
        n = 25 if p["page"] == 1 else 3
        return Resp(200, text="<h2>28 results</h2>" + "".join(jb_article(p["page"] * 100 + i) for i in range(n)))
    if p["searchstring"] == "ui designer":
        return Resp(200, text="<h2>1 result</h2>" + jb_article(900, "User interface (UI) designer", "Vancouver (BC)"))
    return Resp(200, text="<h2>0 results</h2>")


http = FakeHttp(jb_answer)
rows, health = job_bank.read(http=http, sleep=NO_SLEEP)
check("full first page -> page 2; other queries one page",
      [(c[2]["params"]["searchstring"], c[2]["params"]["page"]) for c in http.calls][:3],
      [("product manager", 1), ("product manager", 2), ("product owner", 1)])
check("row", (len(rows), rows[0]["job_url"], rows[0]["company"], rows[0]["location"], rows[0]["date_posted"], rows[-1]["location"]),
      (29, "https://www.jobbank.gc.ca/jobsearch/jobposting/50750100", "LYNKED Inc.", "London, Canada", "2026-11-18",
       "Vancouver, Canada"))
check("no error", health["error"], None)
rows, health = job_bank.read(http=FakeHttp(lambda m, u, k: Resp(200, text="<html>Access denied</html>")), sleep=NO_SLEEP)
check("page without a result list reported", health["error"], "'product manager' page 1: no result list in the page (changed or blocked)")

print("-- JobsIreland --")


def ji_job(i, title="Senior Product Designer", company="Fexco", city="Blackrock", county="Co. Dublin", active=True):
    return {"id": f"abc{i}", "positionTitle": title, "companyName": company, "active": active, "datePosted": "2026-11-30",
            "location": {"CITY": city, "COUNTY": county, "COUNTRY": "CTY109"}}


def ji_answer(method, url, kw):
    offset = kw["params"]["offset"]
    if offset == 0:
        return Resp(200, {"totalCount": 1003, "data": [ji_job(i) for i in range(1000)]})
    return Resp(200, {"totalCount": 1003, "data": [ji_job(1000, "UX Lead", None, "N/A", "Galway"),
                                                   ji_job(1001, "Product Owner", "Acme", "Athenry,", "Galway"),
                                                   ji_job(1002, active=False)]})


http = FakeHttp(ji_answer)
rows, health = jobs_ireland.read(http=http, sleep=NO_SLEEP)
check("pages by 1000 until the total", [c[2]["params"]["offset"] for c in http.calls], [0, 1000])
check("row", (rows[0]["job_url"], rows[0]["location"], rows[0]["date_posted"]),
      ("https://jobsireland.ie/search-jobs/description?jobId=abc0", "Blackrock, Ireland", "2026-11-30"))
check("hidden company, county when no city, stray comma, inactive dropped",
      [(r["company"], r["location"]) for r in rows[1000:]],
      [(jobs_ireland.COMPANY_HIDDEN, "Galway, Ireland"), ("Acme", "Athenry, Ireland")])
check("health", (health["rows"], health["total"], health["error"]), (1002, 1003, None))

print("-- Twente --")


def tw_job(i, title="Senior UX Designer", location="Enschede", title_en=None, deleted=False):
    return {"id": i, "title": title, "title_en": title_en, "organisation_name": "Acme BV", "location": location,
            "absolute_url": f"https://twente.com/en/vacatures/{i}/x/", "page_url": f"/en/vacatures/{i}/x/",
            "job_description": "<p>Ontwerp onze app.</p>", "job_description_en": None, "deleted": deleted}


def tw_answer(method, url, kw):
    offset = kw["params"]["offset"]
    if offset == 0:
        return Resp(200, {"count": 99, "next": "https://twente.com/api/vacancy/?offset=96", "results": [tw_job(i) for i in range(96)]})
    return Resp(200, {"count": 99, "next": None, "results": [tw_job(96, "Productontwerper", "", "Product Designer"),
                                                             tw_job(97, location="Hengelo"), tw_job(98, deleted=True)]})


http = FakeHttp(tw_answer)
rows, health = twente.read(http=http, sleep=NO_SLEEP)
check("pages by 96 until there is no next page", [c[2]["params"]["offset"] for c in http.calls], [0, 96])
check("row", (rows[0]["job_url"], rows[0]["company"], rows[0]["location"], rows[0]["description"]),
      ("https://twente.com/en/vacatures/0/x/", "Acme BV", "Enschede, Netherlands", "Ontwerp onze app."))
check("English title when there is one, no city -> country, deleted dropped",
      [(r["title"], r["location"]) for r in rows[96:]], [("Product Designer", "Netherlands"), ("Senior UX Designer", "Hengelo, Netherlands")])
check("health", (health["rows"], health["total"], health["error"]), (98, 99, None))

print("-- GOV.UK Find a job --")


def fj_card(i, title="Senior UX Designer", employer="Hippo Digital", where=" - Leeds, Yorkshire"):
    return (f'<div data-testid="searchResultCard-{i}"><a href="/jobs/{i}"><h2>{title}</h2></a>'
            f'<p data-testid="searchResultCardEmployer"><span>{employer}</span><span>{where}</span></p>'
            f'<p data-testid="searchResultCardJobDescription">Design our services.</p><a href="/jobs/{i}">Read more</a></div>')


def fj_answer(method, url, kw):
    q, page = kw["params"]["keywords"], kw["params"]["pageNumber"]
    if q == "ux designer":
        if page == 1:
            return Resp(200, text="<main>45 ux designer jobs in UK Showing results 1 to 30 of 45" + "".join(fj_card(f"a{i}") for i in range(30)) + "</main>")
        return Resp(200, text="<main>Showing results 31 to 45 of 45" + fj_card("b1", where=" - None, None") + fj_card("b2", where="") + "</main>")
    return Resp(200, text="<main>0 jobs in UK No results found</main>")


http = FakeHttp(fj_answer)
rows, health = find_a_job.read(http=http, sleep=NO_SLEEP)
check("2 pages of 30 for a full first page, one page for the rest",
      [(c[2]["params"]["keywords"], c[2]["params"]["pageNumber"]) for c in http.calls][:3], [("ux designer", 1), ("ux designer", 2), ("product designer", 1)])
check("row", (rows[0]["job_url"], rows[0]["company"], rows[0]["title"], rows[0]["location"], rows[0]["description"]),
      ("https://www.jobs.service.gov.uk/jobs/a0", "Hippo Digital", "Senior UX Designer", "Leeds, Yorkshire, United Kingdom", "Design our services."))
check("'None, None' and no place -> country", [r["location"] for r in rows[30:]], ["United Kingdom", "United Kingdom"])
check("no results is not an error", (health["rows"], health["error"]), (32, None))
check("changed page reported", find_a_job.read(http=FakeHttp(lambda m, u, k: Resp(200, text="<html>Service unavailable</html>")), sleep=NO_SLEEP)[1]["error"],
      "'ux designer' page 1: no result list in the page (changed or blocked)")


class FjPage:
    def __init__(self):
        self.visited, self.fetched = [], []

    def goto(self, url, **kw):
        self.visited.append(url)

    def evaluate(self, js, url):
        self.fetched.append(url)
        if "keywords=ux+designer" in url:
            return {"status": 200, "text": "<main>Showing results 1 to 1 of 1" + fj_card("c1") + "</main>"}
        return {"status": 200, "text": "<main>No results found</main>"}


fj_page = FjPage()
rows, health = find_a_job.read(http=FakeHttp(lambda m, u, k: Resp(403)), sleep=NO_SLEEP,
                               browser_runner=lambda c, read_with: read_with(type("B", (), {"page": fj_page})()))
check("refused directly (403) -> read through Chrome from the jobs page",
      (fj_page.visited, len(fj_page.fetched), len(rows), rows[0]["job_url"], health["error"]),
      ([find_a_job.START_PAGE], len(find_a_job.QUERIES), 1, "https://www.jobs.service.gov.uk/jobs/c1", None))
check("other direct failure reported", find_a_job.read(http=FakeHttp(lambda m, u, k: Resp(500)), sleep=NO_SLEEP)[1]["error"],
      "'ux designer' page 1: HTTP 500")

print("-- UX Work --")
UX_TODAY = date(2026, 12, 14)


def ux_item(i, title="Senior Product Designer at Acme", company="Acme", where="Amsterdam", kind="Full-time", lang="English", new="New", **extra):
    pin = '<svg class="bi bi-geo-alt"><path d="M8 16"/></svg> '
    item = {"titel": title, "bedrijfsnaam": company, "intro": pin + where, "sec_text": f"Product Design &bull; {kind} &bull; {lang}",
            "url": f"https://uxwork.nl/en/job/x_{i}/", "promoted": "", "closed": "", "new": new, "ad": ""}
    item.update(extra)
    return item


UX_PAGE_1 = [ux_item(1), ux_item(2, new="3d", where="Amsterdam, Zwolle"), ux_item(3, lang="Dutch"), ux_item(4, lang="Dutch, English"),
             ux_item(5, kind="Freelance"), ux_item(6, where="Remote"), ux_item(7, closed="closed"), ux_item(8, ad="ad", sec_text="<b>Sponsored</b>"),
             ux_item(9, title="UX Lead", company="Bol", lang="Engels", new='<span class="badge">New</span>')]


def ux_answer(method, url, kw):
    return Resp(200, {1: UX_PAGE_1, 2: [ux_item(10, new="12d", where="Den Haag")], 3: [ux_item(11, closed="closed")], 4: [ux_item(12)]}.get(kw["params"]["page"], []))


http = FakeHttp(ux_answer)
rows, health = uxwork.read(http=http, sleep=NO_SLEEP, today=UX_TODAY)
check("pages until one with only closed listings (the old ones that follow)", [c[2]["params"]["page"] for c in http.calls], [1, 2, 3])
check("English only; freelance, remote, closed and sponsored skipped",
      [r["job_url"].rsplit("_", 1)[1] for r in rows], ["1/", "2/", "9/", "10/"])
check("row: title without 'at company', first city, today for New",
      (rows[0]["title"], rows[0]["company"], rows[0]["location"], rows[0]["date_posted"]), ("Senior Product Designer", "Acme", "Amsterdam, Netherlands", "2026-12-14"))
check("'3d' and '12d' are days before today", [rows[1]["date_posted"], rows[1]["location"], rows[3]["date_posted"]], ["2026-12-11", "Amsterdam, Netherlands", "2026-12-02"])
check("health", (health["rows"], health["error"]), (4, None))


class UxPage:
    def __init__(self):
        self.visited = []

    def goto(self, url, **kw):
        self.visited.append(url)

    def evaluate(self, js, url):
        return {"status": 200, "text": json.dumps(UX_PAGE_1 if "page=1" in url else [])}


ux_page = UxPage()
rows, health = uxwork.read(http=FakeHttp(lambda m, u, k: Resp(200, text="<html>Checking your browser</html>")), sleep=NO_SLEEP, today=UX_TODAY,
                           browser_runner=lambda c, read_with: read_with(type("B", (), {"page": ux_page})()))
check("blocked directly (challenge page) -> read through Chrome from the jobs page", (ux_page.visited, len(rows), health["error"]),
      ([uxwork.START_PAGE], 3, None))

print("-- Brainport (browser answers faked) --")
bp_calls = []


def fake_pages(query, page):
    bp_calls.append((query, page))
    if query != "designer":
        return {"data": [], "meta": {"current_page": 1, "last_page": 1}}
    data = [{"title": f"UX Designer {page}-{i}", "url": f"https://careers.test/{page}-{i}", "job_date": "2026-11-23",
             "organization": {"name": "Philips"}, "location": {"name": "Eindhoven"}} for i in range(15)]
    return {"data": data, "meta": {"current_page": page, "last_page": 2}}


rows, health = brainport.read(sleep=NO_SLEEP, pages=fake_pages)
check("search then load more", [p for q, p in bp_calls if q == "designer"], [1, 2])
check("row", (len(rows), rows[0]["location"], rows[0]["date_posted"]), (30, "Eindhoven, Netherlands", "2026-11-23"))

print("-- VDAB (browser answers faked) --")


def fake_vdab(query, page):
    if query != "product designer":
        return {"resultaten": [], "paginaGrootte": 15}
    res = [{"id": {"id": 75000000 + page * 100 + i}, "vacaturefunctie": {"naam": "Digital Product Designer"},
            "vacatureBedrijfsnaam": f"Sopra Steria {i}", "tewerkstellingsLocatieRegioOfAdres": "DIEGEM",
            "eerstePublicatieDatum": "2026-06-16T16:41:49Z"} for i in range(15 if page == 1 else 3)]
    return {"resultaten": res, "paginaGrootte": 15}


rows, health = vdab.read(sleep=NO_SLEEP, search=fake_vdab)
check("row", (len(rows), rows[0]["job_url"], rows[0]["location"], rows[0]["date_posted"]),
      (18, "https://www.vdab.be/vindeenjob/vacatures/75000100", "Diegem, Belgium", "2026-06-16"))
check("results page url", vdab.page_url("ux designer", 2),
      "https://www.vdab.be/vindeenjob/vacatures?trefwoord=ux%20designer&sort=standaard&sinds=9000&p=2")

print("-- duplicates across hubs and job sites --")
INDEX = build_index(COMPANIES, ALIASES)
row = common.make_row
dup_rows = [
    ("li", row("https://li.test/1", "Bolt", "Senior Product Designer", "Tallinn, Estonia")),
    ("workinestonia", row("https://cv.ee/1?utm_source=workinestonia", "Bolt Technology OÜ", "Senior Product Designer", "Estonia")),
    ("workinestonia", row("https://cv.ee/1", "Bolt", "Senior Product Designer", "Estonia")),
    ("welcometonl", row("https://emp.test/a", "Mendix", "Product Designer (m/f/d)", "Rotterdam")),
    ("southholland", row("https://careers.mendix.test/a", "Mendix B.V.", "Product Designer", "Rotterdam, Netherlands")),
    ("brainport", row("https://careers.mendix.test/b", "Mendix", "Product Designer - all genders", "Eindhoven, Netherlands")),
    ("arbetsformedlingen", row("https://af.test/1", "Spotify AB", "Senior Design Lead", "Stockholm, Sweden")),
    ("indeed", row("https://indeed.test/1", "Spotify", "Senior Design Lead", "Stockholm")),
    ("talentberlin", row("https://tb.test/1", "SATO Europe GmbH", "Senior UX Lead (m/w/d)", "Berlin, Germany")),
    ("makeitinmunich", row("https://mm.test/1", "SATO Europe", "Senior UX Lead", "Munich, Germany")),
    ("hirehelsinki", row("https://fi.test/1", "Nomentia", "Senior UX Designer", "Espoo, Finland")),
    ("workinfinland", row("https://fi.test/1", "Nomentia", "Senior UX Designer", "Espoo, Finland")),
    ("jobsplus", row("https://jp.test/1", jobsplus.COMPANY_HIDDEN, "Senior Product Designer", "Sliema, Malta")),
    ("jobsplus", row("https://jp.test/2", jobsplus.COMPANY_HIDDEN, "Senior UX Designer", "Gzira, Malta")),
]
fresh, om = build_fresh_roles(dup_rows, INDEX, "2026-11-27")
everything = list(fresh.values()) + list(om.values())


def find(employer_word):
    return [r for _, r in everything if employer_word.lower() in (r.get("employer") or r.get("url")).lower()]


bolt = [r for _, r in everything if "Senior Product Designer" == r["title"] and "Estonia" in r["location"]]
check("Bolt: LI + Work in Estonia -> one role, LI's link", (len(bolt), bolt[0]["url"] if bolt else None,
                                                        sorted(bolt[0]["sources"]) if bolt else None),
      (1, "https://li.test/1", ["li", "workinestonia"]))
mendix = [r for _, r in everything if r["title"].startswith("Product Designer")]
check("Mendix on 3 Dutch hubs, 3 spellings, 2 cities -> one role", (len(mendix), sorted(mendix[0]["sources"]) if mendix else None),
      (1, ["brainport", "southholland", "welcometonl"]))
spotify = [r for _, r in everything if r["title"] == "Senior Design Lead" and "Sweden" in (r.get("market") or "Sweden")
           and "Stockholm" in r["location"]]
check("Spotify: Indeed + Arbetsförmedlingen -> one role, Indeed's link", (len(spotify), spotify[0]["url"] if spotify else None),
      (1, "https://indeed.test/1"))
sato = [r for _, r in everything if r.get("employer", "").startswith("SATO")]
check("same employer and title in two German cities -> one role (accepted limitation)", len(sato), 1)
finland = [r for _, r in everything if "Finland" in r["location"]]
check("Hire Helsinki + Work in Finland, same link -> one role with both", (len(finland), sorted(finland[0]["sources"]) if finland else None),
      (1, ["hirehelsinki", "workinfinland"]))
malta = [r for _, r in everything if "Malta" in r["location"]]
check("Jobsplus roles with the hidden company stay apart by title", len(malta), 2)

existing = {"companies": {}, "openMarket": {"roles": [
    {"employer": "Adyen", "market": "Netherlands", "title": "Senior Product Designer", "location": "Amsterdam",
     "url": "https://li.test/old", "postedDate": "2026-11-20", "source": "li", "sources": ["li"], "sponsorshipSignal": [],
     "lastSeenAt": "2026-11-26"},
    {"employer": "Adyen N.V.", "market": "Netherlands", "title": "Senior Product Designer (m/f/d)",
     "location": "Amsterdam, Netherlands", "url": "https://wtnl.test/old", "postedDate": None, "source": "welcometonl",
     "sources": ["welcometonl"], "sponsorshipSignal": ["visa sponsorship"], "lastSeenAt": "2026-11-26"}]}}
snapshot = merge_and_prune(existing, {}, "2026-11-27", fresh_open_market_roles={})
adyen = snapshot["openMarket"]["roles"]
check("old duplicates merged in the snapshot", (len(adyen), sorted(adyen[0]["sources"]), adyen[0]["url"],
                                                adyen[0]["sponsorshipSignal"]),
      (1, ["li", "welcometonl"], "https://li.test/old", ["visa sponsorship"]))

print(f"\n{'all passed' if not failures else str(failures) + ' FAILED'}")
sys.exit(1 if failures else 0)
