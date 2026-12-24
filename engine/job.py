"""A calculation that runs beside the interface, so the page stays usable and can stop it."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from catalogs.presets import PipeSpec
from engine import view
from engine.messages import INFO, Issue
from engine.project import Project, sized_inp, verify_sized
from engine.sizer import SizingCancelled, SizingConfig, SizingResult, auto_size_network


@dataclass
class SizingJob:
    project: Project
    catalogue: list[PipeSpec]
    config: SizingConfig
    phase: str = "start"
    result: SizingResult | None = None
    sized: bytes | None = None  # the network ready for EPANET, only when it was checked
    issues: list[Issue] = field(default_factory=list)  # why there is no result, or no file
    started: float = field(default_factory=time.monotonic)
    _stop: threading.Event = field(default_factory=threading.Event)
    _thread: threading.Thread | None = None

    def start(self) -> "SizingJob":
        self._thread = threading.Thread(target=self._work, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    @property
    def stopping(self) -> bool:
        return self._stop.is_set()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def wait(self, seconds: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(seconds)

    def _work(self) -> None:
        def progress(phase: str, _velocity: float, _pressure: float) -> None:
            self.phase = phase

        try:
            result = auto_size_network(
                self.project.wn, self.catalogue, self.config, inp=self.project.inp,
                on_progress=progress, should_stop=self._stop.is_set,
            )
            if result.reliable:
                content = sized_inp(self.project, result)
                issue = verify_sized(content, result)
                if issue is None:
                    self.sized = content
                else:
                    self.issues = [issue]
            self.result = result
        except SizingCancelled:
            self.issues = [Issue("stopped_nothing", INFO)]
        except BaseException as exc:  # the page must always learn that the work ended
            self.issues = view.explain(exc)
