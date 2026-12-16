# main.py - starts Enviro with the over-the-air updater's safety net.
#
# PROTECTED: never changes over the air (see ota.py). Enviro's own
# program now lives in app.py, which releases can change.
from machine import Pin
Pin(2, Pin.OUT, value=True)  # keep the power on (Enviro does this too)

from time import sleep
sleep(0.5)  # Enviro issue #117: may not boot without this

import ota
try:
    ota.boot()  # finishes or undoes an update; rolls back a failing release
except Exception as e:
    ota.log("boot check failed:", e)

# settings.py (updatable) overrides config.py (board only: passwords etc.)
try:
    import config
    try:
        import settings
        for _k in dir(settings):
            # a release may not move the updater, switch it off, or touch logins
            if not _k.startswith("_") and _k not in ("ota_url", "ota_enabled", "provisioned") \
                    and not _k.startswith("wifi_") and "password" not in _k:
                setattr(config, _k, getattr(settings, _k))
    except Exception as e:
        ota.log("settings.py failed to load:", e)
        if ota.load_state()["status"] == "trial":
            ota.crashed(e)
    provisioned = getattr(config, "provisioned", False)
except Exception:
    config = None
    provisioned = False

# Holding the button at power-on, or no config, means Enviro's setup mode,
# which runs until you finish it: no watchdog then.
if provisioned and not Pin(7, Pin.IN, Pin.PULL_DOWN).value():
    ota.start_watchdog()
    try:
        ota.arm_safety_alarm(getattr(config, "reading_frequency", 5) + 1)
    except Exception as e:
        ota.log("could not set safety alarm:", e)

try:
    import enviro
    if config:
        ota.hook(enviro, config)
    import app  # Enviro's program; ends by going to sleep
except Exception as e:
    ota.crashed(e)
