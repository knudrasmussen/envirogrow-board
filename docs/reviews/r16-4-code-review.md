# r16 review, round 4: fresh independent code review of the round-3 fixes (17 Dec 2026)

Reviewed be4709e. All tests passed before the fixes. Round-3 fixes confirmed correct: the caps
re-arm after a spell ends, humid → mould risk keeps the timer, clock-fix shifts cover the new timers,
ids rise in publish order, old saved state upgrades cleanly, no MicroPython problems.

| # | Severity | Finding | Fix |
|---|---|---|---|
| M1 | major | The 60-min fast-mode cap near the dew point never fired when readings flickered across the 4 °C line (simulated: 360 wakes in 6 h, one a minute) | A near-dew-point spell ends only after 30 min clear; test (scenario 20: 360 wakes before, under 120 after) |
| m1 | minor | One failed or stuck reading restarted the humid spell's 10-min first hour | A bad reading pauses check-ins; the spell timer clears only when the spell ends |
| m2 | minor | Each failed event upload was followed by an extra heartbeat attempt one wake later | The heartbeat retry waits for the event back-off; the clock-jump guard widened to match |
| m3 | minor | A clock jump back made outside the clock fix could postpone the caps | Timers restart if the clock is before them (`event_since`, `near_since`, `damp_since`) |
| m4 | minor | Spec out of date (sensor_fault rule, retry waits, fast-mode limit) | Spec fixed |
| m5 | minor | The test sensor's pressure never moved, so the new stuck rule was untested | Pressure varies; test (scenario 19: a still room with pressure moving is not "stuck") |

Info, no change: a room between 65 and 70 % stays "humid" with 30-min check-ins (owner's requirement;
48 joins a day at most); no "sensor recovered" event; payload states default to false if the rules crash.
