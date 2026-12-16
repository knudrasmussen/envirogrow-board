# ota.py - over-the-air updates for Enviro.
#
# PROTECTED: this file, main.py and config.py never change over the air.
# They only change by USB (bin/install-usb), so a bad release can't break
# the safety net that rolls bad releases back.
#
# Only uses modules built into the firmware, never Enviro's own code.
import os, json, time, binascii, hashlib

UPDATER_VERSION = 1

DIR = "ota-data"  # not "ota": a folder of that name would shadow ota.py
STATE = DIR + "/state.json"
CURRENT = DIR + "/manifest.json"     # the release that's installed and proven good
CANDIDATE = DIR + "/candidate.json"  # a new release on trial
STAGE = DIR + "/stage"               # downloads wait here until all are good
BACKUP = DIR + "/backup"             # files a release replaced, until it's proven good
LOG = DIR + "/log.txt"

MAX_TRIAL_BOOTS = 3      # wakes without a good upload before rolling back
AWAKE_LIMIT_S = 180      # normal wake: longer than this means stuck
UPLOAD_LIMIT_S = 300     # uploading a backlog of readings
UPDATE_LIMIT_S = 420     # downloading a release
MIN_FREE_BYTES = 64 * 1024

PROTECTED = ("main.py", "ota.py", "config.py")
DATA = ("ota-data/", "uploads/", "readings/", "log.txt", "last_time.txt",
        "sync_time.txt", "reattempt_upload.txt", "ca.crt")


# ---------------------------------------------------------------- small helpers

def log(*parts):
    msg = " ".join(str(p) for p in parts)
    t = time.localtime()
    line = "%04d-%02d-%02d %02d:%02d:%02d ota: %s\n" % (t[0], t[1], t[2], t[3], t[4], t[5], msg)
    print(line, end="")
    try:
        mkdirs(DIR)
        if size(LOG) > 8192:  # keep the log small: drop the oldest half
            with open(LOG) as f:
                keep = f.read()[-4096:]
            with open(LOG, "w") as f:
                f.write(keep)
        with open(LOG, "a") as f:
            f.write(line)
    except Exception:
        pass


def exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def is_dir(path):
    try:
        return os.stat(path)[0] & 0x4000 != 0
    except OSError:
        return False


def size(path):
    try:
        return os.stat(path)[6]
    except OSError:
        return 0


def parent(path):
    i = path.rfind("/")
    return path[:i] if i > 0 else ""


def mkdirs(path):
    if not path or is_dir(path):
        return
    mkdirs(parent(path))
    os.mkdir(path)


def rmtree(path):
    if not exists(path):
        return
    if is_dir(path):
        for name in os.listdir(path):
            rmtree(path + "/" + name)
        os.rmdir(path)
    else:
        os.remove(path)


def move(src, dst):
    mkdirs(parent(dst))
    if exists(dst):
        os.remove(dst)
    os.rename(src, dst)


def read_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, obj):
    # write then rename, so a power cut never leaves half a file
    mkdirs(parent(path))
    with open(path + ".tmp", "w") as f:
        json.dump(obj, f)
    move(path + ".tmp", path)


def sha256_file(path):
    h = hashlib.sha256()
    buf = bytearray(1024)
    with open(path, "rb") as f:
        while True:
            n = f.readinto(buf)
            if not n:
                break
            h.update(buf[:n] if n < len(buf) else buf)
    return binascii.hexlify(h.digest()).decode()


def free_bytes():
    s = os.statvfs("/")
    return s[0] * s[4]


# ---------------------------------------------------------------- state

def load_state():
    st = read_json(STATE, {}) or {}
    st.setdefault("status", "ok")     # ok | installing | trial
    st.setdefault("boots", 0)
    st.setdefault("bad", [])          # release numbers that were rolled back
    st.setdefault("last_check", 0)
    st.setdefault("last", "")         # human summary of the last event
    return st


def save_state(st):
    write_json(STATE, st)


def current_version():
    return (read_json(CURRENT, {}) or {}).get("version", 0)


def report():
    # added to every reading, so the version and outcome show up over MQTT
    st = load_state()
    status = st["status"] if st["status"] != "ok" else (st["last"] or "ok")
    return {"ota_version": current_version(), "ota_status": status}


# ---------------------------------------------------------------- watchdog
# The hardware watchdog restarts the board unless fed every 8 s. A timer
# feeds it, but only until the current deadline passes. So a hard freeze
# (timer stops) and a soft hang (deadline passes) both end in a restart.

_wdt = None
_timer = None
_deadline_start = 0
_deadline_s = AWAKE_LIMIT_S


def _feed(_t):
    if time.ticks_diff(time.ticks_ms(), _deadline_start) < _deadline_s * 1000:
        _wdt.feed()


def start_watchdog():
    global _wdt, _timer
    from machine import WDT, Timer
    set_deadline(AWAKE_LIMIT_S)
    _wdt = WDT(timeout=8000)
    _timer = Timer(-1)
    _timer.init(period=1000, mode=Timer.PERIODIC, callback=_feed)


def set_deadline(seconds):
    global _deadline_start, _deadline_s
    _deadline_start = time.ticks_ms()
    _deadline_s = seconds
    if _wdt:
        _wdt.feed()


def hold():
    # for USB maintenance: keep feeding the watchdog until the next restart
    set_deadline(10 ** 7)


# ---------------------------------------------------------------- RTC safety alarm
# On battery a crash or watchdog restart cuts the power, and only the clock
# chip's alarm can switch it back on. Enviro sets that alarm when it goes to
# sleep normally; this sets one at boot in case it never gets that far.

def arm_safety_alarm(minutes):
    from pimoroni_i2c import PimoroniI2C
    from pcf85063a import PCF85063A
    rtc = PCF85063A(PimoroniI2C(4, 5, 100000))
    dt = rtc.datetime()
    minute = dt[4] + minutes
    hour = (dt[3] + minute // 60) % 24
    minute %= 60
    rtc.clear_alarm_flag()
    rtc.set_alarm(0, minute, hour)
    rtc.enable_alarm_interrupt(True)


# ---------------------------------------------------------------- boot, rollback

def _sync_clock():
    # so our log lines carry the real time (Enviro does the same, later)
    try:
        from pimoroni_i2c import PimoroniI2C
        from pcf85063a import PCF85063A
        from machine import RTC
        t = PCF85063A(PimoroniI2C(4, 5, 100000)).datetime()
        RTC().datetime((t[0], t[1], t[2], t[6], t[3], t[4], t[5], 0))
    except Exception:
        pass


def boot():
    _sync_clock()
    st = load_state()
    if st["status"] == "installing":
        rollback("install was interrupted")
    elif st["status"] == "trial":
        st["boots"] += 1
        save_state(st)
        log("trial of release", st.get("version"), "wake", st["boots"], "of", MAX_TRIAL_BOOTS)
        if st["boots"] > MAX_TRIAL_BOOTS:
            rollback("no good upload after %d wakes" % MAX_TRIAL_BOOTS)


def rollback(reason):
    st = load_state()
    cand = read_json(CANDIDATE, {}) or {}
    bad = cand.get("version", st.get("version"))
    log("rolling back release", bad, "-", reason)
    for p in cand.get("changed", []) + cand.get("removed", []):
        b = BACKUP + "/" + p
        if exists(b):
            move(b, p)
        elif p in cand.get("added", []) and exists(p):
            os.remove(p)
    rmtree(BACKUP)
    rmtree(STAGE)
    if exists(CANDIDATE):
        os.remove(CANDIDATE)
    if bad and bad not in st["bad"]:
        st["bad"].append(bad)
    st["status"] = "ok"
    st["boots"] = 0
    st["version"] = current_version()
    st["last"] = "rolled back %s: %s" % (bad, reason)
    save_state(st)


def crashed(exc):
    # main.py lands here if Enviro couldn't even start
    import sys, io, machine
    buf = io.StringIO()
    sys.print_exception(exc, buf)
    log("crash before Enviro started:", buf.getvalue())
    st = load_state()
    if st["status"] in ("trial", "installing"):
        rollback("crashed at start: %s" % exc)
        machine.reset()
    # nothing to roll back: power off and let the safety alarm wake us
    from machine import Pin
    set_deadline(15 * 60)
    Pin(2, Pin.IN)       # release the power hold (battery: switches off)
    time.sleep(10 * 60)  # USB: we're still on, so wait and restart
    machine.reset()


def upload_ok():
    # a good upload proves a release on trial works
    st = load_state()
    if st["status"] != "trial":
        return
    move(CANDIDATE, CURRENT)
    rmtree(BACKUP)
    st["status"] = "ok"
    st["boots"] = 0
    st["last"] = "updated to %s" % current_version()
    save_state(st)
    log("release", current_version(), "proven good")


# ---------------------------------------------------------------- network

def wifi_on(cfg):
    import network, rp2
    rp2.country(getattr(cfg, "wifi_country", "GB"))
    w = network.WLAN(network.STA_IF)
    w.active(True)
    if not w.isconnected():
        w.connect(cfg.wifi_ssid, cfg.wifi_password)
        start = time.ticks_ms()
        while not w.isconnected():
            if w.status() < 0:
                raise OSError("wifi failed, status %d" % w.status())
            if time.ticks_diff(time.ticks_ms(), start) > 20000:
                raise OSError("wifi timed out")
            time.sleep(0.25)
    return w


def wifi_off():
    try:
        import network
        w = network.WLAN(network.STA_IF)
        w.disconnect()
        w.active(False)
    except Exception:
        pass


def _open(url, timeout=20):
    # plain HTTP/1.0 GET; returns (stream, length). HTTP/1.0 = no chunking.
    import socket
    proto, _, host, path = url.split("/", 3)
    port = 443 if proto == "https:" else 80
    ai = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)[0]
    s = socket.socket(ai[0], socket.SOCK_STREAM, ai[2])
    s.settimeout(timeout)
    s.connect(ai[-1])
    if port == 443:
        import ssl
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.verify_mode = ssl.CERT_NONE  # integrity comes from the fingerprints
        s = ctx.wrap_socket(s, server_hostname=host)
    s.write(("GET /%s HTTP/1.0\r\nHost: %s\r\nUser-Agent: enviro-ota\r\n\r\n" % (path, host)).encode())
    status = s.readline().split(None, 2)
    length = None
    while True:
        h = s.readline()
        if not h or h == b"\r\n":
            break
        k, _, v = h.decode().partition(":")
        if k.strip().lower() == "content-length":
            length = int(v)
    if len(status) < 2 or status[1] != b"200":
        s.close()
        raise OSError("HTTP %s for %s" % (status[1:2], url))
    return s, length


def fetch_json(url):
    s, length = _open(url)
    try:
        data = b""
        while length is None or len(data) < length:
            chunk = s.read(1024)
            if not chunk:
                break
            data += chunk
            if len(data) > 16384:
                raise OSError("manifest too big")
        return json.loads(data.decode())
    finally:
        s.close()


def download(url, dest, want_size, want_sha):
    mkdirs(parent(dest))
    h = hashlib.sha256()
    got = 0
    s, _ = _open(url)
    try:
        with open(dest, "wb") as f:
            while got < want_size:
                chunk = s.read(min(1024, want_size - got))
                if not chunk:
                    break
                h.update(chunk)
                f.write(chunk)
                got += len(chunk)
    finally:
        s.close()
    if got != want_size:
        raise OSError("%s: got %d of %d bytes" % (dest, got, want_size))
    if binascii.hexlify(h.digest()).decode() != want_sha:
        raise OSError("%s: fingerprint does not match" % dest)


# ---------------------------------------------------------------- updates

def safe_path(p):
    return (isinstance(p, str) and p and not p.startswith("/") and ".." not in p
            and p not in PROTECTED and not any(p == d or p.startswith(d) for d in DATA))


def check_manifest(m):
    if not isinstance(m, dict) or not isinstance(m.get("version"), int) or not isinstance(m.get("tag"), str):
        raise ValueError("manifest is malformed")
    for p, entry in m.get("files", {}).items():
        if not safe_path(p):
            raise ValueError("manifest names a file it may not touch: %s" % p)
        if not (isinstance(entry, list) and len(entry) == 2):
            raise ValueError("bad manifest entry for %s" % p)


def plan(new, cur):
    # which files to download, which to delete, which are brand new
    changed = [p for p, (sz, sha) in new["files"].items()
               if not exists(p) or size(p) != sz or sha256_file(p) != sha]
    removed = [p for p in cur.get("files", {}) if p not in new["files"] and safe_path(p)]
    added = [p for p in changed if not exists(p)]
    return changed, removed, added


def check_for_update(cfg, force=False):
    """Called after a good upload. Returns a short result string."""
    if not getattr(cfg, "ota_enabled", True):
        return "disabled"
    st = load_state()
    if st["status"] != "ok":
        return "busy (%s)" % st["status"]
    now = time.time()
    hours = getattr(cfg, "ota_check_hours", 1)
    if not force and 0 <= now - st["last_check"] < hours * 3600:
        return "not due"
    base = cfg.ota_url.rstrip("/") + "/"
    set_deadline(UPDATE_LIMIT_S)
    try:
        wifi_on(cfg)
        new = fetch_json(base + "main/manifest.json")
        st["last_check"] = now
        save_state(st)
        check_manifest(new)
        cur = read_json(CURRENT, {"version": 0, "files": {}})
        if new["version"] <= cur.get("version", 0):
            return "up to date (%d)" % cur.get("version", 0)
        if new["version"] in st["bad"]:
            return "release %d was rolled back before; waiting for a newer one" % new["version"]
        return install(new, cur, base)
    except Exception as e:
        st = load_state()
        st["last"] = "update failed: %s" % e
        save_state(st)
        log("update failed:", e)
        return "failed: %s" % e
    finally:
        wifi_off()
        rmtree(STAGE)
        set_deadline(AWAKE_LIMIT_S)


def install(new, cur, base):
    changed, removed, added = plan(new, cur)
    log("release", new["version"], ":", len(changed), "file(s) to fetch,", len(removed), "to remove")
    need = sum(new["files"][p][0] for p in changed) * 2 + MIN_FREE_BYTES
    if free_bytes() < need:
        raise OSError("not enough space: need %d, have %d" % (need, free_bytes()))

    # 1. download everything into the holding folder, checking each file
    rmtree(STAGE)
    for p in changed:
        sz, sha = new["files"][p]
        download(base + new["tag"] + "/board/" + p, STAGE + "/" + p, sz, sha)
    for p in changed:
        if p.endswith(".py"):
            try:
                with open(STAGE + "/" + p) as f:
                    compile(f.read(), p, "exec")
            except MemoryError:
                pass  # too big to check here; bin/release already checked it
            except SyntaxError as e:
                raise OSError("%s does not compile: %s" % (p, e))

    # 2. swap in. A power cut from here on is rolled back at the next boot.
    cand = dict(new)
    cand["changed"], cand["removed"], cand["added"] = changed, removed, added
    write_json(CANDIDATE, cand)
    st = load_state()
    st["status"] = "installing"
    st["version"] = new["version"]
    save_state(st)
    rmtree(BACKUP)
    for p in changed + removed:
        if exists(p):
            move(p, BACKUP + "/" + p)
    for p in changed:
        move(STAGE + "/" + p, p)

    # 3. on trial until the new release completes a good upload
    st["status"] = "trial"
    st["boots"] = 0
    st["last"] = "trying release %d" % new["version"]
    save_state(st)
    log("release", new["version"], "installed, on trial")
    return "installed %d" % new["version"]


# ---------------------------------------------------------------- Enviro hooks

def hook(enviro, cfg):
    """Wrap three Enviro functions. Enviro calls them by name internally,
    so replacing them on the module catches every call."""
    orig_sleep = enviro.sleep
    orig_upload = enviro.upload_readings
    orig_readings = enviro.get_sensor_readings

    def sleep(time_override=None):
        minutes = time_override or getattr(cfg, "reading_frequency", 5)
        set_deadline(minutes * 60 + 120)
        return orig_sleep(time_override)

    def upload_readings():
        set_deadline(UPLOAD_LIMIT_S)
        ok = orig_upload()
        set_deadline(AWAKE_LIMIT_S)
        if ok:
            upload_ok()
            result = check_for_update(cfg)
            if result != "not due":
                log("update check:", result)
        return ok

    def get_sensor_readings():
        readings = orig_readings()
        try:
            readings.update(report())
        except Exception:
            pass
        return readings

    enviro.sleep = sleep
    enviro.upload_readings = upload_readings
    enviro.get_sensor_readings = get_sensor_readings
