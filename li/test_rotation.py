from datetime import datetime, timedelta, timezone

import match

match.use_default_role_settings()
from match import normalize_employer_name, role_identity
from roles import EXPIRY_DAYS, merge_and_prune
from roles import SEARCHED_MARKETS
from scrape import (
    BOARD_MARKETS, all_combos, SEARCH_TERMS, LOCATIONS, SCHEDULE_INTERVAL_HOURS, observed_run_gap_hours,
)

failures = 0


def check(label, actual, expected):
    global failures
    ok = actual == expected
    failures += 0 if ok else 1
    print(f"  {'OK ' if ok else 'FAIL'}  {label}")
    if not ok:
        print(f"    actual:   {actual!r}\n    expected: {expected!r}")


def days_ago(n):
    return (datetime.now(timezone.utc) - timedelta(days=n)).strftime("%Y-%m-%d")


def fresh_entry(key, title, location, role):
    return {role_identity(key, title, location): (key, role)}


print("-- combo coverage --")
combos = all_combos()
check("total combo count", len(combos), len(SEARCH_TERMS) * len(LOCATIONS))
check("no duplicate combos", len(set(combos)), len(combos))

check("LI and IN search the 4 markets", [l.split(",")[-1].strip() for l in LOCATIONS], ["Singapore", "Netherlands", "United Kingdom", "Germany"])
check("job board markets, in order: the 4, then the UAE (Naukrigulf, Dubai)", SEARCHED_MARKETS, ["Singapore", "Netherlands", "United Kingdom", "Germany", "United Arab Emirates"])
check("markets per board", BOARD_MARKETS, {"li": SEARCHED_MARKETS[:4], "indeed": SEARCHED_MARKETS[:4], "naukrigulf": ["United Arab Emirates"]})

print("-- observed_run_gap_hours --")
def hist(*hours_apart):
    t = datetime(2026, 11, 1, tzinfo=timezone.utc); out = [{"at": t.strftime("%Y-%m-%dT%H:%M:%SZ")}]
    for h in hours_apart:
        t += timedelta(hours=h); out.append({"at": t.strftime("%Y-%m-%dT%H:%M:%SZ")})
    return out
check("median of the gaps", observed_run_gap_hours(hist(4, 6, 9)), 6)
check("even count: mean of the middle two", observed_run_gap_hours(hist(4, 5, 7, 9)), 6)
check("fewer than 3 gaps: the schedule", observed_run_gap_hours(hist(6, 6)), float(SCHEDULE_INTERVAL_HOURS))
check("bad timestamps skipped", observed_run_gap_hours(hist(5, 6, 7) + [{"at": "nope"}, {}]), 6)

print("-- merge_and_prune --")
today = days_ago(0)

existing = {"companies": {}}
fresh = fresh_entry("acme", "Director of Product Design", "Singapore", {
    "title": "Director of Product Design", "location": "Singapore", "url": "https://li.com/jobs/1",
    "postedDate": today, "source": "li", "lastSeenAt": today,
})
snap = merge_and_prune(existing, fresh, today)
check("Case 1: role present", len(snap["companies"].get("acme", {}).get("roles", [])), 1)

existing = {"companies": {"acme": {"roles": [
    {"title": "Head of Design", "location": "London", "url": "https://li.com/jobs/OLD",
     "postedDate": days_ago(3), "source": "li", "lastSeenAt": days_ago(3)},
]}}}
fresh = {}
snap = merge_and_prune(existing, fresh, today)
check("Case 2: untouched-this-run role carried over", len(snap["companies"]["acme"]["roles"]), 1)
check("Case 2: lastSeenAt unchanged (not falsely refreshed)", snap["companies"]["acme"]["roles"][0]["lastSeenAt"], days_ago(3))

existing = {"companies": {"acme": {"roles": [
    {"title": "Head of Design", "location": "London", "url": "https://li.com/jobs/STALE",
     "postedDate": days_ago(EXPIRY_DAYS + 1), "source": "li", "lastSeenAt": days_ago(EXPIRY_DAYS + 1)},
]}}}
snap = merge_and_prune(existing, {}, today)
check("Case 3: expired role pruned", snap["companies"].get("acme", {}).get("roles", []), [])

existing = {"companies": {"acme": {"roles": [
    {"title": "Head of Design", "location": "London", "url": "https://li.com/jobs/FRESHISH",
     "postedDate": days_ago(EXPIRY_DAYS - 1), "source": "li", "lastSeenAt": days_ago(EXPIRY_DAYS - 1)},
]}}}
snap = merge_and_prune(existing, {}, today)
check("Case 4: not-yet-expired role survives", len(snap["companies"]["acme"]["roles"]), 1)

existing = {"companies": {"acme": {"roles": [
    {"title": "Head of Design", "location": "London", "url": "https://li.com/jobs/REFRESH",
     "postedDate": days_ago(10), "source": "li", "lastSeenAt": days_ago(10)},
]}}}
fresh = fresh_entry("acme", "Head of Design", "London", {
    "title": "Head of Design", "location": "London", "url": "https://li.com/jobs/REFRESH",
    "postedDate": days_ago(10), "source": "li", "lastSeenAt": today,
})
snap = merge_and_prune(existing, fresh, today)
check("Case 5: re-found role's lastSeenAt refreshed", len(snap["companies"]["acme"]["roles"]), 1)
check("Case 5: re-found role's lastSeenAt refreshed (value)", snap["companies"]["acme"]["roles"][0]["lastSeenAt"], today)

existing = {"companies": {
    "acme": {"roles": [{"title": "X", "location": "L", "url": "https://x.com/1", "postedDate": today, "source": "li", "lastSeenAt": days_ago(2)}]},
    "beta": {"roles": [{"title": "Y", "location": "L", "url": "https://x.com/2", "postedDate": today, "source": "li", "lastSeenAt": days_ago(EXPIRY_DAYS + 5)}]},
}}
fresh = fresh_entry("gamma", "Z", "L", {"title": "Z", "location": "L", "url": "https://x.com/3", "postedDate": today, "source": "li", "lastSeenAt": today})
snap = merge_and_prune(existing, fresh, today)
check("Case 6: acme carried over", "acme" in snap["companies"], True)
check("Case 6: beta expired away entirely", "beta" in snap["companies"], False)
check("Case 6: gamma added fresh", "gamma" in snap["companies"], True)

print("-- merge_and_prune: openMarket branch (Phase 2.5) --")
existing = {"companies": {}, "openMarket": {"roles": [
    {"employer": "Example Fintech", "market": "Singapore", "title": "Director of Product Design",
     "location": "Singapore", "url": "https://li.com/jobs/OM1", "postedDate": days_ago(10),
     "source": "li", "sources": ["li"], "lastSeenAt": days_ago(10)},
]}}
fresh_om = fresh_entry(normalize_employer_name("Example Fintech"), "Director of Product Design", "Singapore", {
    "employer": "Example Fintech", "market": "Singapore", "title": "Director of Product Design",
    "location": "Singapore", "url": "https://li.com/jobs/OM1", "postedDate": days_ago(10),
    "source": "li", "sources": ["li"], "lastSeenAt": today,
})
snap = merge_and_prune(existing, {}, today, fresh_open_market_roles=fresh_om)
check("Case 7: open-market role count unchanged (matched, not duplicated)", len(snap["openMarket"]["roles"]), 1)
check("Case 7: open-market role's lastSeenAt refreshed", snap["openMarket"]["roles"][0]["lastSeenAt"], today)

print("-- merge_and_prune: open market keeps only its markets (1 Dec 2026) --")
existing = {"companies": {}, "openMarket": {"roles": [
    {"employer": "Aussie Bank", "market": "Australia", "title": "Head of Design", "location": "Sydney, Australia",
     "url": "https://li.com/jobs/AU1", "postedDate": days_ago(2), "source": "li", "sources": ["li"], "lastSeenAt": days_ago(2)},
    {"employer": "Dutch Bank", "market": "Netherlands", "title": "Head of Design", "location": "Amsterdam, Netherlands",
     "url": "https://li.com/jobs/NL1", "postedDate": days_ago(2), "source": "li", "sources": ["li"], "lastSeenAt": days_ago(2)},
]}}
snap = merge_and_prune(existing, {}, today, markets=SEARCHED_MARKETS)
check("Case 8: roles outside the 5 markets dropped, the rest kept", [r["market"] for r in snap["openMarket"]["roles"]], ["Netherlands"])
snap = merge_and_prune(existing, {}, today)
check("Case 8: without a market list (talent hubs) both kept", len(snap["openMarket"]["roles"]), 2)

print(f"\n{'ALL PASSED' if failures == 0 else f'{failures} FAILED'}")
if failures:
    raise SystemExit(1)
