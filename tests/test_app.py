# Runs board/app.py on the Mac against fake Enviro / ota / MQTT modules, wake after wake.
#   python3 tests/test_app.py
import json, os, sys, tempfile, types, shutil
import gc; gc.mem_free = lambda: 100000  # MicroPython only

BOARD = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "board"))
APP = open(os.path.join(BOARD, "app.py")).read()
sys.path.insert(0, BOARD)

published = []          # (topic, payload, retain)
all_published = []      # never cleared
broker_up = [True]
clock = [0]             # minutes since 2026-12-16 00:00
humidity = [60.0]
sensor_dead = [False]
sensor_stuck = [False]
pressure_stuck = [False]
qos_seen = []
trial = ["ok"]
next_sleep = [None]
probe_ms = [50.0]       # fake probe period (20 = dry .. 80 = wet with the test calibration)
pumped = []     # what app.py asked enviro.sleep() for
ntp_ahead_min = [None]
last_check = [1000.0]   # updater's last check (fake time() is 1000.0): just checked = not due  # internet time minus board clock; None = no answer


def fake_modules():
    m = {}
    m["ujson"] = json
    m["time"] = types.SimpleNamespace(sleep=lambda s: None, ticks_ms=lambda: 2345, ticks_diff=lambda a, b: a - b,
                                      time=lambda: 1000.0)

    helpers = types.ModuleType("enviro.helpers")
    def now():
        t = clock[0]
        return "2026-12-16T%02d:%02d:00Z" % (t // 60 % 24, t % 60)
    helpers.datetime_string = now
    helpers.timestamp = lambda s: 1797379200 + clock[0] * 60
    helpers.uid = lambda: "e6614c311b615623"

    class Client:
        def __init__(self, *a, **k): pass
        def connect(self):
            if not broker_up[0]:
                raise OSError("ETIMEDOUT")
        def publish(self, topic, msg, retain=False, qos=0):
            if not broker_up[0]:
                raise OSError("ECONNRESET")
            qos_seen.append((topic, qos))
            published.append((topic, json.loads(msg), retain))
            all_published.append((topic, json.loads(msg), retain))
        def disconnect(self): pass
        def set_callback(self, f): self.cb = f
        def subscribe(self, t): pass
        def wait_msg(self): raise OSError("timeout")
        sock = types.SimpleNamespace(settimeout=lambda s: None)
    mqtt = types.ModuleType("enviro.mqttsimple"); mqtt.MQTTClient = Client

    enviro = types.ModuleType("enviro")
    enviro.helpers = helpers
    enviro.mqttsimple = mqtt
    enviro.model = "grow"
    enviro.wifi_rssi = -61
    log = types.SimpleNamespace(info=lambda *a: None, error=lambda *a: print("ERROR", *a))
    enviro.logging = log
    enviro.startup = lambda: None
    enviro.is_clock_set = lambda: True
    enviro.connect_to_wifi = lambda: True
    enviro.get_sensor_readings = lambda: {"temperature": None if sensor_dead[0] else 21.0 + (0 if sensor_stuck[0] else (clock[0] % 3) * 0.1),
                                          "humidity": None if sensor_dead[0] else humidity[0],
                                          "pressure": None if sensor_dead[0] else 1006.0 + (0 if pressure_stuck[0] else (clock[0] % 7) * 0.01),
                                          "luminance": 3.0, "moisture_a": None, "voltage": 4.4,
                                          "last_wake_end": "asleep", "ota_version": 12, "ota_status": "ok"}
    class Slept(Exception): pass
    enviro.Slept = Slept
    def sleep(t=None):
        next_sleep[0] = t
        raise Slept()
    enviro.sleep = sleep
    def exception(e): raise e
    enviro.exception = exception
    enviro.halt = lambda msg: sleep()
    enviro.blink_activity_led = lambda *a: None
    enviro.activity_led = lambda b: None
    enviro.pulse_activity_led = lambda *a: None
    enviro.stop_activity_led = lambda: None
    m["enviro"], m["enviro.helpers"], m["enviro.mqttsimple"] = enviro, helpers, mqtt
    grow = types.ModuleType("enviro.boards.grow")
    grow.read_probe = lambda i: (probe_ms[0], 10)
    def run_pump(i, secs): pumped.append((i, secs))
    grow.run_pump = run_pump
    boards = types.ModuleType("enviro.boards"); boards.grow = grow
    m["enviro.boards"], m["enviro.boards.grow"] = boards, grow

    ota = types.ModuleType("ota")
    ota.awake_limit_s = 180
    ota.set_deadline = lambda s: None
    import time as _time
    ota.check_hours = 6
    ota.load_state = lambda: {"status": trial[0], "last_check": last_check[0]}  # just checked: not due
    def proven(): trial[0] = "ok"
    ota.proven = proven
    ota.check = lambda *a, **k: "not due"
    m["ota"] = ota
    m["config"] = types.SimpleNamespace(nickname="bathroom-pothos", mqtt_broker_address="x",
                                        mqtt_broker_username="u", mqtt_broker_password="p")
    net = types.ModuleType("network")
    class W:
        def __init__(self, *a): pass
        def disconnect(self): pass
        def active(self, v=None): pass
    net.WLAN, net.STA_IF = W, 0
    m["network"] = net
    m["machine"] = types.SimpleNamespace(RTC=lambda: types.SimpleNamespace(
        datetime=lambda: (2026, 12, 16, 2, clock[0] // 60 % 24, clock[0] % 60, 0, 0)))
    enviro.vbus_present = False
    enviro.last_wake_end = "asleep"
    enviro.set_stage = lambda s: None

    def board_dt():
        t = clock[0]
        return (2026, 12, 16 + t // 1440, t // 60 % 24, t % 60, 0, 2)
    def set_dt(dt=None):
        if dt is None:
            return board_dt()
        clock[0] = (dt[2] - 16) * 1440 + dt[3] * 60 + dt[4]
    enviro.rtc = types.SimpleNamespace(datetime=set_dt, enable_timer_interrupt=lambda v: None)
    enviro.i2c = types.SimpleNamespace(writeto_mem=lambda *a: None)
    enviro.arm_safety_alarm = lambda: None
    enviro.warn_led, enviro.WARN_LED_OFF = (lambda s: None), 0
    phew = types.ModuleType("phew"); ntp = types.ModuleType("phew.ntp")
    def fetch(**k):
        if ntp_ahead_min[0] is None:
            return None
        t = clock[0] + ntp_ahead_min[0]
        return (2026, 12, 16 + t // 1440, t // 60 % 24, t % 60, 0, 2, 350)
    ntp.fetch = fetch
    phew.ntp = ntp
    m["phew"], m["phew.ntp"] = phew, ntp
    return m


def wake():
    mods = fake_modules()
    saved = {k: sys.modules.get(k) for k in mods}
    sys.modules.update(mods)
    try:
        exec(compile(APP, "app.py", "exec"), {"__name__": "app"})
    except mods["enviro"].Slept:
        pass
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    t = next_sleep[0]
    clock[0] = clock[0] + t if t else (clock[0] // 5 + 1) * 5  # Enviro aligns to 5 min


def topics():
    return [p[0].split("/")[-1] if p[0].count("/") > 1 else "latest" for p in published]


def main():
    d = tempfile.mkdtemp()
    os.chdir(d)
    sys.modules.pop("shower", None)

    # 1. first wake: no record of an upload -> goes online
    wake()
    assert "latest" in topics(), topics()
    latest = [p for p in published if p[0] == "enviro/bathroom-pothos"][-1]
    assert latest[2] is True
    r = latest[1]["readings"]
    for k in ("dew_point", "spread", "event", "voltage", "wifi_rssi", "last_wake_end", "ota_version"):
        assert k in r, k
    assert r["event"] == "none"
    published.clear()

    # 2. quiet: 5-min wakes, offline until the heartbeat (r16: 390 min, report by exception)
    start = clock[0]
    while clock[0] < start + 385:
        wake()
        assert next_sleep[0] is None  # quiet = normal 5-min sleep
    assert published == [], topics()
    while not published:
        wake()
    hist = [p for p in published if p[0].endswith("/history")]
    n = sum(len(p[1]["readings"]) for p in hist)
    assert 76 <= n <= 80, n  # ~78 readings in 390 min
    assert len(hist) == 3  # batches of 30
    assert [p for p in published if p[0] == "enviro/bathroom-pothos"][-1][1]["reason"] == "heartbeat"
    assert not any(p[0].endswith("/event") for p in published)
    assert not os.path.exists("minutes.txt")
    r = [p for p in published if p[0] == "enviro/bathroom-pothos"][-1][1]["readings"]
    assert r["awake_ms"] == 2345 and r["interval"] == 5
    published.clear()

    # 3. a shower: jump -> fast mode (1 min), event at once, latest every 5 min, end
    seq = [75, 88, 92, 92, 92, 92, 90, 88, 85, 80, 75, 70, 66, 63, 62, 61, 60, 60, 60, 60]
    sleeps = []
    for h in seq:
        humidity[0] = h
        wake()
        sleeps.append(next_sleep[0])
    assert sleeps[0] == 1, sleeps
    ev = [p[1]["event"] for p in published if p[0].endswith("/event")]
    assert ev[0] == "shower_start" and "shower_end" in ev, ev
    latest_n = sum(1 for p in published if p[0] == "enviro/bathroom-pothos")
    assert 4 <= latest_n <= 10, latest_n  # not every minute
    published.clear()
    humidity[0] = 60
    for _ in range(25):
        wake()
    assert next_sleep[0] is None, "back to 5-min readings once calm"
    published.clear()

    # 4. broker down during a quiet spell: readings kept, sent at a later heartbeat
    broker_up[0] = False
    t0 = clock[0]
    while clock[0] < t0 + 70:
        wake()
    broker_up[0] = True
    while clock[0] < t0 + 400:
        wake()
    n = sum(len(p[1]["readings"]) for p in published if p[0].endswith("/history"))
    assert n >= 76, n  # nothing lost while the broker was down
    published.clear()

    # 6. damp room for hours: fast mode and event uploads stop after an hour
    humidity[0] = 82  # 21 C / 82 % -> spread ~3, condensation risk
    t0 = clock[0]
    while clock[0] < t0 + 240:
        wake()
    assert next_sleep[0] is None, "still in fast mode after 4 h of damp"
    late = [p for p in published if p[0] == "enviro/bathroom-pothos"
            and p[1]["timestamp"] >= "2026-12-16T%02d:%02d" % ((t0 + 120) // 60 % 24, (t0 + 120) % 60)]
    # owner's requirement (r16): while humid / at mould risk, check in regularly;
    # round 3: every 10 min for the first hour, then every 30
    assert 3 <= len(late) <= 6, len(late)
    upd = [p[1] for p in published if p[0].endswith("/event") and p[1]["event"] == "event_update"
           and p[1]["timestamp"] >= late[0][1]["timestamp"]]
    assert upd and all(u["state"] in ("humid", "mould_risk") for u in upd), upd[:2]
    humidity[0] = 60
    for _ in range(5):
        wake()
    published.clear()

    # 7. broker down while a shower starts: event kept and sent later, no per-minute retries
    broker_up[0] = False
    tries = [0]
    for h in (80, 92, 92, 92, 92, 92):
        humidity[0] = h
        wake()
    broker_up[0] = True
    humidity[0] = 92
    for _ in range(15):  # the retries run 5, 10, 20 ... min apart
        wake()
    ev = [p[1]["event"] for p in published if p[0].endswith("/event")]
    assert "shower_start" in ev, ev
    humidity[0] = 60
    for _ in range(30):
        wake()
    published.clear()

    # 8. watering: off by default (nothing read), then on with one plant
    import settings
    assert not pumped
    saved = {k: getattr(settings, k) for k in ("water_auto", "channels", "cal", "refill_id")}
    settings.water_auto, settings.channels, settings.refill_id = True, {"A": "pothos-1"}, 1
    settings.cal = {"A": {"dry_ms": 20.0, "wet_ms": 80.0, "ml_per_s": 2.0, "prime_s": 3.0, "volts": 4.4}}
    probe_ms[0] = 36.0  # ~27 %: dry
    clock[0] = (clock[0] // 1440 + 1) * 1440 + 8 * 60  # next day 08:00 UTC (December: GMT)
    published.clear()
    for _ in range(30):
        wake()
        if len(pumped) == 2:
            probe_ms[0] = 50.0  # the water arrived: wetter at the flow check
    assert len(pumped) == 2, pumped  # two pulses, split
    wev = [p[1]["action"] for p in published if p[0].endswith("/water")]
    assert wev.count("dose") == 2 and "cycle_done" in wev and "refill" in wev, wev
    for k, v in saved.items():
        setattr(settings, k, v)
    published.clear()

    # 5. on trial: online every wake, proven after the first
    trial[0] = "trial"
    wake()
    assert "latest" in topics() and trial[0] == "ok"

    # r15 probe results reach a history row (no bluetooth module in this fake: "no")
    hist = [r for p in all_published if p[0].endswith("/history") for r in p[1]["readings"]]
    probe_rows = [r for r in hist if "ble" in r]
    assert probe_rows and probe_rows[0]["ble"] == "no" and "ble_err" in probe_rows[0], probe_rows[:1]
    assert sum(1 for r in hist if "compile_kBps" in r or "compile_err" in r) == 1  # once only
    assert any("t_enviro" in r and "als" in r for r in hist)

    # 9. clock 94 min slow (17 Dec): the next upload corrects it and says so
    published.clear()
    broker_up[0] = True
    ntp_ahead_min[0] = 94
    before = clock[0]
    for _ in range(100):
        wake()
        if any(p[0].endswith("/event") for p in published):
            break
    ev = [p[1] for p in published if p[0].endswith("/event")]
    assert ev and ev[-1]["event"] == "clock_fixed" and ev[-1]["trigger"] == "+5640 s", ev
    assert ev[-1]["clock_fix_s"] == 5640
    st = json.load(open("detect.json"))
    base = 1797379200 // 60  # the fake helpers' minute 0
    # stored as the corrected minute (old minute + 94), i.e. no more than one nap before now
    assert 0 < base + clock[0] - st["last_upload"] <= 5, (st["last_upload"] - base, clock[0])
    ntp_ahead_min[0] = 0  # now right: no more fixes
    published.clear()
    for _ in range(8):
        wake()
    assert not any(p[0].endswith("/event") and p[1]["event"] == "clock_fixed" for p in published)
    # 10. r16 report by exception: a damp spell -> humid/mould events with their fields;
    #     a shower -> event_update every 5 min; the heartbeat rides on the update check
    published.clear()
    ntp_ahead_min[0] = None
    humidity[0] = 74  # damp but no condensation (spread ~5)
    t0 = clock[0]
    while clock[0] < t0 + 200:
        wake()
    ev = [p[1] for p in published if p[0].endswith("/event")]
    names = [e["event"] for e in ev]
    assert "humid_start" in names and "mould_risk_start" in names, names
    assert [e for e in ev if e["event"] == "mould_risk_start"][0]["minutes"] >= 180
    humidity[0] = 55
    for _ in range(12):
        wake()
    names = [p[1]["event"] for p in published if p[0].endswith("/event")]
    assert "humid_end" in names and "mould_risk_end" in names, names
    published.clear()
    for h in (60, 75, 90, 92, 92, 92, 92, 92, 92, 92, 92, 92, 92):
        humidity[0] = h
        wake()
    names = [p[1]["event"] for p in published if p[0].endswith("/event")]
    assert "shower_start" in names and "event_update" in names, names
    humidity[0] = 55
    for _ in range(40):
        wake()
    published.clear()
    last_check[0] = 1000.0 - 7 * 3600  # an update check is due now
    wake()
    latest = [p[1] for p in published if p[0] == "enviro/bathroom-pothos"]
    assert latest and latest[-1]["reason"] == "heartbeat", published
    assert "pressure_trend_3h" in latest[-1]["readings"]
    last_check[0] = 1000.0
    published.clear()
    for _ in range(10):
        wake()
    assert published == [], "quiet again after the heartbeat"

    # 11. broker down with an event pending: retries back off (not a Wi-Fi join every 5 min)
    published.clear()
    joins = [0]
    import types as _ty
    broker_up[0] = False
    humidity[0] = 55
    for _ in range(3):
        wake()
    st = json.load(open("detect.json"))
    st["pending_events"] = [["battery_low", "VSYS 3.85 V", "2026-12-16T00:00:00Z", {"voltage": 3.85}]]
    st["fails"] = 0
    json.dump(st, open("detect.json", "w"))
    tries = 0
    t0 = clock[0]
    while clock[0] < t0 + 300:
        before = json.load(open("detect.json")).get("fails", 0)
        wake()
        if json.load(open("detect.json")).get("fails", 0) > before:
            tries += 1
    assert 3 <= tries <= 9, tries  # 5, 10, 20, 40, then hourly (round 5) -> ~8, not 60
    broker_up[0] = True
    while not any(p[0].endswith("/event") for p in published) and clock[0] < t0 + 1000:
        wake()
    ev = [p[1] for p in published if p[0].endswith("/event")]
    assert ev and ev[0]["event"] == "battery_low" and ev[0]["voltage"] == 3.85, ev
    assert json.load(open("detect.json"))["fails"] == 0

    # 12. dead temperature/RH sensor: the wake carries on and reports sensor_fault once
    published.clear()
    sensor_dead[0] = True
    for _ in range(4):
        wake()
    ev = [p[1]["event"] for p in published if p[0].endswith("/event")]
    assert ev.count("sensor_fault") == 1, ev
    sensor_dead[0] = False

    # 13. Hubert's ask: trial -> proven -> heartbeat -> a failed heartbeat backs off and
    #     retries within the hour (not 6.5 h later), never every wake
    published.clear()
    trial[0] = "trial"
    wake()
    assert trial[0] == "ok"  # proven on its first upload
    for _ in range(13):  # an hour of quiet wakes
        wake()
    last_check[0] = 1000.0 - 7 * 3600
    wake()
    hb = [p[1] for p in published if p[0] == "enviro/bathroom-pothos"]
    assert hb and hb[-1]["reason"] == "heartbeat", [(h["reason"], h["timestamp"]) for h in hb]
    last_check[0] = 1000.0
    published.clear()
    broker_up[0] = False
    t0 = clock[0]
    while clock[0] < t0 + 400:  # past the next heartbeat: it fails
        before = json.load(open("detect.json")).get("fails", 0)
        wake()
    fails_at = json.load(open("detect.json")).get("fails", 0)
    attempts = []
    t1 = clock[0]
    while clock[0] < t1 + 300:
        before = json.load(open("detect.json")).get("fails", 0)
        wake()
        if json.load(open("detect.json")).get("fails", 0) > before:
            attempts.append(clock[0])
    gaps = [b - a for a, b in zip(attempts, attempts[1:])]
    assert attempts and all(g <= 65 for g in gaps) and len(attempts) <= 8, (fails_at, attempts)
    broker_up[0] = True
    wake_until = clock[0] + 70
    while clock[0] < wake_until and not published:
        wake()
    assert published and json.load(open("detect.json"))["fails"] == 0, "recovered within the hour"

    # events: QoS 1, with id and age_s; retained payload carries the states
    published.clear(); qos_seen.clear()
    for h in (60, 75, 90, 92, 92):
        humidity[0] = h
        wake()
    ev = [p[1] for p in published if p[0].endswith("/event")]
    assert ev and all("id" in e and "age_s" in e for e in ev), ev
    assert all(q == 1 for t, q in qos_seen if t.endswith("/event"))
    for e in [p[1] for p in all_published if p[0].endswith("/event")]:  # HA reads RH from the event
        assert all(k in e for k in ("temperature", "humidity", "dew_point", "spread")), e
    ids = [e["id"] for e in ev]
    assert len(set(ids)) == len(ids)
    r = [p[1] for p in published if p[0] == "enviro/bathroom-pothos"][-1]["readings"]
    assert "humid" in r and "mould_risk" in r and "ota_version" in r
    humidity[0] = 55
    for _ in range(40):
        wake()

    # 15. round 3: a humid winter day: check-ins every 10 min for the first hour, then every 30
    published.clear()
    humidity[0] = 72
    t0 = clock[0]
    while clock[0] < t0 + 8 * 60:
        wake()
    ups = [p[1] for p in published if p[0].endswith("/event") and p[1]["event"] == "event_update"]
    mins = [int(u["timestamp"][11:13]) * 60 + int(u["timestamp"][14:16]) for u in ups]
    gaps = [(b - a) % 1440 for a, b in zip(mins, mins[1:])]
    assert gaps and gaps[0] <= 10 and gaps[-1] >= 30, gaps
    assert all(g >= 30 for g in gaps[-8:]) and len(ups) <= 26, (len(ups), gaps)  # not 48 in 8 h

    # 16. round 3: the sensor sticks during the spell: the check-ins stop, the heartbeat stays
    sensor_stuck[0] = pressure_stuck[0] = True
    for _ in range(40):  # stuck_min (120) passes
        wake()
    published.clear()
    for _ in range(36):  # 3 h more
        wake()
    ups = [p for p in published if p[0].endswith("/event") and p[1]["event"] == "event_update"]
    assert ups == [], len(ups)
    sensor_stuck[0] = pressure_stuck[0] = False
    humidity[0] = 55
    for _ in range(40):
        wake()

    # 18. Gemini: air just above its dew point but no event (spread 3-4 C): fast mode
    #     stops after an hour, not a wake every minute for ever
    humidity[0] = 70.0
    t0 = clock[0]
    while clock[0] < t0 + 360:  # creeps up to 79 % (spread ~3.8) over 3 h: no event ever starts
        humidity[0] = min(79.0, 70.0 + (clock[0] - t0) * 0.05)
        wake()
    assert json.load(open("detect.json")).get("event_since") is None  # really no event
    assert next_sleep[0] is None, "still waking every minute after 6 h just above dew point"
    humidity[0] = 55
    for _ in range(40):
        wake()

    # 19. round 4: a still room (temperature and RH unchanged) with pressure moving is not "stuck"
    published.clear()
    sensor_stuck[0] = True
    humidity[0] = 60
    for _ in range(40):
        wake()
    ev = [p[1]["event"] for p in published if p[0].endswith("/event")]
    assert "sensor_fault" not in ev, ev
    sensor_stuck[0] = False

    # 20. round 4: readings flickering across the fast-mode line (spread ~4 C) don't reset its
    #     60-min cap: not a wake a minute for 6 h
    humidity[0] = 70.0
    t0 = clock[0]
    while clock[0] < t0 + 180:  # creep up slowly, no event
        humidity[0] = min(78.0, 70.0 + (clock[0] - t0) * 0.05)
        wake()
    n, t1 = 0, clock[0]
    while clock[0] < t1 + 360:
        humidity[0] = 76.0 if n % 10 == 9 else 78.0
        wake()
        n += 1
    assert json.load(open("detect.json")).get("event_since") is None  # really no event
    assert n < 120, n  # 1-min wakes would be ~360
    humidity[0] = 55
    for _ in range(40):
        wake()

    # 21. round 5: a long outage in a humid room: back within the hour once the network
    #     returns (not 6.5 h), and one Wi-Fi join per retry
    humidity[0] = 75
    for _ in range(80):
        wake()
    joins = [0]
    broker_up[0] = False
    t0 = clock[0]
    while clock[0] < t0 + 10 * 60:
        before = json.load(open("detect.json")).get("fails", 0)
        wake()
        if json.load(open("detect.json")).get("fails", 0) > before:
            joins[0] += 1
    assert joins[0] <= 20, joins[0]  # about hourly, not every 10 or 30 min
    broker_up[0] = True
    published.clear()
    t1 = clock[0]
    while not published and clock[0] < t1 + 400:
        wake()
    assert published and clock[0] - t1 <= 65, clock[0] - t1

    # 22. round 5: one bad reading in a humid spell pauses the check-ins, it doesn't restart the spell
    st = json.load(open("detect.json"))
    since = st["damp_since"]
    sensor_dead[0] = True
    wake()
    sensor_dead[0] = False
    wake()
    assert json.load(open("detect.json"))["damp_since"] == since
    humidity[0] = 55
    for _ in range(40):
        wake()

    # 23. round 5: a clock jump back (not made by the clock fix) restarts the timers and
    #     doesn't strand a heartbeat retry
    broker_up[0] = False
    last_check[0] = 1000.0 - 7 * 3600
    for _ in range(3):
        wake()
    last_check[0] = 1000.0
    st = json.load(open("detect.json"))
    assert st.get("hb_retry_at") is not None and st.get("fails", 0) > 0
    broker_up[0] = True
    clock[0] -= 300  # the board's clock jumps back 5 h
    published.clear()
    wake()
    assert any(p[0] == "enviro/bathroom-pothos" for p in published), "retry stranded by the jump"
    for _ in range(40):
        wake()

    # 17. round 3: clock_fixed gets the highest id of its upload (HA keeps "drop id <= last seen")
    published.clear()
    humidity[0] = 72
    for _ in range(14):
        wake()
    ntp_ahead_min[0] = 3
    while not any(p[0].endswith("/event") and p[1]["event"] == "clock_fixed" for p in published):
        wake()
    ntp_ahead_min[0] = None
    ev = [p[1] for p in published if p[0].endswith("/event")]
    assert ev[-1]["event"] == "clock_fixed" and ev[-1]["id"] == max(e["id"] for e in ev), \
        [(e["event"], e["id"]) for e in ev]
    humidity[0] = 55
    for _ in range(40):
        wake()

    shutil.rmtree(d)
    print("app.py: all wake scenarios ok")


if __name__ == "__main__":
    main()
