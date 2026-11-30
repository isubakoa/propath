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
from scrape import PRIORITY_LOCATIONS, LOCATIONS, SEARCH_TERMS, li_key, li_searches, run_indeed_all, run_li_trickle_step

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
priority_keys = [li_key(*s) for s in searches if s[0] in PRIORITY_LOCATIONS]
T0 = 1_800_000_000

print("-- order: priority markets first, then the rest --")
picked = []
t = T0
for _ in range(len(searches)):
    check_status = step(t)
    picked.append(calls[-1][0])
    t += 15 * 60
check("every search ran once in the round", len(set(zip(picked, [c[1] for c in calls]))), len(searches))
check("the first searches are all priority markets", set(picked[:len(priority_keys)]), set(PRIORITY_LOCATIONS))
check("then the other markets", set(picked[len(priority_keys):]), set(LOCATIONS) - set(PRIORITY_LOCATIONS))
check("coverage recorded for every search", len(snap()["liCoverage"]), len(searches))
check("existing keys kept (liHistory)", snap().get("liHistory"), [{"at": "x"}])
check("Indeed health kept", snap()["openMarket"]["sourceHealth"]["indeed"], {"searches": 340})
check("trickle health written", snap()["openMarket"]["sourceHealth"]["li"]["mode"], "trickle")
check("trickle settings written", snap()["openMarket"]["liTrickle"]["searches"], len(searches))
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

print("-- after the Mac has been off, priority markets go first again --")
t3 = t2 + 3600 + 1 + 10 * 3600
step(t3)
check("first search after a long gap is a priority market", calls[-1][0] in PRIORITY_LOCATIONS, True)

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
check("priority markets searched first", {loc for _, loc in seen[:len(PRIORITY_LOCATIONS) * len(SEARCH_TERMS)]}, set(PRIORITY_LOCATIONS))
check("LinkedIn coverage kept", after["liCoverage"], before["liCoverage"])
check("LinkedIn health kept", after["openMarket"]["sourceHealth"]["li"], before["openMarket"]["sourceHealth"]["li"])
check("Indeed health replaced", after["openMarket"]["sourceHealth"]["indeed"]["searches"], len(seen))
check("Indeed health counts relevant and new", "new" in after["openMarket"]["sourceHealth"]["indeed"], True)
check("full-sweep flag set", after["openMarket"]["indeedFullSweep"], True)
check("run gap recorded", after["openMarket"]["runEveryHours"], 3)
check("rotation fields dropped", "fullCycleHours" in after["openMarket"], False)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'ALL OK' if not failures else f'{failures} FAILURE(S)'}")
raise SystemExit(1 if failures else 0)
