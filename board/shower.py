# shower.py - on-board shower and condensation detection.
#
# Pure logic, no hardware: runs on the board and in the Mac tests (tests/).
# Each wake: step(state, reading, cfg) -> (state, events). The state is a
# small dict saved between wakes (see app.py).
import math

DEFAULTS = {
    "shower_rise_rh": 8.0,          # RH rise (%RH) over the last few readings = shower
    "shower_lookback_min": 6,       # ... measured over this many minutes
    "shower_end_margin_rh": 5.0,    # shower over when RH is back within this of where it started
    "shower_max_min": 120,          # ... or after this long, whatever RH does
    "condensation_spread": 3.0,     # temp - dew point below this (°C) = cold surfaces fog
    "condensation_clear_spread": 4.0,  # ... clear again above this
    "projection_spread": 1.0,       # condensation risk if the trend reaches this spread ...
    "projection_min": 10,           # ... within this many minutes
    "projection_points": 5,         # trend from the last this-many readings
}
KEEP = 8  # recent readings kept in the state


def dew_point(t, rh):
    """Magnus formula (Sonntag 1990 constants), °C."""
    if rh is None or t is None or rh <= 0:
        return None
    a, b = 17.62, 243.12
    g = math.log(rh / 100.0) + a * t / (b + t)
    return b * g / (a - g)


def _slope(points):
    # least squares slope of (minute, value) pairs
    n = len(points)
    mx = sum(p[0] for p in points) / n
    my = sum(p[1] for p in points) / n
    sxx = sum((p[0] - mx) ** 2 for p in points)
    if sxx == 0:
        return 0.0
    return sum((p[0] - mx) * (p[1] - my) for p in points) / sxx


def new_state():
    return {"recent": [], "shower": False, "shower_base": None, "shower_since": None,
            "condensation": False}


def step(state, minute, t, rh, cfg=None):
    """minute: minutes since 2000 (any steady clock). Returns (state, events);
    each event is (name, trigger)."""
    c = dict(DEFAULTS)
    if cfg:
        c.update(cfg)
    events = []
    dp = dew_point(t, rh)
    spread = None if dp is None else t - dp

    # forget readings that are too old to compare with (e.g. after a long gap)
    window = max(c["shower_lookback_min"], c["projection_points"] * 3)
    recent = [r for r in state.get("recent", []) if 0 < minute - r[0] <= window]

    # --- shower: a sudden rise in humidity
    if rh is not None:
        before = [r[1] for r in recent if minute - r[0] <= c["shower_lookback_min"] and r[1] is not None]
        if not state["shower"]:
            if before and rh - min(before) >= c["shower_rise_rh"]:
                state["shower"] = True
                state["shower_base"] = min(before)
                state["shower_since"] = minute
                events.append(("shower_start", "rh_rise"))
        else:
            back = rh <= state["shower_base"] + c["shower_end_margin_rh"]
            too_long = minute - state["shower_since"] >= c["shower_max_min"]
            if back or too_long:
                state["shower"] = False
                events.append(("shower_end", "rh_back" if back else "timeout"))

    # --- condensation: air close to its dew point, or heading there fast
    if spread is not None:
        pts = [(r[0], r[2]) for r in recent if r[2] is not None][-(c["projection_points"] - 1):]
        pts.append((minute, spread))
        projected = False
        if len(pts) >= 3:
            s = _slope(pts)
            if s < 0 and spread + s * c["projection_min"] < c["projection_spread"]:
                projected = True
        if not state["condensation"]:
            if spread < c["condensation_spread"]:
                state["condensation"] = True
                events.append(("condensation_risk", "spread_low"))
            elif projected:
                state["condensation"] = True
                events.append(("condensation_risk", "spread_trend"))
        elif spread > c["condensation_clear_spread"] and not projected:
            state["condensation"] = False
            events.append(("condensation_clear", "spread_high"))

    recent.append([minute, rh, None if spread is None else round(spread, 2)])
    state["recent"] = recent[-KEEP:]
    return state, events, dp, spread


def event_name(state):
    return "shower" if state["shower"] else ("condensation" if state["condensation"] else "none")
