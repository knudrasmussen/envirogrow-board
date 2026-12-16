# envirogrow-board

Code for a Pimoroni Enviro Grow (Pico W), based on
[Pimoroni Enviro](https://github.com/pimoroni/enviro) v0.2.0, with over-the-air updates from
[micropython-safe-ota](https://github.com/knudrasmussen/micropython-safe-ota).

- `board/` mirrors the board's filesystem. `app.py` is Enviro's own `main.py`.
- `board/main.py` starts Enviro inside the updater's safety net: trial runs, rollback,
  watchdog (also on button wakes), and a clock-chip alarm so a battery-powered board always
  wakes again. A new release has 12 wakes (~1 hour) to prove itself: readings must actually
  leave the board. The update check runs every wake, even if the upload failed.
- A release can only change these settings, within limits: reading/upload/resync frequency,
  auto_water, moisture targets, USB temperature offset, ota_check_hours (1-24).
- `board/settings.py` holds ordinary settings and travels with releases.
  `config.py` (board only, never in git) holds the logins, `ota_url` and `ota_enabled`.
- **Releases are signed.** `bin/release` reads the key from Doppler (`home`/`dev_personal`
  `ENVIROGROW_OTA_KEY`); the board holds the same key as `ota_key` in `config.py` and refuses
  anything unsigned or signed with another key.
- Each MQTT reading carries `ota_version` and `ota_status`.

## Commands
    bin/release           # commit first; the board picks it up within the hour
    bin/install-usb       # main.py changes or a new updater version (board on USB)
    bin/status            # the board's update state and log (restarts it after)

## Talking to the board over USB
Always use `mpremote connect auto resume ...`. Without `resume`, mpremote soft-resets the board,
the watchdog stops being fed, and the board restarts 8 s later.

Licence: MIT (Enviro's, see LICENSE).
