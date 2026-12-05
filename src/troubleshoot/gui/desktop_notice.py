"""A small card in the corner of the desktop (desktop mode) while the automatic tests run: what's
being tested, and a way back. When the tests finish it says so, without jumping in front of what
you're doing."""

from __future__ import annotations

import tkinter as tk

from . import theme as T

TASKBAR = 46  # tint2 panel height (etc/troubleshoot/tint2rc)


class DesktopNotice(tk.Toplevel):
    def __init__(self, master, on_open):
        # Its own window class, and no window manager frame: Openbox makes "Troubleshoot" windows full
        # screen and maximises normal ones.
        super().__init__(master, class_="TroubleshootNotice", bg=T.PANEL_HI)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        inner = tk.Frame(self, bg=T.PANEL, padx=T.px(0.8), pady=T.px(0.6))
        inner.pack(padx=2, pady=2)
        self.head = tk.Label(inner, font=T.FONTS["bold"], bg=T.PANEL, fg=T.FG, anchor="w", justify="left")
        self.head.pack(anchor="w")
        self.text = tk.Label(inner, font=T.FONTS["small"], bg=T.PANEL, fg=T.MUTED, anchor="w", justify="left",
                             wraplength=T.px(18))
        self.text.pack(anchor="w", pady=(T.px(0.1), T.px(0.4)))
        self.button = T.button(inner, "Show tests", on_open, "secondary", "small", takefocus=0)
        self.button.pack(anchor="w")
        self.done = None

    def update_status(self, head: str, text: str, done: bool) -> None:
        self.head.configure(text=head, fg=T.GOOD if done else T.FG)
        self.text.configure(text=text)
        if done != self.done:
            self.done = done
            if done:
                self.button.configure(text="See the results", bg=T.ACCENT, activebackground=T.ACCENT_HI, fg="white")
            else:
                self.button.configure(text="Show tests")
        self.place_in_corner()

    def place_in_corner(self) -> None:
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        x = self.winfo_screenwidth() - w - T.px(0.8)
        y = self.winfo_screenheight() - h - TASKBAR - T.px(0.8)
        self.geometry(f"+{x}+{y}")
        self.lift()
