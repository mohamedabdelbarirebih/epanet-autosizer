"""Desktop window of EPANET Auto-Sizer: network, rules, result (English / French).

All calculations run in one background thread, so the window always answers. The logic shared with
the Studio is in `engine.view`.
"""

from __future__ import annotations

import argparse
import gc
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable

import customtkinter as ctk

from catalogs.presets import CatalogError, PipeSpec
from engine import view
from engine.about import AUTHOR, EMAIL, LINKEDIN
from engine.checks import check_project, is_blocked
from engine.epanet_launcher import find_epanet_exe, open_in_epanet, resolve_active_epanet_file
from engine.i18n import get_language, resource_root, set_language, t
from engine.messages import BLOCKER, INFO, OK, PROBLEM, WARNING, Issue
from engine.project import Project, load_project, save_result
from engine.sizer import (
    PressureLimit,
    SizingCancelled,
    SizingConfig,
    SizingResult,
    auto_size_network,
    highest_possible_pressure,
)

Color = tuple[str, str]  # (light mode, dark mode)
TONES: dict[str, Color] = {
    OK: ("#1A7F37", "#4AC26B"),
    WARNING: ("#8A5A00", "#E3B341"),
    PROBLEM: ("#C62828", "#FF7B72"),
    BLOCKER: ("#C62828", "#FF7B72"),
    INFO: ("#57606A", "#A0A8B0"),
}
BANNERS: dict[str, Color] = {
    OK: ("#DDF4E4", "#12351F"),
    WARNING: ("#FFF3D1", "#3A2D0A"),
    PROBLEM: ("#FDE4E2", "#43191A"),
    BLOCKER: ("#FDE4E2", "#43191A"),
}
ICONS = {OK: "\u2714", WARNING: "\u26a0", PROBLEM: "\u2716", BLOCKER: "\u2716", INFO: "\u2139"}
MUTED: Color = ("#57606A", "#A0A8B0")
CARD: Color = ("#FFFFFF", "#2B2D31")
PAGE: Color = ("#F3F5F7", "#1E1F22")
ACCENT: Color = ("#0B63B5", "#2F81D6")
QUIET: dict[str, Any] = {
    "fg_color": "transparent", "border_width": 1, "border_color": ("#AAB2BB", "#5A6068"),
    "text_color": ("#1F2328", "#E6E8EB"), "hover_color": ("#E3E7EB", "#3A3D42"),
}
SEGMENTS: dict[str, Any] = {
    "fg_color": ("#D8DEE4", "#3A3D42"), "unselected_color": ("#D8DEE4", "#3A3D42"),
    "unselected_hover_color": ("#C5CDD5", "#4A4E54"), "selected_color": ("#FFFFFF", "#5A6472"),
    "selected_hover_color": ("#FFFFFF", "#5A6472"), "text_color": ("#1F2328", "#F0F2F4"),
}
LIST_LIMIT = 150  # rows drawn at once in the pipe and hydrant pickers


def _pick(color: Color) -> str:
    """The colour of the current mode, for the plain Tk widgets."""
    return color[1] if ctk.get_appearance_mode() == "Dark" else color[0]


class WrapLabel(ctk.CTkLabel):
    """A label whose text wraps to the width it is given."""

    def __init__(self, master: Any, **options: Any) -> None:
        super().__init__(master, justify="left", anchor="w", **({"height": 20} | options))
        self._last_width = 0
        # CTkLabel.bind would also listen to its inner text, whose own width changes with the wrapping
        tk.Frame.bind(self, "<Configure>", self._fit, add="+")

    def _fit(self, event: tk.Event) -> None:
        width = int(event.width / self._get_widget_scaling()) - 4
        if width > 40 and abs(width - self._last_width) > 2:
            self._last_width = width
            self.configure(wraplength=width)


class CalmScrollbar(ctk.CTkScrollbar):
    """CTkScrollbar redraws, and so lays out the window, each time it is told a position. When the
    layout moves the position again, that never ends. Here the position is applied a moment later."""

    def __init__(self, master: Any, **options: Any) -> None:
        super().__init__(master, **options)
        self._latest: tuple[float, float] | None = None

    def set(self, start_value: float, end_value: float) -> None:
        waiting = self._latest is not None
        self._latest = (float(start_value), float(end_value))
        if not waiting:
            self.after(15, self._apply_latest)

    def _apply_latest(self) -> None:
        latest, self._latest = self._latest, None
        if latest is not None and self.winfo_exists() and latest != (self._start_value, self._end_value):
            # Nothing to scroll: the bar melts into the page
            useless = latest[0] <= 0 and latest[1] >= 1
            self.configure(button_color=self.cget("fg_color") if useless else ("#A8B0B8", "#5A6068"))
            super().set(*latest)


class ScrollArea(ctk.CTkFrame):
    """A page that scrolls; put the content in `inner`."""

    def __init__(self, master: Any, color: Color = PAGE) -> None:
        super().__init__(master, fg_color="transparent")
        self.canvas = tk.Canvas(self, highlightthickness=0, bd=0, bg=_pick(color))
        self.bar = CalmScrollbar(self, command=self.canvas.yview, fg_color=color)
        self.bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.inner = ctk.CTkFrame(self.canvas, fg_color=color, corner_radius=0)
        self.window = self.canvas.create_window(0, 0, anchor="nw", window=self.inner)
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.window, width=e.width))
        self.inner.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))

    def wheel(self, delta: int) -> None:
        if self.inner.winfo_height() > self.canvas.winfo_height():
            self.canvas.yview_scroll(int(-delta / 40), "units")


def scroll_with_wheel(event: tk.Event) -> None:
    """Scroll the page under the pointer, whatever small widget is in between."""
    widget = event.widget
    while widget is not None and not isinstance(widget, str):
        if isinstance(widget, ttk.Treeview):
            return
        if isinstance(widget, ScrollArea):
            widget.wheel(event.delta)
            return
        widget = getattr(widget, "master", None)


def _set_icon(window: Any) -> None:
    try:
        window.iconbitmap(str(resource_root() / "assets" / "icon.ico"))
    except Exception:
        pass  # only decoration


class Picker(ctk.CTkToplevel):
    """Searchable list of junctions or pipes to tick."""

    def __init__(
        self, master: Any, title: str, prompt: str, names: list[str], chosen: set[str], lang: str,
        suggest: list[str] | None = None,
    ) -> None:
        super().__init__(master, fg_color=PAGE)
        self.title(title)
        _set_icon(self)
        self.geometry("420x520")
        self.minsize(360, 380)
        self.transient(master)
        self.names, self.chosen, self.lang = names, set(chosen), lang
        self.result: set[str] | None = None

        ctk.CTkLabel(self, text=title, font=ctk.CTkFont(size=15, weight="bold"), anchor="w").pack(
            fill="x", padx=16, pady=(14, 0)
        )
        WrapLabel(self, text=prompt, text_color=MUTED).pack(fill="x", padx=16, pady=(0, 8))
        self.search = ctk.CTkEntry(self, placeholder_text=t("search", lang))
        self.search.pack(fill="x", padx=16)
        self.search.bind("<KeyRelease>", lambda _e: self._fill())

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.pack(side="bottom", fill="x", padx=16, pady=12)
        ctk.CTkButton(buttons, text=t("apply", lang), width=100, command=self._apply).pack(side="right")
        ctk.CTkButton(buttons, text=t("cancel", lang), width=90, command=self.destroy, **QUIET).pack(
            side="right", padx=8
        )
        ctk.CTkButton(buttons, text=t("select_none", lang), width=90, command=self._clear, **QUIET).pack(side="left")
        if suggest:
            ctk.CTkButton(
                self, text=t("hydrants_suggest", lang), command=lambda: self._suggest(suggest), **QUIET
            ).pack(side="bottom", fill="x", padx=16)
        area = ScrollArea(self, CARD)
        area.pack(fill="both", expand=True, padx=16, pady=10)
        self.list, self.scroll = area.inner, area.canvas
        self._fill()
        self.bind("<Escape>", lambda _e: self.destroy())
        self.after(150, self._take_focus)

    def _take_focus(self) -> None:
        if self.winfo_exists():
            self.grab_set()
            self.search.focus_set()

    def _fill(self) -> None:
        for child in self.list.winfo_children():
            child.destroy()
        self.scroll.yview_moveto(0)
        wanted = self.search.get().strip().lower()
        found = [n for n in self.names if wanted in n.lower()]
        found.sort(key=lambda n: n not in self.chosen)  # the ticked ones first
        for name in found[:LIST_LIMIT]:
            box = ctk.CTkCheckBox(self.list, text=name)
            if name in self.chosen:
                box.select()
            box.configure(command=lambda b=box, n=name: self._tick(n, bool(b.get())))
            box.pack(anchor="w", pady=2)
        if len(found) > LIST_LIMIT:
            text = t("list_more", self.lang, n=len(found) - LIST_LIMIT)
            WrapLabel(self.list, text=text, text_color=MUTED).pack(fill="x", pady=6)

    def _tick(self, name: str, on: bool) -> None:
        (self.chosen.add if on else self.chosen.discard)(name)

    def _clear(self) -> None:
        self.chosen.clear()
        self._fill()

    def _suggest(self, names: list[str]) -> None:
        self.chosen = set(names)
        self._fill()

    def _apply(self) -> None:
        self.result = self.chosen
        self.destroy()


class Worker:
    """Runs one calculation at a time, away from the window."""

    def __init__(self) -> None:
        self.jobs: queue.Queue = queue.Queue()
        self.answers: queue.Queue = queue.Queue()
        self.busy = 0
        threading.Thread(target=self._loop, daemon=True).start()

    def submit(self, work: Callable[[], Any], done: Callable[[Any], None], failed: Callable[[BaseException], None]) -> None:
        self.busy += 1
        self.jobs.put((work, done, failed))

    def _loop(self) -> None:
        while True:
            work, done, failed = self.jobs.get()
            try:
                answer = work()
            except BaseException as exc:  # noqa: BLE001 - everything is explained to the user
                self.answers.put((failed, exc))
            else:
                self.answers.put((done, answer))

    def deliver(self) -> None:
        """Hand the finished answers over; called by the window."""
        while True:
            try:
                callback, answer = self.answers.get_nowait()
            except queue.Empty:
                return
            self.busy -= 1
            callback(answer)


class AutoSizerApp(ctk.CTk):
    def __init__(self, initial_input: str | None = None) -> None:
        super().__init__(fg_color=PAGE)
        self.lang = get_language()
        self.geometry("940x720")
        self.minsize(820, 600)

        self.page: ScrollArea | None = None
        self.worker = Worker()
        self.step = 0
        self.loading = False
        self.running = False
        self.path: Path | None = None  # file asked for, even if it could not be opened
        self.project: Project | None = None
        self.findings: list[Issue] = []
        self.rules = view.Rules.preset("standard")
        self.show_more = False
        self.errors: dict[str, str] = {}
        self.problems: list[Issue] = []
        self.catalogue_key = "full"
        self.own_catalogue: tuple[str, list[PipeSpec]] | None = None
        self.catalogue_error = ""
        self.limit: PressureLimit | None = None
        self.limit_state = "none"  # none, waiting, ready
        self.limit_ticket = 0
        self.config_used: SizingConfig | None = None
        self.result: SizingResult | None = None
        self.stop_event = threading.Event()
        self.progress: tuple[str, float] = ("start", 0.0)
        self.started = 0.0
        self.notice: tuple[str, str] | None = None  # (tone, text) under the result
        self.result_tab = "todo"
        self.last_epanet = self._last_epanet_file() if not initial_input else None

        # Python's cleaner may run in any thread, and deleting a window object from the calculation
        # thread can block the window. So it only runs here, from `_tick`.
        gc.disable()
        self.cleaned = time.monotonic()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._build_frame()
        self.bind_all("<MouseWheel>", scroll_with_wheel)
        self.after(60, self._tick)
        if initial_input:
            self.open_path(Path(initial_input))

    # -- window ------------------------------------------------------------------------------
    def report_callback_exception(self, _type: Any, exc: BaseException, _trace: Any) -> None:
        issue = view.explain(exc)[0]
        messagebox.showerror(t("app_title", self.lang), issue.text(self.lang), parent=self)

    def _tick(self) -> None:
        try:
            self.worker.deliver()
            if self.running:
                self._refresh_progress()
            if time.monotonic() - self.cleaned > 5:
                gc.collect()
                self.cleaned = time.monotonic()
        finally:
            self.after(60, self._tick)

    def _close(self) -> None:
        """Let the calculation stop by itself first: EPANET must not be cut in the middle."""
        self.stop_event.set()
        self.withdraw()
        deadline = time.monotonic() + 20

        def leave() -> None:
            if self.worker.busy and time.monotonic() < deadline:
                self.after(50, leave)
            else:
                self.destroy()

        leave()

    def _build_frame(self) -> None:
        for child in self.winfo_children():
            child.destroy()
        self.title(t("app_title", self.lang))
        _set_icon(self)
        header = ctk.CTkFrame(self, corner_radius=0, fg_color=CARD)
        header.pack(fill="x")
        self.steps = ctk.CTkFrame(header, fg_color="transparent")
        self.steps.pack(side="left", padx=16, pady=10)
        language = ctk.CTkSegmentedButton(header, values=["EN", "FR"], **SEGMENTS, command=self._change_language)
        language.set(self.lang.upper())
        language.pack(side="right", padx=16)
        self._signature()
        self.footer = ctk.CTkFrame(self, corner_radius=0, fg_color=CARD, height=64)
        self.footer.pack(side="bottom", fill="x")
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True)
        self.render()

    def _signature(self) -> None:
        """The author's name and contacts, on every page."""
        line = ctk.CTkFrame(self, corner_radius=0, fg_color=CARD)
        line.pack(side="bottom", fill="x")
        small = ctk.CTkFont(size=11)
        ctk.CTkLabel(line, text=t("made_by", self.lang, name=AUTHOR), text_color=MUTED, font=small, height=22).pack(
            side="left", padx=(16, 0), pady=(0, 4)
        )
        for text, address in ((EMAIL, f"mailto:{EMAIL}"), ("LinkedIn", LINKEDIN)):
            link = ctk.CTkLabel(line, text=text, text_color=ACCENT, font=small, height=22, cursor="hand2")
            link.bind("<Button-1>", lambda _e, a=address: webbrowser.open(a))
            link.pack(side="left", padx=(16, 0), pady=(0, 4))

    def _change_language(self, value: str) -> None:
        self._remember_fields()
        self.lang = set_language(value)
        self.errors, self.problems = {}, []
        self._build_frame()

    def _allowed(self, step: int) -> bool:
        ready = self.project is not None and not is_blocked(self.findings)
        return not self.running and not self.loading and (step == 0 or (ready and (step == 1 or self.result is not None)))

    def go(self, step: int) -> None:
        if self._allowed(step):
            self._remember_fields()
            self.step = step
            self.notice = None
            self.render()

    def render(self) -> None:
        for area in (self.steps, self.footer, self.body):
            for child in area.winfo_children():
                child.destroy()
        for number, key in enumerate(("step_network", "step_rules", "step_result")):
            here = number == self.step
            ctk.CTkButton(
                self.steps, text=f"{number + 1}   {t(key, self.lang)}", width=120, height=32, corner_radius=16,
                fg_color=ACCENT if here else "transparent", hover_color=("#D8DEE4", "#3A3D42") if not here else ACCENT,
                text_color=("white", "white") if here else (("#1F2328", "#E6E8EB") if self._allowed(number) else MUTED),
                font=ctk.CTkFont(size=13, weight="bold" if here else "normal"),
                command=lambda n=number: self.go(n), state="normal" if self._allowed(number) or here else "disabled",
            ).pack(side="left", padx=(0, 6))
        self.entries: dict[str, ctk.CTkEntry] = {}
        if self.running:
            self._running_page()
        else:
            (self._network_page, self._rules_page, self._result_page)[self.step]()

    # -- small pieces ----------------------------------------------------------------------
    def _page(self) -> ctk.CTkFrame:
        self.page = ScrollArea(self.body)
        self.page.pack(fill="both", expand=True, padx=(14, 4), pady=8)
        return self.page.inner

    def _title(self, parent: Any, text: str, help_text: str = "") -> None:
        ctk.CTkLabel(parent, text=text, font=ctk.CTkFont(size=20, weight="bold"), anchor="w").pack(
            fill="x", padx=6, pady=(6, 0)
        )
        if help_text:
            WrapLabel(parent, text=help_text, text_color=MUTED).pack(fill="x", padx=6, pady=(0, 6))

    def _card(self, parent: Any, title: str = "") -> ctk.CTkFrame:
        card = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=10)
        card.pack(fill="x", padx=4, pady=6)
        if title:
            ctk.CTkLabel(card, text=title, font=ctk.CTkFont(size=14, weight="bold"), anchor="w").pack(
                fill="x", padx=14, pady=(10, 2)
            )
        return card

    def _main_button(self, text: str, command: Callable[[], None], enabled: bool = True) -> ctk.CTkButton:
        button = ctk.CTkButton(
            self.footer, text=text, height=40, fg_color=ACCENT if enabled else ("#C9D1D9", "#3A3D42"),
            text_color_disabled=("#6E7781", "#8B949E"), font=ctk.CTkFont(size=14, weight="bold"),
            command=command, state="normal" if enabled else "disabled",
        )
        button.pack(side="right", padx=16, pady=12, ipadx=10)
        return button

    def _side_button(self, text: str, command: Callable[[], None], side: str = "left") -> ctk.CTkButton:
        button = ctk.CTkButton(self.footer, text=text, height=40, command=command, **QUIET)
        button.pack(side=side, padx=(16, 0) if side == "left" else (0, 0), pady=12)
        return button

    def _finding(self, parent: Any, issue: Issue, compact: bool = False) -> None:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=1 if compact else 5)
        ctk.CTkLabel(
            row, text=ICONS[issue.severity], width=24, text_color=TONES[issue.severity], font=ctk.CTkFont(size=16)
        ).pack(side="left", anchor="n")
        text = ctk.CTkFrame(row, fg_color="transparent")
        text.pack(side="left", fill="x", expand=True, padx=(4, 0))
        weight = "normal" if compact else "bold"
        WrapLabel(text, text=issue.title(self.lang), font=ctk.CTkFont(size=13, weight=weight)).pack(fill="x")
        advice = issue.advice(self.lang)
        if advice:
            WrapLabel(text, text=advice, text_color=MUTED).pack(fill="x")
        if issue.fix is not None and issue.fix[0] == "p_min":
            ctk.CTkButton(
                text, text=t("fix_p_min", self.lang, value=issue.fix[1]), fg_color=ACCENT,
                command=lambda: self._apply_fix(issue.fix),
            ).pack(anchor="w", pady=(4, 2))

    # -- step 1: network -------------------------------------------------------------------
    @staticmethod
    def _last_epanet_file() -> Path | None:
        try:
            return resolve_active_epanet_file("")
        except Exception:  # only a suggestion
            return None

    def _network_page(self) -> None:
        page = self._page()
        if self.loading:
            self._title(page, t("loading", self.lang))
            bar = ctk.CTkProgressBar(page, mode="indeterminate", progress_color=ACCENT)
            bar.pack(fill="x", padx=6, pady=14)
            bar.start()
            return
        if self.project is None and not self.findings:
            self._title(page, t("open_title", self.lang), t("open_help", self.lang))
            card = self._card(page)
            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(pady=36)
            ctk.CTkButton(
                row, text=t("open_file", self.lang), height=48, width=220, fg_color=ACCENT,
                font=ctk.CTkFont(size=15, weight="bold"), command=self._browse,
            ).pack()
            ctk.CTkButton(row, text=t("try_example", self.lang), command=self._open_example, width=220, **QUIET).pack(
                pady=(10, 0)
            )
            if self.last_epanet is not None:
                hint = self._card(page)
                WrapLabel(hint, text=t("in_epanet", self.lang, name=self.last_epanet.name)).pack(
                    side="left", fill="x", expand=True, padx=14, pady=10
                )
                ctk.CTkButton(
                    hint, text=t("use_it", self.lang), width=90, command=lambda: self.open_path(self.last_epanet), **QUIET
                ).pack(side="right", padx=14)
            return

        name = self.project.name if self.project else (self.path.name if self.path else "")
        blocked = self.project is None or is_blocked(self.findings)
        card = self._card(page)
        ctk.CTkLabel(card, text=name, font=ctk.CTkFont(size=18, weight="bold"), anchor="w").pack(
            fill="x", padx=14, pady=(12, 0)
        )
        if self.project is not None:
            WrapLabel(card, text=view.network_summary(self.project, self.lang), text_color=MUTED).pack(fill="x", padx=14)
        if self.path is not None and self.path.exists():
            when = datetime.fromtimestamp(self.path.stat().st_mtime).strftime("%d/%m/%Y %H:%M")
            WrapLabel(card, text=t("saved_at", self.lang, when=when), text_color=MUTED, font=ctk.CTkFont(size=12)).pack(
                fill="x", padx=14
            )
        ctk.CTkFrame(card, height=8, fg_color="transparent").pack()

        checks = self._card(page, t("checks_title" if self.project else "cannot_open", self.lang))
        if self.project is not None:
            attention = any(i.severity == WARNING for i in self.findings)
            tone = BLOCKER if blocked else WARNING if attention else OK
            key = "checks_blocked" if blocked else "checks_attention" if attention else "checks_ready"
            WrapLabel(checks, text=t(key, self.lang), text_color=TONES[tone]).pack(fill="x", padx=14, pady=(0, 6))
        for issue in self.findings:
            self._finding(checks, issue, compact=issue.severity in (OK, INFO))
        ctk.CTkFrame(checks, height=8, fg_color="transparent").pack()

        self._side_button(t("open_other", self.lang), self._browse)
        if self.path is not None:
            self._side_button(t("reload", self.lang), lambda: self.open_path(self.path))
        else:
            self._side_button(t("try_example", self.lang), self._open_example)
        self._main_button(t("next_rules", self.lang), lambda: self.go(1), enabled=not blocked)

    def _browse(self) -> None:
        folder = self.path.parent if self.path and self.path.parent.exists() else None
        chosen = filedialog.askopenfilename(
            parent=self, title=t("open_title", self.lang), initialdir=folder,
            filetypes=[(t("file_type_networks", self.lang), "*.net *.inp"), (t("file_type_all", self.lang), "*.*")],
        )
        if chosen:
            self.open_path(Path(chosen))

    def open_path(self, path: Path) -> None:
        self._load(lambda: load_project(path), path)

    def _open_example(self) -> None:
        lang = self.lang
        self._load(lambda: view.example_project(lang), None)

    def _load(self, opener: Callable[[], Project], path: Path | None) -> None:
        if self.loading or self.running:
            return
        same_file = path is not None and path == self.path
        self.path, self.project, self.findings, self.result = path, None, [], None
        self.limit_state, self.limit_ticket = "none", self.limit_ticket + 1
        if not same_file:  # names from another network mean nothing here
            self.rules.hydrants, self.rules.fixed_pipes = set(), set()
        self.loading, self.step = True, 0
        self.render()

        def work() -> tuple[Project, list[Issue]]:
            project = opener()
            return project, check_project(project)

        def done(answer: tuple[Project, list[Issue]]) -> None:
            self.loading = False
            self.project, self.findings = answer
            self.render()

        def failed(exc: BaseException) -> None:
            self.loading = False
            self.findings = view.explain(exc)
            self.render()

        self.worker.submit(work, done, failed)

    # -- step 2: rules ---------------------------------------------------------------------
    def _rules_page(self) -> None:
        lang = self.lang
        page = self._page()
        self._title(page, t("rules_title", lang))
        for issue in self.problems:
            self._finding(self._card(page), issue)

        presets = ctk.CTkFrame(page, fg_color="transparent")
        presets.pack(fill="x", padx=4, pady=4)
        current = self.rules.matching_preset()
        for column, name in enumerate(view.PRESETS):
            presets.grid_columnconfigure(column, weight=1, uniform="preset")
            chosen = name == current
            ctk.CTkButton(
                presets, text=f"{t('preset_' + name, lang)}\n{t('preset_' + name + '_help', lang)}", height=58,
                fg_color=ACCENT if chosen else CARD, text_color=("white", "white") if chosen else ("#1F2328", "#E6E8EB"),
                hover_color=ACCENT if chosen else ("#E3E7EB", "#3A3D42"), border_width=1,
                border_color=ACCENT if chosen else ("#D0D7DE", "#444950"), command=lambda n=name: self._use_preset(n),
            ).grid(row=0, column=column, sticky="ew", padx=3)

        main = self._card(page)
        for name in view.MAIN_FIELDS:
            self._number(main, name, t(f"{name}_help", lang))
        self.hint_box = ctk.CTkFrame(main, fg_color="transparent")
        self.hint_box.pack(fill="x", padx=14, pady=(2, 12))
        self._show_limit()

        fire = self._card(page)
        switch = ctk.CTkSwitch(
            fire, text=t("fire_switch", lang), font=ctk.CTkFont(size=14, weight="bold"), progress_color=ACCENT,
            command=self._toggle_fire,
        )
        if self.rules.fire:
            switch.select()
        switch.pack(anchor="w", padx=14, pady=(12, 0))
        WrapLabel(fire, text=t("fire_help", lang), text_color=MUTED).pack(fill="x", padx=14, pady=(0, 8))
        if self.rules.fire:
            chosen_nodes = sorted(self.rules.hydrants)
            text = t("hydrants_some", lang, n=len(chosen_nodes), names=_short(chosen_nodes)) if chosen_nodes else t("hydrants_none", lang)
            self._choice(fire, t("hydrants", lang), text, self._pick_hydrants)
            for name in view.FIRE_FIELDS:
                self._number(fire, name)
            self._switch(fire, "fire_use_reserve")
            ctk.CTkFrame(fire, height=8, fg_color="transparent").pack()

        ctk.CTkButton(
            page, text=("\u25be  " if self.show_more else "\u25b8  ") + t("less_settings" if self.show_more else "more_settings", lang),
            fg_color="transparent", hover_color=("#E3E7EB", "#3A3D42"), text_color=ACCENT, anchor="w", command=self._toggle_more,
        ).pack(anchor="w", padx=2, pady=2)
        if self.show_more:
            pipes = self._card(page, t("group_catalog", lang))
            self._catalogue_row(pipes)
            fixed = sorted(self.rules.fixed_pipes)
            text = t("fixed_some", lang, n=len(fixed), names=_short(fixed)) if fixed else t("fixed_none", lang)
            self._choice(pipes, t("fixed_pipes", lang), text, self._pick_fixed)
            self._switch(pipes, "update_roughness")
            self._switch(pipes, "demand_nodes_only")
            ctk.CTkFrame(pipes, height=8, fg_color="transparent").pack()
            pn = self._card(page, t("group_pn", lang))
            for name in view.PN_FIELDS:
                self._number(pn, name)
            self._switch(pn, "check_static_pressure_for_pn")
            ctk.CTkFrame(pn, height=8, fg_color="transparent").pack()
            advice = self._card(page, t("group_advisory", lang))
            for name in view.ADVISORY_FIELDS:
                self._number(advice, name)
            ctk.CTkFrame(advice, height=8, fg_color="transparent").pack()

        self._side_button(t("back", lang), lambda: self.go(0))
        self._main_button(t("run", lang), self.start)
        if self.errors:
            ctk.CTkLabel(self.footer, text=t("settings_wrong", lang), text_color=TONES[PROBLEM]).pack(side="right")
        if self.limit_state == "none":
            self._ask_limit()

    def _row(self, parent: Any, label: str, help_text: str = "") -> ctk.CTkFrame:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=4)
        row.grid_columnconfigure(0, weight=1)
        words = ctk.CTkFrame(row, fg_color="transparent")
        words.grid(row=0, column=0, sticky="ew")
        WrapLabel(words, text=label, font=ctk.CTkFont(size=13)).pack(fill="x")
        if help_text:
            WrapLabel(words, text=help_text, text_color=MUTED, font=ctk.CTkFont(size=12)).pack(fill="x")
        return row

    def _number(self, parent: Any, name: str, help_text: str = "") -> None:
        row = self._row(parent, t(name, self.lang), help_text)
        wrong = self.errors.get(name)
        entry = ctk.CTkEntry(row, width=90, justify="right", font=ctk.CTkFont(size=14))
        shown = self.rules.numbers.get(name, "")
        entry.insert(0, shown.replace(".", ",") if self.lang == "fr" else shown)
        if wrong:
            entry.configure(border_color=TONES[PROBLEM])
        entry.grid(row=0, column=1, padx=(10, 6))
        entry.bind("<FocusOut>", lambda _e: self._fields_changed())
        entry.bind("<Return>", lambda _e: self._fields_changed())
        ctk.CTkLabel(row, text=view.UNITS[name], width=34, anchor="w", text_color=MUTED).grid(row=0, column=2)
        if wrong:
            WrapLabel(row, text=wrong, text_color=TONES[PROBLEM]).grid(row=1, column=0, columnspan=3, sticky="ew")
        self.entries[name] = entry

    def _switch(self, parent: Any, name: str) -> None:
        box = ctk.CTkCheckBox(parent, text=t(name, self.lang), fg_color=ACCENT)
        if self.rules.switches[name]:
            box.select()
        box.configure(command=lambda: self._set_switch(name, bool(box.get())))
        box.pack(anchor="w", padx=14, pady=5)

    def _choice(self, parent: Any, label: str, text: str, command: Callable[[], None]) -> None:
        row = self._row(parent, label)
        ctk.CTkButton(row, text=text, width=230, command=command, **QUIET).grid(row=0, column=1)

    def _catalogue_row(self, parent: Any) -> None:
        names = view.catalogue_choices(self.lang)
        if self.own_catalogue is not None:
            names["own"] = t("catalogue_loaded", self.lang, name=self.own_catalogue[0], n=len(self.own_catalogue[1]))
        names["browse"] = t("catalogue_own", self.lang)
        keys = {text: key for key, text in names.items()}
        row = self._row(parent, t("catalogue", self.lang))
        menu = ctk.CTkOptionMenu(row, values=list(keys), width=250, fg_color=ACCENT, button_color=ACCENT,
                                 command=lambda text: self._choose_catalogue(keys[text]))
        menu.set(names[self.catalogue_key])
        menu.grid(row=0, column=1)
        if self.catalogue_error:
            WrapLabel(row, text=self.catalogue_error, text_color=TONES[PROBLEM]).grid(row=1, column=0, columnspan=2, sticky="ew")

    def _catalogue(self) -> list[PipeSpec]:
        if self.catalogue_key == "own" and self.own_catalogue is not None:
            return self.own_catalogue[1]
        return view.get_catalogue(self.catalogue_key)

    def _choose_catalogue(self, key: str) -> None:
        self.catalogue_error = ""
        if key == "browse":
            path = filedialog.askopenfilename(
                parent=self, title=t("catalogue_own", self.lang),
                filetypes=[(t("file_type_csv", self.lang), "*.csv"), (t("file_type_all", self.lang), "*.*")],
            )
            if path:
                try:
                    self.own_catalogue = (Path(path).name, view.open_catalogue(path, self.lang))
                    self.catalogue_key = "own"
                except CatalogError as exc:
                    issue = Issue("catalog_unreadable", PROBLEM, {"reason": exc.text(self.lang)})
                    self.catalogue_error = issue.text(self.lang)
        else:
            self.catalogue_key = key
        self._rules_touched()

    def _remember_fields(self) -> None:
        for name, entry in getattr(self, "entries", {}).items():
            if entry.winfo_exists():
                typed = entry.get().strip()
                if typed.replace(",", ".") != self.rules.numbers.get(name):
                    self.rules.numbers[name] = typed

    def _fields_changed(self) -> None:
        """A number was typed: refresh what depends on it without rebuilding the page."""
        before = dict(self.rules.numbers)
        self._remember_fields()
        if self.rules.numbers == before:
            return
        if "d_min_mm" in self.entries and self.rules.numbers["d_min_mm"] != before["d_min_mm"]:
            self._ask_limit()
        else:
            self._show_limit()

    def _rules_touched(self) -> None:
        """Rules changed in a way that changes the page itself."""
        self._remember_fields()
        self.errors, self.problems, self.limit_state = {}, [], "none"
        self._render_keeping_position()

    def _render_keeping_position(self) -> None:
        position = self.page.canvas.yview()[0] if self.page is not None and self.page.winfo_exists() else 0.0
        self.render()
        self.update_idletasks()
        if self.page is not None and self.page.winfo_exists():
            self.page.canvas.yview_moveto(position)

    def _use_preset(self, name: str) -> None:
        fresh = view.Rules.preset(name)
        fresh.hydrants, fresh.fixed_pipes = self.rules.hydrants, self.rules.fixed_pipes
        self.rules, self.entries = fresh, {}
        if fresh.fire and not fresh.hydrants and self.project is not None:
            fresh.hydrants = set(view.suggest_hydrants(self.project))
        self._rules_touched()

    def _toggle_fire(self) -> None:
        self._remember_fields()
        self.rules.fire = not self.rules.fire
        if self.rules.fire and not self.rules.hydrants and self.project is not None:
            self.rules.hydrants = set(view.suggest_hydrants(self.project))
        self._rules_touched()

    def _toggle_more(self) -> None:
        self._remember_fields()
        self.show_more = not self.show_more
        self._render_keeping_position()

    def _set_switch(self, name: str, on: bool) -> None:
        self.rules.switches[name] = on
        if name != "fire_use_reserve":
            self._rules_touched()

    def _pick_hydrants(self) -> None:
        assert self.project is not None
        self._remember_fields()
        dialog = Picker(self, t("hydrants_title", self.lang), t("hydrants_prompt", self.lang),
                        list(self.project.wn.junction_name_list), self.rules.hydrants, self.lang,
                        suggest=view.suggest_hydrants(self.project))
        self.wait_window(dialog)
        if dialog.result is not None:
            self.rules.hydrants = dialog.result
            self._rules_touched()

    def _pick_fixed(self) -> None:
        assert self.project is not None
        self._remember_fields()
        dialog = Picker(self, t("fixed_title", self.lang), t("fixed_prompt", self.lang),
                        list(self.project.wn.pipe_name_list), self.rules.fixed_pipes, self.lang)
        self.wait_window(dialog)
        if dialog.result is not None:
            self.rules.fixed_pipes = dialog.result
            self._rules_touched()

    def _ask_limit(self) -> None:
        """Find out in the background how much pressure the source can give."""
        if self.project is None:
            return
        self.limit_ticket += 1
        ticket, project, catalogue = self.limit_ticket, self.project, self._catalogue()
        config, _, _ = view.read_rules(_without_fire(self.rules), project, self.lang)
        self.limit, self.limit_state = None, "ready"
        if config is None:
            self._show_limit()
            return
        self.limit_state = "waiting"
        self._show_limit()

        def done(limit: PressureLimit | None) -> None:
            if ticket == self.limit_ticket:
                self.limit, self.limit_state = limit, "ready"
                self._show_limit()

        self.worker.submit(
            lambda: highest_possible_pressure(project.wn, catalogue, config, project.inp), done, lambda _exc: done(None)
        )

    def _show_limit(self) -> None:
        box = getattr(self, "hint_box", None)
        if box is None or not box.winfo_exists():
            return
        for child in box.winfo_children():
            child.destroy()
        if self.limit_state == "waiting":
            WrapLabel(box, text=t("limit_unknown", self.lang), text_color=MUTED).pack(fill="x")
            return
        tone, text, value = view.limit_hint(self.limit, view.parse_number(self.rules.numbers["p_min"]), self.lang)
        if not text:
            return
        ctk.CTkLabel(box, text=ICONS[tone], text_color=TONES[tone], width=22).pack(side="left", anchor="n")
        if value is not None:
            ctk.CTkButton(
                box, text=t("use_value", self.lang, value=value), width=110, command=lambda: self._set_p_min(value), **QUIET
            ).pack(side="right", padx=(8, 0))
        WrapLabel(box, text=text, text_color=TONES[tone]).pack(side="left", fill="x", expand=True)

    def _set_p_min(self, value: float) -> None:
        self._remember_fields()
        self.rules.numbers["p_min"] = f"{value:g}"
        self.entries = {}
        self.errors.pop("p_min", None)
        self._render_keeping_position()

    def _apply_fix(self, fix: tuple[str, float] | None) -> None:
        if fix is not None and self._allowed(1):
            self.rules.numbers[fix[0]] = f"{fix[1]:g}"
            self.start()

    # -- calculation -----------------------------------------------------------------------
    def start(self) -> None:
        if self.running or self.loading or self.project is None:
            return
        self._remember_fields()
        config, self.errors, self.problems = view.read_rules(self.rules, self.project, self.lang)
        if config is None:
            self.step = 1
            if set(self.errors) & set(view.ADVANCED_FIELDS):
                self.show_more = True
            self.render()
            return
        project, catalogue = self.project, self._catalogue()
        self.config_used, self.running, self.notice = config, True, None
        self.stop_event = stop = threading.Event()
        self.progress, self.simulations = ("start", 0.0), 0
        self.started = time.monotonic()
        self.step = 2
        self.render()

        def on_progress(phase: str, _velocity: float, _pressure: float) -> None:
            self.progress = (phase, time.monotonic())

        def work() -> SizingResult:
            return auto_size_network(
                project.wn, catalogue, config, inp=project.inp, on_progress=on_progress, should_stop=stop.is_set
            )

        def done(result: SizingResult) -> None:
            self.running, self.result, self.result_tab = False, result, "todo"
            self.render()

        def failed(exc: BaseException) -> None:
            self.running, self.step = False, 1
            self.result = None
            cancelled = isinstance(exc, SizingCancelled)
            self.problems = [Issue("stopped_nothing", INFO)] if cancelled else view.explain(exc)
            self.render()

        self.worker.submit(work, done, failed)

    def _running_page(self) -> None:
        page = ctk.CTkFrame(self.body, fg_color="transparent")
        page.pack(fill="both", expand=True, padx=40, pady=40)
        ctk.CTkLabel(page, text=t("running_title", self.lang), font=ctk.CTkFont(size=22, weight="bold"), anchor="w").pack(fill="x")
        bar = ctk.CTkProgressBar(page, mode="indeterminate", progress_color=ACCENT)
        bar.pack(fill="x", pady=18)
        bar.start()
        self.phase_label = WrapLabel(page, text="", font=ctk.CTkFont(size=15))
        self.phase_label.pack(fill="x")
        self.time_label = ctk.CTkLabel(page, text="", text_color=MUTED, anchor="w")
        self.time_label.pack(fill="x", pady=(2, 18))
        WrapLabel(page, text=t("running_note", self.lang), text_color=MUTED).pack(fill="x")
        self.stop_button = self._side_button(t("stop", self.lang), self._stop, side="right")
        self.stop_button.pack_configure(padx=16)
        if self.stop_event.is_set():
            self._stop()
        self._refresh_progress()

    def _refresh_progress(self) -> None:
        label = getattr(self, "phase_label", None)
        if label is None or not label.winfo_exists():
            return
        text = t(f"phase_{self.progress[0]}", self.lang)
        if label.cget("text") != text:
            label.configure(text=text)
        seconds = f"{time.monotonic() - self.started:.0f} s"
        if self.time_label.cget("text") != seconds:
            self.time_label.configure(text=seconds)

    def _stop(self) -> None:
        self.stop_event.set()
        self.stop_button.configure(text=t("stopping", self.lang), state="disabled")

    # -- step 3: result --------------------------------------------------------------------
    def _result_page(self) -> None:
        result, config, lang = self.result, self.config_used, self.lang
        if result is None or config is None:
            self.step = 1
            self.render()
            return
        page = ctk.CTkFrame(self.body, fg_color="transparent")
        page.pack(fill="both", expand=True, padx=14, pady=10)
        judged = view.verdict(result, lang)
        banner = ctk.CTkFrame(page, fg_color=BANNERS[judged.tone], corner_radius=10)
        banner.pack(fill="x", padx=4)
        ctk.CTkLabel(banner, text=ICONS[judged.tone], font=ctk.CTkFont(size=26), text_color=TONES[judged.tone], width=44).pack(
            side="left", padx=(10, 0), pady=10
        )
        words = ctk.CTkFrame(banner, fg_color="transparent")
        words.pack(side="left", fill="x", expand=True, padx=8, pady=10)
        WrapLabel(words, text=judged.title, font=ctk.CTkFont(size=18, weight="bold")).pack(fill="x")
        WrapLabel(words, text=judged.text).pack(fill="x")

        figures = ctk.CTkFrame(page, fg_color="transparent")
        figures.pack(fill="x", pady=8)
        for column, tile in enumerate(view.tiles(result, config, lang)):
            figures.grid_columnconfigure(column, weight=1, uniform="tile")
            box = ctk.CTkFrame(figures, fg_color=CARD, corner_radius=10)
            box.grid(row=0, column=column, sticky="nsew", padx=4)
            WrapLabel(box, text=tile.label, text_color=MUTED, font=ctk.CTkFont(size=12)).pack(fill="x", padx=12, pady=(8, 0))
            color = TONES[tile.tone] if tile.tone == PROBLEM else ("#1F2328", "#F0F2F4")
            ctk.CTkLabel(box, text=tile.value, font=ctk.CTkFont(size=20, weight="bold"), text_color=color, anchor="w").pack(fill="x", padx=12)
            ctk.CTkLabel(box, text=tile.note, text_color=MUTED, font=ctk.CTkFont(size=12), anchor="w").pack(fill="x", padx=12, pady=(0, 8))

        if self.notice is not None:
            tone, text = self.notice
            strip = ctk.CTkFrame(page, fg_color=BANNERS.get(tone, CARD), corner_radius=10)
            strip.pack(fill="x", padx=4, pady=(0, 6))
            WrapLabel(strip, text=text, text_color=TONES[tone]).pack(fill="x", padx=14, pady=8)

        tabs = {
            f"{t('tab_todo', lang)} ({sum(i.severity != OK for i in result.issues)})": "todo", t("tab_pipes", lang): "pipes",
            t("tab_bill", lang): "bill", t("tab_nodes", lang): "nodes", t("tab_map", lang): "map",
        }
        bar = ctk.CTkSegmentedButton(page, values=list(tabs), **SEGMENTS, command=lambda v: self._show_tab(tabs[v]))
        bar.set(next(text for text, key in tabs.items() if key == self.result_tab))
        bar.pack(anchor="w", padx=4, pady=(0, 6))
        self.tab_area = ctk.CTkFrame(page, fg_color=CARD, corner_radius=10)
        self.tab_area.pack(fill="both", expand=True, padx=4)
        self._show_tab(self.result_tab)

        self._side_button(t("change_rules", lang), lambda: self.go(1))
        self._side_button(t("open_studio", lang), self._open_studio)
        button = self._main_button(t("save_open", lang), self._save_open, enabled=result.reliable)
        button.pack_configure(padx=(8, 16))
        side = self._side_button(t("save_as", lang), self._save_as, side="right")
        side.configure(state="normal" if result.reliable else "disabled", width=130)

    def _show_tab(self, key: str) -> None:
        self.result_tab = key
        for child in self.tab_area.winfo_children():
            child.destroy()
        result, lang = self.result, self.lang
        assert result is not None and self.project is not None
        if key == "todo":
            scroll = ScrollArea(self.tab_area, CARD)
            scroll.pack(fill="both", expand=True, padx=4, pady=6)
            area = scroll.inner
            for issue in result.issues:
                self._finding(area, issue)
            if not result.issues:
                ctk.CTkLabel(area, text=t("nothing_to_say", lang), text_color=MUTED).pack(anchor="w", padx=14, pady=10)
        elif key == "map":
            NetworkMap(self.tab_area, self.project, result, lang).pack(fill="both", expand=True, padx=6, pady=6)
        else:
            table = {"pipes": view.pipe_table, "nodes": view.node_table, "bill": view.length_table}[key](result, lang)
            tones = None
            if key == "pipes":
                tones = [view.pipe_state(r)[0] for r in result.pipe_report.to_dict("records")]
            elif key == "nodes":
                tones = [view.node_state(r)[0] for r in result.node_report.to_dict("records")]
            top = ctk.CTkFrame(self.tab_area, fg_color="transparent")
            top.pack(side="bottom", fill="x", padx=10, pady=(2, 8))
            ctk.CTkButton(top, text=t("export_table", lang), command=lambda: self._export(table, key), **QUIET).pack(side="right")
            Table(self.tab_area, table, tones, lang).pack(fill="both", expand=True, padx=8, pady=8)

    # -- saving ----------------------------------------------------------------------------
    def _confirm_save(self) -> bool:
        assert self.result is not None
        if self.result.feasible:
            return True
        return messagebox.askyesno(
            t("save_with_problems_title", self.lang), t("save_with_problems", self.lang), icon="warning", parent=self
        )

    def _save_open(self) -> None:
        if self._confirm_save():
            assert self.project is not None
            folder = self.path.parent if self.path is not None else _documents()
            self._save(folder / self.project.default_save_name(), open_after=True)

    def _save_as(self) -> None:
        assert self.project is not None
        if not self._confirm_save():
            return
        chosen = filedialog.asksaveasfilename(
            parent=self, title=t("save_as", self.lang), defaultextension=".inp",
            initialdir=self.path.parent if self.path is not None else _documents(),
            initialfile=self.project.default_save_name(), filetypes=[("EPANET .inp", "*.inp")], confirmoverwrite=False,
        )
        if chosen:
            # The content is EPANET text: under a .net name EPANET would refuse to open it
            self._save(Path(chosen).with_suffix(".inp"), open_after=False)

    def _save(self, target: Path, open_after: bool) -> None:
        project, result, lang = self.project, self.result, self.lang
        assert project is not None and result is not None

        def done(report: Any) -> None:
            if not report.verified:
                self.notice = (BLOCKER, report.issue.text(lang))
                self.render()
                return
            lines = [t("saved", lang, name=str(report.path))]
            if report.backup is not None:
                lines.append(t("saved_backup", lang, name=report.backup.name))
            elif project.path is None or report.path != project.path:
                lines.append(t("saved_original_safe", lang))
            tone = OK
            if open_after:
                try:
                    opened = open_in_epanet(report.path) if find_epanet_exe() else None
                except OSError:
                    opened = None
                if opened is None:
                    tone = WARNING
                    lines.append(t("saved_no_epanet", lang))
            self.notice = (tone, "\n".join(lines))
            self.render()

        def failed(exc: BaseException) -> None:
            self.notice = (PROBLEM, view.explain(exc)[0].text(lang))
            self.render()

        self.worker.submit(lambda: save_result(project, result, target), done, failed)

    def _export(self, table: Any, kind: str) -> None:
        assert self.project is not None
        chosen = filedialog.asksaveasfilename(
            parent=self, title=t("export_table", self.lang), defaultextension=".csv",
            initialdir=self.path.parent if self.path is not None else _documents(),
            initialfile=f"{self.project.stem}_{kind}.csv", filetypes=[(t("file_type_csv", self.lang), "*.csv")],
        )
        if not chosen:
            return
        try:
            Path(chosen).write_bytes(view.csv_bytes(table, self.lang))
            self.notice = (OK, t("exported", self.lang, name=chosen))
        except OSError:
            self.notice = (PROBLEM, Issue("save_denied", PROBLEM, {"name": chosen}).text(self.lang))
        self.render()

    def _open_studio(self) -> None:
        if getattr(sys, "frozen", False):
            command = [sys.executable, "--studio"]
            folder = Path(sys.executable).resolve().parent
        else:
            command = [sys.executable, str(resource_root() / "epanet_companion.py"), "--studio"]
            folder = resource_root()
        if self.path is not None:
            command += ["--input", str(self.path)]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            subprocess.Popen(command, cwd=str(folder), close_fds=True, creationflags=flags)
            self.notice = (INFO, t("studio_starting", self.lang))
        except OSError as exc:
            self.notice = (PROBLEM, view.explain(exc)[0].text(self.lang))
        self.render()


def _short(names: list[str], limit: int = 3) -> str:
    return ", ".join(names[:limit]) + ("\u2026" if len(names) > limit else "")


def _without_fire(rules: view.Rules) -> view.Rules:
    return view.Rules(dict(rules.numbers), dict(rules.switches), False, set(), set(rules.fixed_pipes))


def _documents() -> Path:
    folder = Path.home() / "Documents"
    return folder if folder.is_dir() else Path.home()


class Table(tk.Frame):
    """Sortable table that stays fast with thousands of rows."""

    def __init__(self, master: Any, data: Any, tones: list[str] | None, lang: str) -> None:
        super().__init__(master, bg=_pick(CARD))
        scale = ctk.ScalingTracker.get_widget_scaling(self)
        style = ttk.Style(self)
        style.theme_use("clam")
        ground, ink = _pick(CARD), _pick(("#1F2328", "#E6E8EB"))
        style.configure("Sizer.Treeview", background=ground, fieldbackground=ground, foreground=ink, borderwidth=0,
                        bordercolor=ground, lightcolor=ground, darkcolor=ground,
                        rowheight=int(26 * scale), font=("Segoe UI", 10))
        style.configure("Sizer.Treeview.Heading", background=_pick(("#EAEEF2", "#3A3D42")), foreground=ink,
                        relief="flat", font=("Segoe UI", 10, "bold"), padding=(4, 4))
        style.map("Sizer.Treeview", background=[("selected", _pick(ACCENT))], foreground=[("selected", "white")])
        style.map("Sizer.Treeview.Heading", background=[("active", _pick(("#D8DEE4", "#4A4E54")))])
        columns = [str(c) for c in data.columns]
        self.tree = ttk.Treeview(self, columns=columns, show="headings", style="Sizer.Treeview")
        vertical = CalmScrollbar(self, fg_color=CARD, command=self.tree.yview)
        horizontal = CalmScrollbar(self, fg_color=CARD, command=self.tree.xview, orientation="horizontal")
        self.tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        for tone, color in TONES.items():
            if tone != OK:
                self.tree.tag_configure(tone, foreground=_pick(color))
        numeric = {str(c): data[c].dtype.kind in "if" for c in data.columns}
        heading = tk.font.Font(family="Segoe UI", size=10, weight="bold")
        cell = tk.font.Font(family="Segoe UI", size=10)
        for name in columns:
            side = "e" if numeric[name] else "w"
            widest = max((str(v) for v in data[name].iloc[:300]), key=len, default="")
            self.tree.heading(name, text=name, anchor=side, command=lambda c=name: self._sort(c))
            self.tree.column(name, anchor=side, width=max(heading.measure(name), cell.measure(widest), int(56 * scale)) + 24, stretch=False)
        self.rows = [
            (tuple(row), tones[i] if tones else OK) for i, row in enumerate(data.itertuples(index=False, name=None))
        ]
        self.columns, self.lang, self.descending = columns, lang, {}
        self._fill()

    def _text(self, value: Any) -> str:
        if isinstance(value, float):
            if value != value:
                return "\u2014"
            text = f"{value:g}" if abs(value) < 1e6 else f"{value:.0f}"
            return text.replace(".", ",") if self.lang == "fr" else text
        return str(value)

    def _fill(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for values, tone in self.rows:
            tag = (tone,) if tone in (PROBLEM, WARNING) else ()
            self.tree.insert("", "end", values=[self._text(v) for v in values], tags=tag)

    def _sort(self, name: str) -> None:
        index = self.columns.index(name)
        down = self.descending[name] = not self.descending.get(name, False)
        self.rows.sort(key=lambda r: (r[0][index] != r[0][index], r[0][index]), reverse=down)
        self._fill()


class NetworkMap(ctk.CTkFrame):
    """Drawing of the network: problems in red, wider lines for wider pipes."""

    def __init__(self, master: Any, project: Project, result: SizingResult, lang: str) -> None:
        super().__init__(master, fg_color="transparent")
        self.project, self.lang = project, lang
        self.pipes = {r["pipe_id"]: r for r in result.pipe_report.to_dict("records")}
        self.nodes = {r["node_id"]: r for r in result.node_report.to_dict("records")}
        if not view.has_map(project):
            WrapLabel(self, text=t("map_no_coordinates", lang), text_color=MUTED).pack(fill="x", padx=10, pady=10)
            return
        self.info = ctk.CTkLabel(self, text=t("map_hint", lang), anchor="w", text_color=MUTED)
        self.info.pack(side="bottom", fill="x", padx=8)
        self.canvas = tk.Canvas(self, highlightthickness=0, bg=_pick(("#FBFCFD", "#232529")))
        self.canvas.pack(fill="both", expand=True)
        self.pending: str | None = None
        self.canvas.bind("<Configure>", self._later)
        self.canvas.bind("<Leave>", lambda _e: self.info.configure(text=t("map_hint", lang)))

    def _later(self, _event: tk.Event) -> None:
        if self.pending is not None:
            self.after_cancel(self.pending)
        self.pending = self.after(80, self._paint)

    def _paint(self) -> None:
        self.pending = None
        canvas, wn = self.canvas, self.project.wn
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        lines = {}
        for name, link in wn.links():
            points = [link.start_node.coordinates, *(link.vertices or []), link.end_node.coordinates]
            lines[name] = [(float(x), float(y)) for x, y in points]
        places = {n: tuple(map(float, node.coordinates)) for n, node in wn.nodes()}
        everything = [p for line in lines.values() for p in line] + list(places.values())
        xs, ys = [p[0] for p in everything], [p[1] for p in everything]
        spread_x, spread_y = max(xs) - min(xs), max(ys) - min(ys)
        margin = 34
        scale = min((width - 2 * margin) / (spread_x or 1e-9), (height - 2 * margin) / (spread_y or 1e-9))
        left = (width - spread_x * scale) / 2
        top = (height - spread_y * scale) / 2

        def place(point: tuple[float, float]) -> tuple[float, float]:
            return left + (point[0] - min(xs)) * scale, top + (max(ys) - point[1]) * scale

        biggest = max((r["new_dn_mm"] for r in self.pipes.values()), default=1.0) or 1.0
        plain = {OK: ("#2B6CB0", "#6CB2F0"), INFO: ("#2B6CB0", "#6CB2F0")}
        for name, line in lines.items():
            row = self.pipes.get(name)
            flat = [c for p in line for c in place(p)]
            if row is None:  # pump or valve
                item = canvas.create_line(*flat, fill=_pick(("#6B4FA0", "#B79CED")), width=3, dash=(5, 3))
                text = f"{t('legend_pump' if name in wn.pump_name_list else 'legend_valve', self.lang)} {name}"
            else:
                tone, state = view.pipe_state(row)
                color = _pick({**TONES, **plain}[tone])
                item = canvas.create_line(*flat, fill=color, width=1.5 + 5 * row["new_dn_mm"] / biggest, capstyle="round")
                speed = f"{row['peak_velocity_ms']:.2f} m/s"
                text = f"{name}: {row['pipe_spec']} \u00b7 {speed} \u00b7 {t(state, self.lang)}"
            self._explain(item, text)
        radius = 5 if len(self.nodes) < 300 else 2.5
        for name, point in places.items():
            x, y = place(point)
            row = self.nodes.get(name)
            if row is None:
                tank = name in wn.tank_name_list
                item = canvas.create_rectangle(x - 8, y - 8, x + 8, y + 8, fill=_pick(("#1F2328", "#E6E8EB")) if not tank else _pick(("#0E7C86", "#4FC3CE")), outline="")
                text = f"{t('legend_tank' if tank else 'legend_reservoir', self.lang)} {name}"
            else:
                tone, state = view.node_state(row)
                bad = tone == PROBLEM
                color = _pick(TONES[PROBLEM]) if bad else _pick(CARD)
                size = radius + (2 if bad else 0)
                item = canvas.create_oval(x - size, y - size, x + size, y + size, fill=color, outline=_pick(("#1F2328", "#C9D1D9")))
                low = row["min_pressure_m"]
                shown = f"{low:.1f} m" if low == low else t("no_water", self.lang)
                text = f"{name}: {shown} \u00b7 {t(state, self.lang)}"
            self._explain(item, text)
            if len(places) <= 60:
                canvas.create_text(x + 8, y - 9, text=name, anchor="w", fill=_pick(MUTED), font=("Segoe UI", 9))

    def _explain(self, item: int, text: str) -> None:
        shown = text.replace(".", ",") if self.lang == "fr" and " m" in text else text
        self.canvas.tag_bind(item, "<Enter>", lambda _e: self.info.configure(text=shown))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="EPANET Auto-Sizer window.")
    parser.add_argument("--input", "-i", default=None, help="EPANET .net or .inp file to open.")
    args = parser.parse_args(argv)
    ctk.set_appearance_mode("system")
    app = AutoSizerApp(args.input)
    app.mainloop()
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--probe":
        from engine.probe import run_probe

        raise SystemExit(run_probe(sys.argv[2:]))
    raise SystemExit(main())
