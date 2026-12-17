# python3 tests/test_clockfix.py
import calendar, os, sys, tempfile, types
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "board"))
import clockfix

os.chdir(tempfile.mkdtemp())


class Board:
    def __init__(self, dt):
        self.dt, self.writes, self.armed = dt, [], 0
        self.fail_set = False
        self.rtc = types.SimpleNamespace(datetime=self._dt, enable_timer_interrupt=lambda v: None)
        self.WARN_LED_OFF = 0
        self.warn_led = lambda s: None
        self.i2c = types.SimpleNamespace(writeto_mem=lambda a, r, b: self.writes.append(b))
    def _dt(self, t=None):
        if t is None:
            return self.dt
        if self.fail_set:
            raise OSError("I2C error")
        self.dt = tuple(t[0:7])
    def arm_safety_alarm(self):
        self.armed += 1


# epoch() agrees with the calendar, incl. leap days and year ends
for t in [(2026, 12, 17, 7, 1, 0), (2028, 2, 29, 23, 59, 59), (2026, 12, 31, 23, 59, 59), (2027, 1, 1, 0, 0, 0)]:
    assert clockfix.epoch(*t) == calendar.timegm(t + (0, 0, 0)), t

# 94 min slow (17 Dec): corrected, alarm re-armed, sync time written
real = (2026, 12, 17, 7, 1, 5, 3, 351)
b = Board((2026, 12, 17, 5, 26, 59, 3))
off = clockfix.check(b, fetch=lambda: real)
assert off == 94 * 60 + 6, off
assert b.dt == real[0:7] and b.writes == [b'\x10', b'\x00'] and b.armed == 1
assert open("sync_time.txt").read() == "2026-12-17T07:01:05Z"

# across midnight, clock fast
b = Board((2026, 12, 18, 0, 2, 0, 4))
assert clockfix.check(b, fetch=lambda: (2026, 12, 17, 23, 59, 0, 3, 351)) == -180

# under a minute: left alone
b = Board((2026, 12, 17, 7, 0, 30, 3))
assert clockfix.check(b, fetch=lambda: real) is None and b.writes == []

# no answer or nonsense from the time server: left alone
for bad in (None, (1970, 1, 1, 0, 0, 0, 3, 1)):
    b = Board((2026, 12, 17, 5, 0, 0, 3))
    assert clockfix.check(b, fetch=lambda: bad) is None and b.writes == []
# a failed write: clock left running, alarm re-armed, no false "fixed", weekly sync not muted
os.remove("sync_time.txt")
b = Board((2026, 12, 17, 5, 26, 59, 3)); b.fail_set = True
try:
    clockfix.check(b, fetch=lambda: real)
except OSError:
    pass
assert b.writes == [b'\x10', b'\x00'] and b.armed == 1 and not os.path.exists("sync_time.txt")

# write "succeeds" but reads back wrong: not reported as fixed
b = Board((2026, 12, 17, 5, 26, 59, 3))
b._dt = lambda t=None: (2026, 12, 17, 5, 27, 0, 3)
b.rtc.datetime = b._dt
assert clockfix.check(b, fetch=lambda: real) is None and b.armed == 1
print("clockfix: all passed")
