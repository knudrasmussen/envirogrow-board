# settings.py - ordinary settings. Changes here reach the board over the air
# with the next release. Passwords and network addresses stay in config.py
# on the board and never go to GitHub.

# how often to take a reading, in minutes
reading_frequency = 5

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
