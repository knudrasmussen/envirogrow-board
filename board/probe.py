# One-off measurements for r15 (17 Dec 2026). Results go into the next kept
# history row, so they reach enviro/<nickname>/history.
#   compile_bench(): how fast this board turns .py source into code, so we
#     know how much of the 3.4 s start-up is compiling (r16 decides on .mpy).
#   ble_probe(): does this MicroPython build have Bluetooth? Free RAM before
#     and after switching it on, start-up time, then a few seconds of
#     advertising as "pothos-ble-test" so heimdall can measure the range.
import time

PROBE_FILE = "probe.json"
BLE_RUNS = 24          # once an hour for a day, then stop
BLE_SECONDS = 8
NAME = b"pothos-ble-test"


def load():
    try:
        import ujson
        with open(PROBE_FILE) as f:
            return ujson.load(f)
    except Exception:
        return {}


def save(p):
    try:
        import ujson
        with open(PROBE_FILE, "w") as f:
            ujson.dump(p, f)
    except Exception:
        pass


def compile_bench(path="water.py"):
    """Source bytes compiled per ms (= kB/s), timing one real module."""
    import gc
    with open(path) as f:
        src = f.read()
    gc.collect()
    t0 = time.ticks_ms()
    compile(src, path, "exec")
    ms = max(1, time.ticks_diff(time.ticks_ms(), t0))
    return {"compile_kBps": round(len(src) / ms, 1), "compile_ms": ms, "compile_bytes": len(src)}


def ble_probe(seconds=BLE_SECONDS):
    import gc
    gc.collect()
    r = {"ble": "no", "mem_before": gc.mem_free()}
    try:
        import bluetooth
    except Exception as e:
        r["ble_err"] = ("import: %s" % e)[:80]
        return r
    b = None
    try:
        t0 = time.ticks_ms()
        b = bluetooth.BLE()
        b.active(True)
        r["ble_on_ms"] = time.ticks_diff(time.ticks_ms(), t0)
        gc.collect()
        r["mem_after"] = gc.mem_free()
        adv = b"\x02\x01\x06" + bytes((len(NAME) + 1, 0x09)) + NAME  # flags + full name
        t1 = time.ticks_ms()
        b.gap_advertise(100000, adv_data=adv)  # every 100 ms
        r["ble_adv_ms"] = time.ticks_diff(time.ticks_ms(), t1)
        r["ble"] = "yes"
        time.sleep(seconds)
    except Exception as e:
        r["ble_err"] = str(e)[:80]
    finally:
        try:
            if b:
                b.gap_advertise(None)
                b.active(False)
        except Exception:
            pass
    return r


def active():
    """True while the measurements are still running (24 h after install)."""
    return load().get("ble_runs", 0) < BLE_RUNS


def run(minute, set_deadline=None, update_due=False):
    """Call near the end of a wake, radio off. Returns a dict to report, or {}.
    update_due: an update check follows this wake, so leave the radio alone."""
    p = load()
    out = {}
    if not p.get("bench_done"):
        p["bench_done"] = True  # first, so a crash in it can't repeat every wake
        save(p)
        try:
            out.update(compile_bench())
        except Exception as e:
            out["compile_err"] = str(e)[:80]
    hour = minute // 60
    if p.get("ble_runs", 0) < BLE_RUNS and p.get("ble_hour") != hour and not update_due:
        p["ble_runs"] = p.get("ble_runs", 0) + 1
        p["ble_hour"] = hour
        save(p)  # before the radio: a hang can't make it retry every wake
        if set_deadline:
            set_deadline(60)
        out.update(ble_probe())
        out["ble_run"] = p["ble_runs"]
    return out
