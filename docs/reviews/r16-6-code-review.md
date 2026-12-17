# r16 review, round 6: fresh independent code review of the round-5 fixes (17 Dec 2026)

Reviewed e552898. **No majors.** All tests pass. Simulated 80 outages (RH 55–92 %, 30–1500 min,
4 start offsets): whenever the board had noticed the outage it was back within 60 min of the
network returning; long outages settle at one join an hour. The two retry clocks can't double up.
No stale retry state after a success or on upgrade from r15. The test changes in scenarios 7 and
11 are timing effects of the faster first retry, not hidden bugs.

| # | Severity | Finding | Fix |
|---|---|---|---|
| 1 | minor | A term in the retry formula could never be the smallest; its comment was misleading | Removed (behaviour unchanged); `fails` capped in the formula |
| 2 | minor | Two stale comments in the upload block | Reworded |
| 3 | minor | Spec: "back within an hour" only holds once the board has noticed the outage | Spec fixed |
| – | info | New events skip the back-off during an outage (bounded per shower); hourly retries even on a low battery (~24 failed joins a day in a multi-day outage); trial wakes ignore the back-off (predates r16) | Noted for later |

**Review gate: clean.** Rounds 1–6 (code), round 3 (Gemini) saved in this folder.
