"""Desktop mode: hiding the troubleshooter, and bringing it back."""

import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from troubleshoot import desktop, util  # noqa: E402


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = desktop.SHOW_REQUEST, util.run
        desktop.SHOW_REQUEST = os.path.join(self.tmp.name, "show")

    def tearDown(self):
        desktop.SHOW_REQUEST, util.run = self.old
        self.tmp.cleanup()

    def test_show_request_is_seen_once(self):
        self.assertFalse(desktop.show_requested())
        open(desktop.SHOW_REQUEST, "w").close()  # what troubleshoot-show does
        self.assertTrue(desktop.show_requested())
        self.assertFalse(desktop.show_requested())

    def test_start_clears_an_old_request_and_reports_errors(self):
        open(desktop.SHOW_REQUEST, "w").close()
        util.run = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "", "")
        self.assertIsNone(desktop.start())
        self.assertFalse(os.path.exists(desktop.SHOW_REQUEST))
        util.run = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "tint2: not installed")
        self.assertIn("tint2", desktop.start())


class AppDesktopModeTests(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk
            tk.Tk().destroy()
        except Exception as e:
            self.skipTest(f"Tk not available: {e}")
        self.old_sound = os.environ.get("TROUBLESHOOT_SOUND")
        os.environ["TROUBLESHOOT_SOUND"] = "0"
        from troubleshoot.gui import app as G
        self.G = G
        self.calls = []
        self.saved = desktop.start, desktop.stop, desktop.show_requested
        desktop.start = lambda: self.calls.append("start")
        desktop.stop = lambda: self.calls.append("stop")
        self.requested = False
        desktop.show_requested = lambda: self.requested
        self.app = G.App(fast=True, windowed=True)

    def tearDown(self):
        if hasattr(self, "app"):
            self.app.root.destroy()
            desktop.start, desktop.stop, desktop.show_requested = self.saved
        if hasattr(self, "old_sound"):
            if self.old_sound is None:
                os.environ.pop("TROUBLESHOOT_SOUND", None)
            else:
                os.environ["TROUBLESHOOT_SOUND"] = self.old_sound

    def test_hides_while_the_desktop_is_open_and_comes_back_on_request(self):
        page = self.app.page
        self.app.desktop_mode()
        self.app.root.update()
        self.assertEqual(self.calls, ["start"])
        self.assertEqual(self.app.root.state(), "withdrawn")
        self.app.watch_desktop()
        self.assertEqual(self.app.root.state(), "withdrawn")  # no request yet
        self.requested = True
        self.app.watch_desktop()
        self.app.root.update()
        self.assertEqual(self.calls, ["start", "stop"])
        self.assertEqual(self.app.root.state(), "normal")
        self.assertIs(self.app.page, page)  # back exactly where it was

    def test_a_desktop_that_fails_to_start_keeps_the_app_visible(self):
        desktop.start = lambda: "The desktop couldn't start: tint2 missing"
        shown = []
        self.G.messagebox.showerror = lambda *a, **k: shown.append(a)
        self.app.desktop_mode()
        self.assertEqual(self.app.root.state(), "normal")
        self.assertTrue(shown)


if __name__ == "__main__":
    unittest.main()
