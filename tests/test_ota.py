"""Host-side tests for board/ota.py: install, trial, rollback, refusals.
Runs on the Mac with plain Python; the network and hardware are faked."""
import hashlib, io, json, os, shutil, sys, tempfile, time, types, unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "board"))
import ota

ota.time = types.SimpleNamespace(
    time=time.time, localtime=time.localtime, sleep=lambda s: None,
    ticks_ms=lambda: int(time.monotonic() * 1000), ticks_diff=lambda a, b: a - b)
ota.wifi_on = lambda cfg: None
ota.wifi_off = lambda: None

BASE = "https://example.invalid/repo/"


def entry(data):
    return [len(data), hashlib.sha256(data).hexdigest()]


class FakeServer:
    def __init__(self):
        self.files = {}

    def open(self, url, timeout=20):
        if url not in self.files:
            raise OSError("HTTP 404 for " + url)
        data = self.files[url]
        return io.BytesIO(data), len(data)


class OtaTest(unittest.TestCase):
    def setUp(self):
        self.old_cwd = os.getcwd()
        self.dir = tempfile.mkdtemp()
        os.chdir(self.dir)
        self.server = FakeServer()
        ota._open = self.server.open
        self.cfg = types.SimpleNamespace(ota_url=BASE, ota_enabled=True, ota_check_hours=1)
        # release 1 is installed: a.py, b.txt, lib/c.py
        self.v1 = {"a.py": b"x = 1\n", "b.txt": b"old\n", "lib/c.py": b"y = 2\n"}
        for p, d in self.v1.items():
            ota.mkdirs(ota.parent(p))
            Path(p).write_bytes(d)
        ota.write_json(ota.CURRENT, {"version": 1, "tag": "r1",
                                     "files": {p: entry(d) for p, d in self.v1.items()}})

    def tearDown(self):
        os.chdir(self.old_cwd)
        shutil.rmtree(self.dir)

    def publish(self, version, files, corrupt=None):
        m = {"version": version, "tag": "r%d" % version, "files": {p: entry(d) for p, d in files.items()}}
        self.server.files[BASE + "main/manifest.json"] = json.dumps(m).encode()
        for p, d in files.items():
            self.server.files[BASE + "r%d/board/%s" % (version, p)] = corrupt if p == "a.py" and corrupt else d
        return m

    def contents(self):
        out = {}
        for p in ("a.py", "b.txt", "lib/c.py", "new.py"):
            if ota.exists(p):
                out[p] = Path(p).read_bytes()
        return out

    # v2 changes a.py, drops b.txt, adds new.py, leaves lib/c.py alone
    V2 = {"a.py": b"x = 2\n", "lib/c.py": b"y = 2\n", "new.py": b"z = 3\n"}

    def test_install_then_proven_good(self):
        self.publish(2, self.V2)
        self.assertEqual(ota.check_for_update(self.cfg), "installed 2")
        self.assertEqual(self.contents(), self.V2)
        self.assertEqual(ota.load_state()["status"], "trial")
        self.assertTrue(ota.exists(ota.BACKUP + "/a.py"))
        self.assertFalse(ota.exists(ota.STAGE))

        ota.boot()
        ota.upload_ok()
        st = ota.load_state()
        self.assertEqual(st["status"], "ok")
        self.assertEqual(ota.current_version(), 2)
        self.assertFalse(ota.exists(ota.BACKUP))
        self.assertEqual(ota.report(), {"ota_version": 2, "ota_status": "updated to 2"})

    def test_rolls_back_after_three_failed_wakes(self):
        self.publish(2, self.V2)
        ota.check_for_update(self.cfg)
        for _ in range(3):
            ota.boot()
            self.assertEqual(ota.load_state()["status"], "trial")
        ota.boot()  # 4th wake with no good upload
        self.assertEqual(self.contents(), self.v1)
        st = ota.load_state()
        self.assertEqual(st["status"], "ok")
        self.assertEqual(st["bad"], [2])
        self.assertEqual(ota.current_version(), 1)
        self.assertIn("rolled back 2", ota.report()["ota_status"])
        # and it won't try release 2 again
        st["last_check"] = 0
        ota.save_state(st)
        self.assertIn("rolled back before", ota.check_for_update(self.cfg))

    def test_corrupt_download_changes_nothing(self):
        self.publish(2, self.V2, corrupt=b"x = 666\n")
        self.assertIn("fingerprint", ota.check_for_update(self.cfg))
        self.assertEqual(self.contents(), self.v1)
        self.assertEqual(ota.load_state()["status"], "ok")
        self.assertFalse(ota.exists(ota.STAGE))

    def test_missing_file_on_server_changes_nothing(self):
        self.publish(2, self.V2)
        del self.server.files[BASE + "r2/board/new.py"]
        self.assertIn("404", ota.check_for_update(self.cfg))
        self.assertEqual(self.contents(), self.v1)

    def test_syntax_error_changes_nothing(self):
        bad = dict(self.V2, **{"a.py": b"def f(:\n"})
        self.publish(2, bad)
        self.assertIn("does not compile", ota.check_for_update(self.cfg))
        self.assertEqual(self.contents(), self.v1)

    def test_power_cut_mid_install_is_undone_at_boot(self):
        self.publish(2, self.V2)
        real_move = ota.move
        calls = []

        def flaky_move(src, dst):
            calls.append(src)
            if len(calls) == 4:  # two backed up, one swapped in, then power cut
                raise KeyboardInterrupt
            real_move(src, dst)
        ota.move = flaky_move
        try:
            with self.assertRaises(KeyboardInterrupt):
                ota.check_for_update(self.cfg)
        finally:
            ota.move = real_move
        self.assertEqual(ota.load_state()["status"], "installing")
        ota.boot()
        self.assertEqual(self.contents(), self.v1)
        self.assertEqual(ota.load_state()["status"], "ok")

    def test_refuses_to_touch_protected_files(self):
        for p in ("ota.py", "main.py", "config.py", "ota-data/state.json", "../x.py", "/x.py", "uploads/a.json"):
            self.publish(2, {p: b"evil\n"})
            ota.save_state(dict(ota.load_state(), last_check=0))
            self.assertIn("may not touch", ota.check_for_update(self.cfg), p)
        self.assertEqual(self.contents(), self.v1)

    def test_only_checks_when_due(self):
        self.publish(1, self.v1)
        self.assertEqual(ota.check_for_update(self.cfg), "up to date (1)")
        self.publish(2, self.V2)
        self.assertEqual(ota.check_for_update(self.cfg), "not due")
        self.assertEqual(ota.check_for_update(self.cfg, force=True), "installed 2")

    def test_off_switch(self):
        self.cfg.ota_enabled = False
        self.publish(2, self.V2)
        self.assertEqual(ota.check_for_update(self.cfg), "disabled")
        self.assertEqual(self.contents(), self.v1)

    def test_no_new_update_while_on_trial(self):
        self.publish(2, self.V2)
        ota.check_for_update(self.cfg)
        self.publish(3, self.v1)
        self.assertEqual(ota.check_for_update(self.cfg, force=True), "busy (trial)")


if __name__ == "__main__":
    unittest.main()
