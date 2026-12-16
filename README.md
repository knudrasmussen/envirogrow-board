# envirogrow-board

Code for a Pimoroni Enviro Grow (Pico W), based on
[Pimoroni Enviro](https://github.com/pimoroni/enviro) v0.2.0, with over-the-air updates.

## How updates work
- `board/` mirrors the board's filesystem. `app.py` is Enviro's own `main.py`.
- `bin/release` checks the code (MicroPython syntax + tests), stamps a new version in
  `manifest.json` (every file with its size and SHA-256), tags `rN` and pushes.
- After each good upload the board checks `manifest.json` on `main` (hourly by default).
  If the version is newer, it downloads changed files from tag `rN`, checks each fingerprint,
  and swaps them in all at once, keeping backups.
- The new release is on trial until it completes an upload. After 3 wakes without one,
  or if an install was cut short, the board restores the backup.
- A hardware watchdog restarts the board if it freezes or stays awake too long.
- Each MQTT reading carries `ota_version` and `ota_status`.

## Never updated over the air
- `config.py`: Wi-Fi, MQTT logins, `ota_enabled` (off switch), `ota_url`. Board only, never in git.
- `main.py` and `ota.py`: the safety net. Change these with `bin/install-usb`.
- The MicroPython firmware.

## Commands
    bin/release --check   # checks only
    bin/release           # publish (commit your changes first)
    bin/install-usb       # first install, or main.py/ota.py changes (board on USB)
    python3 -m unittest discover -s tests

## Talking to the board over USB
Always use `mpremote connect auto resume ...`. Without `resume`, mpremote soft-resets the board,
the watchdog stops being fed, and the board restarts 8 s later (safe, but it cuts long jobs short).
To keep it still for a long session: `mpremote resume exec "import ota; ota.hold()"`, then `mpremote reset` when done.

Licence: MIT (Enviro's, see LICENSE).
