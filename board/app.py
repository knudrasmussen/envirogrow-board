# app.py - Enviro's program for bathroom-pothos (started by main.py).
#
# Every wake: read the sensors with Wi-Fi OFF and keep the reading on the
# board. Wake every reading_frequency minutes (5) when quiet, every
# fast_minutes (1) when humidity jumps or the air nears its dew point.
# Go online only when it matters:
#   - a shower or condensation risk starts or ends (shower.py): send at once,
#     then the latest every event_upload_minutes while it lasts;
#   - the heartbeat is due (settings.heartbeat_minutes): send everything kept;
#   - a new release is on trial: send every wake, so it can prove itself.
# MQTT topics:
#   enviro/<nickname>          latest reading, retained (as before, plus new fields)
#   enviro/<nickname>/history  the kept readings, in batches of up to 30
#   enviro/<nickname>/event    shower_start/shower_end/condensation_risk/condensation_clear
# (main.py already waits the 0.5 s Enviro issue #117 needs)
import time
T_APP = time.ticks_ms()  # ms from power-on to here: boot, main.py, updater checks
import enviro
import os, ujson

MINUTES = "minutes.txt"       # kept readings, one JSON object a line
OLDER = "minutes.old"         # when MINUTES gets big it moves here (one generation)
STATE = "detect.json"         # detector state + when we last went online
MAX_BYTES = 60000             # ~400 readings a file, so ~13 h kept at most
BATCH = 30


def setting(name, default):
  try:
    import settings
    return getattr(settings, name, default)
  except Exception:
    return default


CLOCK_FIX = [0]  # seconds the clock was corrected by during this wake
CLOCK_FIX_ID = [None]  # event id reserved for a clock_fixed event this wake


def shift_minutes(st, d):
  """The clock jumped by d minutes: move every stored minute with it, so timers
  (fast mode, heartbeat, events, watering) keep their real length."""
  for k in ("fast_until", "event_since", "last_upload", "last_event_upload", "shower_since", "hb_retry_at", "damp_since", "near_since", "near_last", "hb_retry_from"):
    if isinstance(st.get(k), int):
      st[k] += d
  if st.get("recent"):
    st["recent"] = [[r[0] + d] + list(r[1:]) for r in st["recent"]]
  if st.get("p_hist"):
    st["p_hist"] = [[h[0] + d, h[1]] for h in st["p_hist"]]
  try:
    import rules
    rules.shift(st.setdefault("rules", {}), d)
  except Exception as e:
    enviro.logging.error(f"! rules clock shift failed: {e}")
  try:
    import watering
    watering.shift_minutes(d)
  except Exception as e:
    enviro.logging.error(f"! watering clock shift failed: {e}")


def update_due(margin_s=0, if_unknown=True):
  """Will the updater go online at the end of this wake? Same rule as ota.check()
  (margin_s=0). The heartbeat rides on that wake (Wi-Fi is up anyway); the
  Bluetooth probe keeps out of its way, with a 10-min margin."""
  try:
    import ota, config
    if not getattr(config, "ota_enabled", True):
      return False
    last = ota.load_state().get("last_check", 0)
    return not (0 <= time.time() - last < ota.check_hours * 3600 - margin_s)
  except Exception:
    return if_unknown


def load_state():
  import shower
  try:
    with open(STATE) as f:
      st = ujson.load(f)
    if "recent" in st:
      return st
  except Exception:
    pass
  st = shower.new_state()
  st["last_upload"] = None
  return st


def save_state(st):
  with open(STATE + ".tmp", "w") as f:
    ujson.dump(st, f)
  os.rename(STATE + ".tmp", STATE)


def size(path):
  try:
    return os.stat(path)[6]
  except OSError:
    return 0


def keep(row):
  if size(MINUTES) > MAX_BYTES:
    os.rename(MINUTES, OLDER)  # replaces the older generation, if any
  with open(MINUTES, "a") as f:
    f.write(ujson.dumps(row) + "\n")


def try_keep(row):
  try:
    keep(row)
  except Exception as e:  # e.g. flash full: still upload, which clears space
    enviro.logging.error(f"! could not keep reading: {e}")


def batches():
  # streams the kept readings, oldest first, BATCH at a time (little RAM)
  for path in (OLDER, MINUTES):
    try:
      f = open(path)
    except OSError:
      continue
    rows = []
    with f:
      for line in f:
        line = line.strip()
        if line:
          try:
            rows.append(ujson.loads(line))
          except ValueError:
            continue  # a line cut short by a power loss
        if len(rows) >= BATCH:
          yield rows
          rows = []
    if rows:
      yield rows


def forget_kept():
  for path in (OLDER, MINUTES):
    try:
      os.remove(path)
    except OSError:
      pass


def on_trial():
  try:
    import ota
    return ota.load_state()["status"] == "trial"
  except Exception:
    return False


SEND_MS = {}


def new_event(st, name, trigger, when, extras=None):
  """[name, trigger, when, extras] with a per-board id that survives retries,
  so HA can drop a resent duplicate."""
  st["seq"] = st["seq"] + 1
  x = dict(extras or {})
  x["id"] = st["seq"]
  return [name, trigger, when, x]


def event_msg(e, r, sent=None):
  """[name, trigger, when, extras?] + the reading -> the /event payload (docs/message-formats.md).
  sent: when this upload happens (ISO), for age_s."""
  msg = {"event": e[0], "trigger": e[1], "timestamp": e[2],
         "temperature": r.get("temperature"), "humidity": r.get("humidity"),
         "dew_point": r.get("dew_point"), "spread": r.get("spread")}
  if len(e) > 3 and e[3]:
    msg.update(e[3])
  if sent:
    try:
      h = enviro.helpers
      msg["age_s"] = max(0, h.timestamp(sent) - h.timestamp(e[2]))
    except Exception:
      pass
  return msg


def send(payload, events, water_events=()):
  """One Wi-Fi + MQTT session for everything. True if it all went."""
  import config, ota
  from enviro.mqttsimple import MQTTClient
  t_wifi = time.ticks_ms()
  connected = enviro.connect_to_wifi()
  SEND_MS["wifi_ms"] = time.ticks_diff(time.ticks_ms(), t_wifi)
  if not connected:
    return False
  topic = "enviro/" + config.nickname
  ok = False
  client = None
  enviro.activity_led(60)  # white on while uploading
  t_mqtt = time.ticks_ms()
  try:
    payload["readings"]["wifi_rssi"] = enviro.wifi_rssi
    client = MQTTClient(payload["uid"], config.mqtt_broker_address,
                        user=config.mqtt_broker_username, password=config.mqtt_broker_password,
                        keepalive=60)
    client.connect()
    r = payload["readings"]
    for e in events:  # QoS 1: the broker confirms each, or the whole upload counts as failed
      client.publish(topic + "/event", ujson.dumps(event_msg(e, r, payload["timestamp"])), qos=1)
    for e in water_events:
      client.publish(topic + "/water", ujson.dumps(e))
    # commands (e.g. {"refill_id": n} from HA's "bottle refilled" button) are
    # retained on .../cmd: pick up the latest each time we're online
    try:
      import watering
      got = []
      client.set_callback(lambda t, m: got.append(m))
      client.subscribe(topic + "/cmd")
      client.sock.settimeout(1)
      try:
        client.wait_msg()
      except OSError:
        pass  # nothing retained
      client.sock.settimeout(15)
      for m in got:
        watering.note_command(m)
    except Exception as e:
      enviro.logging.error(f"! command check failed: {e}")
    for rows in batches():
      ota.set_deadline(120)  # per batch, so a long backlog can't trip the watchdog
      client.publish(topic + "/history", ujson.dumps({
        "nickname": config.nickname, "uid": payload["uid"], "sent": payload["timestamp"],
        "readings": rows}))
    # QoS 1: waits for the broker's acknowledgement, which also proves the
    # batches sent before it on this connection arrived
    client.publish(topic, ujson.dumps(payload), retain=True, qos=1)
    ok = True
    SEND_MS["mqtt_ms"] = time.ticks_diff(time.ticks_ms(), t_mqtt)
    # after the readings are safely sent: check the clock against an
    # internet time server and correct it (Enviro only does this weekly)
    try:
      import clockfix
      fix = clockfix.check(enviro)
      if fix is not None:
        CLOCK_FIX[0] = fix
        enviro.logging.info(f"> clock was {fix} s off: corrected")
        client.publish(topic + "/event", ujson.dumps(event_msg(
          ["clock_fixed", "%+d s" % fix, payload["timestamp"], {"clock_fix_s": fix, "id": CLOCK_FIX_ID[0]}],
          r, payload["timestamp"])), qos=1)
    except Exception as e:
      enviro.logging.error(f"! clock check failed: {e}")
  except Exception as e:
    enviro.logging.error(f"! upload failed: {e}")
  finally:
    enviro.activity_led(0)
    try:
      if client:
        client.disconnect()
    except Exception:
      pass
    try:
      import network
      wlan = network.WLAN(network.STA_IF)
      wlan.disconnect()
      wlan.active(False)
    except Exception:
      pass
  return ok


try:
  enviro.startup()

  if not enviro.is_clock_set():
    enviro.logging.info("> clock not set, synchronise from ntp server")
    if not enviro.sync_clock_from_ntp():
      enviro.halt("! failed to synchronise clock")

  import shower, config, ota
  from enviro import helpers

  reading = enviro.get_sensor_readings()  # includes voltage, last_wake_end, ota fields
  enviro.blink_activity_led()
  now = helpers.datetime_string()
  minute = helpers.timestamp(now) // 60

  st = load_state()
  reading["awake_ms"] = st.get("awake_ms")  # how long the previous wake took
  reading["boot_ms"] = T_APP                  # this wake: power-on to app start
  reading["read_ms"] = time.ticks_diff(time.ticks_ms(), T_APP)  # app start to here (sensors)
  for k in ("wifi_ms", "mqtt_ms"):              # the last upload's Wi-Fi join and MQTT session
    reading["last_" + k] = st.get(k)
  prev = st["recent"][-1] if st.get("recent") else None
  cfg = {k: setting(k, v) for k, v in shower.DEFAULTS.items()}
  st, events, dp, spread = shower.step(st, minute, reading.get("temperature"), reading.get("humidity"), cfg)
  reading["dew_point"] = None if dp is None else round(dp, 2)
  reading["spread"] = None if spread is None else round(spread, 2)
  reading["event"] = shower.event_name(st)
  rule_events = []
  reading["humid"] = reading["mould_risk"] = False
  if "seq" not in st:  # a lost state file mustn't restart ids below ones HA has seen
    st["seq"] = minute * 10
  try:
    import rules
    rcfg = {k: setting(k, v) for k, v in rules.DEFAULTS.items()}
    rule_events = rules.step(st.setdefault("rules", {}), minute, reading, rcfg)
    reading["humid"] = bool(st["rules"].get("humid"))       # current states, retained, so HA
    reading["mould_risk"] = bool(st["rules"].get("mould"))  # can catch up after a restart
    reading["pressure_trend_3h"] = rules.pressure_trend(st.setdefault("p_hist", []), minute, reading.get("pressure"))
  except Exception as e:
    enviro.logging.error(f"! rules failed: {e}")

  # watering (water.py decides; may run one pump pulse now)
  water_events, water_wake = [], None
  try:
    import watering
    water_events, water_wake = watering.run(reading, minute, now)
  except Exception as e:
    import sys, io
    buf = io.StringIO()
    sys.print_exception(e, buf)
    enviro.logging.error("! watering failed: " + buf.getvalue())
    if st.get("water_crash_day") != minute // 1440:  # report once a day, not every wake
      st["water_crash_day"] = minute // 1440
      water_events = [{"timestamp": now, "channel": None, "action": "alert", "reason": "watering crashed: %s" % e}]

  # fast mode: humidity jumped, air near its dew point, or an event is on
  rise = prev is not None and 0 < minute - prev[0] <= 2 * setting("reading_frequency", 5) \
    and reading.get("humidity") is not None and prev[1] is not None \
    and reading["humidity"] - prev[1] >= setting("fast_rise_rh", 3.0)
  near = spread is not None and spread < setting("fast_spread", 4.0)
  # a long event (a damp room for hours) stops counting: back to 5-min readings
  # and heartbeat-only uploads, or the batteries pay for it all day
  if reading["event"] == "none":
    st["event_since"] = None
  elif st.get("event_since") is None or minute < st["event_since"]:  # (a clock jump back)
    st["event_since"] = minute
  long_event = st.get("event_since") is not None and \
    minute - st["event_since"] >= setting("event_fast_max_min", 60)
  # air sitting just above its dew point (no event yet) gets the same 60-min cap,
  # or a room at ~80 % would mean a wake every minute for as long as it stays there
  # (a spell ends only after 30 min clear, so readings flickering across the line can't reset it)
  if near:
    last_near = st.get("near_last")
    if st.get("near_since") is None or last_near is None \
        or minute - last_near > max(30, 2 * setting("reading_frequency", 5)) \
        or minute < st["near_since"]:
      st["near_since"] = minute
    st["near_last"] = minute
  if long_event or (near and minute - st["near_since"] >= setting("event_fast_max_min", 60)):
    near = False
  if rise or near or (reading["event"] != "none" and not long_event):
    st["fast_until"] = minute + setting("fast_calm_minutes", 10)
  fast = minute < (st.get("fast_until") or 0)
  reading["interval"] = setting("fast_minutes", 1) if fast else setting("reading_frequency", 5)

  row = {"timestamp": now, "temperature": reading.get("temperature"), "humidity": reading.get("humidity"),
        "pressure": reading.get("pressure"), "luminance": reading.get("luminance"),
        "dew_point": reading["dew_point"], "spread": reading["spread"], "voltage": reading.get("voltage"),
        "awake_ms": reading["awake_ms"], "boot_ms": T_APP}
  try:
    import probe
    if probe.active():  # r15 timing details, only while the measurements run (24 h)
      row["als"] = reading.get("als")
      row["t_enviro"] = getattr(enviro, "T_START", None)
      if hasattr(enviro, "T_END"):
        row["enviro_ms"] = time.ticks_diff(enviro.T_END, enviro.T_START)
  except Exception:
    pass
  row.update(st.pop("probe", None) or {})
  try_keep(row)

  last = st.get("last_upload")
  # heartbeat: on the wake the updater goes online anyway (every ota_check_hours),
  # or after heartbeat_minutes at the latest
  heartbeat = setting("heartbeat_minutes", 390)
  retry_at = st.get("hb_retry_at")
  if retry_at is not None and st.get("fails", 0) > 0:
    # a heartbeat failed: only the back-off decides (a clock jump back can't strand it)
    due = minute >= retry_at or minute < (st.get("hb_retry_from") or 0)
  else:
    due = last is None or minute - last >= heartbeat or minute < last \
      or (update_due(0, False) and minute - last >= 60)
  ongoing = reading["event"] != "none" and not long_event
  # humid spell / mould risk (owner's requirement): check in regularly for as long as it lasts
  # only on a trustworthy reading: a dead or stuck sensor mustn't hold the board in check-ins
  rs = st.get("rules") or {}
  spell = "mould_risk" if rs.get("mould") else ("humid" if rs.get("humid") else None)
  if not spell:
    st["damp_since"] = None
  elif st.get("damp_since") is None or minute < st["damp_since"]:
    st["damp_since"] = minute  # a bad reading pauses check-ins but doesn't restart the spell
  damp = spell if reading.get("humidity") is not None and not rs.get("stuck") else None
  every = setting("event_upload_minutes", 5) if ongoing else setting("humid_update_minutes", 10)
  if damp and not ongoing:
    # every 10 min for the first hour, then every 30 (a winter bathroom can stay humid for days)
    if minute - st["damp_since"] >= setting("humid_fast_max_min", 60):
      every = max(every, setting("humid_slow_minutes", 30))
    v = reading.get("voltage")
    if v is not None and v < setting("battery_low_v", 3.9):
      every = max(every, 60)  # low battery: hourly, so a damp week can't flatten it
  # events not yet sent (a failed upload) go out with the next one
  pending = st.get("pending_events") or []
  fresh = [new_event(st, e[0], e[1], now) for e in events] + \
    [new_event(st, e[0], e[1], now, e[2]) for e in rule_events]
  events = (pending + fresh)[-10:]
  st["pending_events"] = events
  last_ev = st.get("last_event_upload")
  # 5 min normally; after failed uploads 10, 20, 40 ... up to the heartbeat (a dead broker
  # mustn't cost a Wi-Fi join every 5 min, least of all with a low battery)
  wait = min(every * 2 ** min(st.get("fails", 0), 7), setting("heartbeat_minutes", 390))
  retry_ok = last_ev is None or minute - last_ev >= wait or minute < last_ev
  event_due = (ongoing or damp or pending) and retry_ok
  water_pending = (st.get("water_pending") or []) + water_events
  st["water_pending"] = water_pending[-20:]
  happening = bool(fresh) or event_due or bool(water_events) \
    or (bool(water_pending) and retry_ok)

  if happening or due or on_trial():
    if (ongoing or damp) and not fresh and retry_ok:  # the regular check-in during a spell
      state = reading["event"] if ongoing else damp
      events = events + [new_event(st, "event_update", state, now, {"state": state})]
    CLOCK_FIX_ID[0] = new_event(st, "", "", now)[3]["id"]  # reserved last: ids rise in publish order
    for e in events:
      enviro.logging.info(f"> event: {e[0]} ({e[1]})")
    payload = {"nickname": config.nickname, "timestamp": now, "readings": reading,
               "model": enviro.model, "uid": helpers.uid(),
               "reason": "event" if happening else ("heartbeat" if due else "trial")}
    ota.set_deadline(120)
    sent = send(payload, events, st["water_pending"])
    st.update(SEND_MS)
    if ongoing or damp or events or water_pending:
      st["last_event_upload"] = minute  # also after a failure: retry in 5 min, not every minute
    st["fails"] = 0 if sent else st.get("fails", 0) + 1
    if sent:
      st["hb_retry_at"] = None
      st["pending_events"] = []
      st["water_pending"] = []
      st["last_upload"] = minute
      forget_kept()
      try:
        ota.proven()  # readings left the board: this release works
      except Exception as e:
        enviro.logging.error(f"! proven failed: {e}")
    else:
      # any failed upload: try again in 5, 10, 20, 40, then every 60 min (sooner if the event
      # back-off is shorter), not after another 6.5 h. The retry carries any waiting events and
      # restarts their back-off too, so it's one Wi-Fi join per retry, never two.
      st["hb_retry_at"] = minute + min(every * 2 ** min(st["fails"], 7), 5 * 2 ** (st["fails"] - 1), 60)
      st["hb_retry_from"] = minute
    ota.set_deadline(ota.awake_limit_s)

  # slow pulse only while the updater is online checking/fetching a release
  _check = ota.check
  def check(*a, **k):
    enviro.pulse_activity_led(0.5)
    try:
      return _check(*a, **k)
    finally:
      enviro.stop_activity_led()
  ota.check = check

  if CLOCK_FIX[0]:
    shift_minutes(st, int(round(CLOCK_FIX[0] / 60)))
  st["awake_ms"] = time.ticks_ms()  # since power-on: this wake's length, near enough
  save_state(st)  # before the probe: a radio hang can't lose this wake's bookkeeping

  # r15 one-off measurements (compile speed, Bluetooth); reported in the next kept row
  try:
    import probe
    got = probe.run(minute, ota.set_deadline, update_due(600, True))
    if got:
      st["probe"] = got
      st["awake_ms"] = time.ticks_ms()
      save_state(st)
      enviro.logging.info(f"> probe: {got}")
  except Exception as e:
    enviro.logging.error(f"! probe failed: {e}")
  ota.set_deadline(ota.awake_limit_s)
  nap = setting("fast_minutes", 1) if fast else None
  if water_wake:  # a watering cycle needs a wake in water_wake minutes (never
    # longer than the normal reading interval: showers still need watching)
    nap = min(water_wake, nap if nap is not None else setting("reading_frequency", 5))
  enviro.sleep(nap)

except Exception as exc:
  enviro.exception(exc)
