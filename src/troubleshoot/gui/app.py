"""Main window: profile choice → hands-on tests → automatic tests → results."""

from __future__ import annotations

import os
import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox

from .. import apps, catalog, desktop, report, sound, util
from ..checks import sysinfo
from ..model import Context, Result, Status
from ..runner import run_one
from . import theme as T
from .apps_page import AppsPage, WifiPage
from .audio import AudioTest
from .battery_meter import BatteryMeter
from .desktop_notice import DesktopNotice
from .keyboard import KeyboardTest
from .mascot import Bubble, Mascot, Pulse
from .picker import GamePicker
from .pointer import PointerTest
from .screen import ScreenTest
from .webcam import WebcamTest

INTERACTIVE_PAGES = {"screen": ScreenTest, "keyboard": KeyboardTest, "pointer": PointerTest,
                     "webcam": WebcamTest, "audio": AudioTest}

# What Chip says while each automatic test runs.
CHATTER = {
    "sysinfo": "Getting to know this computer…",
    "graphics": "Checking the graphics chip has a proper driver…",
    "battery": "Checking how healthy the battery is…",
    "network": "Listening for Wi-Fi networks…",
    "bluetooth": "Saying hello to Bluetooth gadgets nearby…",
    "storage": "Reading the drives' health diaries. I only read – I never change anything!",
    "memory": "Writing patterns into the memory and checking every one comes back the same…",
    "cpu": "Giving the processor a proper workout. It's supposed to get warm and loud!",
    "kernel_log": "Checking whether any hardware complained while I was testing…",
}

VERDICT_FACE = {Status.PASS: "excited", Status.WARN: "thinking", Status.FAIL: "worried", Status.SKIP: "thinking"}
VERDICT_LINE = {
    Status.PASS: "Great news – everything I tested looks healthy!",
    Status.WARN: "Mostly good! A few things could use some attention.",
    Status.FAIL: "I found some problems. Don't worry – I'll explain each one and what to do.",
    Status.SKIP: "Hmm, I couldn't test anything on this computer.",
}


class App:
    def __init__(self, fast: bool = False, windowed: bool = False):
        self.fast = fast
        self.windowed = windowed
        self.in_desktop = False
        self.notice: DesktopNotice | None = None
        self.root = tk.Tk(className="troubleshoot")
        self.root.title("Hardware Troubleshooter")
        T.setup(self.root)
        if windowed:
            self.root.geometry(os.environ.get("TROUBLESHOOT_GEOMETRY", "1366x768+0+0"))
        else:
            self.root.geometry(f"{self.root.winfo_screenwidth()}x{self.root.winfo_screenheight()}+0+0")
            self.root.attributes("-fullscreen", True)
        self.root.protocol("WM_DELETE_WINDOW", lambda: None)  # only our own buttons may close it
        self.page: tk.Frame | None = None
        self.player = sound.player()
        # Top corner: battery meter (laptops) and the sound toggle.
        self.topbar = tk.Frame(self.root, bg=T.PANEL_HI)
        self.mute_btn = tk.Button(self.topbar, font=T.FONTS["small"], command=self.toggle_sound, relief="flat",
                                  bd=0, bg=T.PANEL_HI, fg=T.FG, activebackground=T.ACCENT, takefocus=0,
                                  padx=T.px(0.6), pady=T.px(0.2), cursor="hand2")
        self.update_mute_btn()
        self.mute_btn.pack(side="left")
        self.battery = BatteryMeter(self.topbar, T.PANEL_HI,
                                    pack_opts={"padx": (T.px(0.6), T.px(0.4)), "pady": T.px(0.15)})
        # Keyboard: arrow keys move between options everywhere, Esc goes back.
        for seq, step in (("<Down>", 1), ("<Right>", 1), ("<Up>", -1), ("<Left>", -1)):
            self.root.bind(seq, lambda e, s=step: self.arrow_nav(e, s))
        self.root.bind("<Escape>", lambda e: self.go_back())
        self.info = sysinfo.collect()
        self.welcome()
        marker = os.environ.get("TROUBLESHOOT_STARTED_FILE")
        if marker:
            open(marker, "a").close()

    def run(self):
        self.root.mainloop()

    def show(self, frame: tk.Frame):
        if self.page is not None:
            self.page.destroy()
        for seq in ("1", "2", "3", "4", "s", "S", "g", "G", "w", "W", "d", "D"):
            self.root.unbind(f"<KeyPress-{seq}>")
        self.page = frame
        frame.pack(fill="both", expand=True)
        # Music: none during hands-on tests (they need quiet speakers, mic and keyboard), arcade music
        # in Chip's games, calm music everywhere else.
        self.player.quiet = isinstance(frame, tuple(INTERACTIVE_PAGES.values()))
        if self.player.quiet:
            self.player.music(None)
            self.topbar.place_forget()
        else:
            if not self.in_desktop:  # the desktop is quiet; music resumes when the app comes back
                self.player.music(self.page_music())
            self.topbar.place(relx=1.0, x=-T.px(0.5), y=T.px(0.4), anchor="ne")
            self.topbar.lift()

        self.root.after_idle(self.focus_initial)

    # --- keyboard navigation -----------------------------------------------------------------
    def arrow_nav(self, event, step):
        w = event.widget
        # Text boxes use the arrows for the cursor; games and the hands-on tests use them too.
        if isinstance(w, (tk.Entry, tk.Text, tk.Spinbox)) or (isinstance(w, tk.Canvas) and not isinstance(w, T.Card)):
            return None
        if isinstance(self.page, tuple(INTERACTIVE_PAGES.values())):
            return None
        target = w.tk_focusNext() if step > 0 else w.tk_focusPrev()
        if target is not None:
            target.focus_set()
        return "break"

    def go_back(self):
        back = getattr(self.page, "back", None)
        if back is not None:
            back()

    def focus_initial(self):
        """Give each page a sensible starting point for the keyboard (unless it chose one itself)."""
        page = self.page
        if page is None or not page.winfo_exists() or isinstance(page, tuple(INTERACTIVE_PAGES.values())):
            return
        # focus_lastfor() includes focus a page requested that Tk hasn't applied yet.
        current = self.root.focus_lastfor()
        if current is not None and current is not page and str(current).startswith(str(page) + "."):
            return
        target = getattr(page, "initial_focus", None) or self._first_card(page) or self._first_focusable(page)
        if target is not None and target.winfo_exists():
            target.focus_set()

    @staticmethod
    def _first_focusable(page):
        w = page.tk_focusNext()
        for _ in range(200):
            if w is None:
                return None
            if w is not page and str(w).startswith(str(page) + "."):
                return w
            w = w.tk_focusNext()
        return None

    @staticmethod
    def _first_card(widget):
        for child in widget.winfo_children():
            if isinstance(child, T.Card) and child.command is not None:
                return child
            found = App._first_card(child)
            if found is not None:
                return found
        return None

    def toggle_sound(self):
        self.player.set_enabled(not self.player.enabled)
        self.update_mute_btn()

    def update_mute_btn(self):
        self.mute_btn.configure(text="♪  Sound on" if self.player.enabled else "♪  Sound off",
                                fg=T.FG if self.player.enabled else T.MUTED)

    # --- 1. welcome --------------------------------------------------------------------------
    def welcome(self):
        page = tk.Frame(self.root, bg=T.BG)
        Pulse(page, T.px(2.2)).pack(side="top", fill="x", pady=(T.px(1), 0))
        inner = tk.Frame(page, bg=T.BG)
        inner.place(relx=0.5, rely=0.5, anchor="center")

        left = tk.Frame(inner, bg=T.BG)
        left.pack(side="left", anchor="n", padx=(0, T.px(2.5)))
        Mascot(left, T.px(12), "happy").pack(anchor="w")
        Bubble(left, "Hi, I'm Chip! I'll give this computer a full check-up and explain "
                     "everything I find in plain words.\n\nHow thorough should I be?",
               wrap=T.px(15), tail="top").pack(anchor="w", pady=(T.px(0.5), 0))

        right = tk.Frame(inner, bg=T.BG)
        right.pack(side="left", anchor="n")
        T.label(right, "Hardware Troubleshooter", "huge").pack(anchor="w")
        T.label(right, f"{self.info['vendor']} {self.info['product']}  ·  {self.info['cpu']}  ·  "
                       f"{self.info['ram_total']} RAM", fg=T.MUTED, wrap=T.px(44)).pack(anchor="w", pady=(0, T.px(1.2)))
        ram = util.ram_boot_status()
        if ram == "ram":
            T.label(right, "✔  Running from memory – you can unplug the USB stick now.", "bold", T.GOOD).pack(
                anchor="w", pady=(0, T.px(0.8)))
        elif ram == "fallback":
            T.label(right, "Not enough memory to run from RAM – keep the USB stick plugged in.", "bold",
                    T.WARN).pack(anchor="w", pady=(0, T.px(0.8)))
        for n, prof in enumerate(catalog.PROFILES.values(), start=1):
            icon, color = T.PROFILE_STYLE[prof.key]
            card = T.Card(right, command=lambda p=prof: self.choose(p))
            card.pack(fill="x", pady=T.px(0.3))
            if prof.key == "standard":
                page.initial_focus = card
            card.configure(width=T.px(36))
            row = tk.Frame(card.body, bg=T.PANEL)
            row.pack(fill="x")
            badge = tk.Canvas(row, width=T.px(2.6), height=T.px(2.6), bg=T.PANEL, highlightthickness=0)
            T.rounded(badge, 0, 0, T.px(2.6), T.px(2.6), T.px(0.7), fill=color, outline="")
            badge.create_text(T.px(1.3), T.px(1.3), text=icon, fill="white", font=T.FONTS["icon"])
            badge.pack(side="left", anchor="n", padx=(0, T.px(0.9)))
            text = tk.Frame(row, bg=T.PANEL)
            text.pack(side="left", fill="x", expand=True)
            head = tk.Frame(text, bg=T.PANEL)
            head.pack(fill="x")
            T.label(head, f"{prof.title}", "h2", bg=T.PANEL).pack(side="left")
            if prof.key == "standard":
                tk.Label(head, text=" Recommended ", font=T.FONTS["small"], bg=color, fg="white").pack(
                    side="left", padx=T.px(0.6))
            T.label(head, f"{prof.duration}   [{n}]", "small", T.MUTED, bg=T.PANEL).pack(side="right")
            T.label(text, prof.description, "small", T.MUTED, bg=T.PANEL, wrap=T.px(30)).pack(anchor="w")
        T.label(right, "Press 1–4 or click (G for games & apps, W for the web browser, D for the desktop). "
                       "The tests never change anything on your disks. For a deep memory test, restart and "
                       "pick \"Deep memory test\" in the boot menu.", "small", T.MUTED,
                wrap=T.px(36)).pack(anchor="w", pady=(T.px(0.6), 0))
        self.power_bar(page)  # created last so Tab reaches it after the main options
        self.show(page)
        # Bind keys after show() (which clears old bindings).
        for n, prof in enumerate(catalog.PROFILES.values(), start=1):
            self.root.bind(f"<KeyPress-{n}>", lambda e, p=prof: self.choose(p))
        for k in ("g", "G"):
            self.root.bind(f"<KeyPress-{k}>", lambda e: self.apps_page())
        if apps.browser():
            for k in ("w", "W"):
                self.root.bind(f"<KeyPress-{k}>", lambda e: self.open_browser(self.welcome))
        if desktop.available():
            for k in ("d", "D"):
                self.root.bind(f"<KeyPress-{k}>", lambda e: self.desktop_mode())

    def apps_page(self):
        """Chip's games plus the bundled open-source games and apps (from the welcome screen)."""
        page = AppsPage(self.root, self.welcome, self.play_builtin, self.wifi_page,
                        lambda: self.open_browser(self.apps_page))
        page.back = self.welcome
        self.show(page)

    def wifi_page(self, then=None, back=None):
        back = back or self.apps_page
        page = WifiPage(self.root, back, then)
        page.back = back
        self.show(page)

    # --- desktop mode ------------------------------------------------------------------------
    def desktop_mode(self):
        """Hide the troubleshooter and show a desktop (taskbar, apps menu, icons). Its
        "Back to Chip" icon brings this window back with everything as it was. During the automatic
        tests a small card in the corner shows their progress, and when they're done."""
        err = desktop.start()
        if err:
            messagebox.showerror("Desktop", err, parent=self.root)
            return
        self.player.music(None)
        self.in_desktop = True
        self.root.withdraw()
        if isinstance(self.page, RunPage):
            self.notice = DesktopNotice(self.root, self.leave_desktop)
        self.root.after(500, self.watch_desktop)

    def watch_desktop(self):
        if not self.in_desktop:
            return
        if desktop.show_requested():
            self.leave_desktop()
            return
        if self.notice is not None:
            if isinstance(self.page, RunPage):
                self.notice.update_status(self.page.title.cget("text") or "Testing…",
                                          self.page.overall.cget("text"), done=False)
            elif isinstance(self.page, ResultsPage):
                self.notice.update_status("✔  All tests are done!", "Chip has your results.", done=True)
        self.root.after(400, self.watch_desktop)

    def leave_desktop(self):
        desktop.stop()
        self.in_desktop = False
        if self.notice is not None:
            self.notice.destroy()
            self.notice = None
        self.root.deiconify()
        if not self.windowed:
            self.root.attributes("-fullscreen", True)
        self.root.lift()
        self.root.focus_force()
        if not self.player.quiet:
            self.player.music(self.page_music())

    def page_music(self) -> str:
        page = self.page
        playing = getattr(page, "is_game", False) or (isinstance(page, RunPage) and page.game is not None)
        return "arcade" if playing else "chill"

    def open_browser(self, back):
        """Open the web browser; without a network, offer Wi-Fi first (``back`` is where to return)."""
        app = apps.browser()
        if app is None:
            messagebox.showinfo("Web browser", "No web browser is installed on this system.", parent=self.root)
        elif not apps.online():
            self.wifi_page(then=app, back=back)
        else:
            err = apps.launch(app)
            if err:
                messagebox.showerror("Web browser", err, parent=self.root)

    def play_builtin(self, cls):
        page = tk.Frame(self.root, bg=T.BG)
        top = tk.Frame(page, bg=T.BG)
        top.pack(fill="x", padx=T.px(1.5), pady=(T.px(1), 0))
        T.button(top, "◀  All games & apps", self.apps_page, "secondary", "small").pack(side="left")
        game = cls(page)
        game.pack(fill="both", expand=True, padx=T.px(1.5), pady=T.px(1))
        page.is_game = True
        page.back = self.apps_page
        self.show(page)

    def power_bar(self, page):
        bar = tk.Frame(page, bg=T.BG)
        bar.pack(side="bottom", fill="x", padx=T.px(1.5), pady=T.px(1))
        T.button(bar, "Power off", lambda: self.power("poweroff"), "secondary", "small").pack(side="right")
        T.button(bar, "Restart", lambda: self.power("reboot"), "secondary", "small").pack(
            side="right", padx=T.px(0.6))
        T.button(bar, "Exit to command line", self.quit, "secondary", "small").pack(side="left")
        T.button(bar, "Games & apps  (G)", self.apps_page, "primary", "small").pack(side="left", padx=T.px(0.6))
        if apps.browser():
            T.button(bar, "Web browser  (W)", lambda: self.open_browser(self.welcome), "secondary",
                     "small").pack(side="left")
        if desktop.available():
            T.button(bar, "Desktop  (D)", self.desktop_mode, "secondary", "small").pack(side="left",
                                                                                       padx=T.px(0.6))

    def power(self, action):
        if not messagebox.askyesno("Confirm", "Power off the computer?" if action == "poweroff"
                                   else "Restart the computer?", parent=self.root):
            return
        if util.is_root() and not self.fast:
            util.run(["systemctl", action])
        self.root.destroy()

    def quit(self):
        self.root.destroy()

    def choose(self, prof: catalog.Profile):
        if prof.key == "custom":
            self.custom(prof)
        else:
            self.start(prof, None)

    # --- 1b. custom selection ----------------------------------------------------------------
    def custom(self, prof):
        page = tk.Frame(self.root, bg=T.BG)
        page.back = self.welcome
        inner = tk.Frame(page, bg=T.BG)
        inner.place(relx=0.5, rely=0.5, anchor="center")
        T.label(inner, "Choose tests", "h1").pack(anchor="w", pady=(0, T.px(1)))
        vars_: dict[str, tk.BooleanVar] = {}
        for tid in catalog.ORDER:
            if tid == "sysinfo":
                continue
            spec = catalog.TESTS[tid]
            v = tk.BooleanVar(value=True)
            tk.Checkbutton(inner, text=f"{spec.name} – {spec.description}", variable=v, bg=T.BG, fg=T.FG,
                           selectcolor=T.PANEL_HI, activebackground=T.BG, activeforeground=T.FG,
                           highlightthickness=2, highlightcolor="white", highlightbackground=T.BG,
                           font=T.FONTS["body"], anchor="w").pack(anchor="w", fill="x")
            vars_[tid] = v
        row = tk.Frame(inner, bg=T.BG)
        row.pack(anchor="w", pady=T.px(1.2))
        b = T.button(row, "Start", lambda: self.start(prof, {k for k, v in vars_.items() if v.get()}))
        b.pack(side="left")
        T.button(row, "Back", self.welcome, "secondary").pack(side="left", padx=T.px(1))
        self.show(page)
        b.focus_set()

    # --- 2. running the plan -----------------------------------------------------------------
    def start(self, prof: catalog.Profile, only: set[str] | None):
        self.profile = prof
        self.plan = catalog.plan(prof, only)
        self.results: list[Result] = []
        self.idx = 0
        self.run_page = None
        has_interactive = any(spec.interactive for spec, _ in self.plan)
        if has_interactive:
            self.interactive_intro()
        else:
            self.next()

    def interactive_intro(self):
        page = tk.Frame(self.root, bg=T.BG)
        inner = tk.Frame(page, bg=T.BG)
        inner.place(relx=0.5, rely=0.5, anchor="center")
        names = [spec.name.lower() for spec, _ in self.plan if spec.interactive]
        Mascot(inner, T.px(9), "excited").pack(side="left", anchor="n", padx=(0, T.px(1.5)))
        col = tk.Frame(inner, bg=T.BG)
        col.pack(side="left")
        T.label(col, "Part 1: let's do this together", "h1").pack(anchor="w")
        Bubble(col, "First I need your eyes, ears and fingers for a few minutes – we'll check the "
                    + ", ".join(names) + ".\n\nAfter that I'll run the automatic tests on my own, and you "
                    "can walk away (or play a game). Laptops: please keep the charger plugged in.",
               wrap=T.px(30)).pack(anchor="w", pady=T.px(1))
        b = T.button(col, "Let's go!  (Enter)", self.next)
        b.pack(anchor="w")
        self.show(page)
        b.focus_set()

    def next(self):
        if self.idx >= len(self.plan):
            if (not self.in_desktop and self.run_page is not None and self.run_page.winfo_exists()
                    and self.run_page.game is not None):
                return self.run_page.all_done(self.results_page)  # don't interrupt a game
            return self.results_page()
        spec, params = self.plan[self.idx]
        if spec.interactive:
            self.run_page = None
            page = INTERACTIVE_PAGES[spec.test_id](self.root, self.record)
            self.show(page)
        else:
            if self.run_page is None or not self.run_page.winfo_exists():
                self.run_page = RunPage(self.root, self)
                self.show(self.run_page)
            self.run_page.start_test(spec, params)

    def record(self, result: Result):
        self.results.append(result)
        self.idx += 1
        self.root.after(10, self.next)

    # --- 3. results --------------------------------------------------------------------------
    def results_page(self):
        self.show(ResultsPage(self.root, self))
        status = report.verdict(self.results)[0]
        self.player.music(None)
        sound.sfx({Status.PASS: "result_pass", Status.FAIL: "result_fail"}.get(status, "result_warn"))
        self.root.after(1800, lambda: isinstance(self.page, ResultsPage) and not self.in_desktop
                        and self.player.music("chill"))


class RunPage(tk.Frame):
    """Progress screen for the unattended tests."""

    def __init__(self, master, app: App):
        super().__init__(master, bg=T.BG)
        self.app = app
        self.q: queue.Queue = queue.Queue()
        self.cancel = threading.Event()
        self.anim = 0

        left = tk.Frame(self, bg=T.PANEL, width=T.px(20))
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        self.chip = Mascot(left, T.px(7), "thinking", bg=T.PANEL)
        self.chip.pack(anchor="w", padx=T.px(1), pady=(T.px(1), 0))
        self.bubble = Bubble(left, "", wrap=T.px(15), font="small", fill=T.BG)
        self.bubble.pack(anchor="w", padx=T.px(0.6), pady=(T.px(0.4), T.px(0.8)))
        T.label(left, "Tests", "bold", T.MUTED, bg=T.PANEL).pack(anchor="w", padx=T.px(1))
        self.rows: dict[str, tuple[tk.Label, tk.Label]] = {}
        done = {r.test_id: r for r in app.results}
        for spec, _ in app.plan:
            row = tk.Frame(left, bg=T.PANEL)
            row.pack(fill="x", padx=T.px(1), pady=T.px(0.15))
            icon = T.label(row, "·", "bold", T.MUTED, bg=T.PANEL, width=2)
            icon.pack(side="left")
            name = T.label(row, spec.name, "body", T.MUTED, bg=T.PANEL)
            name.pack(side="left")
            self.rows[spec.test_id] = (icon, name)
            if spec.test_id in done:
                self.mark(spec.test_id, done[spec.test_id].status)

        right = tk.Frame(self, bg=T.BG)
        right.pack(side="left", fill="both", expand=True, padx=T.px(2), pady=T.px(1.5))
        interactive_done = any(s.interactive for s, _ in app.plan)
        T.label(right, ("Part 2: " if interactive_done else "") + "automatic tests", "small", T.ACCENT_HI).pack(anchor="w")
        self.title = T.label(right, "", "h1")
        self.title.pack(anchor="w")
        self.desc = T.label(right, "", "body", T.MUTED, wrap=T.px(45))
        self.desc.pack(anchor="w")
        self.bar = tk.Canvas(right, height=T.px(1.4), bg=T.PANEL, highlightthickness=0)
        self.bar.pack(fill="x", pady=(T.px(1.5), T.px(0.5)))
        self.msg = T.label(right, "", "body")
        self.msg.pack(anchor="w")
        self.overall = T.label(right, "", "small", T.MUTED)
        self.overall.pack(anchor="w", pady=(T.px(0.3), 0))
        self.sensors = T.label(right, "", "small", T.MUTED)
        self.sensors.pack(anchor="w")
        btns = tk.Frame(right, bg=T.BG)
        btns.pack(fill="x", pady=T.px(0.8))
        self.skip_btn = T.button(btns, "Skip this test  (S)", self.skip, "secondary", "small", takefocus=0)
        self.skip_btn.pack(side="left")
        self.games_btn = T.button(btns, "Play a game while you wait", self.show_games, "primary", "small",
                                  takefocus=0)
        self.games_btn.pack(side="right", padx=(T.px(0.5), 0))
        self.log_btn = T.button(btns, "Test log", self.show_log, "secondary", "small", takefocus=0)
        self.log_btn.pack(side="right")
        if desktop.available():  # use the computer while the tests run
            T.button(btns, "Desktop  (D)", app.desktop_mode, "secondary", "small", takefocus=0).pack(
                side="right", padx=(0, T.px(0.5)))
        self.done_banner = tk.Frame(right, bg=T.GOOD)
        self.content = tk.Frame(right, bg=T.BG)
        self.content.pack(fill="both", expand=True)
        self.log = tk.Text(self.content, height=8, bg="#0b1220", fg=T.MUTED, font=T.FONTS["mono"], relief="flat",
                           highlightthickness=0, wrap="none", state="disabled")
        self.picker = None
        self.game = None
        self.back = self.show_games  # Esc leaves a game and returns to the game list
        self.show_games()
        self.frac: float | None = 0.0
        self.after(100, self.poll)
        self.after(500, self.update_sensors)

    def mark(self, tid: str, status: Status | None):
        icon, name = self.rows[tid]
        if status is None:
            icon.configure(text="▶", fg=T.ACCENT_HI)
            name.configure(fg=T.FG)
        else:
            icon.configure(text=T.STATUS_ICONS[status], fg=T.STATUS_COLORS[status])
            name.configure(fg=T.MUTED)

    # --- games ------------------------------------------------------------------------------
    def show_games(self):
        self.close_game()
        self.log.pack_forget()
        self.set_skip_keys(True)
        if self.picker is None:
            self.picker = tk.Frame(self.content, bg=T.BG)
            T.label(self.picker, "You can walk away now – or play something while I work:", "small",
                    T.MUTED).pack(anchor="w", pady=(0, T.px(0.3)))
            GamePicker(self.picker, self.play, self.launch_app).pack(fill="x")
        self.picker.pack(fill="both", expand=True)

    def play(self, cls):
        self.close_game()
        self.log.pack_forget()
        if self.picker is not None:
            self.picker.pack_forget()
        self.set_skip_keys(False)  # S is a game key (WASD)
        self.game = cls(self.content)
        self.game.pack(fill="both", expand=True)
        self.app.player.music("arcade")

    def launch_app(self, app):
        err = apps.launch(app)
        if err:
            self.bubble.set(err)
        elif app.heavy and getattr(self, "spec", None) is not None and self.spec.test_id == "cpu":
            self.bubble.set(f"Starting {app.name}! It may be a bit slow while I'm stress-testing the "
                            "processor – that's normal.")
        else:
            self.bubble.set(f"Starting {app.name}! Close its window when you're done; I'll keep testing.")

    def close_game(self):
        if self.game is not None:
            self.game.destroy()
            self.game = None
            self.app.player.music("chill")

    def show_log(self):
        self.close_game()
        if self.picker is not None:
            self.picker.pack_forget()
        self.log.pack(fill="both", expand=True)
        self.set_skip_keys(True)

    def set_skip_keys(self, on: bool):
        """S skips the test, D opens the desktop - except while playing (WASD are game keys)."""
        keys = {"s": self.skip, "S": self.skip}
        if desktop.available():
            keys.update(d=self.app.desktop_mode, D=self.app.desktop_mode)
        for k, fn in keys.items():
            if on:
                self.app.root.bind(f"<KeyPress-{k}>", lambda e, fn=fn: fn())
            else:
                self.app.root.unbind(f"<KeyPress-{k}>")

    def all_done(self, show_results):
        """Tests finished while a game is open: offer the results instead of switching away."""
        self.title.configure(text="All tests are done!")
        self.chip.set("excited")
        self.bubble.set("All done! Finish your game, then let's look at the results together.")
        self.desc.configure(text="")
        self.msg.configure(text="Finish your game, then open the results.")
        self.frac = 1.0
        self.skip_btn.configure(state="disabled")
        b = self.done_banner
        b.pack(fill="x", pady=(0, T.px(0.6)), before=self.content)
        T.label(b, "✔  All tests are finished.", "bold", "white").pack(side="left", padx=T.px(1), pady=T.px(0.5))
        T.button(b, "See the results", show_results, "secondary", takefocus=0).pack(side="right", padx=T.px(0.6),
                                                                                    pady=T.px(0.4))

    def start_test(self, spec, params):
        self.set_skip_keys(self.game is None)
        self.spec = spec
        self.cancel = threading.Event()
        self.title.configure(text=spec.name)
        self.desc.configure(text=spec.description)
        self.bubble.set(CHATTER.get(spec.test_id, "Working on it…"))
        self.chip.set("thinking")
        self.msg.configure(text="Starting…")
        self.frac = 0.0
        self.started = time.monotonic()
        self.mark(spec.test_id, None)
        auto = [s for s, _ in self.app.plan if not s.interactive]
        pos = auto.index(spec) + 1
        self.overall.configure(text=f"Automatic test {pos} of {len(auto)}")
        self.skip_btn.configure(state="normal")
        ctx = Context(params=params, cancel=self.cancel,
                      progress=lambda f, m: self.q.put(("progress", f, m)),
                      log=lambda l: self.q.put(("log", l)),
                      time_scale=0.05 if self.app.fast else 1.0)
        threading.Thread(target=lambda: self.q.put(("done", run_one(spec, ctx))), daemon=True).start()

    def skip(self):
        self.cancel.set()
        self.skip_btn.configure(state="disabled")
        self.msg.configure(text="Stopping…")

    def poll(self):
        if not self.winfo_exists():
            return
        try:
            while True:
                item = self.q.get_nowait()
                if item[0] == "progress":
                    self.frac, text = item[1], item[2]
                    self.msg.configure(text=text)
                elif item[0] == "log":
                    self.log.configure(state="normal")
                    self.log.insert("end", item[1].rstrip() + "\n")
                    self.log.see("end")
                    self.log.configure(state="disabled")
                elif item[0] == "done":
                    res: Result = item[1]
                    self.mark(res.test_id, res.status)
                    self.app.record(res)
                    if not self.winfo_exists():
                        return
        except queue.Empty:
            pass
        self.draw_bar()
        self.after(100, self.poll)

    def draw_bar(self):
        c = self.bar
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if self.frac is None:  # unknown duration: bouncing block
            self.anim = (self.anim + 6) % (2 * w or 1)
            x = self.anim if self.anim < w else 2 * w - self.anim
            c.create_rectangle(max(0, x - w * 0.15), 0, min(w, x + w * 0.15), h, fill=T.ACCENT, outline="")
        else:
            c.create_rectangle(0, 0, w * max(0.0, min(1.0, self.frac)), h, fill=T.ACCENT, outline="")

    def update_sensors(self):
        if not self.winfo_exists():
            return
        temps = util.cpu_temps()
        parts = []
        if temps:
            parts.append(f"CPU temperature: {max(temps.values()):.0f} °C")
        fans = util.fan_speeds()
        if fans:
            parts.append("Fan: " + ", ".join(f"{v} RPM" for v in list(fans.values())[:3]))
        if hasattr(self, "started"):
            parts.append(f"Elapsed: {util.fmt_duration(time.monotonic() - self.started)}")
        self.sensors.configure(text="   ·   ".join(parts))
        self.after(2000, self.update_sensors)


class ResultsPage(tk.Frame):
    def __init__(self, master, app: App):
        super().__init__(master, bg=T.BG)
        self.app = app
        results = app.results
        status, head, para = report.verdict(results)

        banner = tk.Frame(self, bg=T.STATUS_COLORS[status])
        banner.pack(fill="x")
        Mascot(banner, T.px(5.5), VERDICT_FACE.get(status, "happy")).pack(side="left", padx=(T.px(1.5), T.px(1)),
                                                                          pady=T.px(0.6))
        words = tk.Frame(banner, bg=T.STATUS_COLORS[status])
        words.pack(side="left", fill="x", expand=True, pady=T.px(0.6))
        T.label(words, head, "h1", "white").pack(anchor="w")
        line = VERDICT_LINE.get(status, "") + ("" if status is Status.PASS else " " + para)
        T.label(words, line, "body", "white", wrap=T.px(70)).pack(anchor="w")

        bar = tk.Frame(self, bg=T.BG)
        bar.pack(side="bottom", fill="x", padx=T.px(1.5), pady=T.px(1))
        T.button(bar, "Save report to USB drive", self.save).pack(side="left")
        T.button(bar, "Run another test", app.welcome, "secondary").pack(side="left", padx=T.px(1))
        if apps.browser():  # e.g. to look up a part or a manual from the next steps
            T.button(bar, "Web browser", lambda: app.open_browser(lambda: app.show(ResultsPage(app.root, app))),
                     "secondary").pack(side="left")
        if desktop.available():  # e.g. to copy files off a drive before replacing it
            T.button(bar, "Desktop", app.desktop_mode, "secondary").pack(side="left", padx=T.px(1))
        T.button(bar, "Power off", lambda: app.power("poweroff"), "secondary").pack(side="right")
        T.button(bar, "Restart", lambda: app.power("reboot"), "secondary").pack(side="right", padx=T.px(1))
        self.saved = T.label(self, "", "small", T.MUTED, wrap=T.px(90))
        self.saved.pack(side="bottom", anchor="w", padx=T.px(1.5))

        body = tk.Frame(self, bg=T.BG)
        body.pack(fill="both", expand=True, padx=T.px(1.5), pady=(T.px(1), 0))
        left = tk.Frame(body, bg=T.BG, width=T.px(24))
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        T.label(left, "Results – select one for details", "small", T.MUTED).pack(anchor="w", pady=(0, T.px(0.3)))
        self.items: list[tuple[tk.Frame, Result | None]] = []
        self.add_item(left, None, "Summary & next steps", T.STATUS_COLORS[status], T.STATUS_ICONS[status])
        for r in report.sorted_results(results):
            self.add_item(left, r, r.name, T.STATUS_COLORS[r.status], T.STATUS_ICONS[r.status])

        self.text = tk.Text(body, bg=T.PANEL, fg=T.FG, font=T.FONTS["body"], relief="flat", wrap="word",
                            padx=T.px(1.2), pady=T.px(1), highlightthickness=0, cursor="arrow")
        sb = tk.Scrollbar(body, command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True, padx=(T.px(1), 0))
        self.text.tag_configure("h", font=T.FONTS["h2"], spacing3=T.px(0.4))
        self.text.tag_configure("sub", font=T.FONTS["bold"], spacing1=T.px(0.8), spacing3=T.px(0.2))
        self.text.tag_configure("muted", foreground=T.MUTED)
        self.text.tag_configure("bullet", lmargin1=T.px(0.6), lmargin2=T.px(1.6), spacing1=T.px(0.15))
        for s, col in T.STATUS_COLORS.items():
            self.text.tag_configure(s.value, foreground=col, font=T.FONTS["bold"])
        self.sel = 0
        self.select(0)
        self.initial_focus = self.items[0][0]

    def add_item(self, parent, result, text, color, icon):
        i = len(self.items)
        row = tk.Frame(parent, bg=T.BG, cursor="hand2", takefocus=1, highlightthickness=2,
                       highlightcolor="white", highlightbackground=T.BG)
        row.pack(fill="x", pady=1)
        row.bind("<FocusIn>", lambda e, i=i: self.select(i))  # arrows/Tab move through the results
        a = T.label(row, icon, "bold", color, width=2)
        a.pack(side="left")
        b = T.label(row, text, "body")
        b.pack(side="left", fill="x", expand=True)
        for w in (row, a, b):
            w.bind("<Button-1>", lambda e, i=i: self.select(i))
        self.items.append((row, result))

    def select(self, i):
        self.sel = i
        for n, (row, _) in enumerate(self.items):
            bg = T.PANEL_HI if n == i else T.BG
            row.configure(bg=bg)
            for w in row.winfo_children():
                w.configure(bg=bg)
        r = self.items[i][1]
        t = self.text
        t.configure(state="normal")
        t.delete("1.0", "end")
        if r is None:
            self.render_summary()
        else:
            t.insert("end", r.name + "\n", "h")
            t.insert("end", r.status.label.upper(), r.status.value)
            t.insert("end", f"   {r.summary}\n")
            if r.details:
                t.insert("end", "What we found\n", "sub")
                for d in r.details:
                    t.insert("end", f"•  {d}\n", ("bullet", "muted"))
            if r.explanation and r.status is not Status.INFO:
                t.insert("end", "What this means\n", "sub")
                t.insert("end", r.explanation + "\n")
            if r.next_steps:
                t.insert("end", "What to do next\n", "sub")
                for n, s in enumerate(r.next_steps, 1):
                    t.insert("end", f"{n}.  {s}\n", "bullet")
            if r.duration >= 1:
                t.insert("end", f"\nTest time: {util.fmt_duration(r.duration)}\n", "muted")
        t.configure(state="disabled")

    def render_summary(self):
        t = self.text
        results = self.app.results
        status, head, para = report.verdict(results)
        t.insert("end", "Summary\n", "h")
        counts = {s: sum(1 for r in results if r.status is s) for s in Status}
        for s in (Status.FAIL, Status.WARN, Status.PASS, Status.SKIP):
            if counts[s]:
                t.insert("end", f"{counts[s]} {s.label.lower()}   ", s.value)
        t.insert("end", f"\nProfile: {self.app.profile.title}\n", "muted")
        problems = [r for r in report.sorted_results(results) if r.status in (Status.FAIL, Status.WARN)]
        if problems:
            t.insert("end", "Most important things to do\n", "sub")
            n = 1
            for r in problems:
                if r.next_steps:
                    t.insert("end", f"{n}.  {r.name}: {r.next_steps[0]}\n", "bullet")
                    n += 1
            t.insert("end", "\nSelect a test on the left for the full explanation.\n", "muted")
        else:
            t.insert("end", "Next steps\n", "sub")
            for n, s in enumerate(report.GENERIC_HEALTHY_STEPS, 1):
                t.insert("end", f"{n}.  {s}\n", "bullet")
        skipped = [r for r in results if r.status is Status.SKIP]
        if skipped:
            t.insert("end", "Not tested\n", "sub")
            for r in skipped:
                t.insert("end", f"•  {r.name}: {r.summary}\n", ("bullet", "muted"))

    def save(self):
        self.saved.configure(text="Saving…", fg=T.MUTED)
        self.update_idletasks()
        try:
            paths, problem = report.save(self.app.results, self.app.profile.title,
                                         lambda q: messagebox.askyesno("Save to this USB stick?", q, parent=self))
        except OSError as e:
            self.saved.configure(text=f"Could not save the report: {e}", fg=T.BAD)
            return
        if problem:
            self.saved.configure(text=problem + "  " + "  ·  ".join(paths), fg=T.WARN)
        else:
            self.saved.configure(text="Saved: " + "  ·  ".join(paths), fg=T.GOOD)


def main(fast: bool = False, windowed: bool = False) -> None:
    App(fast=fast, windowed=windowed).run()
