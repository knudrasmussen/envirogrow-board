# r16 review, round 5: fresh independent code review of the round-4 fixes (17 Dec 2026)

Reviewed 6a10909. All tests passed before the fixes. Round-4 fixes confirmed correct: the
near-dew-point cap survives flickering readings, a bad reading pauses (not restarts) a humid spell,
timers restart on a clock jump back, retry clocks stay aligned (no double joins), no upload storms.

| # | Severity | Finding | Fix |
|---|---|---|---|
| M1 | major (round-4 regression) | In a humid room the heartbeat retry followed the event back-off up to 390 min, so the board could stay silent ~6 h after an outage ended (simulated: 330 min after an 8 h outage; 40 min in a dry room) | Any failed upload retries after 5, 10, 20, 40 min, then hourly, carrying waiting events; test (scenario 21: 215 min before, under 65 after) |
| m1 | minor | The widened clock-jump guard could hold a retry back for hours | The retry stores when it was set; a clock before that fires it at once; test (scenario 23) |
| m2 | minor | The near-dew-point cap failed with `reading_frequency` over 30 min (not live: it's 5) | Spell gap is max(30 min, 2 readings) |
| m3 | minor | Three round-4 fixes had no tests | Tests added (scenarios 21–23) |
| – | info | Spec: one-off event retries in a dry room; stuck sensor keeps `humid` | Spec updated |
