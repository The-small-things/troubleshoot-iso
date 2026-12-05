"""Desktop mode: a simple desktop (taskbar, apps menu, desktop icons) to use the files, a terminal
and the other bundled apps freely. The troubleshooter hides while it's open and comes back,
where you left it, when the desktop's "Back to Chip" icon runs ``troubleshoot-show``."""

from __future__ import annotations

import os
import shutil

from . import util

SCRIPT = os.environ.get("TROUBLESHOOT_DESKTOP_SCRIPT", "/usr/local/lib/troubleshoot/desktop")
SHOW_REQUEST = os.environ.get("TROUBLESHOOT_SHOW_REQUEST", "/run/troubleshoot/show")


def available() -> bool:
    return os.path.exists(SCRIPT) and bool(shutil.which("tint2")) and bool(shutil.which("pcmanfm"))


def start() -> str | None:
    """Start the taskbar and desktop icons. Returns an error message, or None."""
    clear_show_request()
    res = util.run(["sh", SCRIPT, "start"], timeout=20)
    if res.returncode != 0:
        return "The desktop couldn't start: " + ((res.stderr or res.stdout).strip() or f"exit code {res.returncode}")
    return None


def stop() -> None:
    util.run(["sh", SCRIPT, "stop"], timeout=20)


def clear_show_request() -> None:
    try:
        os.remove(SHOW_REQUEST)
    except OSError:
        pass


def show_requested() -> bool:
    """True (once) after the desktop's "Back to Chip" icon asked for the app to come back."""
    if os.path.exists(SHOW_REQUEST):
        clear_show_request()
        return True
    return False
