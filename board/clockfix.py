# Checks the clock chip against an internet time server on every upload and
# corrects it if it is a minute or more out. Enviro itself only re-syncs once
# a week, so a clock that stopped or jumped stayed wrong for days (17 Dec 2026:
# 94 min slow after one night).

MAX_OFF_S = 60


def epoch(y, mo, d, h, mi, s):
    """Seconds since 1970 (UTC), same answer on MicroPython and CPython."""
    if mo <= 2:
        y -= 1
    era = y // 400
    yoe = y - era * 400
    doy = (153 * (mo + (-3 if mo > 2 else 9)) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    days = era * 146097 + doe - 719468
    return days * 86400 + h * 3600 + mi * 60 + s


def check(enviro, fetch=None):
    """Seconds the clock was off (internet minus board) if it was corrected, else None."""
    if fetch is None:
        from phew import ntp
        fetch = lambda: ntp.fetch(synch_with_rtc=False, timeout=2)
    t = fetch()
    if not t or not (2026 <= t[0] < 2100):
        return None
    b = enviro.rtc.datetime()  # (year, month, day, hour, minute, second, weekday)
    off = epoch(*t[0:6]) - epoch(*b[0:6])
    if -MAX_OFF_S < off < MAX_OFF_S:
        return None
    if not set_chip(enviro, t):
        return None
    return off


def set_chip(enviro, t):
    """The same steps as Enviro's sync_clock_from_ntp. Whatever fails, the clock
    is left running with a wake-up alarm. True only if the new time reads back."""
    try:
        enviro.i2c.writeto_mem(0x51, 0x00, b'\x10')  # reset so the new time takes
        enviro.rtc.datetime(t)
    finally:
        for step in (lambda: enviro.i2c.writeto_mem(0x51, 0x00, b'\x00'),  # running
                     lambda: enviro.rtc.enable_timer_interrupt(False),
                     lambda: enviro.warn_led(enviro.WARN_LED_OFF),  # reset may turn its clock output on
                     enviro.arm_safety_alarm):  # the reset wiped the wake-up alarm
            try:
                step()
            except Exception:
                pass
    if tuple(enviro.rtc.datetime()[0:6]) != tuple(t[0:6]):
        return False
    try:
        import machine
        machine.RTC().datetime((t[0], t[1], t[2], t[6], t[3], t[4], t[5], 0))
    except Exception:
        pass
    with open("sync_time.txt", "w") as f:
        f.write("{0:04d}-{1:02d}-{2:02d}T{3:02d}:{4:02d}:{5:02d}Z".format(*t))
    return True
