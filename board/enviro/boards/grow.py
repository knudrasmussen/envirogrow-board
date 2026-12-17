import time
from breakout_bme280 import BreakoutBME280
from breakout_ltr559 import BreakoutLTR559
from machine import Pin, PWM
from enviro import i2c
from phew import logging

CHANNEL_NAMES = ['A', 'B', 'C']

bme280 = BreakoutBME280(i2c, 0x77)
ltr559 = BreakoutLTR559(i2c)

piezo_pwm = PWM(Pin(28))

moisture_sensor_pins = [
  Pin(15, Pin.IN, Pin.PULL_DOWN),
  Pin(14, Pin.IN, Pin.PULL_DOWN),
  Pin(13, Pin.IN, Pin.PULL_DOWN)
]

pump_pins = [
  Pin(12, Pin.OUT, value=0),
  Pin(11, Pin.OUT, value=0),
  Pin(10, Pin.OUT, value=0)
]

def read_probe(i, window_ms=1500, want=12):
  """(period_ms, intervals) for probe i (0-2): time between the probe's pulse
  edges. (None, n) if it gave fewer than 2 edges. Microsecond timing; the
  caller treats fewer than 5 intervals as a fault, never as dry soil."""
  sensor = moisture_sensor_pins[i]
  last_value = sensor.value()
  start = time.ticks_ms()
  first = None
  last = None
  edges = 0
  while edges < want and time.ticks_diff(time.ticks_ms(), start) <= window_ms:
    value = sensor.value()
    if value != last_value:
      now = time.ticks_us()
      if first is None:
        first = now
      last = now
      edges += 1
      last_value = value
  if edges < 2:
    return None, max(0, edges - 1)
  intervals = edges - 1
  return round(time.ticks_diff(last, first) / intervals / 1000, 3), intervals


def run_pump(i, seconds):
  """Run pump i (0-2) for seconds. The pin goes low whatever happens."""
  try:
    pump_pins[i].value(1)
    time.sleep(seconds)
  finally:
    pump_pins[i].value(0)

# make a semi convincing drip noise
def drip_noise():
  piezo_pwm.duty_u16(32768)
  for i in range(0, 10):
      f = i * 20
      piezo_pwm.freq((f * f) + 1000)      
      time.sleep(0.02)
  piezo_pwm.duty_u16(0)


def raw_als(ltr_data):
  """Raw light counts (ch0, ch1), gain and integration time, to see whether
  the repeating lux values are the sensor's coarse steps (r15)."""
  try:
    return [ltr_data[getattr(BreakoutLTR559, k)] for k in ("ALS_0", "ALS_1", "GAIN", "INTEGRATION_TIME")]
  except Exception:
    return None


def get_sensor_readings(seconds_since_last, is_usb_power):
  # bme280 returns the register contents immediately and then starts a new reading
  # we want the current reading so do a dummy read to discard register contents first
  try:
    bme280.read()
    time.sleep(0.1)
    bme280_data = bme280.read()
  except Exception as e:  # a dead sensor: report it (sensor_fault), keep the board running
    logging.error(f"! bme280 read failed: {e}")
    bme280_data = None
  ltr_data = ltr559.get_reading()
  # Probes and pumps are handled by app.py + watering.py (watering design v3).
  # Enviro's own water() is gone: it pumped on a dead probe (no pulses = "dry").
  from ucollections import OrderedDict
  return OrderedDict({
    "temperature": round(bme280_data[0], 2) if bme280_data else None,
    "humidity": round(bme280_data[2], 2) if bme280_data else None,
    "pressure": round(bme280_data[1] / 100.0, 2) if bme280_data else None,
    "luminance": round(ltr_data[BreakoutLTR559.LUX], 2),
    "als": raw_als(ltr_data),
    "moisture_a": None,
    "moisture_b": None,
    "moisture_c": None
  })
