# r16 review, round 3: second opinion (Gemini) on a written summary (17 Dec 2026)

Gemini saw a summary, not the code, so each claim was checked against the code.

| # | Gemini's severity | Claim | Verdict | Action |
|---|---|---|---|---|
| 1 | major | Fast mode (1-min wakes) can run for ever with the air 3–4 °C above its dew point and no event | **Confirmed** by a new test: a room creeping up to ~79 % woke every minute for 6 h. Present since r12 | Same 60-min cap as events; test (scenario 18) |
| 2 | major | Humid check-ins every 10 min drain the battery in a damp winter | Confirmed (also round-3 code review #2) | 10 min for the first hour, then 30 (hourly on a low battery): no more than the old routine upload |
| 3 | major | The 6-min shower lookback misses a slow rise across two 5-min readings | True in theory; real showers have been caught since r12 | Later, with field data |
| 4 | major | The mould dip rule resets on a ~15-min door opening | True; the alert is a proxy for failed drying | Later: tune against field data |
| 5 | major | A release on trial rolls back before the 6-h heartbeat | Not so: every wake on trial uploads | None |
| 6 | major | Event ids restart after state loss | Confirmed (also code review #4) | Fixed |
| 7 | major | A clock step back wipes the shower history | Not so: the clock fix shifts the history with it (r14) | None |
| – | minor | "Stuck sensor" could trip on a still night | Unlikely at 0.01 resolution, but it now also pauses check-ins | Pressure must also be unchanged |
| – | minor | Mould risk should also use the dew-point spread (cold walls) | Good idea | Later |
| – | minor | HA should use the retained states as well as events | Already in the HA plan | None |
| – | minor | Read the battery under Wi-Fi load | Good idea | Later |
