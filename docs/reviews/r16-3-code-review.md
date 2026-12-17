# r16 review, round 3: fresh independent code review (17 Dec 2026)

Reviewed `main..r16-exception` at 2bce7bc. All tests passed before the fixes.

| # | Severity | Finding | Fix |
|---|---|---|---|
| 1 | major | A dead or stuck RH sensor during a humid spell kept the 10-min check-ins going for ever (~144 Wi-Fi joins a day) | Check-ins only on a valid, non-stuck RH reading; test (scenario 16) |
| 2 | major | Humid check-ins had no time limit; a winter bathroom can stay humid for days | 10 min for the first hour, then 30 min (hourly on a low battery); settings `humid_fast_max_min`, `humid_slow_minutes`; tests (scenarios 6, 15) |
| 3 | minor | `clock_fixed` got a lower id than the `event_update` published before it | Its id is reserved last; spec: ids rise in publish order; test (scenario 17) |
| 4 | minor | A lost state file restarted ids at 1, so HA would drop events for months | Ids start from the clock (minutes × 10) when there is no saved count |
| 5 | minor | The spec's "longest normal silence" was wrong | Spec: about 6 h 35 min; 8 h expiry still covers it |
| 6 | minor | A failed event upload left a stale heartbeat retry time | A failed event upload clears it (its own back-off retries); a failed heartbeat sets it |
| 7 | minor | The 10-event outage buffer drops the oldest silently | Documented in the spec; a drop counter is deferred |
| 8 | minor | The spec said Wi-Fi is "up anyway" at the update check; it rejoins | Spec wording fixed |
| 9 | minor | `humid`/`mould_risk` missing from the payload if the rules crash | Defaulted to false first |
| 10 | info | Sample `trigger` text | No change |

Home Assistant notes passed on: watch for any message on the retained topic (not `reason:
"heartbeat"`); treat a missing `age_s` as unknown; use 8 h everywhere.
