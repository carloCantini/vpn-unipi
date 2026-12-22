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
real_running, real_save = v.client_running, v.save_config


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
            real_save({"user": "u", "pass": "p"})
            self.assertEqual(stat.S_IMODE(os.stat(v.CONFIG_FILE).st_mode), 0o600)
            self.assertEqual(v.load_config()["pass"], "p")


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.tun = self.foreign = False
        self.script = ""
        self.starts, self.saved, self.errors = [], [], []
        test = self

        class FakeProcess(RealProcess):
            def start(self, program, args):
                test.starts.append(program)
                super().start("bash", ["-c", test.script])

        v.QProcess = FakeProcess
        v.load_config = lambda: {"server": "s", "realm": "r", "group": "2", "user": "u", "pass": "p"}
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
