# r16 review, round 1: independent code reviewer (17 Dec 2026)

Scope: `main..r16-exception` at 0e1db14 (report by exception: rules.py, app.py wiring).

| # | Severity | Finding | Fix |
|---|---|---|---|
| 1 | major | Heartbeat used a 10-min early "update due" margin, but the updater checks at the full interval: two Wi-Fi sessions every 6 h | Heartbeat uses the updater's exact rule (margin 0); the 10-min margin is kept only for the Bluetooth probe |
| 2 | major | `sensor_fault` "read failed" could never fire: a dead BME280 raised and crashed the wake | grow.py returns None readings on a failed read |
| 3 | minor | `clock_fixed` lacked the common event fields promised in the spec | Built with the shared event helper |
| 4 | major | Pending events retried every 5 min with no limit: ~288 Wi-Fi joins a day with the broker down | Back-off 5, 10, 20 … min up to the heartbeat |
| 5 | minor | `pressure_trend_3h` spec and code disagreed | Spec now describes the 15-min samples and 3 h scaling |
| 6 | minor | `humid_end`/`mould_risk_end` minutes included the 30-min clear wait | Measured to the start of the clear period |
| 7 | major | With updates disabled, the heartbeat went hourly | "Update due" is false when updates are off |
| 8 | minor | `event_update` every minute during trial + shower | Only on the 5-min beat |

All fixed in 6c4b0d5, with tests.
