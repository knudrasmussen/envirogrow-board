"""Shared bits for bin/release and bin/install-usb."""
import hashlib, json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOARD = os.path.join(ROOT, "board")
MANIFEST = os.path.join(ROOT, "manifest.json")
REPO = "knudrasmussen/envirogrow-board"
OTA_URL = "https://raw.githubusercontent.com/%s/" % REPO

# never part of a release: they only change by USB
PROTECTED = {"main.py", "ota.py", "config.py"}


def die(msg):
    print("✗ " + msg)
    sys.exit(1)


def run(*cmd, **kw):
    return subprocess.run(cmd, cwd=ROOT, check=True, text=True, **kw)


def board_files():
    """Every file in board/ that a release ships, path -> [size, sha256]."""
    files = {}
    for dirpath, dirs, names in os.walk(BOARD):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__pycache__")
        for name in sorted(names):
            if name.startswith(".") or name.endswith(".pyc"):
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, BOARD).replace(os.sep, "/")
            if rel in PROTECTED:
                continue
            data = open(full, "rb").read()
            files[rel] = [len(data), hashlib.sha256(data).hexdigest()]
    return files


def all_py():
    for dirpath, _, names in os.walk(BOARD):
        for n in names:
            if n.endswith(".py"):
                yield os.path.join(dirpath, n)


def syntax_check():
    """Every .py must compile as MicroPython."""
    bad = []
    for path in all_py():
        r = subprocess.run(["uvx", "--quiet", "--from", "mpy-cross", "mpy-cross", "-o", os.devnull, path],
                           capture_output=True, text=True)
        if r.returncode:
            bad.append(r.stderr.strip() or r.stdout.strip())
    if bad:
        die("these files don't compile:\n" + "\n".join(bad))


def read_manifest():
    try:
        return json.load(open(MANIFEST))
    except FileNotFoundError:
        return {"version": 0, "tag": "", "files": {}}
