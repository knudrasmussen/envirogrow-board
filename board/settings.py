# settings.py - ordinary settings. Changes here reach the board over the air
# with the next release. Passwords and network addresses stay in config.py
# on the board and never go to GitHub.

# how often to wake and take a reading when all is quiet, in minutes (Wi-Fi off)
reading_frequency = 5

# fast mode: read every fast_minutes when RH rose at least fast_rise_rh since
# the last reading, or temp - dew point is below fast_spread (°C), or an event
# is on; back to reading_frequency after fast_calm_minutes without a trigger
fast_minutes = 1
fast_rise_rh = 3.0
fast_spread = 4.0
fast_calm_minutes = 10

# go online at least this often (minutes) with every reading kept since
heartbeat_minutes = 390  # r16: report by exception; the heartbeat rides on the 6-hourly update check
# while a shower / condensation lasts, send the latest reading this often;
# the start and end of each go out at once
event_upload_minutes = 5
# while the room is humid (humid_start .. humid_end) or at mould risk, check in this often
# for the first humid_fast_max_min, then every humid_slow_minutes (hourly on a low battery)
humid_update_minutes = 10
humid_fast_max_min = 60
humid_slow_minutes = 30
# an event older than this (e.g. a bathroom damp for hours) goes back to
# 5-min readings and heartbeat uploads; its end still goes out at once
event_fast_max_min = 60

# shower / condensation detection (see shower.py)
shower_rise_rh = 8.0             # %RH rise within shower_lookback_min = shower
shower_lookback_min = 6          # > reading_frequency, so quiet readings compare
shower_end_margin_rh = 5.0       # over when back within this of where it started
shower_max_min = 120
condensation_spread = 3.0        # air temp - dew point below this (°C) = risk
condensation_clear_spread = 4.0
projection_spread = 1.0          # ... or the trend reaches this spread
projection_min = 10              # ... within this many minutes
projection_points = 5

# upload after this many readings (1 = every reading)
upload_frequency = 1

# re-sync the clock from the internet every this many hours
resync_frequency = 168

# Enviro's own auto_water/moisture targets are NOT used any more (its stock
# watering pumped on a dead probe). Kept off for safety.
auto_water = False
moisture_target_a = 0
moisture_target_b = 0
moisture_target_c = 0

# ---- watering (water.py; design: envirogrow docs/watering-design.md v3) ----
# Master switch. Off: probes are read and "would_dose" logged, pumps never run.
water_auto = False
# which sockets have a plant: e.g. {"A": "pothos-1", "B": "pothos-2", "C": "pothos-3"}
channels = {}
# per channel, measured with Hendrik: probe in air (dry_ms) and in a soaked pot
# (wet_ms); pump ml_per_s, prime_s (tube refill) and the battery volts at the test
cal = {}
# calibration day: read all three probes every wake (costs battery; switch off after)
probe_raw_every_wake = False
probe_read_minutes = 60
trigger_pct = 35.0               # dry at or below this % of dry->wet range
water_window = (8, 11)           # UK local time, summer time handled
temp_floor_c = 16.0
pump_min_vsys = 3.6
min_days_between = (2, 4)        # (Mar-Oct, Nov-Feb)
dose_ml = (25, 15)               # per watering, given as 2 pulses split_minutes apart
split_minutes = 15
daily_cap_ml = 40
weekly_cap_ml = (100, 60)
bottle_ml = 750
bottle_warn_ml = 150
bottle_stop_ml = 50
# bump to act once (only a higher number counts, so a rollback can't re-fire):
refill_id = 0                    # bottle refilled (HA's button does this over MQTT too)
water_reset_id = 0               # clear locks (flow fail, pump interrupted, ...)
pump_test = None                 # {"id": 1, "channel": "A", "seconds": 10}: USB power only

# Enviro runs warm on USB power; this much is taken off the temperature (°C)
usb_power_temperature_offset = 4.5

# battery voltage correction: the Pico's ADC reads a few % off. Set to
# (multimeter reading of the battery pack) / (voltage the board reports), 0.8-1.2
vsys_scale = 1.0

# how often to look for a new release, in hours (1-24)
ota_check_hours = 6
