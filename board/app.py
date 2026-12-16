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


def send(payload, events):
  """One Wi-Fi + MQTT session for everything. True if it all went."""
  import config, ota
  from enviro.mqttsimple import MQTTClient
  if not enviro.connect_to_wifi():
    return False
  topic = "enviro/" + config.nickname
  ok = False
  client = None
  enviro.activity_led(60)  # white on while uploading
  try:
    payload["readings"]["wifi_rssi"] = enviro.wifi_rssi
    client = MQTTClient(payload["uid"], config.mqtt_broker_address,
                        user=config.mqtt_broker_username, password=config.mqtt_broker_password,
                        keepalive=60)
    client.connect()
    r = payload["readings"]
    for name, trigger in events:
      client.publish(topic + "/event", ujson.dumps({
        "event": name, "trigger": trigger, "timestamp": payload["timestamp"],
        "temperature": r.get("temperature"), "humidity": r.get("humidity"),
        "dew_point": r.get("dew_point"), "spread": r.get("spread")}))
    for rows in batches():
      ota.set_deadline(120)  # per batch, so a long backlog can't trip the watchdog
      client.publish(topic + "/history", ujson.dumps({
        "nickname": config.nickname, "uid": payload["uid"], "sent": payload["timestamp"],
        "readings": rows}))
    client.publish(topic, ujson.dumps(payload), retain=True)
    ok = True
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
  prev = st["recent"][-1] if st.get("recent") else None
  cfg = {k: setting(k, v) for k, v in shower.DEFAULTS.items()}
  st, events, dp, spread = shower.step(st, minute, reading.get("temperature"), reading.get("humidity"), cfg)
  reading["dew_point"] = None if dp is None else round(dp, 2)
  reading["spread"] = None if spread is None else round(spread, 2)
  reading["event"] = shower.event_name(st)

  # fast mode: humidity jumped, air near its dew point, or an event is on
  rise = prev is not None and 0 < minute - prev[0] <= 2 * setting("reading_frequency", 5) \
    and reading.get("humidity") is not None and prev[1] is not None \
    and reading["humidity"] - prev[1] >= setting("fast_rise_rh", 3.0)
  near = spread is not None and spread < setting("fast_spread", 4.0)
  if rise or near or reading["event"] != "none":
    st["fast_until"] = minute + setting("fast_calm_minutes", 10)
  fast = minute < (st.get("fast_until") or 0)
  reading["interval"] = setting("fast_minutes", 1) if fast else setting("reading_frequency", 5)

  keep({"timestamp": now, "temperature": reading.get("temperature"), "humidity": reading.get("humidity"),
        "pressure": reading.get("pressure"), "luminance": reading.get("luminance"),
        "dew_point": reading["dew_point"], "spread": reading["spread"], "voltage": reading.get("voltage"),
        "awake_ms": reading["awake_ms"]})

  last = st.get("last_upload")
  heartbeat = setting("heartbeat_minutes", 30)
  due = last is None or minute - last >= heartbeat or minute < last
  ongoing = reading["event"] != "none"
  last_ev = st.get("last_event_upload")
  event_due = ongoing and (last_ev is None or minute - last_ev >= setting("event_upload_minutes", 5)
                           or minute < last_ev)
  happening = bool(events) or event_due

  if happening or due or on_trial():
    for e in events:
      enviro.logging.info(f"> event: {e[0]} ({e[1]})")
    payload = {"nickname": config.nickname, "timestamp": now, "readings": reading,
               "model": enviro.model, "uid": helpers.uid()}
    ota.set_deadline(120)
    if send(payload, events):
      st["last_upload"] = minute
      if ongoing or events:
        st["last_event_upload"] = minute
      forget_kept()
      try:
        ota.proven()  # readings left the board: this release works
      except Exception as e:
        enviro.logging.error(f"! proven failed: {e}")
    elif not happening:
      st["last_upload"] = minute  # quiet: retry at the next heartbeat, not every minute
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

  import time
  st["awake_ms"] = time.ticks_ms()  # since power-on: this wake's length, near enough
  save_state(st)
  enviro.sleep(setting("fast_minutes", 1) if fast else None)

except Exception as exc:
  enviro.exception(exc)
