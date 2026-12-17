# Loads the REAL board/enviro/boards/grow.py against fake chips, so a missing
# or broken function (what Enviro calls each wake) fails on the Mac.
#   python3 tests/test_grow.py
import os, sys, types, importlib.util
from collections import OrderedDict

BOARD = os.path.join(os.path.dirname(__file__), "..", "board")
pins = {}


class Pin:
    IN, OUT, PULL_DOWN = 0, 1, 2
    def __init__(self, n, mode=None, pull=None, value=None):
        self.n = n; pins[n] = self
        self.v = value or 0
    def value(self, v=None):
        if v is None:
            return self.v
        self.v = v


class PWM:
    def __init__(self, p): pass
    def duty_u16(self, d): pass
    def freq(self, f): pass


fake = {
    "machine": types.SimpleNamespace(Pin=Pin, PWM=PWM),
    "breakout_bme280": types.SimpleNamespace(BreakoutBME280=lambda i2c, a: types.SimpleNamespace(read=lambda: (19.5, 100650.0, 61.2))),
    "breakout_ltr559": types.SimpleNamespace(BreakoutLTR559=type("L", (), {"LUX": 4, "__init__": lambda s, i: None,
                                                                          "get_reading": lambda s: (0, 0, 0, 0, 3.5)})),
    "enviro": types.SimpleNamespace(i2c=None),
    "phew": types.SimpleNamespace(logging=types.SimpleNamespace(error=lambda *a: None, info=lambda *a: None)),
    "ucollections": types.SimpleNamespace(OrderedDict=OrderedDict),
}
sys.modules.update(fake)
import time as _t
t = types.SimpleNamespace(sleep=lambda s: None, ticks_ms=lambda: int(_t.monotonic() * 1000),
                          ticks_us=lambda: int(_t.monotonic() * 1e6), ticks_diff=lambda a, b: a - b)
sys.modules["time"] = t

spec = importlib.util.spec_from_file_location("grow", os.path.join(BOARD, "enviro", "boards", "grow.py"))
grow = importlib.util.module_from_spec(spec)
spec.loader.exec_module(grow)

r = grow.get_sensor_readings(300, False)
assert r["temperature"] == 19.5 and r["humidity"] == 61.2 and r["pressure"] == 1006.5 and r["luminance"] == 3.5
assert r["moisture_a"] is None
assert not hasattr(grow, "water"), "stock water() must stay deleted"
assert grow.read_probe(0, window_ms=20) == (None, 0)  # no pulses = no reading (a fault upstream)
grow.run_pump(1, 0.01)
assert pins[11].v == 0
try:
    grow.time.sleep = lambda s: (_ for _ in ()).throw(RuntimeError("crash mid-pulse"))
    grow.run_pump(0, 1)
except RuntimeError:
    pass
assert pins[12].v == 0, "pump must be off after a crash"
# a dead BME280: None readings (rules.py reports sensor_fault), not a crashed wake
def dead():
    raise OSError("I2C")
grow.bme280 = types.SimpleNamespace(read=dead)
grow.time.sleep = lambda s: None
r = grow.get_sensor_readings(300, False)
assert r["temperature"] is None and r["humidity"] is None and r["pressure"] is None and r["luminance"] == 3.5
print("grow.py: real module ok")
