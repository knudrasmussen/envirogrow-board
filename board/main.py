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

ENVIRO_DATA = ("uploads", "readings", "log.txt", "last_time.txt", "sync_time.txt",
               "reattempt_upload.txt", "ca.crt", "config.py.bak")
TRIAL_BOOTS = 12          # ~1 hour of 5-minute wakes to prove a new release
SAFETY_WAKE_MIN = 6       # if all else fails, the clock chip wakes us after this

# The only settings a release may change, with what's allowed for each.
# Everything else in config.py (logins, broker, nickname, updater) is USB only.
SETTINGS = {
    "reading_frequency": (int, 1, 60),
    "upload_frequency": (int, 1, 50),
    "resync_frequency": (int, 1, 24 * 30),
    "auto_water": (bool, None, None),
    "moisture_target_a": (int, 0, 100),
    "moisture_target_b": (int, 0, 100),
    "moisture_target_c": (int, 0, 100),
    "usb_power_temperature_offset": (float, -10, 10),
    "ota_check_hours": (int, 1, 24),
}


def rtc_chip():
    from pimoroni_i2c import PimoroniI2C
    from pcf85063a import PCF85063A
    return PCF85063A(PimoroniI2C(4, 5, 100000))


def sync_clock():
    # so log lines carry the real time (Enviro does the same, later)
    from machine import RTC
    t = rtc_chip().datetime()
    RTC().datetime((t[0], t[1], t[2], t[6], t[3], t[4], t[5], 0))


def arm_safety_alarm(minutes=SAFETY_WAKE_MIN):
    # On battery, a crash or watchdog restart cuts the power and only the
    # clock chip's alarm switches it back on. Enviro sets that alarm when it
    # goes to sleep; this sets one in case it never gets that far.
    try:
        rtc = rtc_chip()
        dt = rtc.datetime()
        minute = dt[4] + minutes
        hour = (dt[3] + minute // 60) % 24
        rtc.clear_alarm_flag()
        rtc.set_alarm(0, minute % 60, hour)
        rtc.enable_alarm_interrupt(True)
    except Exception as e:
        ota.log("could not set safety alarm:", e)


def power_down_and_wait(minutes=SAFETY_WAKE_MIN):
    # battery: switches off until the alarm; USB: still on, so wait and restart
    import machine
    arm_safety_alarm(minutes)
    ota.set_deadline(minutes * 60 + 120)
    Pin(2, Pin.IN)
    time.sleep(minutes * 60)
    machine.reset()


def apply_settings(config):
    import settings
    for name, (kind, lo, hi) in SETTINGS.items():
        if not hasattr(settings, name):
            continue
        value = getattr(settings, name)
        ok = isinstance(value, bool) if kind is bool else \
            (isinstance(value, (int, float)) and not isinstance(value, bool) and lo <= value <= hi
             and (kind is float or int(value) == value))
        if ok:
            setattr(config, name, kind(value))
        else:
            ota.log("settings.py: ignored %s = %r (allowed: %s)" % (name, value, kind.__name__ if lo is None
                                                                        else "%s..%s" % (lo, hi)))


try:
    sync_clock()
except Exception:
    pass

try:
    import config
except Exception:
    config = None  # Enviro will go into setup mode

try:
    url = getattr(config, "ota_url", None)
    ota.setup(url.rstrip("/") + "/main/manifest.json" if url else None,
              signing_key=getattr(config, "ota_key", None), require_signature=True,
              trial_boots=TRIAL_BOOTS, protect=("config.py",), keep=ENVIRO_DATA)
except Exception as e:
    ota.log("updater setup failed:", e)

try:
    ota.boot()  # finishes or undoes anything a power cut interrupted; rolls back a failing release
except Exception as e:
    ota.log("boot check failed:", e)

if config:
    try:
        apply_settings(config)
        ota.check_hours = getattr(config, "ota_check_hours", 1)
    except Exception as e:
        ota.log("settings.py failed to load:", e)
        ota.crashed(e)  # rolls back if a release on trial broke it

# The watchdog runs on every normal boot, including button wakes. Holding the
# button at power-on can mean Enviro's setup mode (a web page you fill in),
# so that gets a long deadline instead of none. No config at all = setup mode.
if config and getattr(config, "provisioned", False):
    button_held = Pin(7, Pin.IN, Pin.PULL_DOWN).value()
    ota.start_watchdog(30 * 60 if button_held else None)
    arm_safety_alarm()


def uploads_waiting():
    try:
        import os
        return len(os.listdir("uploads"))
    except OSError:
        return 0


def hook(enviro):
    """Wrap three Enviro functions. Enviro calls them by name internally,
    so replacing them on the module catches every call."""
    orig_sleep, orig_upload, orig_readings = enviro.sleep, enviro.upload_readings, enviro.get_sensor_readings

    def wifi():
        ota.wifi_connect(config.wifi_ssid, config.wifi_password, getattr(config, "wifi_country", "GB"))

    def sleep(time_override=None):
        # Every wake ends here, whether or not the upload worked, so a
        # broken release can still receive its fix.
        try:
            if getattr(config, "ota_enabled", True):
                result = ota.check(connect=wifi, disconnect=ota.wifi_disconnect)
                if result != "not due":
                    ota.log("update check:", result)
        except Exception as e:
            ota.log("update check crashed:", e)
        minutes = time_override if isinstance(time_override, int) and time_override > 0 \
            else getattr(config, "reading_frequency", 5)
        ota.set_deadline(minutes * 60 + 120)
        return orig_sleep(time_override)

    def upload_readings():
        before = uploads_waiting()
        ota.set_deadline(300)  # a backlog of readings can take a while
        ok = orig_upload()
        ota.set_deadline(ota.awake_limit_s)
        # proof that a release works: readings actually left the board
        if ok and before and uploads_waiting() < before:
            try:
                ota.proven()
            except Exception as e:
                ota.log("proven() failed:", e)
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
    power_down_and_wait()
