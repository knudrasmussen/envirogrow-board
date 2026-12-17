# r16 review, round 2: the owner's two independent reviews, checked against the code (17 Dec 2026)

| # | Severity | Finding | Fix |
|---|---|---|---|
| 1 | major | Events were QoS 0 and not retained: one missed during a Home Assistant restart was lost | Events QoS 1; retained payload carries the `humid`/`mould_risk` states; events carry `age_s` |
| 2 | major | A failed heartbeat postponed the next by 6.5 h: up to ~13 h of silence | Retry after 5, 10, 20, 40 min, then hourly; worst normal gap 6 h 5 min |
| 3 | info | A rollback to r15 means no humid/mould events | `ota_version` is in the retained payload; HA runs dual-mode |
| 4 | major | Resends after a failed upload could duplicate events | Stable per-event `id`; HA drops seen ids |
| 5 | minor | The on-board trial never exercises the heartbeat or back-off | Simulation test: trial → proven → heartbeat → failed heartbeat → back-off → recovery |
| – | major (found by the new test) | A failed sensor read stored in the shower detector's history crashed later wakes | shower.py skips empty readings; regression test |

Claims checked and rejected, with reasons: flash wear (estimated >10 years at current write rates);
the 8 s watchdog limiting 13 s wakes (it is a feed interval; wakes are bounded by their own deadlines,
and ~60 upload wakes of 10–13 s have run without a watchdog restart).

Roadmap advice taken: `.mpy` alone next and measure; Bluetooth readings only if they beat r16;
no command beacon for now; frozen modules before any rewrite.
