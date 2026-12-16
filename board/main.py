# main.py - Enviro with safe over-the-air updates.
# Updater: ota.py from https://github.com/knudrasmussen/micropython-safe-ota
#
# PROTECTED: this file, ota.py and config.py change only by USB
# (bin/install-usb). Enviro's own program lives in app.py, which releases
# can change.
from machine import Pin
Pin(2, Pin.OUT, value=True)  # keep the power on (Enviro does this too)

from time import sleep
sleep(0.5)  # Enviro issue #117: may not boot without this

import time
import ota

ENVIRO_DATA = ("uploads/", "readings/", "log.txt", "last_time.txt", "sync_time.txt",
               "reattempt_upload.txt", "ca.crt")


def rtc_chip():
    from pimoroni_i2c import PimoroniI2C
    from pcf85063a import PCF85063A
    return PCF85063A(PimoroniI2C(4, 5, 100000))


def sync_clock():
    # so log lines carry the real time (Enviro does the same, later)
    from machine import RTC
    t = rtc_chip().datetime()
    RTC().datetime((t[0], t[1], t[2], t[6], t[3], t[4], t[5], 0))


def arm_safety_alarm(minutes):
    # On battery, a crash or watchdog restart cuts the power and only the
    # clock chip's alarm switches it back on. Enviro sets that alarm when it
    # goes to sleep; this sets one at boot in case it never gets that far.
    rtc = rtc_chip()
    dt = rtc.datetime()
    minute = dt[4] + minutes
    hour = (dt[3] + minute // 60) % 24
    rtc.clear_alarm_flag()
    rtc.set_alarm(0, minute % 60, hour)
    rtc.enable_alarm_interrupt(True)


def power_down_and_wait(minutes):
    # battery: switches off until the alarm; USB: still on, so wait and restart
    import machine
    ota.set_deadline(minutes * 60 + 120)
    Pin(2, Pin.IN)
    time.sleep(minutes * 60)
    machine.reset()


try:
    sync_clock()
except Exception:
    pass

try:
    import config
except Exception:
    config = None  # Enviro will go into setup mode

url = getattr(config, "ota_url", None)
ota.setup(url.rstrip("/") + "/main/manifest.json" if url else None,
          signing_key=getattr(config, "ota_key", None),
          protect=("config.py",), keep=ENVIRO_DATA)
try:
    ota.boot()  # undoes an interrupted install; rolls back a failing release
except Exception as e:
    ota.log("boot check failed:", e)

# settings.py (released) overrides config.py (board only: passwords etc.)
if config:
    try:
        import settings
        for _k in dir(settings):
            # a release may not move the updater, switch it off, or touch logins
            if not _k.startswith("_") and (not _k.startswith("ota_") or _k == "ota_check_hours") \
                    and _k != "provisioned" and not _k.startswith("wifi_") and "password" not in _k:
                setattr(config, _k, getattr(settings, _k))
        ota.check_hours = getattr(config, "ota_check_hours", 1)
    except Exception as e:
        ota.log("settings.py failed to load:", e)
        ota.crashed(e)  # rolls back if a release on trial broke it

# Holding the button at power-on, or no config, means Enviro's setup mode,
# which runs until you finish it: no watchdog then.
if config and getattr(config, "provisioned", False) and not Pin(7, Pin.IN, Pin.PULL_DOWN).value():
    ota.start_watchdog()
    try:
        arm_safety_alarm(getattr(config, "reading_frequency", 5) + 1)
    except Exception as e:
        ota.log("could not set safety alarm:", e)


def hook(enviro):
    """Wrap three Enviro functions. Enviro calls them by name internally,
    so replacing them on the module catches every call."""
    orig_sleep, orig_upload, orig_readings = enviro.sleep, enviro.upload_readings, enviro.get_sensor_readings

    def wifi():
        ota.wifi_connect(config.wifi_ssid, config.wifi_password, getattr(config, "wifi_country", "GB"))

    def sleep(time_override=None):
        ota.set_deadline((time_override or getattr(config, "reading_frequency", 5)) * 60 + 120)
        return orig_sleep(time_override)

    def upload_readings():
        ota.set_deadline(300)  # a backlog of readings can take a while
        ok = orig_upload()
        ota.set_deadline(ota.awake_limit_s)
        if ok:
            ota.proven()  # a good upload proves a release on trial works
            if getattr(config, "ota_enabled", True):
                result = ota.check(connect=wifi, disconnect=ota.wifi_disconnect)
                if result != "not due":
                    ota.log("update check:", result)
        return ok

    def get_sensor_readings():
        readings = orig_readings()
        try:
            readings.update(ota.report())
        except Exception:
            pass
        return readings

    enviro.sleep, enviro.upload_readings, enviro.get_sensor_readings = sleep, upload_readings, get_sensor_readings


try:
    import enviro
    if config:
        hook(enviro)
    import app  # Enviro's program; ends by going to sleep
except Exception as e:
    ota.crashed(e)  # on trial: rolls back and restarts
    power_down_and_wait(10)
