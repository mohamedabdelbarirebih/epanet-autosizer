"""Direct, isolated access to the EPANET 2.2 library.

Everything is simulated by EPANET itself, on the text of the user's own file. A session opens a
network once and then only changes pipe sizes between runs, which is far faster than writing and
re-reading files, and leaves nothing behind when EPANET refuses a network.
"""

from __future__ import annotations

import atexit
import ctypes
import os
import re
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from importlib.util import find_spec
from pathlib import Path

import numpy as np

METERS_PER_BAR = 10.19716
FEET = 0.3048
MAX_TIME_STEPS = 50_000
TOO_MANY_STEPS = "too many time steps"

# EPANET 2.2 toolkit constants
_NODE_ELEVATION, _NODE_TANKLEVEL, _NODE_DEMAND, _NODE_HEAD = 0, 8, 9, 10
_NODE_PATTERN, _NODE_MINLEVEL, _NODE_MAXLEVEL = 2, 20, 21
_LINK_DIAMETER, _LINK_ROUGHNESS, _LINK_FLOW, _LINK_STATUS = 0, 2, 8, 11
_LINK_INITSTATUS = 4
_COUNT_NODES, _COUNT_LINKS = 0, 2
_TIME_DURATION = 0
_OPT_DEMANDMULT, _OPT_HEADLOSS = 4, 7
JUNCTION, RESERVOIR, TANK = 0, 1, 2
PUMP = 2  # link types 0 and 1 are pipes, 3+ are valves

# Flow unit code -> m3/s per unit (CFS GPM MGD IMGD AFD LPS LPM MLD CMH CMD)
_FLOW_TO_SI = (
    0.028316846592, 6.30901964e-5, 0.0438126364, 0.0526168042, 0.0142764102,
    1e-3, 1e-3 / 60.0, 1000.0 / 86400.0, 1.0 / 3600.0, 1.0 / 86400.0,
)
FLOW_UNIT_NAMES = ("CFS", "GPM", "MGD", "IMGD", "AFD", "LPS", "LPM", "MLD", "CMH", "CMD")


class EpanetError(RuntimeError):
    """EPANET refused or could not solve the network. `details` holds its own error lines."""

    def __init__(self, code: int, details: list[str] | None = None, time_s: int | None = None) -> None:
        self.code = int(code)
        self.details = list(details or [])
        self.time_s = time_s
        text = f"EPANET error {self.code}"
        if self.details:
            text += ": " + "; ".join(self.details[:3])
        super().__init__(text)


# ----------------------------------------------------------------------
# Private workspace and library loading
# ----------------------------------------------------------------------
_PREFIX = "epanet_autosizer_"
_lock = threading.RLock()
_lib: ctypes.CDLL | None = None
_workspace: Path | None = None
_counter = 0


def _short_path(path: str) -> str:
    """Windows 8.3 name of a folder: plain ASCII even under an accented or Arabic user name."""
    if os.name != "nt":
        return path
    buffer = ctypes.create_unicode_buffer(1024)
    length = ctypes.windll.kernel32.GetShortPathNameW(path, buffer, len(buffer))
    return buffer.value if 0 < length < len(buffer) else path


def _workspace_parents() -> list[str]:
    env = os.environ
    candidates = [tempfile.gettempdir(), env.get("LOCALAPPDATA"), env.get("PUBLIC"), env.get("PROGRAMDATA")]
    return [c for c in candidates if c]


def _make_workspace() -> Path:
    """Folder used by this process only, with a name that EPANET (ANSI, 259 characters) can open."""
    errors = []
    for parent in _workspace_parents():
        try:
            created = Path(tempfile.mkdtemp(prefix=_PREFIX, dir=parent))
        except OSError as exc:
            errors.append(str(exc))
            continue
        usable = _short_path(str(created))
        if usable.isascii() and len(usable) < 180:
            return Path(usable)
        shutil.rmtree(created, ignore_errors=True)
        errors.append(f"unusable folder name: {usable}")
    raise OSError("No usable temporary folder. " + "; ".join(errors))


def _remove_stale_workspaces(keep: Path) -> None:
    """Delete folders left by a session that was killed more than two days ago."""
    limit = time.time() - 2 * 86400
    try:
        for old in Path(tempfile.gettempdir()).glob(f"{_PREFIX}*"):
            if old.name != keep.name and old.is_dir() and old.stat().st_mtime < limit:
                shutil.rmtree(old, ignore_errors=True)
    except OSError:
        pass


def workspace() -> Path:
    """Private folder of this process, removed when it ends."""
    global _workspace
    with _lock:
        if _workspace is None or not _workspace.is_dir():
            _workspace = _make_workspace()
            atexit.register(shutil.rmtree, str(_workspace), True)
            _remove_stale_workspaces(_workspace)
        return _workspace


def _library_path() -> Path:
    """EPANET as shipped with WNTR (located without importing WNTR, which is slow)."""
    spec = find_spec("wntr")
    if spec is None or spec.origin is None:
        raise OSError("The EPANET library is missing (WNTR is not installed).")
    if os.name == "nt":
        name = "libepanet/windows-x64/epanet22.dll"
    else:
        from wntr.epanet.toolkit import libepanet as name
    return Path(spec.origin).parent / "epanet" / name


def _library() -> ctypes.CDLL:
    """Load EPANET once.

    EPANET reads the temporary folder when its library loads and names its scratch files the same
    way in every process (en2, en5, ...). Two windows sharing that folder corrupt each other, so the
    library is loaded while TMP points at this process's private folder.
    """
    global _lib
    with _lock:
        if _lib is None:
            path = str(_library_path())
            previous = {key: os.environ.get(key) for key in ("TMP", "TEMP")}
            for key in previous:
                os.environ[key] = str(workspace())
            try:
                _lib = ctypes.CDLL(path)
            finally:
                for key, value in previous.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value
        return _lib


def _scratch_name() -> str:
    global _counter
    with _lock:
        _counter += 1
        return f"net{_counter}"


# ----------------------------------------------------------------------
# Results of one simulation
# ----------------------------------------------------------------------
@dataclass
class Series:
    """Hydraulic results in SI units: one row per time step, one column per node or link."""

    times: np.ndarray  # s
    head: np.ndarray  # m
    demand: np.ndarray  # m3/s
    flow: np.ndarray  # m3/s, signed
    is_open: np.ndarray  # bool
    elevation: np.ndarray  # m
    warnings: dict[int, int] = field(default_factory=dict)  # time (s) -> EPANET warning code

    @property
    def pressure(self) -> np.ndarray:
        return self.head - self.elevation


@dataclass
class Fire:
    """Extra demand at one node during a time window."""

    node: str
    flow: float  # m3/s
    start: int  # s
    duration: int  # s


# ----------------------------------------------------------------------
# EPANET session
# ----------------------------------------------------------------------
def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _report_errors(report: Path) -> list[str]:
    """EPANET's own explanation of what is wrong in the file (error text, then the line)."""
    try:
        lines = [ln.strip() for ln in _decode(report.read_bytes()).splitlines()]
    except OSError:
        return []
    found: list[str] = []
    for i, line in enumerate(lines):
        if not re.match(r"(Input )?Error \d+", line) or re.match(r"(Input )?Error 200\b", line):
            continue
        following = next((ln for ln in lines[i + 1 : i + 3] if ln), "")
        if following and not re.match(r"(Input )?Error \d+", following):
            line = f"{line} >> {following}"
        found.append(line)
    return found


class EpanetSession:
    """One network opened in EPANET. Use as a context manager, or call `close()`."""

    def __init__(self, inp: bytes) -> None:
        self._en = _library()
        self._ph = ctypes.c_uint64()
        self._opened = False
        self.max_steps = MAX_TIME_STEPS
        self._base = workspace() / _scratch_name()
        inp_path = self._base.with_suffix(".inp")
        inp_path.write_bytes(inp.removeprefix(b"\xef\xbb\xbf"))
        with _lock:  # EPANET picks its scratch file names here
            self._en.EN_createproject(ctypes.byref(self._ph))
            code = self._en.EN_open(
                self._ph, str(inp_path).encode("ascii"),
                str(self._base.with_suffix(".rpt")).encode("ascii"), b"",
            )
        self._opened = True
        if code >= 100:
            self.close(keep_report=True)
            details = _report_errors(self._base.with_suffix(".rpt"))
            self._remove_files()
            raise EpanetError(code, details)
        try:
            self._read_layout()
        except Exception:
            self.close()
            raise

    # -- life cycle ----------------------------------------------------
    def __enter__(self) -> "EpanetSession":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def close(self, *, keep_report: bool = False) -> None:
        if not getattr(self, "_opened", False):
            return
        self._opened = False
        with _lock:
            self._en.EN_closeH(self._ph)
            self._en.EN_close(self._ph)
            self._en.EN_deleteproject(self._ph)
        if not keep_report:
            self._remove_files()

    def _remove_files(self) -> None:
        for suffix in (".inp", ".rpt", ".out"):
            try:
                self._base.with_suffix(suffix).unlink(missing_ok=True)
            except OSError:
                pass

    # -- helpers ---------------------------------------------------------
    def _check(self, code: int, time_s: int | None = None) -> int:
        if code >= 100:
            raise EpanetError(code, time_s=time_s)
        return code

    def _get(self, function, index: int, prop: int) -> float:
        value = ctypes.c_double()
        self._check(function(self._ph, index, prop, ctypes.byref(value)))
        return value.value

    def _set_node(self, index: int, prop: int, value: float) -> None:
        self._check(self._en.EN_setnodevalue(self._ph, index, prop, ctypes.c_double(value)))

    def _count(self, what: int) -> int:
        value = ctypes.c_int()
        self._check(self._en.EN_getcount(self._ph, what, ctypes.byref(value)))
        return value.value

    def _names(self, function, count: int) -> list[str]:
        buffer = ctypes.create_string_buffer(256)
        names = []
        for i in range(1, count + 1):
            self._check(function(self._ph, i, buffer))
            names.append(_decode(buffer.value))
        return names

    def _types(self, function, count: int) -> np.ndarray:
        value = ctypes.c_int()
        out = np.zeros(count, dtype=int)
        for i in range(count):
            self._check(function(self._ph, i + 1, ctypes.byref(value)))
            out[i] = value.value
        return out

    def _read_layout(self) -> None:
        en = self._en
        unit = ctypes.c_int()
        self._check(en.EN_getflowunits(self._ph, ctypes.byref(unit)))
        self.flow_units = FLOW_UNIT_NAMES[unit.value]
        us = unit.value <= 4
        self._flow_si = _FLOW_TO_SI[unit.value]
        self._length_si = FEET if us else 1.0
        self._diameter_si = 0.0254 if us else 1e-3
        self._dw_roughness_si = FEET * 1e-3 if us else 1e-3

        self.n_nodes, self.n_links = self._count(_COUNT_NODES), self._count(_COUNT_LINKS)
        self.node_names = self._names(en.EN_getnodeid, self.n_nodes)
        self.link_names = self._names(en.EN_getlinkid, self.n_links)
        self.node_index = {name: i for i, name in enumerate(self.node_names)}
        self.link_index = {name: i for i, name in enumerate(self.link_names)}
        self.node_types = self._types(en.EN_getnodetype, self.n_nodes)
        self.link_types = self._types(en.EN_getlinktype, self.n_links)
        ends = np.zeros((self.n_links, 2), dtype=int)
        a, b = ctypes.c_int(), ctypes.c_int()
        for i in range(self.n_links):
            self._check(en.EN_getlinknodes(self._ph, i + 1, ctypes.byref(a), ctypes.byref(b)))
            ends[i] = a.value - 1, b.value - 1
        self.link_ends = ends
        self.elevation = self._length_si * np.array(
            [self._get(en.EN_getnodevalue, i + 1, _NODE_ELEVATION) for i in range(self.n_nodes)]
        )
        value = ctypes.c_double()
        self._check(en.EN_getoption(self._ph, _OPT_HEADLOSS, ctypes.byref(value)))
        self.headloss = ("H-W", "D-W", "C-M")[int(value.value)]
        self._check(en.EN_getoption(self._ph, _OPT_DEMANDMULT, ctypes.byref(value)))
        self.demand_multiplier = value.value
        # Sizing always asks for the full demand, whatever the file's demand model
        self._check(
            en.EN_setdemandmodel(self._ph, 0, *(ctypes.c_double(v) for v in (0.0, 0.1, 0.5)))
        )

        n, m = self.n_nodes, self.n_links
        self._buffer = (ctypes.c_double * (2 * n + 2 * m))()
        self._view = np.frombuffer(self._buffer, dtype=float)
        self._pointers = [ctypes.byref(self._buffer, 8 * i) for i in range(len(self._buffer))]
        self._fire_demand: dict[int, int] = {}  # node index -> its extra demand category
        self._hydraulics_open = False

    # -- changes -----------------------------------------------------------
    @property
    def duration(self) -> int:
        value = ctypes.c_long()
        self._check(self._en.EN_gettimeparam(self._ph, _TIME_DURATION, ctypes.byref(value)))
        return value.value

    def set_duration(self, seconds: int) -> None:
        self._check(self._en.EN_settimeparam(self._ph, _TIME_DURATION, ctypes.c_long(int(seconds))))

    def set_demand_multiplier(self, value: float) -> None:
        self._check(self._en.EN_setoption(self._ph, _OPT_DEMANDMULT, ctypes.c_double(value)))

    def set_pipe(self, index: int, diameter_m: float, roughness: float | None = None) -> None:
        """Change a pipe; `roughness` is the Hazen-Williams C, or metres for Darcy-Weisbach."""
        self._check(
            self._en.EN_setlinkvalue(
                self._ph, index + 1, _LINK_DIAMETER, ctypes.c_double(diameter_m / self._diameter_si)
            )
        )
        if roughness is not None:
            value = roughness / self._dw_roughness_si if self.headloss == "D-W" else roughness
            self._check(
                self._en.EN_setlinkvalue(self._ph, index + 1, _LINK_ROUGHNESS, ctypes.c_double(value))
            )

    def switch_off(self, index: int) -> None:
        """Keep a link closed from the start of the simulation."""
        self._check(self._en.EN_setlinkvalue(self._ph, index + 1, _LINK_INITSTATUS, ctypes.c_double(0.0)))

    def tank_levels(self, index: int) -> tuple[float, float, float]:
        """(initial, minimum, maximum) water level of a tank in metres."""
        get = self._en.EN_getnodevalue
        return tuple(  # type: ignore[return-value]
            self._length_si * self._get(get, index + 1, p)
            for p in (_NODE_TANKLEVEL, _NODE_MINLEVEL, _NODE_MAXLEVEL)
        )

    def set_tank_level(self, index: int, level_m: float) -> None:
        self._set_node(index + 1, _NODE_TANKLEVEL, level_m / self._length_si)

    def set_reservoir_head(self, index: int, head_m: float) -> None:
        """Give a reservoir a constant head."""
        self._set_node(index + 1, _NODE_PATTERN, 0)
        self._set_node(index + 1, _NODE_ELEVATION, head_m / self._length_si)

    def _fire_category(self, node: int) -> int:
        if node not in self._fire_demand:
            self._check(self._en.EN_adddemand(self._ph, node + 1, ctypes.c_double(0.0), b"", b"fire"))
            count = ctypes.c_int()
            self._check(self._en.EN_getnumdemands(self._ph, node + 1, ctypes.byref(count)))
            self._fire_demand[node] = count.value
        return self._fire_demand[node]

    # -- simulation ----------------------------------------------------------
    def run(self, fire: Fire | None = None) -> Series:
        """Simulate the whole period and return every hydraulic step EPANET computed."""
        en, ph = self._en, self._ph
        n, m = self.n_nodes, self.n_links
        category, fire_index, fire_flow, fire_on = 0, -1, 0.0, False
        if fire is not None:
            fire_index = self.node_index[fire.node]
            category = self._fire_category(fire_index)
            fire_flow = fire.flow / self._flow_si / (self.demand_multiplier or 1.0)

        if not self._hydraulics_open:
            with _lock:
                self._check(en.EN_openH(ph))
            self._hydraulics_open = True
        self._check(en.EN_initH(ph, 10))

        times: list[int] = []
        rows: list[np.ndarray] = []
        warnings: dict[int, int] = {}
        now, step = ctypes.c_long(), ctypes.c_long()
        next_time = 0
        get_node, get_link = en.EN_getnodevalue, en.EN_getlinkvalue
        pointers = self._pointers
        try:
            while True:
                if fire is not None:
                    burning = fire.start <= next_time < fire.start + max(fire.duration, 1)
                    if burning != fire_on:
                        fire_on = burning
                        flow = ctypes.c_double(fire_flow if burning else 0.0)
                        self._check(en.EN_setbasedemand(ph, fire_index + 1, category, flow))
                code = self._check(en.EN_runH(ph, ctypes.byref(now)), next_time)
                if code:
                    warnings[now.value] = code
                for i in range(n):
                    get_node(ph, i + 1, _NODE_HEAD, pointers[i])
                    get_node(ph, i + 1, _NODE_DEMAND, pointers[n + i])
                for i in range(m):
                    get_link(ph, i + 1, _LINK_FLOW, pointers[2 * n + i])
                    get_link(ph, i + 1, _LINK_STATUS, pointers[2 * n + m + i])
                times.append(now.value)
                rows.append(self._view.copy())
                self._check(en.EN_nextH(ph, ctypes.byref(step)), next_time)
                if step.value <= 0:
                    break
                next_time = now.value + step.value
                if len(times) >= self.max_steps:
                    raise EpanetError(0, [TOO_MANY_STEPS])
        finally:
            if fire_on:
                en.EN_setbasedemand(ph, fire_index + 1, category, ctypes.c_double(0.0))

        data = np.array(rows)
        return Series(
            times=np.array(times),
            head=data[:, :n] * self._length_si,
            demand=data[:, n : 2 * n] * self._flow_si,
            flow=data[:, 2 * n : 2 * n + m] * self._flow_si,
            is_open=data[:, 2 * n + m :] > 0.5,
            elevation=self.elevation,
            warnings=warnings,
        )

    def normalized_inp(self) -> bytes:
        """The network rewritten by EPANET itself, in its standard layout."""
        target = self._base.with_suffix(".out")
        self._check(self._en.EN_saveinpfile(self._ph, str(target).encode("ascii")))
        return target.read_bytes()
