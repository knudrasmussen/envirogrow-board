# Design decisions (firmware)

The full log, with who decided and why, lives in the owner's private project notes.
These are the decisions that shape this code.

| Date | Decision | Why |
|---|---|---|
| 16 Dec 2026 | Shower/condensation detection with fixed thresholds, not a Kalman filter | Same catches in a 30-day simulation, far simpler, cheaper on battery |
| 16 Dec 2026 | Watering is open-loop: a fixed dose in two pulses; off until a hardware pump cut-off is fitted | Tiny pots channel water down the walls, so re-reads can't steer a dose; a stuck pin could empty the bottle |
| 16 Dec 2026 | No bottle-level sensor; refill by MQTT command | Simpler |
| 17 Dec 2026 | Clock checked against NTP on every upload | The clock was found 94 min slow; Enviro only re-syncs weekly |
| 17 Dec 2026 | **Report by exception** (r16): events at once (QoS 1, with ids), a heartbeat every 6 h on the update-check wake | Uploads were half the battery budget |
| 17 Dec 2026 | Next: precompiled `.mpy` alone, then measure; BLE readings only if measurements show they beat r16; frozen modules before any rewrite | Independent reviews: one change at a time, measured |
| 17 Dec 2026 | A future rewrite (Rust) is possible, so: no MicroPython-only tricks that are hard to port, and the message formats live in `docs/message-formats.md` | The formats are the contract with Home Assistant and the data store |
