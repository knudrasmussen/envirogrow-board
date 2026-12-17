# Mac tests for board/shower.py:  python3 -m pytest tests/  (or python3 tests/test_shower.py)
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "board"))
import shower


def run(series, start=0, every=1, state=None):
    st = state or shower.new_state()
    out = []
    for i, (t, rh) in enumerate(series):
        st, ev, dp, sp = shower.step(st, start + i * every, t, rh)
        out.append((i, [e[0] for e in ev], shower.event_name(st)))
    return st, out


def names(out):
    return [(i, e) for i, e, _ in out if e]


def test_dew_point_known_values():
    # 20 °C / 50 % -> 9.3 °C; 25 °C / 100 % -> 25 °C
    assert abs(shower.dew_point(20, 50) - 9.26) < 0.1
    assert abs(shower.dew_point(25, 100) - 25) < 0.01
    assert shower.dew_point(20, 0) is None


def test_quiet_room_no_events():
    _, out = run([(19.5, 60 + (i % 3) * 0.5) for i in range(60)])
    assert names(out) == []


def test_shower_start_and_end():
    rh = [60, 60, 61, 72, 85, 92, 93, 90, 84, 78, 72, 67, 64, 63]
    _, out = run([(21, h) for h in rh])
    start = [i for i, e, _ in out if "shower_start" in e]
    end = [i for i, e, _ in out if "shower_end" in e]
    assert start == [3] and end == [12]  # 64 is back within 5 of the 60 it started from
    assert out[5][2] == "shower"


def test_slow_drift_is_not_a_shower():
    # +1 %RH a minute (evening drift) never rises 8 within 4 minutes
    _, out = run([(20, 50 + i) for i in range(30)])
    assert "shower_start" not in sum((e for _, e, _ in out), [])


def test_no_shower_after_long_gap():
    st, _ = run([(20, 50)] * 3)
    # next reading 2 hours later at 70 %: no recent reading to compare with
    st, ev, _, _ = shower.step(st, 2 + 120, 20, 70)
    assert ev == []


def test_shower_timeout():
    st, out = run([(22, 60), (22, 75)] + [(22, 90)] * 130)
    assert any("shower_end" in e for _, e, _ in out)


def test_condensation_low_spread():
    # 22 °C at 85 % RH -> dew point ~19.4, spread ~2.6
    st, out = run([(22, 60), (22, 70), (22, 85)])
    assert "condensation_risk" in sum((e for _, e, _ in out), [])


def test_condensation_trend_fires_before_low_spread():
    # spread falling ~0.8 °C a minute from ~7: projected under 1 within 10 min
    series = [(22, h) for h in (65, 68, 71, 74, 77)]
    st, out = run(series)
    fired = [i for i, e, _ in out if "condensation_risk" in e]
    assert fired and fired[0] <= 4
    sp = shower.step(shower.new_state(), 0, 22, 77)[3]
    assert sp > 3  # it fired on the trend, not on a low spread


def test_condensation_clears_with_hysteresis():
    series = [(22, 85)] * 3 + [(22, 78)] * 3 + [(22, 70)] * 5
    st, out = run(series)
    ev = sum((e for _, e, _ in out), [])
    assert ev.count("condensation_risk") == 1 and ev.count("condensation_clear") == 1


def test_two_minute_interval():
    rh = [60, 60, 75, 90, 90, 80, 66, 63]
    _, out = run([(21, h) for h in rh], every=2)
    assert [i for i, e, _ in out if "shower_start" in e] == [2]

def test_failed_reading_in_history_is_skipped():
    # a dead-sensor wake (None) followed by good ones must not crash
    st = shower.new_state()
    st, ev, _, _ = shower.step(st, 0, 20.0, 50.0)
    st, ev, _, _ = shower.step(st, 1, None, None)
    st, ev, _, _ = shower.step(st, 2, 20.0, 51.0)
    st, ev, _, _ = shower.step(st, 3, 20.5, 62.0)
    assert "shower_start" in [e[0] for e in ev], ev


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f(); print("ok", k)
