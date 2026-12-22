"""Test con un client finto: nessuna VPN reale, nessun file dell'utente toccato."""
import importlib.util
import os
import stat
import sys
import tempfile
import time
import unittest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.dont_write_bytecode = True
PATH = os.path.join(os.path.dirname(__file__), "..", "vpn-unipi-gui.py")
spec = importlib.util.spec_from_file_location("app", PATH)
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)

qt = v.QApplication([])
qt.setQuitOnLastWindowClosed(False)
RealProcess = v.QProcess


def spin(seconds):
    end = time.time() + seconds
    while time.time() < end:
        qt.processEvents()
        time.sleep(0.01)


class HelperTests(unittest.TestCase):
    def test_state(self):
        self.assertEqual(v.compute_state(True, True), "connected")
        self.assertEqual(v.compute_state(True, False), "connecting")
        self.assertEqual(v.compute_state(False, False, True), "connecting")
        self.assertEqual(v.compute_state(False, True), "disconnected")

    def test_username_prompt(self):
        self.assertTrue(v.is_username_prompt("foo\nUsername: "))
        self.assertFalse(v.is_username_prompt("Username: mario\nok"))
        self.assertFalse(v.is_username_prompt("Login Group:"))

    def test_only_the_client_is_matched(self):
        self.assertTrue(v.is_client(["/usr/local/Aventail/AvConnect", ""]))
        self.assertTrue(v.is_client(["java", "-jar", "/usr/local/Aventail/ui/SnwlConnect.jar"]))
        self.assertTrue(v.is_client(["/bin/bash", "/usr/bin/startct", "-s", "x"]))
        self.assertFalse(v.is_client(["vim", "/usr/bin/startct"]))
        self.assertFalse(v.is_client(["less", "aventail.log"]))
        self.assertFalse(v.is_client(["bash", "-c", "ls /usr/local/Aventail"]))
        self.assertFalse(v.is_client([]))

    def test_config_is_private(self):
        with tempfile.TemporaryDirectory() as d:
            v.CONFIG_DIR, v.CONFIG_FILE = d, os.path.join(d, "config.json")
            v.save_config({"user": "u", "pass": "p"})
            self.assertEqual(stat.S_IMODE(os.stat(v.CONFIG_FILE).st_mode), 0o600)
            self.assertEqual(v.load_config()["pass"], "p")


class KeyringTests(unittest.TestCase):
    """secret-tool finto, cercato per primo nel PATH."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.store = os.path.join(self.dir.name, "secret")
        self.old_path = os.environ["PATH"]
        os.environ["PATH"] = self.dir.name + ":" + self.old_path

    def tearDown(self):
        os.environ["PATH"] = self.old_path
        self.dir.cleanup()

    def tool(self, body):
        path = os.path.join(self.dir.name, "secret-tool")
        with open(path, "w") as f:
            f.write("#!/bin/sh\nS='" + self.store + "'\n" + body)
        os.chmod(path, 0o755)

    def test_round_trip(self):
        self.tool('case $1 in store) cat > "$S";; lookup) [ -f "$S" ] && cat "$S";; clear) rm -f "$S";; esac')
        self.assertEqual(v.keyring_get(), "")
        self.assertTrue(v.keyring_set("è \"$x' y"))
        self.assertEqual(v.keyring_get(), "è \"$x' y")
        v.keyring_clear()
        self.assertEqual(v.keyring_get(), "")

    def test_failures_are_not_mistaken_for_success(self):
        self.tool("echo 'no service' >&2; exit 1")
        self.assertIsNone(v.keyring_get())
        self.assertFalse(v.keyring_set("p"))
        self.tool("exit 0")  # dice di aver salvato, ma non è vero
        self.assertFalse(v.keyring_set("p"))


class ControllerTests(unittest.TestCase):
    def setUp(self):
        # Ripristina le funzioni vere alla fine di ogni test
        for name in ("QProcess", "load_config", "save_config", "tunnel_up", "client_pids", "CLIENT_TMP",
                     "find_client", "client_running", "keyring_get", "keyring_set", "keyring_clear"):
            self.addCleanup(setattr, v, name, getattr(v, name))
        self.tun = self.foreign = False
        self.script = ""
        self.starts, self.saved, self.errors = [], [], []
        test = self

        class FakeProcess(RealProcess):
            def start(self, program, args):
                test.starts.append(program)
                test.args = args
                super().start("bash", ["-c", test.script])

        v.QProcess = FakeProcess
        v.load_config = lambda: {"server": "s", "realm": "r", "group": "2", "user": "u"}
        self.keyring = {"pass": "p"}
        self.keyring_ok = True
        v.keyring_get = lambda: self.keyring.get("pass", "") if self.keyring_ok else None
        v.keyring_set = lambda p: self.keyring_ok and (self.keyring.update({"pass": p}) or True)
        v.keyring_clear = self.keyring.clear
        v.save_config = self.saved.append
        v.tunnel_up = lambda: self.tun
        v.client_pids = lambda: []
        v.CLIENT_TMP = "/nonexistent/aventail-ct"
        v.find_client = lambda: "/fake/startct"
        self.c = None
        v.client_running = lambda: self.foreign or bool(
            self.c and self.c.process and self.c.process.state() != RealProcess.ProcessState.NotRunning)
        self.c = v.VPNController()
        self.c.notify_error = self.errors.append

    def tearDown(self):
        self.c.disconnect_vpn()
        if self.c.window:
            self.c.window.close()
        self.c.poll_timer.stop()
        self.c.net_notifier.setEnabled(False)
        self.c.netlink.close()

    def test_username_prompt_retries_once(self):
        self.script = "printf 'Username: '; read x"
        self.c.connect_vpn()
        self.assertEqual(self.c.state, "connecting")
        spin(4)
        self.assertEqual((len(self.starts), len(self.errors), self.c.state), (2, 1, "disconnected"))

    def test_connect_drop_and_exit(self):
        self.script = "printf 'Login Group: '; read x; echo got=$x; sleep 1.5"
        self.c.connect_vpn()
        spin(0.7)
        self.assertTrue(any("got=2" in line for line in self.c.log_lines))
        self.tun = True
        self.c.on_network_event()
        self.assertEqual(self.c.state, "connected")
        self.tun = False
        self.c.on_network_event()
        self.assertEqual(self.c.state, "connecting")
        spin(2)
        self.assertEqual(self.c.state, "disconnected")
        self.assertFalse(self.c.poll_timer.isActive())

    def test_password_reaches_the_client_not_the_file(self):
        self.script = "sleep 1"
        self.c.connect_vpn()
        self.assertEqual(self.args[self.args.index("-p") + 1], "p")
        self.c.show_window()
        self.c.window.pass_input.setText("nuova")
        self.c.window.close()
        self.assertEqual(self.keyring["pass"], "nuova")
        self.assertFalse(any("pass" in s for s in self.saved))

    def test_old_password_is_moved(self):
        self.c.cfg["pass"] = "vecchia"
        self.c.migrate_password()
        self.assertEqual(self.keyring["pass"], "vecchia")
        self.assertNotIn("pass", self.saved[-1])
        self.assertEqual(self.c.get_password(), "vecchia")

    def test_without_keyring_nothing_is_lost(self):
        self.keyring_ok = False
        self.c.cfg["pass"] = "vecchia"
        self.c.migrate_password()
        self.assertEqual(self.c.get_password(), "vecchia")
        self.c.show_window()
        self.c.window.user_input.setText("altro")
        self.c.window.close()
        self.assertEqual((self.saved[-1]["user"], self.saved[-1]["pass"]), ("altro", "vecchia"))

    def test_locked_keyring_does_not_erase_password(self):
        self.keyring_ok = False
        self.c.show_window()
        self.c.window.close()
        self.assertEqual(self.keyring["pass"], "p")

    def test_missing_client(self):
        v.find_client = lambda: None
        self.c.connect_vpn()
        self.assertEqual((self.starts, len(self.errors), self.c.state), ([], 1, "disconnected"))

    def test_window_saves_and_is_destroyed(self):
        self.c.show_window()
        self.c.window.user_input.setText("nuovo")
        v.QSystemTrayIcon.isSystemTrayAvailable = staticmethod(lambda: True)
        self.c.window.close()
        self.assertIsNone(self.c.window)
        self.assertEqual(self.saved[-1]["user"], "nuovo")

    def test_foreign_client_is_polled_until_gone(self):
        self.foreign = True
        self.c.check_connection_state()
        self.assertTrue(self.c.poll_timer.isActive())
        self.foreign = False
        spin(3.4)
        self.assertEqual(self.c.state, "disconnected")
        self.assertFalse(self.c.poll_timer.isActive())


if __name__ == "__main__":
    unittest.main()
