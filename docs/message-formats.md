# Message formats (the contract with Home Assistant and the data store)

Status: **r16 (report by exception)**. Marked "new in r16" where it differs from r15.
Kept language-neutral on purpose: a future Rust firmware must send exactly this.

All payloads are JSON objects, UTF-8, sent over MQTT 3.1.1. Times are UTC, ISO 8601 with a `Z`
(`2026-12-17T09:40:05Z`), taken from the board's clock. The board checks its clock against NTP
on every upload and corrects it if it's a minute or more out (`clock_fixed` event).
`null` means "not measured". Units: °C, % RH, hPa, lux, V, ms. Consumers must ignore fields
they don't know: fields get added, never renamed or removed without a note here.

`<n>` below is the board's nickname (e.g. `bathroom-pothos`).

## When the board goes online (new in r16)
- **At once** for an event (below).
- **Every 5 min while a shower or condensation risk lasts** (`event_update`), up to 60 min per episode.
- **While the room is humid or at mould risk** (`event_update`, from `humid_start` to
  `humid_end`): every 10 min for the first hour, then every 30 min (hourly if the battery is
  low). Paused while the RH reading is missing or stuck (`sensor_fault` says so); `humid` and
  `mould_risk` then keep their last value until good readings return.
- **Heartbeat every 6 h**, on the same wake as the update check (one wake instead of two),
  390 min at the latest. A failed heartbeat is retried as below.
  **Longest normal silence: about 6 h 35 min** (an event upload just before the update check
  pushes the heartbeat to 390 min, plus one failed try). An HA expiry of 8 h covers it.
  **Watch for any message on the retained topic, not for `reason: "heartbeat"`**: during a
  humid spell every upload says `reason: "event"`.
- **Any failed upload** is retried after 5, 10, 20, 40 min, then hourly, carrying everything
  still waiting. One Wi-Fi join per retry. Once the board has noticed an outage (a failed
  upload), it is back within about an hour of the network returning; if it never noticed (a
  quiet room), it reports at its next normal heartbeat.
- **Every wake while a new release is on trial** (about 1 hour after an update).
- No other uploads: the routine 30-min upload is gone. Readings are still taken every
  5 min (every 1 min when the air is changing fast, for an hour at most) and sent as history
  at the next upload.

## 1. `enviro/<n>`: latest reading (retained, QoS 1)
Sent on every upload. With report by exception it can be up to 6 h old: look at `timestamp`.
```json
{"nickname": "bathroom-pothos", "uid": "e6614c311b615623", "model": "grow",
 "timestamp": "2026-12-17T09:40:05Z",
 "reason": "heartbeat",
 "readings": {
   "temperature": 20.7, "humidity": 47.0, "pressure": 1001.6, "luminance": 18.6,
   "dew_point": 9.0, "spread": 11.7, "pressure_trend_3h": -0.4,
   "event": "none", "humid": false, "mould_risk": false, "interval": 5,
   "voltage": 4.97, "wifi_rssi": -63,
   "moisture_a": null, "moisture_b": null, "moisture_c": null,
   "ota_version": 16, "ota_status": "updated to 16", "last_wake_end": "asleep",
   "awake_ms": 5300, "boot_ms": 3400, "read_ms": 1500, "last_wifi_ms": 2900, "last_mqtt_ms": 2100}}
```
- `reason` (new in r16): `heartbeat` | `event` | `trial`.
- `pressure_trend_3h` (new in r16): hPa change over 3 h. The board keeps a pressure sample every
  15 min for 4 h; it compares now with the sample closest to 3 h ago and scales to exactly 3 h.
  `null` with under 2.5 h of samples (e.g. after a restart).
- `event`: the state right now: `none` | `shower` | `condensation`.
- `humid`, `mould_risk` (new in r16): the humid-spell and mould-risk states right now (true between
  the `_start` and `_end` events). Retained, so HA can catch up after its own restart. Always
  present (false if the board could not work them out).
- `ota_version`, `ota_status`: the running release. HA can tell r16+ (events) from older releases.
- `spread`: temperature minus dew point. Small = condensation on cold surfaces.
- `voltage`: VSYS as the board reads it (reads about 10 % high on AAs; see `vsys_scale`).
- `awake_ms`: how long the **previous** wake took. `boot_ms`: power-on to app start, this wake.

## 2. `enviro/<n>/history`: kept readings (not retained)
Sent on every upload, in batches of up to 30 rows, oldest first. The store keys on `timestamp`.
```json
{"nickname": "bathroom-pothos", "uid": "e6614c311b615623", "sent": "2026-12-17T09:40:05Z",
 "readings": [
   {"timestamp": "2026-12-17T09:15:05Z", "temperature": 20.6, "humidity": 46.8, "pressure": 1001.7,
    "luminance": 18.6, "dew_point": 8.9, "spread": 11.7, "voltage": 4.97,
    "awake_ms": 5250, "boot_ms": 3420}]}
```
Measurement rows (r15, while its 24 h measurement runs) may also carry `als`, `t_enviro`,
`enviro_ms`, `compile_*`, `ble*`, `mem_*`: diagnostics, not readings.

## 3. `enviro/<n>/event`: events (not retained, **QoS 1**, sent at once)
Common fields on every event:
```json
{"event": "shower_start", "trigger": "rh_rise", "timestamp": "2026-12-17T07:12:05Z",
 "temperature": 21.4, "humidity": 78.5, "dew_point": 17.4, "spread": 4.0,
 "id": 1234, "age_s": 0}
```
`trigger` is human-readable text: don't parse it. `timestamp` is when the board saw it.
Every event carries `temperature`, `humidity`, `dew_point` and `spread`, taken at upload time:
the same moment as the event when `age_s` is 0, the latest reading when it was held back.
**Read them from the event itself**; the retained topic's entities can update a few ms later.
`id` (new in r16): rises with every event on this board, in the order they are published,
and stays the same when an event is resent after a failed upload. **Drop an event whose `id` is
not above the last one seen** (ids skip numbers). If the board loses its state file it restarts
ids from its clock (minutes × 10), which is above any id it has used. `age_s` (new in r16):
seconds between `timestamp` and this upload. Over a few seconds = it was held back by a failed
upload. It is left out if the board couldn't work it out: treat missing as unknown.
If more than 10 events pile up during an outage, the oldest are dropped.
The broker acknowledges each event (QoS 1); if any isn't acknowledged, the whole upload counts as
failed and every event in it is resent with the same id.

| event | when | extra fields |
|---|---|---|
| `shower_start` | RH rose ≥ 8 points within 6 min | |
| `shower_end` | RH back near its pre-shower level, or 120 min passed | |
| `condensation_risk` | spread < 3 °C, or projected to drop under 1 °C within 10 min | |
| `condensation_clear` | spread back ≥ 4 °C | |
| `event_update` (new in r16) | every 5 min during a shower or condensation risk (≤ 60 min); while humid or at mould risk: every 10 min for the first hour, then every 30 (hourly on a low battery) | `state`: `shower` \| `condensation` \| `humid` \| `mould_risk` |
| `humid_start` (new in r16) | RH ≥ 70 % for 30 min | |
| `humid_end` (new in r16) | RH < 65 % for 30 min after a `humid_start` | `minutes`: length of the spell |
| `mould_risk_start` (new in r16) | RH ≥ 70 % for 3 h in a row (dips under 10 min ignored) | `minutes` |
| `mould_risk_end` (new in r16) | RH < 65 % for 30 min after a `mould_risk_start` | `minutes` |
| `battery_low` (new in r16) | `voltage` < 3.9 (as read), at most once a day | `voltage` |
| `battery_critical` (new in r16) | `voltage` < 3.6: pumps stop; at most once a day | `voltage` |
| `sensor_fault` (new in r16) | temperature/RH read fails (once a day), or temperature, RH and pressure all unchanged for 2 h | `sensor`, `detail` |
| `clock_fixed` | clock corrected by ≥ 60 s | `clock_fix_s` (internet minus board) |
| `update_installed` (new in r16) | a new release proved itself | `ota_version` |
| `update_rolled_back` (new in r16) | a release failed its trial and was undone | `ota_version`, `detail` |

Thresholds are settings (`settings.py`) and may be tuned; the event names and fields stay.

## 4. `enviro/<n>/water`: watering log (not retained, sent at once)
```json
{"timestamp": "2026-12-17T08:30:05Z", "channel": "A", "plant": "pothos 1", "action": "dose",
 "reason": "pulse 1 of 2", "ml": 12.5, "bottle_left_ml": 600, "temperature": 20.1,
 "humidity": 55.0, "vsys": 4.9, "lux_today": 120, "water_auto": false}
```
`action`: `dose` | `would_dose` | `cycle_done` | `skip` | `fault` | `locked` | `alert` | `refill` |
`bottle_low` | ... (see the watering design). Watering is off until the hardware pump cut-off is fitted.

## 5. `enviro/<n>/cmd`: commands to the board (retained, written by HA)
```json
{"refill_id": 3}
```
Acted on only when `refill_id` is higher than the last one applied. The board reads this topic
when it is online, so a command takes effect at its next upload (up to 6 h with report by exception).

## 6. BTHome / Bluetooth
Not used yet. If readings move to Bluetooth adverts, the format will be specified here first.
