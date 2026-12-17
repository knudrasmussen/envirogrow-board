# watering.py - the board side of watering: probes, pumps, state, settings.
# Decisions are in water.py (pure logic). Called once per wake by app.py.
import os, ujson
import enviro
import water

STATE = "water.json"
LOCKS = "water_locks.json"   # kept apart, so a lost state file can't clear a lock
LETTERS = ("A", "B", "C")


def setting(name, default):
    try:
        import settings
        return getattr(settings, name, default)
    except Exception:
        return default


def load():
    try:
        with open(STATE) as f:
            st = ujson.load(f)
        if "ch" in st:
            return st, False
    except OSError:
        # missing: fine on the very first run; after that it means state was lost
        return water.new_state(), exists_marker()
    except Exception:
        pass
    return water.new_state(), True  # corrupt: bottle unknown, nothing waters until a refill


def exists_marker():
    try:
        os.stat(STATE + ".seen")
        return True
    except OSError:
        return False


def _write(path, obj):
    with open(path + ".tmp", "w") as f:
        ujson.dump(obj, f)
    os.rename(path + ".tmp", path)


def load_locks():
    try:
        with open(LOCKS) as f:
            return ujson.load(f)
    except Exception:
        return {}


def shift_minutes(d):
    """The clock was corrected by d minutes: keep cycle timers their real length."""
    st, lost = load()
    if lost:
        return
    for k in ("latest_min", "last_flush_min", "probe_min"):
        if isinstance(st.get(k), int):
            st[k] += d
    for c in st["ch"].values():
        for k in ("at", "last_dose_min"):
            if isinstance(c.get(k), int):
                c[k] += d
    save(st)


def save(st):
    _write(STATE, st)
    locks = {ch: c["lock"] for ch, c in st["ch"].items() if c.get("state") == "locked"}
    if locks != load_locks():
        _write(LOCKS, locks)
    if not exists_marker():
        with open(STATE + ".seen", "w") as f:
            f.write("1")


def run(reading, minute, now):
    """Reads probes if due, decides, runs at most one pump pulse. Fills the
    reading's moisture/probe/bottle fields. Returns (events, wake_in)."""
    user = {k: setting(k, v) for k, v in water.DEFAULTS.items()}
    cfg, problems = water.config(user)
    st, lost = load()
    events = []
    if "cmd_baseline" not in st:  # first run or lost state
        st = water.baseline(st, cfg, load_locks())
        test0 = setting("pump_test", None)
        st["pump_test_id"] = test0.get("id", 0) if isinstance(test0, dict) else 0
    if lost:
        events.append({"channel": None, "action": "alert", "reason": "state_lost: bottle unknown until a refill"})
    if problems:
        enviro.logging.error("! water settings: " + "; ".join(problems))
        if st.get("problems_day") != minute // 1440:
            st["problems_day"] = minute // 1440
            events.append({"channel": None, "action": "alert", "reason": "bad settings: " + "; ".join(problems)})

    # which channels to read: enabled ones, hourly or during a cycle; all three
    # every wake while calibrating
    raw_every = bool(setting("probe_raw_every_wake", False))
    probes = {}
    if raw_every or water.needs_probes(st, cfg, minute, st.get("probe_min"), setting("probe_read_minutes", 60)):
        from enviro.boards import grow
        st["probe_min"] = minute
        for i, ch in enumerate(LETTERS):
            if ch not in cfg["channels"] and not raw_every:
                continue
            raw, n = grow.read_probe(i)
            status, pct = water.probe(raw, n, cfg["cal"].get(ch, {}))
            probes[ch] = (status, pct, raw)
            reading["moisture_" + ch.lower()] = pct
            reading["moisture_raw_" + ch.lower()] = raw
            reading["probe_" + ch.lower()] = status

    # pump cut off by a restart? (stage marker from the previous wake)
    lwe = getattr(enviro, "last_wake_end", None) or ""
    interrupted = lwe[5:] if lwe.startswith("pump_") and lwe[5:] in LETTERS else None

    import machine
    t = machine.RTC().datetime()  # (y, mo, d, wd, h, mi, s, sub), UTC
    ctx = {"minute": minute, "y": t[0], "mo": t[1], "d": t[2], "h": t[4],
           "temp": reading.get("temperature"), "rh": reading.get("humidity"),
           "vsys": reading.get("voltage"), "usb": bool(enviro.vbus_present),
           "clock_ok": enviro.is_clock_set(), "lux_today": reading.get("luminance"),
           "interrupted": interrupted, "cmd_refill_id": st.get("cmd_refill_id")}
    st, evs, pump, wake_in = water.step(st, ctx, probes, cfg)
    events += evs

    # pump calibration: only on USB (someone is there), once per new id
    test = setting("pump_test", None)
    if isinstance(test, dict) and test.get("id", 0) > st.get("pump_test_id", 0) and test.get("channel") in LETTERS:
        st["pump_test_id"] = test["id"]
        secs = test.get("seconds", 10)
        if pump is not None:
            events.append({"channel": test["channel"], "action": "alert",
                           "reason": "pump_test postponed: a watering pulse runs this wake"})
            st["pump_test_id"] = test["id"] - 1  # tried again next wake
        elif enviro.vbus_present and isinstance(secs, (int, float)) and 1 <= secs <= 30:
            pump = (test["channel"], secs, None)
            if st["bottle_ml"] is not None:
                cal = cfg["cal"].get(test["channel"], {})
                st["bottle_ml"] -= max(0, secs - cal.get("prime_s", 0)) * cal.get("ml_per_s", 0)
            events.append({"channel": test["channel"], "action": "pump_test", "reason": "%s s" % secs,
                           "vsys": reading.get("voltage")})
        else:
            events.append({"channel": test["channel"], "action": "alert",
                           "reason": "pump_test refused: needs USB power and 1-30 s"})

    # keep moisture fields steady between hourly probe reads (HA sensors stay known)
    last = st.setdefault("last_probe", {})
    for ch, (status, pct, raw) in probes.items():
        last[ch] = [status, pct, raw]
    for ch, v in last.items():
        reading["moisture_" + ch.lower()] = v[1]
        reading["moisture_raw_" + ch.lower()] = v[2]
        reading["probe_" + ch.lower()] = v[0]
    save(st)  # before the pump: a restart mid-pulse must find the cycle recorded
    if pump:
        import ota
        from enviro.boards import grow
        ch, secs, ml = pump
        ota.set_deadline(int(secs) + 60)
        enviro.set_stage("pump_" + ch)
        try:
            grow.run_pump(LETTERS.index(ch), secs)
        finally:
            enviro.set_stage("awake")
            ota.set_deadline(ota.awake_limit_s)

    reading.update(water.summary(st, cfg))
    for e in events:
        e["timestamp"] = now
    return events, wake_in


def note_command(msg):
    """Called with a retained message from enviro/<nickname>/cmd."""
    try:
        cmd = ujson.loads(msg)
        rid = int(cmd.get("refill_id", 0))
    except Exception:
        return
    st, lost = load()
    if not lost and rid > (st.get("cmd_refill_id") or 0):
        st["cmd_refill_id"] = rid
        save(st)
