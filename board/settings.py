# settings.py - ordinary settings. Changes here reach the board over the air
# with the next release. Passwords and network addresses stay in config.py
# on the board and never go to GitHub.

# how often to wake and take a reading, in minutes (Wi-Fi stays off)
reading_frequency = 1

# go online at least this often (minutes) with every reading kept since;
# showers and condensation risk go out at once whatever this says
heartbeat_minutes = 30

# shower / condensation detection (see shower.py)
shower_rise_rh = 8.0             # %RH rise within shower_lookback_min = shower
shower_lookback_min = 4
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

# how often to look for a new release, in hours (1-24)
ota_check_hours = 1
