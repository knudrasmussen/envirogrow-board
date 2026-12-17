# python3 tests/test_probe.py
import os, sys, tempfile, types
BOARD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "board")
sys.path.insert(0, BOARD)
import json; sys.modules["ujson"] = json  # the board has ujson
import probe

d = tempfile.mkdtemp(); os.chdir(d)
open("water.py", "w").write(open(os.path.join(BOARD, "water.py")).read())
probe.time = types.SimpleNamespace(ticks_ms=lambda: 0, ticks_diff=lambda a, b: a - b, sleep=lambda s: None)
probe.gc = None
import gc; gc.mem_free = lambda: 100000  # MicroPython only

calls = []
class BLE:
    def active(self, v=None): calls.append(("active", v))
    def gap_advertise(self, interval, adv_data=None): calls.append(("adv", interval, adv_data))
sys.modules["bluetooth"] = types.SimpleNamespace(BLE=BLE)

deadlines = []
r = probe.run(60 * 100, deadlines.append)
assert "compile_kBps" in r and r["compile_bytes"] > 1000, r
assert r["ble"] == "yes" and r["ble_run"] == 1 and deadlines == [60], r
assert calls[0] == ("active", True) and calls[1][0] == "adv" and b"pothos-ble-test" in calls[1][2]
assert calls[-2] == ("adv", None, None) and calls[-1] == ("active", False), calls  # switched off again

# same hour: nothing; the bench never repeats
assert probe.run(60 * 100 + 5) == {}
# a new hour: Bluetooth again, at most 24 times
n = 1
for h in range(101, 140):
    if probe.run(60 * h).get("ble_run"):
        n += 1
assert n == 24, n

# no bluetooth module: reported, not raised
os.remove("probe.json"); del sys.modules["bluetooth"]
sys.modules["bluetooth"] = None
r = probe.run(0)
assert r["ble"] == "no" and "import" in r["ble_err"], r
print("probe: all passed")
