"""Checks on the live system's configuration files."""

import os
import unittest
import xml.etree.ElementTree as ET

ROOT = os.path.join(os.path.dirname(__file__), "..")
OPENBOX_RC = os.path.join(ROOT, "live", "config", "includes.chroot", "etc", "troubleshoot", "openbox-rc.xml")
NS = {"ob": "http://openbox.org/3.4/rc"}


class OpenboxConfigTests(unittest.TestCase):
    def setUp(self):
        self.root = ET.parse(OPENBOX_RC).getroot()

    def test_no_unmodified_click_bindings_on_the_frame(self):
        # Openbox doesn't pass clicks bound in the "Frame" context (which covers the whole
        # window) on to the app. A plain Left/Right click there made every button in the
        # troubleshooter ignore the mouse (fixed in 1.1.1).
        for ctx in self.root.iterfind(".//ob:mouse/ob:context", NS):
            if ctx.get("name") not in ("Frame", "Root", "Desktop"):
                continue
            for bind in ctx.iterfind("ob:mousebind", NS):
                button = bind.get("button", "")
                self.assertIn("-", button, f"unmodified '{button}' click bound in {ctx.get('name')} context")

    def test_keyboard_test_keys_are_not_grabbed(self):
        # Only Alt+Tab may be bound, so the keyboard test sees every other key.
        keys = [k.get("key") for k in self.root.iterfind(".//ob:keyboard/ob:keybind", NS)]
        self.assertEqual(keys, ["A-Tab"])

    def test_troubleshooter_window_rule(self):
        apps = {a.get("class"): a for a in self.root.iterfind(".//ob:applications/ob:application", NS)}
        self.assertIn("Troubleshoot", apps)
        self.assertEqual(apps["Troubleshoot"].findtext("ob:fullscreen", namespaces=NS), "yes")


if __name__ == "__main__":
    unittest.main()


class FirefoxPolicyTests(unittest.TestCase):
    def test_policies_are_valid_and_skip_first_run_screens(self):
        import json
        for rel in ("etc/firefox-esr/policies/policies.json", "usr/lib/firefox-esr/distribution/policies.json"):
            with open(os.path.join(ROOT, "live", "config", "includes.chroot", rel)) as f:
                policies = json.load(f)["policies"]
            self.assertEqual(policies["OverrideFirstRunPage"], "")
            self.assertTrue(policies["UserMessaging"]["SkipOnboarding"])
            self.assertFalse(policies["FirefoxHome"]["SponsoredTopSites"])


class DesktopModeConfigTests(unittest.TestCase):
    INC = os.path.join(ROOT, "live", "config", "includes.chroot")

    def entries(self, folder):
        import configparser
        out = {}
        for name in sorted(os.listdir(folder)):
            cp = configparser.ConfigParser(interpolation=None)
            cp.read(os.path.join(folder, name))
            out[name] = cp["Desktop Entry"]
        return out

    def test_taskbar_launchers_exist(self):
        with open(os.path.join(self.INC, "etc", "troubleshoot", "tint2rc")) as f:
            items = [l.split("=", 1)[1].strip() for l in f if l.startswith("launcher_item_app")]
        self.assertTrue(items)
        for path in items:
            if path.startswith("/usr/share/troubleshoot/"):
                self.assertTrue(os.path.exists(os.path.join(self.INC, path.lstrip("/"))), path)

    def test_launchers_have_commands_and_our_icons_exist(self):
        for folder in (os.path.join(self.INC, "usr", "share", "troubleshoot", "desktop"),
                       os.path.join(self.INC, "root", "Desktop")):
            for name, e in self.entries(folder).items():
                self.assertTrue(e.get("Exec"), name)
                icon = e.get("Icon", "")
                if icon.startswith("/"):
                    self.assertTrue(os.path.exists(os.path.join(self.INC, icon.lstrip("/"))), (name, icon))

    def test_way_back_is_on_the_desktop_and_taskbar(self):
        for folder in (os.path.join(self.INC, "usr", "share", "troubleshoot", "desktop"),
                       os.path.join(self.INC, "root", "Desktop")):
            self.assertEqual(self.entries(folder)["troubleshooter.desktop"]["Exec"], "troubleshoot-show")

    def test_desktop_launchers_are_executable(self):
        # pcmanfm runs launchers on a double click only if they're executable (quick_exec).
        folder = os.path.join(self.INC, "root", "Desktop")
        for name in os.listdir(folder):
            self.assertTrue(os.access(os.path.join(folder, name), os.X_OK), name)
