import fcntl
import json
import logging
import math
import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone

from companies import COMPANIES, ALIASES
from match import build_index
from roles import (ROLE_GROUPS, SEARCH_TERMS, SEARCHED_MARKETS, build_fresh_roles, load_snapshot, market_for_location, merge_and_prune,
                   result_urls, write_snapshot)

DATA_DIR = os.environ.get("PP_DATA_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
OUTPUT_PATH = os.path.normpath(os.path.join(DATA_DIR, "li-snapshot.json"))
TRICKLE_STATE_PATH = os.path.normpath(os.path.join(DATA_DIR, "li-trickle.json"))

LOCATIONS = [
    "Singapore",
    "Netherlands",
    "United Kingdom",
    "Germany",
]

NAUKRIGULF_LOCATIONS = ["Dubai"]


def _canonical_market_name(location_entry):
    return location_entry.split(",")[-1].strip() if "," in location_entry else location_entry


BOARD_MARKETS = {
    "li": list(dict.fromkeys(_canonical_market_name(loc) for loc in LOCATIONS)),
    "indeed": list(dict.fromkeys(_canonical_market_name(loc) for loc in LOCATIONS)),
    "naukrigulf": list(dict.fromkeys(market_for_location(loc) for loc in NAUKRIGULF_LOCATIONS)),
}

assert list(dict.fromkeys(m for ms in BOARD_MARKETS.values() for m in ms)) == SEARCHED_MARKETS, \
    "roles.SEARCHED_MARKETS must be the job boards' markets, in order"


INDEED_COUNTRY = {
    "Singapore": "Singapore",
    "Netherlands": "Netherlands",
    "Germany": "Germany",
    "United Kingdom": "UK",
}

RESULTS_WANTED_PER_SEARCH = 50
HOURS_OLD = 36

PAUSE_BETWEEN_SEARCHES_SECONDS_MIN = 5
PAUSE_BETWEEN_SEARCHES_SECONDS_MAX = 11

BOARD_SOURCES = set(BOARD_MARKETS)

NAUKRIGULF_SEARCH_URL = "https://www.naukrigulf.com/spapi/jobapi/search"
NAUKRIGULF_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "application/json",
    "appid": "205",
    "systemid": "2323",
    "client-type": "desktop",
}
NAUKRIGULF_PAGE_SIZE = 30
NAUKRIGULF_MAX_PAGES = 3
NAUKRIGULF_DAYS_OLD = 14

LI_PAUSE_SECONDS = (60, 90)
LI_WINDOW_MARGIN_SECONDS = 3600
LI_MIN_WINDOW_SECONDS = 3 * 3600
LI_MAX_WINDOW_SECONDS = 7 * 86400
LI_FIRST_WINDOW_SECONDS = 12 * 3600
LI_BLOCK_BACKOFF_SECONDS = (300,)
LI_MAX_BLOCK_WAIT_SECONDS = 300
LI_MAX_BLOCKS_IN_A_ROW = 3
LI_MAX_BLOCK_WAIT_TOTAL_SECONDS = 15 * 60
LI_MAX_REQUESTS_PER_RUN = 36
LI_HISTORY_RUNS = 120

TRICKLE_PACE_MINUTES = (15, 25)
TRICKLE_PAUSE_MINUTES = 60
TRICKLE_LOG_KEEP = 200
TRICKLE_RESET_HOURS = 3
TRICKLE_CARRY_OVER_HOURS = 24
TRICKLE_PRIORITY_MARKET = LOCATIONS[0]
TRICKLE_PRIORITY_MAX_HOURS = 6


class ErrorLogCount(logging.Handler):

    def __init__(self):
        super().__init__(level=logging.ERROR)
        self.count = 0

    def emit(self, record):
        self.count += 1


SCHEDULE_INTERVAL_HOURS = 2
RUN_GAP_SAMPLE_RUNS = 20


def all_combos():
    return [(term, loc) for loc in LOCATIONS for term in SEARCH_TERMS]


def observed_run_gap_hours(history):
    times = []
    for entry in history[-(RUN_GAP_SAMPLE_RUNS + 1):]:
        try:
            times.append(datetime.strptime(entry["at"], "%Y-%m-%dT%H:%M:%SZ").timestamp())
        except (TypeError, KeyError, ValueError):
            continue
    gaps = sorted((b - a) / 3600 for a, b in zip(times, times[1:]) if b > a)
    if len(gaps) < 3:
        return float(SCHEDULE_INTERVAL_HOURS)
    mid = len(gaps) // 2
    return gaps[mid] if len(gaps) % 2 else (gaps[mid - 1] + gaps[mid]) / 2


def li_keyword_groups():
    from li_guest import keyword_groups

    return [kw for titles in ROLE_GROUPS for kw in keyword_groups(titles)]


def li_searches():
    return [(loc, kw) for kw in li_keyword_groups() for loc in LOCATIONS]


def li_key(location, keywords):
    return f"{location}|{keywords}"


def _iso_utc(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _epoch(iso):
    try:
        return datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def run_li(coverage, get=None, sleep=time.sleep, now=time.time, variant=None):
    from li_guest import VARIANTS, Blocked, open_session, page_title, search, search_url

    if get is None:
        variant = variant or random.choice(VARIANTS)
        get = open_session(variant)

    searches = li_searches()
    keys = {li_key(loc, kw) for loc, kw in searches}
    groups = sorted({kw for _, kw in searches}, key=[kw for _, kw in searches].index)
    coverage = {k: v for k, v in (coverage or {}).items() if k in keys}
    searches.sort(key=lambda s: _epoch(coverage.get(li_key(*s))) or 0)

    run_started = now()
    request_log = []
    last_response = {}

    def recording_get(url, **kw):
        resp = get(url, **kw)
        last_response["resp"] = resp
        return resp

    rows, requests_made, done, blocks, capped = [], 0, 0, 0, 0
    blocks_in_a_row = waited = 0
    stopped = False
    referer = None
    for i, (location, keywords) in enumerate(searches):
        if requests_made >= LI_MAX_REQUESTS_PER_RUN:
            print(f"[li] request budget ({LI_MAX_REQUESTS_PER_RUN}) used; "
                  f"{len(searches) - i} search(es) wait for the next run", file=sys.stderr)
            break
        if blocks_in_a_row >= LI_MAX_BLOCKS_IN_A_ROW or waited >= LI_MAX_BLOCK_WAIT_TOTAL_SECONDS:
            stopped = True
            reason = (f"{blocks_in_a_row} blocks in a row" if blocks_in_a_row >= LI_MAX_BLOCKS_IN_A_ROW
                      else f"{int(waited) // 60} min of block waits used (cap {LI_MAX_BLOCK_WAIT_TOTAL_SECONDS // 60} min)")
            print(f"[li] stopped: {reason}; {len(searches) - i} search(es) wait for the next run", file=sys.stderr)
            break
        if i:
            sleep(random.uniform(*LI_PAUSE_SECONDS))
        started = now()
        last = _epoch(coverage.get(li_key(location, keywords)))
        window = (LI_FIRST_WINDOW_SECONDS if last is None
                  else min(max(started - last + LI_WINDOW_MARGIN_SECONDS, LI_MIN_WINDOW_SECONDS),
                           LI_MAX_WINDOW_SECONDS))
        found = None
        for attempt in (1, 2):
            if requests_made >= LI_MAX_REQUESTS_PER_RUN:
                break
            requests_made += 1
            last_response.clear()
            entry = {"s": round(now() - run_started), "loc": location, "g": groups.index(keywords),
                     "windowH": round(window / 3600, 1)}
            request_log.append(entry)
            try:
                found, was_capped = search(recording_get, keywords, location, window, referer=referer)
                entry.update(status=200, cards=len(found))
                capped += was_capped
                blocks_in_a_row = 0
                referer = search_url(keywords, location, window)
                break
            except Blocked as b:
                resp = last_response.get("resp")
                entry.update(status=b.status, blocked=True, title=page_title(resp.text) if resp is not None else "")
                blocks += 1
                blocks_in_a_row += 1
                if blocks_in_a_row >= LI_MAX_BLOCKS_IN_A_ROW:
                    break
                step = LI_BLOCK_BACKOFF_SECONDS[min(blocks_in_a_row, len(LI_BLOCK_BACKOFF_SECONDS)) - 1]
                wait = min(b.wait or step, LI_MAX_BLOCK_WAIT_SECONDS)
                print(f"[li] blocked (HTTP {b.status}{', ' + entry['title'] if entry['title'] else ''}) on "
                      f"{location!r}, request {len(request_log)}; waiting {wait}s"
                      + (", then one retry" if attempt == 1 else ", then the next search"), file=sys.stderr)
                sleep(wait)
                waited += wait
            except Exception as e:
                entry.update(status=getattr(last_response.get("resp"), "status_code", 0), error=type(e).__name__)
                print(f"[li] {location!r} failed: {type(e).__name__}: {e}", file=sys.stderr)
                break
            finally:
                if "resp" in last_response:
                    entry["bytes"] = len(last_response["resp"].text or "")
        if found is not None:
            rows.extend(("li", r) for r in found)
            coverage[li_key(location, keywords)] = _iso_utc(started)
            done += 1
    stopped = stopped or blocks_in_a_row >= LI_MAX_BLOCKS_IN_A_ROW

    end = now()
    covered = [_epoch(coverage.get(li_key(*s))) for s in searches]
    stalest = max(((end - c) / 3600 if c else None) for c in covered) if all(covered) else None
    first_block = next((n for n, e in enumerate(request_log, 1) if e.get("blocked")), None)
    health = {
        "variant": variant,
        "searches": len(searches), "done": done, "requests": requests_made, "blocked": blocks,
        "stoppedEarly": stopped, "rows": len(rows), "capped": capped,
        "stalestHours": round(stalest, 1) if stalest is not None else None,
        "firstBlockRequest": first_block,
        "firstBlockSecs": request_log[first_block - 1]["s"] if first_block else None,
        "minutes": round((end - run_started) / 60, 1),
    }
    print(f"[li] {variant or 'injected'} client: {done} of {len(searches)} searches done, "
          f"{requests_made} requests, {blocks} block(s)"
          + (f", first at request {first_block}" if first_block else "")
          + ("; stopped early" if stopped else ""), file=sys.stderr)
    return rows, coverage, health, request_log


def run_indeed_searches(combos, debug=False, scrape_jobs=None, sleep=time.sleep):
    if scrape_jobs is None:
        from jobspy import scrape_jobs

    errors = ErrorLogCount()
    indeed_logger = logging.getLogger("jobspy.indeed")
    indeed_logger.addHandler(errors)
    rows, failed = [], 0
    capped_by_market = {}
    try:
        for i, (term, location) in enumerate(combos):
            if i:
                sleep(random.uniform(PAUSE_BETWEEN_SEARCHES_SECONDS_MIN, PAUSE_BETWEEN_SEARCHES_SECONDS_MAX))
            indeed_country = INDEED_COUNTRY.get(location)
            if not indeed_country:
                continue
            if debug:
                print(f"[scrape] searching (indeed): {term!r} @ {location!r} ({indeed_country})", file=sys.stderr)
            before = errors.count
            try:
                df = scrape_jobs(
                    site_name=["indeed"],
                    search_term=term,
                    location=location,
                    country_indeed=indeed_country,
                    results_wanted=RESULTS_WANTED_PER_SEARCH,
                    hours_old=HOURS_OLD,
                    verbose=1 if debug else 0,
                )
            except Exception as e:
                print(f"[scrape] indeed search failed ({term!r} @ {location!r}): {e}", file=sys.stderr)
                df = None
                errors.count += 1
            failed += errors.count > before
            if df is not None and len(df):
                rows.extend(("indeed", row) for row in df.to_dict(orient="records"))
                if len(df) >= RESULTS_WANTED_PER_SEARCH:
                    market = _canonical_market_name(location)
                    capped_by_market[market] = capped_by_market.get(market, 0) + 1
    finally:
        indeed_logger.removeHandler(errors)
    capped = sum(capped_by_market.values())
    print(f"[scrape] indeed: {len(combos) - failed} of {len(combos)} searches ok, {len(rows)} results", file=sys.stderr)
    if capped:
        print(f"[scrape] indeed: {capped} search(es) hit the {RESULTS_WANTED_PER_SEARCH}-result cap: "
              + ", ".join(f"{m} {n}" for m, n in sorted(capped_by_market.items(), key=lambda kv: -kv[1])), file=sys.stderr)
    return rows, {"searches": len(combos), "failed": failed, "rows": len(rows), "resultsCap": RESULTS_WANTED_PER_SEARCH,
                  "hoursOld": HOURS_OLD, "capped": capped, "cappedByMarket": capped_by_market}


def naukrigulf_row(job):
    url = str(job.get("JdURL") or "")
    if url and not url.startswith("http"):
        url = "https://www.naukrigulf.com/" + url.lstrip("/")
    try:
        posted = datetime.fromtimestamp(int(job.get("LatestPostedDate")), timezone.utc).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        posted = None
    return {"job_url": url, "company": (job.get("Company") or {}).get("Name") or "", "title": job.get("Designation") or "",
            "location": job.get("Location") or "", "date_posted": posted, "description": job.get("jobInfo") or ""}


def run_naukrigulf_searches(terms, get=None, sleep=time.sleep, now=time.time, debug=False):
    if get is None:
        import requests

        session = requests.Session()
        session.headers.update(NAUKRIGULF_HEADERS)
        get = session.get

    oldest = datetime.fromtimestamp(now() - NAUKRIGULF_DAYS_OLD * 86400, timezone.utc).strftime("%Y-%m-%d")
    combos = [(term, loc) for loc in NAUKRIGULF_LOCATIONS for term in terms]
    rows, failed, requests_made, older = [], 0, 0, 0
    errors = []
    for i, (term, location) in enumerate(combos):
        if i:
            sleep(random.uniform(PAUSE_BETWEEN_SEARCHES_SECONDS_MIN, PAUSE_BETWEEN_SEARCHES_SECONDS_MAX))
        try:
            for page in range(1, NAUKRIGULF_MAX_PAGES + 1):
                if page > 1:
                    sleep(random.uniform(PAUSE_BETWEEN_SEARCHES_SECONDS_MIN, PAUSE_BETWEEN_SEARCHES_SECONDS_MAX))
                requests_made += 1
                resp = get(NAUKRIGULF_SEARCH_URL, params={
                    "Keywords": term, "Location": location.lower(), "Limit": NAUKRIGULF_PAGE_SIZE,
                    "Offset": (page - 1) * NAUKRIGULF_PAGE_SIZE, "pageNo": page, "breadcrumb": 1,
                }, timeout=30)
                if resp.status_code != 200:
                    raise RuntimeError(f"HTTP {resp.status_code}")
                data = resp.json()
                jobs = [j.get("Job") or {} for j in data.get("Jobs") or []]
                for job in jobs:
                    row = naukrigulf_row(job)
                    if location.lower() not in row["location"].lower():
                        continue
                    if not row["date_posted"] or row["date_posted"] < oldest:
                        older += 1
                        continue
                    rows.append(("naukrigulf", row))
                if len(jobs) < NAUKRIGULF_PAGE_SIZE or page * NAUKRIGULF_PAGE_SIZE >= int(data.get("TotalJobsCount") or 0):
                    break
            if debug:
                print(f"[scrape] searched (naukrigulf): {term!r} @ {location!r}", file=sys.stderr)
        except Exception as e:
            failed += 1
            errors.append(f"{type(e).__name__}: {e}"[:120])
            print(f"[scrape] naukrigulf search failed ({term!r} @ {location!r}): {type(e).__name__}: {e}", file=sys.stderr)
    print(f"[scrape] naukrigulf: {len(combos) - failed} of {len(combos)} searches ok, {requests_made} requests, "
          f"{len(rows)} results from the last {NAUKRIGULF_DAYS_OLD} days", file=sys.stderr)
    return rows, {"searches": len(combos), "failed": failed, "requests": requests_made, "rows": len(rows),
                  "daysOld": NAUKRIGULF_DAYS_OLD, "where": list(NAUKRIGULF_LOCATIONS), "lastError": errors[-1] if errors else None}


@contextmanager
def snapshot_lock(path=OUTPUT_PATH):
    with open(f"{path}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def merge_rows_into(existing, rows, debug=False, counts=None):
    index = build_index(COMPANIES, ALIASES)
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    fresh_roles, fresh_open_market_roles = build_fresh_roles(rows, index, today_iso, debug=debug, markets=SEARCHED_MARKETS)
    merge_stats = {}
    snapshot = merge_and_prune(existing, fresh_roles, today_iso, fresh_open_market_roles=fresh_open_market_roles,
                               debug=debug, keep_sources=BOARD_SOURCES, seen_urls=result_urls(rows),
                               stats_out=merge_stats, markets=SEARCHED_MARKETS)
    if counts is not None:
        counts.update(found=len(rows), relevant=len(fresh_roles) + len(fresh_open_market_roles), new=merge_stats.get("added", 0))
    for key, value in existing.items():
        snapshot.setdefault(key, value)
    for key, value in (existing.get("openMarket") or {}).items():
        snapshot["openMarket"].setdefault(key, value)
    return snapshot


def market_fields():
    return {
        "searchedMarkets": list(SEARCHED_MARKETS),
        "boardMarkets": {k: list(v) for k, v in BOARD_MARKETS.items()},
        "searchTerms": list(SEARCH_TERMS),
    }


def trickle_round_hours():
    return round(len(li_searches()) * sum(TRICKLE_PACE_MINUTES) / 2 / 60)


def trickle_settings():
    return {"paceMinutes": list(TRICKLE_PACE_MINUTES), "pauseMinutes": TRICKLE_PAUSE_MINUTES,
            "searches": len(li_searches()), "roundHours": trickle_round_hours(), "resetHours": TRICKLE_RESET_HOURS, "resetAtMidnight": True,
            "priority": TRICKLE_PRIORITY_MARKET, "priorityMaxHours": TRICKLE_PRIORITY_MAX_HOURS,
            "groups": [[p.strip('"') for p in g.split(" OR ")] for g in li_keyword_groups()]}


def run_indeed_all(every_hours, debug=False, scrape=None, naukrigulf=None):
    combos = all_combos()
    print(f"[scrape] Indeed: all {len(LOCATIONS)} markets ({', '.join(LOCATIONS)}) x {len(SEARCH_TERMS)} terms = "
          f"{len(combos)} searches; Naukrigulf: {len(SEARCH_TERMS)} terms in {', '.join(NAUKRIGULF_LOCATIONS)}. "
          f"LinkedIn runs separately, one search at a time.")
    checked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    indeed_rows, indeed_health = (scrape or run_indeed_searches)(combos, debug=debug)
    ng_rows, ng_health = (naukrigulf or run_naukrigulf_searches)(SEARCH_TERMS, debug=debug)
    print(f"[scrape] {len(indeed_rows)} raw Indeed results, {len(ng_rows)} raw Naukrigulf results this run")
    with snapshot_lock():
        existing = load_snapshot(OUTPUT_PATH)
        indeed_counts, ng_counts = {}, {}
        snapshot = merge_rows_into(existing, indeed_rows, debug=debug, counts=indeed_counts)
        snapshot = merge_rows_into(snapshot, ng_rows, debug=debug, counts=ng_counts)
        indeed_health.update(relevant=indeed_counts["relevant"], new=indeed_counts["new"])
        ng_health.update(relevant=ng_counts["relevant"], new=ng_counts["new"])
        om = snapshot["openMarket"]
        for key in ("fullCycleHours", "prioritySweepHours", "priorityMarkets", "unsearchedMarkets"):
            om.pop(key, None)
        snapshot.pop("indeedRotation", None)
        om.update(market_fields())
        om.update({
            "runEveryHours": every_hours,
            "indeedFullSweep": True,
            "liTrickle": trickle_settings(),
            "liEveryHours": trickle_round_hours(),
        })
        health = dict(om.get("sourceHealth") or {})
        health.update({"checkedAt": checked_at, "indeed": indeed_health, "naukrigulf": ng_health})
        om["sourceHealth"] = health
        if debug:
            print(f"[debug] {len(om['roles'])} open-market roles — not written (--debug mode)", file=sys.stderr)
            return snapshot
        write_snapshot(OUTPUT_PATH, snapshot)
    print(f"[scrape] Indeed this run: {indeed_counts['found']} found, {indeed_counts['relevant']} relevant, {indeed_counts['new']} new to the list")
    print(f"[scrape] Naukrigulf this run: {ng_counts['found']} found, {ng_counts['relevant']} relevant, {ng_counts['new']} new to the list")
    print(f"[scrape] wrote {OUTPUT_PATH}: {len(snapshot['openMarket']['roles'])} open-market roles")
    return snapshot


def load_trickle_state(path):
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_trickle_state(path, state):
    tmp = f"{path}.tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, path)


def is_priority_key(key):
    return key.startswith(f"{TRICKLE_PRIORITY_MARKET}|")


def trickle_round(keys, coverage):
    first = [k for k in keys if is_priority_key(k)]
    rest = [k for k in keys if not is_priority_key(k)]
    return first + sorted(rest, key=lambda k: _epoch(coverage.get(k)) or 0)


def pick_trickle_search(searches, state, coverage, now_epoch):
    keys = [li_key(*s) for s in searches]
    log = state.get("log") or []
    last = log[-1] if log else {}
    last_at = _epoch(last.get("at"))
    new_day = bool(last_at) and datetime.fromtimestamp(last_at).date() != datetime.fromtimestamp(now_epoch).date()
    restarted = not last_at or new_day or now_epoch - last_at >= TRICKLE_RESET_HOURS * 3600 or last.get("key") not in keys
    queue = [] if restarted else list(dict.fromkeys(k for k in state.get("queue") or [] if k in keys))
    if not queue:
        queue = trickle_round(keys, coverage)
    stale = [k for k in keys if is_priority_key(k)
             and now_epoch - (_epoch(coverage.get(k)) or 0) >= TRICKLE_PRIORITY_MAX_HOURS * 3600]
    queue = stale + [k for k in queue if k not in stale]
    return searches[keys.index(queue[0])], restarted, queue


def requeue_after(queue, status):
    key, rest = queue[0], queue[1:]
    if status == "ok":
        return rest
    return queue if is_priority_key(key) else rest + [key]


def carried_over_since(location, coverage, now_epoch):
    recent = [e for k, v in coverage.items() if k.startswith(f"{location}|")
              for e in [_epoch(v)] if e and now_epoch - e <= TRICKLE_CARRY_OVER_HOURS * 3600]
    return min(recent) if recent else None


def trickle_health(state, coverage, searches, now_epoch):
    log = state.get("log") or []
    ok12 = {f"{e['loc']}|{e['g']}" for e in log if e.get("status") == "ok" and (_epoch(e.get("at")) or 0) > now_epoch - 12 * 3600}
    midnight = datetime.fromtimestamp(now_epoch).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    refused = sum(1 for e in log if e.get("status") == "refused" and (_epoch(e.get("at")) or 0) >= midnight)
    from li_guest import PAGE_MAX_CARDS

    full_today = sum(1 for e in log if e.get("status") == "ok" and (e.get("cards") or 0) >= PAGE_MAX_CARDS
                     and (_epoch(e.get("at")) or 0) >= midnight)
    covered = [_epoch(coverage.get(li_key(*s))) for s in searches]
    stalest = max((now_epoch - c) / 3600 for c in covered) if all(covered) else None
    last = log[-1] if log else {}
    return {
        "mode": "trickle", "searches": len(searches), "done12h": len(ok12), "refusedToday": refused,
        "lastAt": last.get("at"), "lastMarket": last.get("loc"), "lastStatus": last.get("status"), "lastCards": last.get("cards"),
        "lastRelevant": last.get("relevant"), "lastNew": last.get("new"),
        "pausedUntil": state.get("pausedUntil"), "nextAt": state.get("nextAt"),
        "fullPagesToday": full_today,
        "stalestHours": round(stalest, 1) if stalest is not None else None,
        "stoppedEarly": False,
    }


def run_li_trickle_step(force=False, state_path=TRICKLE_STATE_PATH, get=None, now=time.time, rand=random):
    from li_guest import VARIANTS, Blocked, open_session, search

    t = now()
    state = load_trickle_state(state_path)
    paused_until = _epoch(state.get("pausedUntil"))
    if paused_until and t < paused_until:
        print(f"[li-trickle] LinkedIn refused a recent search; paused until {state['pausedUntil']}")
        return "paused"
    next_at = _epoch(state.get("nextAt"))
    if not force and next_at and t < next_at:
        print(f"[li-trickle] next search due {state['nextAt']}")
        return "not due"

    searches = li_searches()
    groups = sorted({kw for _, kw in searches}, key=[kw for _, kw in searches].index)
    existing = load_snapshot(OUTPUT_PATH)
    all_coverage = existing.get("liCoverage") or {}
    coverage = {k: v for k, v in all_coverage.items() if k in {li_key(*s) for s in searches}}
    (location, keywords), restarted, queue = pick_trickle_search(searches, state, coverage, t)
    last = _epoch(coverage.get(li_key(location, keywords))) or carried_over_since(location, all_coverage, t)
    window = (LI_FIRST_WINDOW_SECONDS if last is None
              else min(max(t - last + LI_WINDOW_MARGIN_SECONDS, LI_MIN_WINDOW_SECONDS), LI_MAX_WINDOW_SECONDS))
    variant = None
    if get is None:
        variant = rand.choice(VARIANTS)
        get = open_session(variant)
    entry = {"at": _iso_utc(t), "key": li_key(location, keywords), "loc": location, "g": groups.index(keywords),
             "windowH": round(window / 3600, 1), "variant": variant}
    if restarted:
        entry["restart"] = True
    rows = []
    try:
        found, _ = search(get, keywords, location, window)
        rows = [("li", r) for r in found]
        entry.update(status="ok", cards=len(found))
    except Blocked as b:
        entry.update(status="refused", http=b.status)
    except Exception as e:
        entry.update(status="error", error=f"{type(e).__name__}: {e}"[:200])

    if entry["status"] == "ok":
        state["pausedUntil"] = None
        state["nextAt"] = _iso_utc(t + rand.uniform(*TRICKLE_PACE_MINUTES) * 60)
    elif entry["status"] == "refused":
        state["pausedUntil"] = _iso_utc(t + TRICKLE_PAUSE_MINUTES * 60)
        state["nextAt"] = state["pausedUntil"]
    else:
        state["nextAt"] = _iso_utc(t + rand.uniform(*TRICKLE_PACE_MINUTES) * 60)
    state.pop("round", None)
    state["queue"] = requeue_after(queue, entry["status"])
    state["lastAt"] = entry["at"]
    state["log"] = ((state.get("log") or []) + [entry])[-TRICKLE_LOG_KEEP:]

    with snapshot_lock():
        snapshot = load_snapshot(OUTPUT_PATH)
        if rows:
            counts = {}
            snapshot = merge_rows_into(snapshot, rows, counts=counts)
            entry.update(relevant=counts["relevant"], new=counts["new"])
        elif entry["status"] == "ok":
            entry.update(relevant=0, new=0)
        snapshot.setdefault("openMarket", {"roles": []})
        cov = dict(snapshot.get("liCoverage") or {})
        if entry["status"] == "ok":
            cov[li_key(location, keywords)] = entry["at"]
        snapshot["liCoverage"] = cov
        om = snapshot["openMarket"]
        om.update(market_fields())
        om.update({"liTrickle": trickle_settings(), "liEveryHours": trickle_round_hours()})
        health = dict(om.get("sourceHealth") or {})
        health["li"] = trickle_health(state, cov, searches, t)
        om["sourceHealth"] = health
        write_snapshot(OUTPUT_PATH, snapshot)
    save_trickle_state(state_path, state)

    if restarted:
        print(f"[li-trickle] new day, or no search for {TRICKLE_RESET_HOURS} h or more, or the searches changed: "
              f"starting again with {TRICKLE_PRIORITY_MARKET}, then the longest waiting")
    where = f"{location} (keyword group {entry['g'] + 1} of {len(groups)})"
    if entry["status"] == "ok":
        print(f"[li-trickle] {where}: {entry['cards']} found, {entry['relevant']} relevant, {entry['new']} new to the list "
              f"(looked back {entry['windowH']} h{', via ' + variant if variant else ''}); next search {state['nextAt']}")
    elif entry["status"] == "refused":
        print(f"[li-trickle] {where}: LinkedIn refused (HTTP {entry.get('http')}{', via ' + variant if variant else ''}); "
              f"pausing LinkedIn until {state['pausedUntil']}")
    else:
        print(f"[li-trickle] {where}: failed ({entry['error']}); next search {state['nextAt']}")
    return entry["status"]


def main():
    debug = "--debug" in sys.argv
    if "--li-one" in sys.argv:
        run_li_trickle_step(force="--force" in sys.argv)
        return
    if "--indeed-all" in sys.argv:
        every = float(sys.argv[sys.argv.index("--every-hours") + 1]) if "--every-hours" in sys.argv else 3
        run_indeed_all(every + 0 if every % 1 else int(every), debug=debug)
        return
    existing = load_snapshot(OUTPUT_PATH)
    combos_this_run = all_combos()
    print(f"[scrape] LI: {len(li_searches())} searches ({len(LOCATIONS)} markets x keyword groups), every run. "
          f"Indeed: all {len(combos_this_run)} searches ({len(SEARCH_TERMS)} terms x {len(LOCATIONS)} markets: "
          f"{', '.join(LOCATIONS)}), every run. Naukrigulf: {len(SEARCH_TERMS)} terms in {', '.join(NAUKRIGULF_LOCATIONS)}, every run; LI up to {LI_MAX_REQUESTS_PER_RUN} requests")

    index = build_index(COMPANIES, ALIASES)
    checked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with ThreadPoolExecutor(max_workers=1) as pool:
        li_job = pool.submit(run_li, existing.get("liCoverage"))
        indeed_rows, indeed_health = run_indeed_searches(combos_this_run, debug=debug)
        ng_rows, ng_health = run_naukrigulf_searches(SEARCH_TERMS, debug=debug)
        li_rows, coverage, li_health, li_log = li_job.result()
    rows = li_rows + indeed_rows + ng_rows
    print(f"[scrape] {len(rows)} raw results this run ({len(li_rows)} li, {len(indeed_rows)} indeed, {len(ng_rows)} naukrigulf)")

    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    fresh_roles, fresh_open_market_roles = build_fresh_roles(rows, index, today_iso, debug=debug, markets=SEARCHED_MARKETS)
    snapshot = merge_and_prune(existing, fresh_roles, today_iso, fresh_open_market_roles=fresh_open_market_roles,
                               debug=debug, keep_sources=BOARD_SOURCES, seen_urls=result_urls(rows),
                               markets=SEARCHED_MARKETS)
    snapshot["liCoverage"] = coverage
    snapshot["liLastRun"] = li_log
    history = existing.get("liHistory") if isinstance(existing.get("liHistory"), list) else []
    snapshot["liHistory"] = (history + [{"at": checked_at, **li_health}])[-LI_HISTORY_RUNS:]
    run_gap = observed_run_gap_hours(snapshot["liHistory"])

    snapshot["openMarket"].update(market_fields())
    snapshot["openMarket"].update({
        "runEveryHours": round(run_gap, 1),
        "liEveryHours": round(math.ceil(li_health["searches"] / LI_MAX_REQUESTS_PER_RUN) * run_gap),
        "sourceHealth": {
            "checkedAt": checked_at,
            "li": li_health,
            "indeed": indeed_health,
            "naukrigulf": ng_health,
        },
    })

    open_market_count = len(snapshot["openMarket"]["roles"])
    if debug:
        print(f"\n[debug] {len(snapshot['companies'])} companies, "
              f"{sum(len(c['roles']) for c in snapshot['companies'].values())} roles total, "
              f"{open_market_count} open-market roles (all searched markets) — "
              f"not written to {OUTPUT_PATH} (--debug mode)", file=sys.stderr)
        return

    with snapshot_lock():
        write_snapshot(OUTPUT_PATH, snapshot)
    total_roles = sum(len(c["roles"]) for c in snapshot["companies"].values())
    print(
        f"[scrape] wrote {OUTPUT_PATH}: {len(snapshot['companies'])} companies, {total_roles} roles, "
        f"{open_market_count} open-market roles"
    )


if __name__ == "__main__":
    main()
