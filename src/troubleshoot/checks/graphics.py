"""Check that a real graphics driver is loaded (not software rendering)."""

from __future__ import annotations

import glob
import os
import re

from .. import util
from ..model import Context, Result, Status, timed

NAME = "Graphics driver"


def nvidia_chips() -> list[dict]:
    """NVIDIA graphics chips: {"slot", "driver" (or None), "boot_vga"}."""
    out = []
    for d in sorted(glob.glob(util.sys_path("bus", "pci", "devices", "*"))):
        cls = util.read(os.path.join(d, "class")) or ""
        if util.read(os.path.join(d, "vendor")) != "0x10de" or not cls.startswith("0x03"):
            continue
        drv = os.path.join(d, "driver")
        out.append({"slot": os.path.basename(d),
                    "driver": os.path.basename(os.path.realpath(drv)) if os.path.exists(drv) else None,
                    "boot_vga": util.read(os.path.join(d, "boot_vga")) == "1"})
    return out


def nvidia_note(chips: list[dict], cmdline: str) -> tuple[list[str], str | None]:
    """Detail lines, and an explanation when an NVIDIA chip runs without a driver."""
    details, why = [], None
    for c in chips:
        if c["driver"]:
            details.append(f"NVIDIA graphics chip ({c['slot']}): driver {c['driver']}")
            continue
        details.append(f"NVIDIA graphics chip ({c['slot']}): not used by this test system")
        if "modprobe.blacklist=nouveau" in cmdline:
            why = ("The NVIDIA graphics chip was switched off for this session (\"Start without the NVIDIA "
                   "driver\" in the boot menu), so it wasn't tested.")
        else:
            why = ("This computer has a second, NVIDIA graphics chip. The screen runs on the main chip, so "
                   "the test system leaves the NVIDIA one alone (its open-source driver freezes some laptops) "
                   "and it wasn't tested.")
    if why:
        why += (" If games or 3D apps crash in your normal operating system, or it doesn't see the NVIDIA "
                "chip at all, the NVIDIA chip (or its driver) may be at fault.")
    return details, why


def classify(renderer: str) -> Status:
    r = renderer.lower()
    if any(s in r for s in ("llvmpipe", "softpipe", "swrast", "software rasterizer")):
        return Status.WARN
    return Status.PASS


@timed
def run(ctx: Context) -> Result:
    if not os.environ.get("DISPLAY"):
        return Result("graphics", NAME, Status.SKIP,
                      "Skipped: no graphical session (text mode).",
                      explanation="This check needs the graphical interface to be running.")
    res = util.run(["glxinfo", "-B"], timeout=20)
    if res.returncode != 0:
        return Result("graphics", NAME, Status.SKIP, "Could not query the graphics driver.",
                      [res.stderr.strip()[:300]])
    m = re.search(r"OpenGL renderer string:\s*(.+)", res.stdout)
    renderer = m.group(1).strip() if m else "unknown"
    details = [f"Renderer: {renderer}"]
    vm = re.search(r"OpenGL version string:\s*(.+)", res.stdout)
    if vm:
        details.append(f"OpenGL: {vm.group(1).strip()}")
    nv_details, nv_why = nvidia_note(nvidia_chips(), util.read(os.path.join(util.PROC, "cmdline")) or "")
    details += nv_details
    status = classify(renderer)
    if status is Status.WARN and nv_why:  # NVIDIA-only computer started without its driver
        return Result("graphics", NAME, Status.INFO,
                      "Graphics run in slow software mode because the NVIDIA driver is switched off.", details,
                      explanation=nv_why)
    if status is Status.WARN:
        return Result(
            "graphics", NAME, Status.WARN,
            "The graphics chip is running in slow software mode.", details,
            explanation="Linux could not load a hardware driver for the graphics chip, so the "
                        "processor is drawing the screen instead. On brand-new or NVIDIA hardware "
                        "this can simply mean the free driver doesn't support the chip yet. If "
                        "your normal operating system also has display glitches, black screens or "
                        "crashes, the graphics chip itself may be faulty.",
            next_steps=[
                "If your normal OS works fine, you can ignore this.",
                "Otherwise, update your graphics driver and BIOS in your normal OS.",
                "Repeated display corruption on every OS points to a hardware graphics fault – "
                "contact the manufacturer or a repair shop.",
            ])
    if nv_why:
        return Result("graphics", NAME, Status.INFO,
                      f"The main graphics chip works ({renderer}); the NVIDIA chip wasn't tested.", details,
                      explanation="The main graphics chip was detected and its driver loaded correctly. " + nv_why)
    return Result("graphics", NAME, Status.PASS, f"Hardware graphics driver is working ({renderer}).",
                  details,
                  explanation="The graphics chip was detected and its driver loaded correctly.")
