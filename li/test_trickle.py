import json
import os
import shutil
import tempfile
from pathlib import Path

TMP = tempfile.mkdtemp()
shutil.copy(Path(__file__).resolve().parent.parent / "data" / "companies.json", TMP)
os.environ["PP_DATA_DIR"] = TMP

import li_guest
import scrape
from scrape import LOCATIONS, SEARCH_TERMS, li_key, li_searches, run_indeed_all, run_li_trickle_step

failures = 0


def check(label, actual, expected):
    global failures
    ok = actual == expected
    failures += 0 if ok else 1
    print(f"  {'OK ' if ok else 'FAIL'}  {label}")
    if not ok:
        print(f"    actual:   {actual!r}\n    expected: {expected!r}")


class FixedRandom:
    def choice(self, seq):
        return seq[0]

    def uniform(self, a, b):
        return a


STATE = os.path.join(TMP, "li-trickle.json")
SNAP = scrape.OUTPUT_PATH
calls = []
replies = []


def fake_search(get, keywords, location, window, referer=None):
    calls.append((location, keywords))
    reply = replies.pop(0) if replies else "ok"
    if reply == "refused":
        raise li_guest.Blocked(429)
    if reply == "error":
        raise RuntimeError("HTTP 500")
    return [{"job_url": f"https://li.test/{len(calls)}", "company": "Some Startup BV",
             "title": "Senior Product Designer", "location": location}], False


li_guest.search = fake_search


def step(t, force=False):
    return run_li_trickle_step(force=force, state_path=STATE, get=lambda *a, **k: None, now=lambda: t, rand=FixedRandom())


def state():
    return json.load(open(STATE))


def snap():
    return json.load(open(SNAP))


with open(SNAP, "w") as f:
    json.dump({"companies": {}, "openMarket": {"roles": [], "sourceHealth": {"checkedAt": "2026-11-30T10:00:00Z", "indeed": {"searches": 340}}},
               "liHistory": [{"at": "x"}]}, f)

searches = li_searches()
T0 = 1_800_000_000

print("-- order: every search once per round --")
picked = []
t = T0
for _ in range(len(searches)):
    check_status = step(t)
    picked.append(calls[-1][0])
    t += 15 * 60
check("every search ran once in the round", len(set(zip(picked, [c[1] for c in calls]))), len(searches))
check("only the open-market markets are searched", set(picked), set(LOCATIONS))
check("coverage recorded for every search", len(snap()["liCoverage"]), len(searches))
check("existing keys kept (liHistory)", snap().get("liHistory"), [{"at": "x"}])
check("Indeed health kept", snap()["openMarket"]["sourceHealth"]["indeed"], {"searches": 340})
check("trickle health written", snap()["openMarket"]["sourceHealth"]["li"]["mode"], "trickle")
check("trickle settings written", snap()["openMarket"]["liTrickle"]["searches"], len(searches))
check("settings carry the order and the title groups", (snap()["openMarket"]["liTrickle"]["order"], snap()["openMarket"]["liTrickle"]["groups"][0][0],
      snap()["openMarket"]["liTrickle"]["groups"][-1][-1], snap()["openMarket"]["liTrickle"]["resetHours"]),
      (LOCATIONS, "senior product designer", "principal product manager", 3))
check("settings say the order restarts at midnight", snap()["openMarket"]["liTrickle"]["resetAtMidnight"], True)
check("roles merged into the open market", len(snap()["openMarket"]["roles"]) > 0, True)
first = state()["log"][0]
check("each search records found / relevant / new", (first["cards"], first["relevant"] <= first["cards"], "new" in first), (1, True, True))
check("health carries the last search's relevant and new counts", "lastNew" in snap()["openMarket"]["sourceHealth"]["li"], True)

print("-- pacing --")
n = len(calls)
check("not due before the pace gap", step(t - 15 * 60 + 60), "not due")
check("no search made", len(calls), n)
check("Run now (force) searches straight away", step(t - 15 * 60 + 120, force=True), "ok")

print("-- refusal pauses LinkedIn for an hour --")
replies.append("refused")
t2 = t + 3600
check("refused", step(t2, force=True), "refused")
check("paused until +60 min", state()["pausedUntil"], scrape._iso_utc(t2 + 3600))
n = len(calls)
check("Run now doesn't override the pause", step(t2 + 600, force=True), "paused")
check("no search made while paused", len(calls), n)
check("refusal counted in health", snap()["openMarket"]["sourceHealth"]["li"]["refusedToday"] >= 1, True)
check("searches again after the pause", step(t2 + 3600 + 1), "ok")

print("-- fixed order: design groups for every market first, then the next group --")
from scrape import pick_trickle_search, carried_over_since
check("order is group by group, markets in order", [(loc, kw == searches[0][1]) for loc, kw in searches],
      [(loc, True) for loc in LOCATIONS] + [(loc, False) for loc in LOCATIONS] * (len(searches) // len(LOCATIONS) - 1))
check("round order follows the list", [c[0] for c in calls[:len(searches)]], [s[0] for s in searches])
k = [li_key(*s) for s in searches]
iso = scrape._iso_utc
check("after a success: the next one", pick_trickle_search(searches, {"log": [{"key": k[2], "status": "ok", "at": iso(T0 - 600)}]}, T0),
      (searches[3], False))
check("after a refusal: the same one again", pick_trickle_search(searches, {"log": [{"key": k[2], "status": "refused", "at": iso(T0 - 3600)}]}, T0),
      (searches[2], False))
check("after the last one: back to the first", pick_trickle_search(searches, {"log": [{"key": k[-1], "status": "ok", "at": iso(T0 - 600)}]}, T0),
      (searches[0], False))
check("3 h or more without a search: start again from the top",
      pick_trickle_search(searches, {"log": [{"key": k[4], "status": "ok", "at": iso(T0 - 3 * 3600)}]}, T0), (searches[0], True))
check("searches changed (unknown key): start from the top",
      pick_trickle_search(searches, {"log": [{"key": "Singapore|old", "status": "ok", "at": iso(T0 - 600)}]}, T0), (searches[0], True))
check("no history: start from the top", pick_trickle_search(searches, {}, T0), (searches[0], True))
from datetime import datetime, timedelta
midnight = datetime.fromtimestamp(T0).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
before, after = (midnight - timedelta(minutes=10)).timestamp(), (midnight + timedelta(minutes=10)).timestamp()
check("first search after midnight: start from the top",
      pick_trickle_search(searches, {"log": [{"key": k[4], "status": "ok", "at": iso(before)}]}, after), (searches[0], True))
check("same day, 20 min later: carry on",
      pick_trickle_search(searches, {"log": [{"key": k[4], "status": "ok", "at": iso(before - 1200)}]}, before), (searches[5], False))
cov = {"Germany|old group 1": iso(T0 - 20 * 3600), "Germany|old group 2": iso(T0 - 5 * 3600),
       "Germany|ancient": iso(T0 - 50 * 3600), "Singapore|x": iso(T0 - 2 * 3600)}
check("a new search looks back to the market's oldest search in the last day", carried_over_since("Germany", cov, T0), T0 - 20 * 3600)
check("nothing recent for the market: none", carried_over_since("Netherlands", cov, T0), None)
t3 = t2 + 3600 + 1 + 10 * 3600
step(t3)
check("each search records its key", "key" in state()["log"][-1], True)
check("a long gap is marked as a restart from the top", (state()["log"][-1].get("restart"), state()["log"][-1]["key"]), (True, k[0]))
check("full pages today counted", "fullPagesToday" in snap()["openMarket"]["sourceHealth"]["li"], True)

print("-- errors don't pause --")
replies.append("error")
check("error", step(t3 + 30 * 60), "error")
check("no pause after an error", state()["pausedUntil"], None)

print("-- Indeed full sweep keeps LinkedIn data --")
seen = []


def fake_indeed(combos, debug=False):
    seen.extend(combos)
    return [("indeed", {"job_url": "https://in.test/1", "company": "Another Startup GmbH",
                        "title": "Senior Product Manager", "location": "Berlin, Germany"})], \
        {"searches": len(combos), "failed": 0, "rows": 1, "resultsCap": 20, "capped": 0, "cappedByMarket": {}}


before = snap()
run_indeed_all(3, scrape=fake_indeed)
after = snap()
check("all markets x all terms", len(seen), len(LOCATIONS) * len(SEARCH_TERMS))
check("only the open-market markets", {loc for _, loc in seen}, set(LOCATIONS))
check("LinkedIn coverage kept", after["liCoverage"], before["liCoverage"])
check("LinkedIn health kept", after["openMarket"]["sourceHealth"]["li"], before["openMarket"]["sourceHealth"]["li"])
check("Indeed health replaced", after["openMarket"]["sourceHealth"]["indeed"]["searches"], len(seen))
check("Indeed health counts relevant and new", "new" in after["openMarket"]["sourceHealth"]["indeed"], True)
check("IN sweep summary written for Runs", json.load(open(os.path.join(TMP, "li-sweep.json")))["searches"], len(seen))
check("full-sweep flag set", after["openMarket"]["indeedFullSweep"], True)
check("run gap recorded", after["openMarket"]["runEveryHours"], 3)
check("rotation fields dropped", "fullCycleHours" in after["openMarket"] or "priorityMarkets" in after["openMarket"], False)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'ALL OK' if not failures else f'{failures} FAILURE(S)'}")
raise SystemExit(1 if failures else 0)
