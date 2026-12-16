# Runs board/app.py on the Mac against fake Enviro / ota / MQTT modules, wake after wake.
#   python3 tests/test_app.py
import json, os, sys, tempfile, types, shutil

BOARD = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "board"))
APP = open(os.path.join(BOARD, "app.py")).read()
sys.path.insert(0, BOARD)

published = []          # (topic, payload, retain)
broker_up = [True]
clock = [0]             # minutes since 2026-12-16 00:00
humidity = [60.0]
trial = ["ok"]


def fake_modules():
    m = {}
    m["ujson"] = json
    m["time"] = types.SimpleNamespace(sleep=lambda s: None)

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
        def publish(self, topic, msg, retain=False):
            published.append((topic, json.loads(msg), retain))
        def disconnect(self): pass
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
    enviro.get_sensor_readings = lambda: {"temperature": 21.0, "humidity": humidity[0], "pressure": 1006.0,
                                          "luminance": 3.0, "moisture_a": None, "voltage": 4.4,
                                          "last_wake_end": "asleep", "ota_version": 12, "ota_status": "ok"}
    class Slept(Exception): pass
    enviro.Slept = Slept
    def sleep(t=None): raise Slept()
    enviro.sleep = sleep
    def exception(e): raise e
    enviro.exception = exception
    enviro.halt = lambda msg: sleep()
    m["enviro"], m["enviro.helpers"], m["enviro.mqttsimple"] = enviro, helpers, mqtt

    ota = types.ModuleType("ota")
    ota.awake_limit_s = 180
    ota.set_deadline = lambda s: None
    ota.load_state = lambda: {"status": trial[0]}
    def proven(): trial[0] = "ok"
    ota.proven = proven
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
    clock[0] += 1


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

    # 2. quiet minutes: offline until the heartbeat (30 min)
    for _ in range(29):
        wake()
    assert published == [], topics()
    wake()  # minute 30
    hist = [p for p in published if p[0].endswith("/history")]
    assert sum(len(p[1]["readings"]) for p in hist) == 30, [len(p[1]["readings"]) for p in hist]
    assert all(len(p[1]["readings"]) <= 30 for p in hist)
    assert not os.path.exists("minutes.txt")
    published.clear()

    # 3. a shower: event goes out at once, then every minute, then shower_end
    for h in (75, 88, 92, 92, 85, 75, 66, 63, 62):
        humidity[0] = h
        wake()
    ev = [p[1]["event"] for p in published if p[0].endswith("/event")]
    assert ev[0] == "shower_start", ev
    assert "shower_end" in ev and "condensation_risk" in ev, ev
    latest_n = sum(1 for p in published if p[0] == "enviro/bathroom-pothos")
    assert latest_n >= 6, latest_n
    published.clear()

    # 4. broker down during a quiet spell: readings kept, sent at the next heartbeat
    humidity[0] = 60
    for _ in range(5):
        wake()  # let condensation clear
    published.clear()
    broker_up[0] = False
    for _ in range(40):
        wake()
    broker_up[0] = True
    for _ in range(40):
        wake()
    n = sum(len(p[1]["readings"]) for p in published if p[0].endswith("/history"))
    assert n >= 40, n
    published.clear()

    # 5. on trial: online every wake, proven after the first
    trial[0] = "trial"
    wake()
    assert "latest" in topics() and trial[0] == "ok"

    shutil.rmtree(d)
    print("app.py: all wake scenarios ok")


if __name__ == "__main__":
    main()
