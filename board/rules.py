# Report-by-exception rules (r16): the board judges the room itself and only
# reports what matters. Pure logic, no hardware, so it runs on the Mac too.
# Event names and fields: docs/message-formats.md.

DEFAULTS = {
    "humid_rh": 70,          # humid_start: RH at or above this ...
    "humid_min": 30,         # ... for this many minutes
    "clear_rh": 65,          # humid_end / mould_risk_end: RH below this ...
    "clear_min": 30,         # ... for this many minutes
    "mould_min": 180,        # mould_risk_start: RH >= humid_rh for 3 h in a row ...
    "dip_min": 10,           # ... ignoring dips shorter than this
    "battery_low_v": 3.9,    # as the board reads VSYS (reads ~10 % high on AAs)
    "battery_critical_v": 3.6,
    "stuck_min": 120,        # sensor_fault: temperature, RH and pressure all unchanged this long
}


def step(rs, minute, reading, cfg):
    """rs: this module's saved state (a dict, changed in place). Returns a list
    of (event, trigger text, extra fields)."""
    ev = []
    t, rh = reading.get("temperature"), reading.get("humidity")
    day = minute // 1440

    # humid spells and mould risk
    if rh is not None:
        if rh >= cfg["humid_rh"]:
            rs["clear_since"] = None
            if rs.get("high_since") is None:
                rs["high_since"] = minute
            rs["last_high"] = minute
            high = minute - rs["high_since"]
            if not rs.get("humid") and high >= cfg["humid_min"]:
                rs["humid"], rs["humid_from"] = True, rs["high_since"]
                ev.append(("humid_start", "RH >= %d%% for %d min" % (cfg["humid_rh"], high), {}))
            if not rs.get("mould") and high >= cfg["mould_min"]:
                rs["mould"], rs["mould_from"] = True, rs["high_since"]
                ev.append(("mould_risk_start", "RH >= %d%% for %d min" % (cfg["humid_rh"], high),
                           {"minutes": high}))
        else:
            if rs.get("high_since") is not None and minute - rs.get("last_high", minute) > cfg["dip_min"]:
                rs["high_since"] = None  # the dip lasted too long: the high run is over
            if rh < cfg["clear_rh"]:
                if rs.get("clear_since") is None:
                    rs["clear_since"] = minute
                if minute - rs["clear_since"] >= cfg["clear_min"]:
                    text = "RH < %d%% for %d min" % (cfg["clear_rh"], minute - rs["clear_since"])
                    if rs.get("humid"):
                        rs["humid"] = False
                        ev.append(("humid_end", text, {"minutes": rs["clear_since"] - rs["humid_from"]}))
                    if rs.get("mould"):
                        rs["mould"] = False
                        ev.append(("mould_risk_end", text, {"minutes": rs["clear_since"] - rs["mould_from"]}))
            else:
                rs["clear_since"] = None

    # battery: once a day at most
    v = reading.get("voltage")
    if v is not None:
        if v < cfg["battery_critical_v"]:
            if rs.get("critical_day") != day:
                rs["critical_day"] = day
                ev.append(("battery_critical", "VSYS %.2f V" % v, {"voltage": v}))
        elif v < cfg["battery_low_v"] and rs.get("low_day") != day:
            rs["low_day"] = day
            ev.append(("battery_low", "VSYS %.2f V" % v, {"voltage": v}))

    # sensor faults: once a day for failed reads; once per stuck spell
    if t is None or rh is None:
        if rs.get("fault_day") != day:
            rs["fault_day"] = day
            ev.append(("sensor_fault", "temperature/RH read failed",
                       {"sensor": "bme280", "detail": "read failed"}))
    else:
        if rs.get("tr") == [t, rh, reading.get("pressure")]:
            if minute - rs["tr_since"] >= cfg["stuck_min"] and not rs.get("stuck"):
                rs["stuck"] = True
                ev.append(("sensor_fault", "unchanged for %d min" % (minute - rs["tr_since"]),
                           {"sensor": "bme280", "detail": "stuck at %s C %s %%" % (t, rh)}))
        else:
            rs["tr"], rs["tr_since"], rs["stuck"] = [t, rh, reading.get("pressure")], minute, False

    # updates: report a release proving itself, or being undone
    status = reading.get("ota_status") or ""
    if status != rs.get("ota_seen"):
        if "ota_seen" in rs:  # not on the very first run
            if status.startswith("updated to"):
                ev.append(("update_installed", status, {"ota_version": reading.get("ota_version")}))
            elif status.startswith("rolled back"):
                ev.append(("update_rolled_back", status[:60],
                           {"ota_version": reading.get("ota_version"), "detail": status[:120]}))
        rs["ota_seen"] = status
    return ev


MINUTE_KEYS = ("high_since", "last_high", "clear_since", "humid_from", "mould_from", "tr_since")


def shift(rs, d):
    """The clock jumped by d minutes: keep the timers their real length."""
    for k in MINUTE_KEYS:
        if isinstance(rs.get(k), int):
            rs[k] += d


def pressure_trend(hist, minute, p, keep_min=240, step_min=15):
    """hist: [[minute, hPa], ...] kept every step_min. Adds this reading, trims,
    and returns hPa change over the last 3 h, or None with under 2.5 h of data."""
    if p is not None and (not hist or minute - hist[-1][0] >= step_min or minute < hist[-1][0]):
        hist.append([minute, p])
    while hist and (minute - hist[0][0] > keep_min or hist[0][0] > minute):
        hist.pop(0)
    if p is None or not hist:
        return None
    old = min(hist, key=lambda h: abs(minute - 180 - h[0]))
    if minute - old[0] < 150:
        return None
    return round((p - old[1]) * 180 / (minute - old[0]), 2)
