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
heartbeat_minutes = 30
# while a shower / condensation lasts, send the latest reading this often;
# the start and end of each go out at once
event_upload_minutes = 5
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

# watering: auto_water switches the pumps on; targets are soil moisture %
# (0 for now: no probes fitted. Set real targets when they go into a pot.)
auto_water = False
moisture_target_a = 0
moisture_target_b = 0
moisture_target_c = 0

# Enviro runs warm on USB power; this much is taken off the temperature (°C)
usb_power_temperature_offset = 4.5

# battery voltage correction: the Pico's ADC reads a few % off. Set to
# (multimeter reading of the battery pack) / (voltage the board reports), 0.8-1.2
vsys_scale = 1.0

# how often to look for a new release, in hours (1-24)
ota_check_hours = 6
