"""The battery meter in the top corner: charge level, and whether the charger is connected."""

from __future__ import annotations

import tkinter as tk

from ..checks import battery
from . import theme as T

REFRESH_MS = 15_000


def color_for(pct: int, state: str) -> str:
    if state in ("charging", "full", "plugged"):
        return T.GOOD
    return T.BAD if pct < 15 else T.WARN if pct < 30 else T.GOOD


def text_for(pct: int, state: str) -> str:
    return {"charging": f"{pct}%  charging", "full": f"{pct}%  full",
            "plugged": f"{pct}%  plugged in"}.get(state, f"{pct}%")


class BatteryMeter(tk.Frame):
    """A battery icon filled to the charge level, with the percentage next to it. Hides itself on
    computers without a battery."""

    def __init__(self, master, bg: str, read=battery.level, pack_opts: dict | None = None):
        super().__init__(master, bg=bg)
        self.read = read
        self.pack_opts = pack_opts or {}
        h = T.px(0.85)
        self.icon = tk.Canvas(self, width=int(h * 2.1), height=h, bg=bg, highlightthickness=0)
        self.icon.pack(side="left", padx=(0, T.px(0.3)))
        self.label = tk.Label(self, font=T.FONTS["small"], bg=bg, fg=T.FG)
        self.label.pack(side="left")
        self.level: tuple[int, str] | None = None
        self.job = None
        self.refresh()

    @property
    def available(self) -> bool:
        return self.level is not None

    def refresh(self):
        try:
            self.level = self.read()
        except OSError:
            self.level = None
        if self.level is not None:
            self.draw(*self.level)
            if not self.winfo_manager():
                siblings = [w for w in self.master.pack_slaves() if w is not self]
                self.pack(side="left", **self.pack_opts, **({"before": siblings[0]} if siblings else {}))
        elif self.winfo_manager():
            self.pack_forget()
        self.job = self.after(REFRESH_MS, self.refresh)

    def draw(self, pct: int, state: str):
        c = self.icon
        c.delete("all")
        w, h = int(c["width"]), int(c["height"])
        tip = max(2, w // 12)
        lw = max(1, h // 9)
        body_w = w - tip - lw
        c.create_rectangle(lw, lw, body_w, h - lw, outline=T.FG, width=lw)
        c.create_rectangle(body_w, h * 0.3, w - 1, h * 0.7, fill=T.FG, outline="")
        inner = body_w - 3 * lw
        fill_w = max(1, round(inner * pct / 100)) if pct > 0 else 0
        if fill_w:
            c.create_rectangle(2 * lw, 2 * lw, 2 * lw + fill_w, h - 2 * lw, fill=color_for(pct, state), outline="")
        if state == "charging":  # lightning bolt
            cx, cy = body_w / 2 + lw / 2, h / 2
            s = h * 0.42
            c.create_polygon(cx + s * 0.15, cy - s, cx - s * 0.55, cy + s * 0.12, cx - s * 0.02, cy + s * 0.12,
                             cx - s * 0.15, cy + s, cx + s * 0.55, cy - s * 0.12, cx + s * 0.02, cy - s * 0.12,
                             fill="white", outline=T.PANEL)
        self.label.configure(text=text_for(pct, state),
                             fg=T.BAD if state == "battery" and pct < 15 else T.FG)

    def destroy(self):
        if self.job:
            self.after_cancel(self.job)
        super().destroy()
