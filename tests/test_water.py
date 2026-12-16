# Mac tests for board/water.py:  python3 tests/test_water.py
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "board"))
import water

CAL = {"dry_ms": 20.0, "wet_ms": 80.0, "ml_per_s": 2.0, "prime_s": 3.0, "volts": 4.5}


def cfg(**kw):
    base = {"water_auto": True, "channels": {"A": "pothos-1"}, "cal": {"A": dict(CAL)}}
    base.update(kw)
    c, problems = water.config(base)
    assert not problems or kw.get("_allow"), problems
    return c


def ctx(minute, h=9, mo=6, **kw):
    # minute counts from a Monday 00:00 UTC; h is UTC hour of that minute's day
    d = {"minute": minute, "y": 2027, "mo": mo, "d": 10, "h": h, "temp": 20.0, "rh": 60.0,
         "vsys": 4.4, "usb": False, "clock_ok": True, "lux_today": 500, "interrupted": None,
         "cmd_refill_id": None}
    d.update(kw)
    return d


def at(day, hour, minute=0):
    return day * 1440 + hour * 60 + minute


def pct_probe(pct):
    raw = 20 + pct / 100 * 60
    return {"A": water.probe(raw, 10, CAL)[:2] + (raw,)}


def run(st, c, day, hour, minute, pct, **kw):
    return water.step(st, ctx(at(day, hour, minute), h=hour, **kw), pct_probe(pct), c)


def full():
    st = water.new_state()
    st["bottle_ml"] = 750.0
    return st


def actions(evs):
    return [e["action"] for e in evs]


def test_probe_faults_never_water():
    assert water.probe(None, 0, CAL) == ("fault", None)        # no pulses (unplugged)
    assert water.probe(50, 3, CAL)[0] == "fault"               # too few intervals
    assert water.probe(500, 10, CAL)[0] == "fault"             # out of band
    assert water.probe(21, 10, CAL)[0] == "fault"              # in open air (~2 %)
    assert water.probe(50, 10, {})[0] == "uncalibrated"
    assert water.probe(50, 10, CAL) == ("ok", 50.0)
    st = full(); c = cfg()
    st, ev, pump, _ = water.step(st, ctx(at(0, 9), h=9), {"A": ("fault", None, None)}, c)
    assert pump is None and "fault" in actions(ev)


def test_full_cycle_two_pulses_then_flow_check():
    st = full(); c = cfg()
    st, ev, pump, wake = run(st, c, 0, 8, 30, 30)  # 08:30 UTC in June = 09:30 BST
    assert pump and pump[0] == "A" and wake == 15
    assert actions(ev) == ["dose"]
    st, ev, pump, wake = run(st, c, 0, 8, 45, 32)
    assert pump and actions(ev) == ["dose"] and wake == 30
    st, ev, pump, wake = run(st, c, 0, 9, 15, 55)
    assert pump is None and actions(ev) == ["cycle_done"]
    assert st["ch"]["A"]["state"] == "idle"
    assert abs(st["bottle_ml"] - (750 - 25)) < 0.5


def test_flow_fail_locks_and_refill_does_not_unlock():
    st = full(); c = cfg()
    st, *_ = run(st, c, 0, 8, 30, 30)
    st, *_ = run(st, c, 0, 8, 45, 30)
    st, ev, pump, _ = run(st, c, 0, 9, 15, 31)  # no rise
    assert "locked" in actions(ev) and st["ch"]["A"]["lock"] == "flow_fail"
    c2 = cfg(refill_id=1)
    st, ev, pump, _ = run(st, c2, 3, 8, 30, 30)
    assert "refill" in actions(ev) and pump is None and st["ch"]["A"]["state"] == "locked"
    c3 = cfg(refill_id=1, water_reset_id=1)
    st, ev, pump, _ = run(st, c3, 3, 8, 35, 30)
    assert "unlocked" in actions(ev) and pump is not None


def test_ids_only_act_when_they_grow():
    st = full(); c = cfg(refill_id=5)
    st, ev, *_ = run(st, c, 0, 3, 0, 60)
    assert "refill" in actions(ev)
    st["bottle_ml"] = 300.0
    st, ev, *_ = run(st, cfg(refill_id=4), 0, 4, 0, 60)  # rollback to older settings
    assert "refill" not in actions(ev) and st["bottle_ml"] == 300.0
    st, ev, *_ = run(st, cfg(refill_id=4), 0, 5, 0, 60, cmd_refill_id=6)  # MQTT command
    assert "refill" in actions(ev) and st["bottle_ml"] == 750.0


def test_window_temperature_battery_clock():
    c = cfg()
    st, ev, pump, _ = run(full(), c, 0, 14, 0, 30)
    assert pump is None and ev == []                     # outside window: quiet
    st, ev, pump, _ = run(full(), c, 0, 8, 30, 30, temp=15.0)
    assert pump is None and "too cold" in ev[0]["reason"]
    st, ev, pump, _ = run(full(), c, 0, 8, 30, 30, vsys=3.3)
    assert pump is None and "battery_low_for_pump" in ev[0]["reason"]
    st, ev, pump, _ = run(full(), c, 0, 8, 30, 30, clock_ok=False)
    assert pump is None and "clock" in ev[0]["reason"]
    st = full(); st["latest_min"] = at(5, 0)              # clock went backwards
    st, ev, pump, _ = run(st, c, 0, 8, 30, 30)
    assert pump is None


def test_bst_and_winter_window():
    assert water.uk_offset_hours(2027, 6, 10, 9) == 1
    assert water.uk_offset_hours(2027, 12, 10, 9) == 0
    assert water.uk_offset_hours(2027, 3, 28, 0) == 0 and water.uk_offset_hours(2027, 3, 28, 1) == 1
    assert water.uk_offset_hours(2027, 10, 31, 0) == 1 and water.uk_offset_hours(2027, 10, 31, 1) == 0
    c = cfg()
    st, ev, pump, _ = water.step(full(), ctx(at(0, 7, 30), h=7, mo=12), pct_probe(30), c)
    assert pump is None  # 07:30 GMT in December: before 08:00
    st, ev, pump, _ = water.step(full(), ctx(at(0, 8, 30), h=8, mo=12), pct_probe(30), c)
    assert pump and abs(pump[2] - 7.5) < 0.2  # winter dose 15 ml -> 7.5 per pulse


def test_min_days_and_caps():
    st = full(); c = cfg()
    st, *_ = run(st, c, 0, 8, 30, 30)
    st, *_ = run(st, c, 0, 8, 45, 30)
    st, *_ = run(st, c, 0, 9, 15, 50)
    st, ev, pump, _ = run(st, c, 1, 8, 30, 30)
    assert pump is None and "watered" in ev[0]["reason"]
    st, ev, pump, _ = run(st, c, 2, 8, 30, 30)
    assert pump is None  # 2 days are counted from the end of the last cycle (09:15)
    st, ev, pump, _ = run(st, c, 2, 9, 30, 30)
    assert pump is not None


def test_bottle_unknown_and_stop():
    c = cfg()
    st, ev, pump, _ = run(water.new_state(), c, 0, 8, 30, 30)
    assert pump is None and "bottle unknown" in ev[0]["reason"]
    st = full(); st["bottle_ml"] = 60.0
    st, ev, pump, _ = run(st, c, 0, 8, 30, 30)
    assert pump is None and ev[0]["action"] == "bottle_empty"


def test_auto_off_logs_would_dose_once_a_day():
    c = cfg(water_auto=False)
    st = full()
    st, ev, pump, _ = run(st, c, 0, 8, 30, 30)
    assert pump is None and actions(ev) == ["would_dose"]
    st, ev, pump, _ = run(st, c, 0, 9, 30, 30)
    assert ev == []


def test_bad_setting_switches_watering_off():
    c, problems = water.config({"water_auto": True, "channels": {"A": "p"}, "trigger_pct": 350})
    assert problems and c["water_auto"] is False


def test_pump_interrupted_locks():
    st = full(); c = cfg()
    st, ev, pump, _ = water.step(st, ctx(at(0, 8, 30), h=8, interrupted="A"), pct_probe(30), c)
    assert pump is None and st["ch"]["A"]["lock"] == "pump_interrupted"


def test_unexpected_rise():
    st = full(); c = cfg()
    st, *_ = run(st, c, 0, 3, 0, 40)
    st, ev, *_ = run(st, c, 0, 4, 0, 70)
    assert ev and ev[0]["action"] == "alert" and "unexpected_rise" in ev[0]["reason"]


def test_pulse_capped_and_voltage_scaled():
    secs, ml = water.pulse_plan(CAL, 12.5, 4.5, 20)
    assert abs(secs - (3 + 6.25)) < 0.1 and abs(ml - 12.5) < 0.1
    secs2, ml2 = water.pulse_plan(CAL, 12.5, 3.6, 20)
    assert secs2 > secs  # weaker cells: longer run for the same ml
    secs3, ml3 = water.pulse_plan(CAL, 100, 4.5, 20)
    assert secs3 == 20 and ml3 < 100  # capped, and logs what it really gave


def test_lost_state_does_not_refill_or_unlock():
    c = cfg(refill_id=3, water_reset_id=2)
    st = water.baseline(water.new_state(), c, {"A": "flow_fail"})
    st, ev, pump, _ = run(st, c, 0, 8, 30, 30, cmd_refill_id=7)
    assert pump is None and st["bottle_ml"] is None and st["ch"]["A"]["state"] == "locked"
    assert "refill" not in actions(ev)
    st, ev, pump, _ = run(st, cfg(refill_id=3, water_reset_id=2), 0, 8, 35, 30, cmd_refill_id=8)
    assert "refill" in actions(ev) and st["ch"]["A"]["state"] == "locked"  # newer refill: bottle only


def test_removed_channel_frees_busy():
    st = full(); c = cfg()
    st, *_ = run(st, c, 0, 8, 30, 30)
    assert st["busy"] == "A"
    c2 = cfg(channels={"B": "p2"}, cal={"B": dict(CAL)})
    st, ev, pump, _ = water.step(st, ctx(at(0, 8, 40), h=8), {"B": ("ok", 30.0, 38.0)}, c2)
    assert st["busy"] == "B" and pump is not None


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f(); print("ok", k)
