# Battery (VSYS) voltage on a Pico W.
#
# The Pico W measures VSYS/3 on GPIO29 (ADC3), but that pin is shared with
# the Wi-Fi chip's clock. Enviro disabled its battery reading because of
# that. This uses the method from Daniel Peron (github.com/danjperron/PicoWSolar),
# as proposed for Enviro in pimoroni/enviro#146: save GPIO29's pad settings,
# disconnect the pad, read, then restore the pad exactly. Call it while
# Wi-Fi is idle (Enviro reads sensors before it connects).
import machine, time

PADS_BANK0 = 0x4001c000


def _pad_addr(gpio):
    return PADS_BANK0 | (4 + 4 * gpio)


def wifi_in_use():
    # only if Wi-Fi was touched this wake (e.g. the weekly clock sync)
    import sys
    if "network" not in sys.modules:
        return False
    import network
    return network.WLAN(network.STA_IF).active()


def read_vsys(samples=10):
    """VSYS in volts: on battery, roughly the battery voltage; on USB ~5 V.
    Returns None if Wi-Fi is on (skipped, to be safe) or the reading fails."""
    if wifi_in_use():
        return None
    addr = _pad_addr(29)
    saved = machine.mem32[addr]
    try:
        machine.mem32[addr] = 0x80   # output disabled, input disabled, no pulls
        time.sleep_ms(2)             # let the voltage settle
        adc = machine.ADC(3)
        total = 0
        for _ in range(samples):
            total += adc.read_u16()
        try:
            import settings
            scale = float(getattr(settings, "vsys_scale", 1.0))
            if not 0.8 <= scale <= 1.2:
                scale = 1.0
        except Exception:
            scale = 1.0
        return round(total / samples * 3 * 3.3 / 65535 * scale, 3)
    except Exception:
        return None
    finally:
        machine.mem32[addr] = saved
