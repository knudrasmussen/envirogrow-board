# python3 tests/test_rules.py
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "board"))
import rules

C = dict(rules.DEFAULTS)


def run(rhs, start=0, every=5, rs=None, **extra):
    rs = {} if rs is None else rs
    out = []
    for i, rh in enumerate(rhs):
        m = start + i * every
        r = {"temperature": 20 + (i % 3) * 0.1, "humidity": rh, "voltage": 4.9, "ota_status": "ok"}
        r.update(extra)
        out += [(m, e[0], e[2]) for e in rules.step(rs, m, r, C)]
    return out, rs


def names(out):
    return [e[1] for e in out]


# humid spell: 30 min at 72 % -> humid_start; 30 min under 65 % -> humid_end
out, rs = run([72] * 8 + [60] * 8)
assert names(out) == ["humid_start", "humid_end"], out
assert out[0][0] == 30 and out[1][2]["minutes"] == 40  # 0..35 high, clear from 40: the wait isn't counted

# a brief dip (5 min) doesn't reset the 3 h mould clock; mould risk then clears
out, rs = run([75] * 20 + [68] + [75] * 20 + [55] * 8)
assert names(out) == ["humid_start", "mould_risk_start", "humid_end", "mould_risk_end"], out
mould = [e for e in out if e[1] == "mould_risk_start"][0]
assert mould[0] == 180 and mould[2]["minutes"] == 180, mould

# a long dip (15 min at 68 %) restarts the clock: no mould risk at 3 h
out, rs = run([75] * 20 + [68] * 3 + [75] * 18)
assert "mould_risk_start" not in names(out), out

# 66-69 %: neither high nor clear -> no end events
out, rs = run([72] * 8 + [67] * 20)
assert names(out) == ["humid_start"], out

# battery: low once a day, critical once a day
rs = {}
ev = []
for m in range(0, 2 * 1440, 60):
    ev += [e[0] for e in rules.step(rs, m, {"temperature": 20 + m % 7, "humidity": 50, "voltage": 3.8, "ota_status": "ok"}, C)]
assert ev.count("battery_low") == 2, ev
rs = {}
ev = [e[0] for e in rules.step(rs, 0, {"temperature": 20, "humidity": 50, "voltage": 3.5, "ota_status": "ok"}, C)]
assert ev == ["battery_critical"], ev

# sensor faults
rs = {}
ev = [e[0] for e in rules.step(rs, 0, {"temperature": None, "humidity": None, "voltage": 4.9}, C)]
ev += [e[0] for e in rules.step(rs, 5, {"temperature": None, "humidity": None, "voltage": 4.9}, C)]
assert ev == ["sensor_fault"], ev  # once a day
rs = {}
ev = []
for m in range(0, 300, 5):
    ev += [e[0] for e in rules.step(rs, m, {"temperature": 20.0, "humidity": 50.0, "voltage": 4.9}, C)]
assert ev == ["sensor_fault"], ev  # stuck, reported once

# updates: nothing on the first run; installed / rolled back after
rs = {}
assert rules.step(rs, 0, {"temperature": 20, "humidity": 50, "ota_status": "trying release 16", "ota_version": 16}, C) == []
e = rules.step(rs, 5, {"temperature": 20.1, "humidity": 50, "ota_status": "updated to 16", "ota_version": 16}, C)
assert [x[0] for x in e] == ["update_installed"] and e[0][2]["ota_version"] == 16
assert rules.step(rs, 10, {"temperature": 20.2, "humidity": 50, "ota_status": "updated to 16", "ota_version": 16}, C) == []
e = rules.step(rs, 15, {"temperature": 20.3, "humidity": 50, "ota_status": "rolled back 17: crashed", "ota_version": 16}, C)
assert [x[0] for x in e] == ["update_rolled_back"]

# clock shift moves the timers
rs = {"high_since": 100, "clear_since": None, "tr_since": 90}
rules.shift(rs, 94)
assert rs["high_since"] == 194 and rs["tr_since"] == 184 and rs["clear_since"] is None

# pressure trend over 3 h
h = []
for m in range(0, 200, 5):
    t = rules.pressure_trend(h, m, 1000.0 - m / 60)  # falling 1 hPa an hour
assert t == -3.0, t
assert rules.pressure_trend([], 0, 1000.0) is None
print("rules: all passed")
