# water.py - watering decisions for up to 3 plants sharing one bottle.
#
# Pure logic, no hardware: runs on the board and in the Mac tests (tests/).
# Design: envirogrow docs/watering-design.md (v3). Each wake app.py calls
#   step(state, ctx, probes, cfg) -> (state, events, pump, wake_in)
# pump is None or (channel, seconds, ml): at most one pulse per wake.
# wake_in: minutes until this module needs a wake (second pulse, flow check).

DEFAULTS = {
    "water_auto": False,
    "channels": {},                 # e.g. {"A": "pothos-1"}; empty = nothing waters
    "trigger_pct": 35.0,            # dry: at or below this % of the calibrated range
    "wet_pct": 70.0,                # "not drying" if never below this for not_drying_days
    "water_window": (8, 11),        # local hours [start, end)
    "temp_floor_c": 16.0,
    "temp_alert_c": 12.0,
    "pump_min_vsys": 3.6,
    "min_days_between": (2, 4),     # (Mar-Oct, Nov-Feb)
    "humid_extra_days": 1,
    "dose_ml": (25, 15),            # (Mar-Oct, Nov-Feb), given as 2 pulses
    "split_minutes": 15,
    "check_minutes": 30,            # flow check this long after the 2nd pulse
    "min_rise_pct": 3.0,
    "pulse_max_s": 20,
    "daily_cap_ml": 40,
    "weekly_cap_ml": (100, 60),
    "bottle_ml": 750,
    "bottle_warn_ml": 150,
    "bottle_stop_ml": 50,
    "unexpected_rise_pct": 15.0,
    "not_drying_days": 10,
    "flush_days": 75,
    "cal": {},                      # {"A": {"dry_ms":.., "wet_ms":.., "ml_per_s":.., "prime_s":.., "volts":..}}
    "refill_id": 0,
    "water_reset_id": 0,
}

RANGES = {  # name: (lo, hi) for plain numbers; out of range = watering off + alert
    "trigger_pct": (5, 80), "wet_pct": (30, 100), "temp_floor_c": (5, 30), "temp_alert_c": (0, 30),
    "pump_min_vsys": (2.5, 5.5), "humid_extra_days": (0, 7), "split_minutes": (5, 60),
    "check_minutes": (10, 120), "min_rise_pct": (0.5, 50), "pulse_max_s": (1, 60),
    "daily_cap_ml": (0, 200), "bottle_ml": (100, 5000), "bottle_warn_ml": (0, 1000),
    "bottle_stop_ml": (0, 1000), "unexpected_rise_pct": (5, 100), "not_drying_days": (2, 60),
    "flush_days": (14, 365),
}
CHANNELS = ("A", "B", "C")
DAY = 1440


def config(user):
    """Merge settings over the defaults; returns (cfg, problems)."""
    c = dict(DEFAULTS)
    problems = []
    for k in DEFAULTS:
        if k in user:
            c[k] = user[k]
    for k, (lo, hi) in RANGES.items():
        v = c[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            problems.append("%s=%r not in %s..%s" % (k, v, lo, hi))
    if not isinstance(c["channels"], dict) or any(ch not in CHANNELS for ch in c["channels"]):
        problems.append("channels must be a dict of A/B/C")
    if problems:
        c["water_auto"] = False  # bad settings never pump
    return c, problems


def winter(month):
    return month in (11, 12, 1, 2)


def season(cfg, name, month):
    v = cfg[name]
    return v[1 if winter(month) else 0] if isinstance(v, (tuple, list)) else v


def uk_offset_hours(y, mo, d, h):
    """1 during British Summer Time (last Sunday of March 01:00 UTC to last
    Sunday of October 01:00 UTC), else 0. Arguments are UTC."""
    def last_sunday(month):
        # day of week of the 31st (Zeller-free: Sakamoto), 0 = Sunday
        t = (0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4)
        yy = y - (month < 3)
        dow = (yy + yy // 4 - yy // 100 + yy // 400 + t[month - 1] + 31) % 7
        return 31 - dow
    start = (3, last_sunday(3), 1)
    end = (10, last_sunday(10), 1)
    now = (mo, d, h)
    return 1 if start <= now < end else 0


def probe(raw_ms, intervals, cal, cfg_min=5.0, cfg_max=200.0):
    """(status, pct). status: ok | fault | uncalibrated. pct only when ok."""
    if raw_ms is None or intervals is None or intervals < 5 or not cfg_min <= raw_ms <= cfg_max:
        return "fault", None
    if not cal or "dry_ms" not in cal or "wet_ms" not in cal or cal["wet_ms"] == cal["dry_ms"]:
        return "uncalibrated", None
    pct = (raw_ms - cal["dry_ms"]) / (cal["wet_ms"] - cal["dry_ms"]) * 100
    if pct < 5:
        return "fault", None  # probe in open air (pulled out of the pot)
    return "ok", round(min(pct, 110.0), 1)


def pulse_plan(cal, ml, vsys, max_s):
    """(seconds, ml actually delivered) for one pulse, or None if not calibrated."""
    if not cal or not cal.get("ml_per_s"):
        return None
    scale = 1.0
    if cal.get("volts") and vsys:
        scale = max(0.5, min(1.5, vsys / cal["volts"]))  # flow falls as the cells sag
    rate = cal["ml_per_s"] * scale
    prime = cal.get("prime_s", 0) / scale
    secs = prime + ml / rate
    if secs > max_s:
        secs = max_s
    return round(secs, 1), round(max(0.0, (secs - prime) * rate), 1)


def new_state():
    return {"ch": {}, "bottle_ml": None, "refill_id": 0, "reset_id": 0, "latest_min": 0,
            "last_flush_min": None, "humid_min": 0, "busy": None}


def baseline(st, cfg, locks=None):
    """After a first run or lost state: current ids count as already applied
    (only a strictly newer refill/reset acts), and remembered locks come back."""
    st["refill_id"] = cfg["refill_id"]
    st["reset_id"] = cfg["water_reset_id"]
    st["cmd_baseline"] = True  # the first retained MQTT command seen is a baseline too
    for ch, reason in (locks or {}).items():
        c = _ch(st, ch)
        c["state"], c["lock"] = "locked", reason
    return st


def _ch(st, ch):
    c = st["ch"].get(ch)
    if c is None:
        c = {"state": "idle", "lock": None, "last_dose_min": None, "day": None, "day_ml": 0.0,
             "week": None, "week_ml": 0.0, "pulses": 0, "given_ml": 0.0, "at": None,
             "before": None, "last_pct": None, "skips": {}, "alerts": {}}
        st["ch"][ch] = c
    return c


def step(st, ctx, probes, cfg):
    """ctx: minute, y, mo, d, h (UTC), temp, rh, vsys, usb, clock_ok, lux_today,
    interrupted (channel whose pump was cut off by a restart, or None),
    cmd_refill_id (from MQTT, or None). probes: {ch: (status, pct, raw_ms)} for the
    channels read this wake (others absent)."""
    m = ctx["minute"]
    events = []
    pump = None
    wake_in = None
    mo = ctx["mo"]
    local_h = (ctx["h"] + uk_offset_hours(ctx["y"], mo, ctx["d"], ctx["h"])) % 24
    today = m // DAY
    week = m // (7 * DAY)

    def ev(ch, action, reason, ml=None, **kw):
        e = {"channel": ch, "plant": cfg["channels"].get(ch) if ch else None, "action": action,
             "reason": reason, "ml": ml, "bottle_left_ml": None if st["bottle_ml"] is None else round(st["bottle_ml"]),
             "temperature": ctx.get("temp"), "humidity": ctx.get("rh"), "vsys": ctx.get("vsys"),
             "lux_today": ctx.get("lux_today"), "water_auto": bool(cfg["water_auto"])}
        e.update(kw)
        events.append(e)

    def once_a_day(c, key, store="skips"):
        if c[store].get(key) == today:
            return False
        c[store][key] = today
        return True

    # --- the clock must be trustworthy before any time-based rule
    clock_ok = ctx["clock_ok"] and m >= st["latest_min"]
    if clock_ok:
        st["latest_min"] = m

    # --- refill (bottle only) and reset (locks), acted on only when the id grows
    if st.get("cmd_baseline") and ctx.get("cmd_refill_id") is not None:
        st["refill_id"] = max(st["refill_id"], ctx["cmd_refill_id"])
        st["cmd_baseline"] = False
    refill = max(cfg["refill_id"], ctx.get("cmd_refill_id") or 0)
    if refill > st["refill_id"]:
        st["refill_id"] = refill
        st["bottle_ml"] = float(cfg["bottle_ml"])
        ev(None, "refill", "refill_id %d" % refill)
    if cfg["water_reset_id"] > st["reset_id"]:
        st["reset_id"] = cfg["water_reset_id"]
        for ch, c in st["ch"].items():
            if c["state"] == "locked":
                ev(ch, "unlocked", "water_reset_id %d (was %s)" % (cfg["water_reset_id"], c["lock"]))
            c["state"], c["lock"] = "idle", None
        st["busy"] = None

    # --- a restart cut a pump off: lock that channel
    if ctx.get("interrupted"):
        ch = ctx["interrupted"]
        c = _ch(st, ch)
        c["state"], c["lock"] = "locked", "pump_interrupted"
        st["busy"] = None
        ev(ch, "locked", "pump_interrupted")

    # --- temperature alert
    t = ctx.get("temp")
    if t is not None and t < cfg["temp_alert_c"] and cfg["channels"]:
        c0 = _ch(st, "A")
        if once_a_day(c0, "cold", "alerts"):
            ev(None, "alert", "too cold %.1f C" % t)

    # --- flush reminder
    if clock_ok and cfg["channels"]:
        if st["last_flush_min"] is None:
            st["last_flush_min"] = m
        elif m - st["last_flush_min"] >= cfg["flush_days"] * DAY:
            st["last_flush_min"] = m
            ev(None, "flush_due", "%d days: flush the pots with plain water" % cfg["flush_days"])

    # --- humid spell bookkeeping (minutes of RH > 85 %, decays over a day)
    if ctx.get("rh") is not None:
        st["humid_min"] = max(0, st["humid_min"] - 5) + (10 if ctx["rh"] > 85 else 0)

    if st["busy"] is not None and st["busy"] not in cfg["channels"]:
        st["busy"] = None  # its channel was switched off mid-cycle
    for ch in CHANNELS:
        if ch not in cfg["channels"]:
            continue
        c = _ch(st, ch)
        status, pct, raw = probes.get(ch, (None, None, None))
        cal = cfg["cal"].get(ch, {})
        if c["day"] != today:
            c["day"], c["day_ml"] = today, 0.0
        if c["week"] != week:
            c["week"], c["week_ml"] = week, 0.0

        if status == "fault" and once_a_day(c, "fault", "alerts"):
            ev(ch, "fault", "probe fault (raw %s ms)" % raw, raw_ms=raw)

        # unexpected rise: wetter by a lot with no dose of ours (hand watering, leak, siphon)
        if status == "ok" and c["last_pct"] is not None and c["state"] == "idle" \
                and pct - c["last_pct"] >= cfg["unexpected_rise_pct"]:
            recent = c["last_dose_min"] is not None and 0 <= m - c["last_dose_min"] < 3 * 60
            if recent:
                c["state"], c["lock"] = "locked", "unexpected_rise"
                ev(ch, "locked", "rose %.0f%% after our dose ended: siphon or leak?" % (pct - c["last_pct"]),
                   moisture_before=c["last_pct"], moisture_after=pct)
            else:
                ev(ch, "alert", "unexpected_rise %.0f%% (hand watering?)" % (pct - c["last_pct"]),
                   moisture_before=c["last_pct"], moisture_after=pct)

        if status == "ok":
            c["last_pct"] = pct
        # not drying: still wet N days after our last dose (soil waterlogged, or probe fault)
        if status == "ok" and clock_ok and pct >= cfg["wet_pct"] \
                and c["last_dose_min"] is not None and m - c["last_dose_min"] >= cfg["not_drying_days"] * DAY \
                and once_a_day(c, "not_drying", "alerts"):
            ev(ch, "alert", "not_drying %d d" % ((m - c["last_dose_min"]) // DAY), moisture_after=pct)

        # ---- cycle in progress: second pulse, then flow check
        if c["state"] in ("pulse2", "check"):
            if not clock_ok or c["at"] is None:
                wake_in = 5 if wake_in is None else min(wake_in, 5)
                continue
            if m < c["at"]:
                left = c["at"] - m
                wake_in = left if wake_in is None else min(wake_in, left)
                continue
            if c["state"] == "pulse2":
                plan = pulse_plan(cal, season(cfg, "dose_ml", mo) / 2, ctx.get("vsys"), cfg["pulse_max_s"])
                ok_to_pump = cfg["water_auto"] and plan and st["bottle_ml"] is not None \
                    and st["bottle_ml"] - plan[1] >= cfg["bottle_stop_ml"] \
                    and (ctx.get("usb") or (ctx.get("vsys") or 0) >= cfg["pump_min_vsys"])
                if ok_to_pump and pump is None:
                    pump = (ch, plan[0], plan[1])
                    c["given_ml"] += plan[1]
                    st["bottle_ml"] -= plan[1]
                    c["day_ml"] += plan[1]
                    c["week_ml"] += plan[1]
                    ev(ch, "dose", "pulse 2/2", ml=plan[1], seconds=plan[0], moisture_before=c["before"])
                else:
                    ev(ch, "skip", "pulse 2/2 not given (auto off, battery, bottle or busy)",
                       moisture_before=c["before"])
                c["state"], c["at"] = "check", m + cfg["check_minutes"]
                wake_in = cfg["check_minutes"] if wake_in is None else min(wake_in, cfg["check_minutes"])
                continue
            # flow check
            c["last_dose_min"] = m
            st["busy"] = None
            if status != "ok":
                c["state"], c["lock"] = "locked", "probe_%s_after_dose" % status
                ev(ch, "locked", c["lock"], ml=c["given_ml"])
            elif c["before"] is not None and pct - c["before"] < cfg["min_rise_pct"]:
                c["state"], c["lock"] = "locked", "flow_fail"
                ev(ch, "locked", "flow_fail: %.0f%% -> %.0f%% after %.0f ml (pump, tube, empty bottle or stuck probe)"
                   % (c["before"], pct, c["given_ml"]), ml=c["given_ml"], moisture_before=c["before"], moisture_after=pct)
            else:
                c["state"] = "idle"
                ev(ch, "cycle_done", "rose %.0f%% -> %.0f%%" % (c["before"], pct), ml=c["given_ml"],
                   moisture_before=c["before"], moisture_after=pct)
            if st["bottle_ml"] is not None and st["bottle_ml"] <= cfg["bottle_warn_ml"] \
                    and once_a_day(c, "bottle_low", "alerts"):
                ev(None, "bottle_low", "%.0f ml left" % st["bottle_ml"])
            continue

        if c["state"] == "locked":
            continue

        # ---- idle: is it due?
        if status != "ok" or pct > cfg["trigger_pct"]:
            continue
        why = None
        dose = season(cfg, "dose_ml", mo)
        plan = pulse_plan(cal, dose / 2, ctx.get("vsys"), cfg["pulse_max_s"])
        min_days = season(cfg, "min_days_between", mo) + (cfg["humid_extra_days"] if st["humid_min"] > 12 * 60 else 0)
        if not clock_ok:
            why = "clock not trusted"
        elif not cfg["water_window"][0] <= local_h < cfg["water_window"][1]:
            why = "outside window"
        elif t is None or t < cfg["temp_floor_c"]:
            why = "too cold %s C" % t
        elif c["last_dose_min"] is not None and m - c["last_dose_min"] < min_days * DAY:
            why = "watered %.1f d ago (min %d)" % ((m - c["last_dose_min"]) / DAY, min_days)
        elif c["day_ml"] + dose > cfg["daily_cap_ml"]:
            why = "daily cap"
        elif c["week_ml"] + dose > season(cfg, "weekly_cap_ml", mo):
            why = "weekly cap"
        elif plan is None:
            why = "pump not calibrated"
        elif st["bottle_ml"] is None:
            why = "bottle unknown (refill to reset)"
        elif st["bottle_ml"] - dose < cfg["bottle_stop_ml"]:
            why = "bottle_empty"
        elif not ctx.get("usb") and (ctx.get("vsys") or 0) < cfg["pump_min_vsys"]:
            why = "battery_low_for_pump %.2f V" % (ctx.get("vsys") or 0)
        elif st["busy"] not in (None, ch) or pump is not None:
            why = "another channel busy"

        if why == "outside window":
            continue  # the normal case most of the day: not worth an event
        if why:
            if once_a_day(c, why.split(" ")[0]):
                action = "bottle_empty" if why == "bottle_empty" else "skip"
                ev(ch, action, "dry %.0f%% but %s" % (pct, why), moisture_before=pct)
            continue
        if not cfg["water_auto"]:
            if once_a_day(c, "would_dose"):
                ev(ch, "would_dose", "dry %.0f%% <= %.0f%%" % (pct, cfg["trigger_pct"]), ml=dose, moisture_before=pct)
            continue
        # start a cycle: pulse 1 now
        pump = (ch, plan[0], plan[1])
        st["busy"] = ch
        c["state"], c["at"], c["before"], c["given_ml"] = "pulse2", m + cfg["split_minutes"], pct, plan[1]
        st["bottle_ml"] -= plan[1]
        c["day_ml"] += plan[1]
        c["week_ml"] += plan[1]
        ev(ch, "dose", "dry %.0f%% <= %.0f%%, pulse 1/2" % (pct, cfg["trigger_pct"]), ml=plan[1],
           seconds=plan[0], moisture_before=pct)
        wake_in = cfg["split_minutes"] if wake_in is None else min(wake_in, cfg["split_minutes"])

    return st, events, pump, wake_in


def needs_probes(st, cfg, minute, last_read_min, every_min):
    """Read the probes this wake? Hourly, or whenever a cycle is running."""
    if not cfg["channels"]:
        return False
    if any(c["state"] in ("pulse2", "check") for ch, c in st["ch"].items() if ch in cfg["channels"]):
        return True
    return last_read_min is None or minute - last_read_min >= every_min or minute < last_read_min


def summary(st, cfg):
    """Fields for the latest reading."""
    out = {"bottle_left_ml": None if st["bottle_ml"] is None else round(st["bottle_ml"])}
    for ch in CHANNELS:
        if ch in cfg["channels"]:
            out["water_state_" + ch.lower()] = st["ch"].get(ch, {}).get("state", "idle")
    return out
