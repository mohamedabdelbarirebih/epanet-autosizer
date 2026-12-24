"""Open a user's network, and save the sized result without touching anything else in their file."""

from __future__ import annotations

import os
import re
import shutil
import uuid
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import wntr

from engine.hydraulics import TOO_MANY_STEPS, EpanetError, EpanetSession, Series, workspace
from engine.messages import BLOCKER, INFO, PROBLEM, Issue, epanet_error_text
from engine.net_reader import net_bytes_to_inp_text
from engine.probe import ProbeResult, probe_network

if TYPE_CHECKING:
    from engine.sizer import SizingResult

_SWMM_SECTIONS = ("[SUBCATCHMENTS]", "[CONDUITS]", "[RAINGAGES]", "[OUTFALLS]")
_NEWLINE = re.compile(r"\r\n|\r|\n")


class ProjectError(Exception):
    """The file cannot be used. `issue` explains why and what to do, in both languages."""

    def __init__(self, issue: Issue) -> None:
        self.issue = issue
        super().__init__(issue.text("en"))


@dataclass
class Project:
    """A network file opened by the tool."""

    name: str
    inp: bytes  # the EPANET text everything is computed from
    wn: wntr.network.WaterNetworkModel
    path: Path | None = None
    encoding: str = "utf-8"
    was_net: bool = False
    baseline: Series | None = None  # the file as it is, before sizing
    issues: list[Issue] = field(default_factory=list)  # found while opening

    @property
    def stem(self) -> str:
        return Path(self.name).stem

    def default_save_name(self) -> str:
        stem = self.stem
        return f"{stem}.inp" if stem.endswith("_sized") else f"{stem}_sized.inp"


@dataclass
class SaveReport:
    """What was written, and the proof that it gives the same results as the calculation."""

    path: Path
    backup: Path | None
    verified: bool
    issue: Issue | None = None


# ----------------------------------------------------------------------
# Opening
# ----------------------------------------------------------------------
def _decode(raw: bytes) -> tuple[str, str]:
    """Return (text, encoding). EPANET for Windows writes ANSI; other programs write UTF-8."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16"), "utf-8"
    try:
        return raw.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace"), "cp1252"


def _parse_model(text: str) -> wntr.network.WaterNetworkModel:
    path = workspace() / f"model_{uuid.uuid4().hex[:8]}.inp"
    try:
        path.write_text(text, encoding="utf-8")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return wntr.network.WaterNetworkModel(str(path))
    finally:
        path.unlink(missing_ok=True)


def _first_cause(exc: BaseException) -> str:
    while exc.__cause__ is not None:
        exc = exc.__cause__
    return re.sub(r"\s+", " ", str(exc))[:200] or type(exc).__name__


def epanet_issue(code: int, details: list[str]) -> Issue:
    """Turn EPANET's refusal into an explanation that names the faulty line."""
    if TOO_MANY_STEPS in details:
        return Issue("epanet_timeout", BLOCKER)
    codes = [code] + [int(m) for d in details for m in re.findall(r"Error (\d+)", d)[:1]]
    if 223 in codes:
        return Issue("no_nodes", BLOCKER)
    if 224 in codes:
        return Issue("no_source", BLOCKER)
    if code == 110:
        return Issue("epanet_no_solution", BLOCKER, {"details": "; ".join(details[:1])})
    for detail in details:
        match = re.match(r"(?:Input )?Error (\d+):?\s*(.*?)(?:\s*>>\s*(.*))?$", detail)
        if match is None:
            continue
        number, message, line = int(match.group(1)), match.group(2), match.group(3)
        if number == 226:
            return Issue("pump_no_curve", BLOCKER, {"pump": message.split()[-1]})
        section = re.search(r"\[\w+\]", message)
        return Issue(
            "epanet_line_error_en_fr", BLOCKER,
            {
                "section": section.group(0) if section else "[...]",
                "what_en": epanet_error_text(number, "en"),
                "what_fr": epanet_error_text(number, "fr"),
                "line": re.sub(r"\s+", " ", line or message).strip(" ;:"),
            },
        )
    return Issue("epanet_refused", BLOCKER, {"code": code, "details": "; ".join(details[:2])})


def _probe_issue(probe: ProbeResult) -> Issue | None:
    if probe.status == "crashed":
        return Issue("epanet_crash", BLOCKER)
    if probe.status == "timeout":
        return Issue("epanet_timeout", BLOCKER)
    if probe.status == "error":
        return epanet_issue(probe.code, probe.details or [])
    return None


def load_project(path: str | Path) -> Project:
    """Open an EPANET .inp or .net file from disk."""
    file_path = Path(path)
    try:
        raw = file_path.read_bytes()
    except FileNotFoundError:
        raise ProjectError(Issue("file_missing", BLOCKER, {"name": file_path.name})) from None
    except OSError as exc:
        reason = exc.strerror or type(exc).__name__
        raise ProjectError(
            Issue("file_unreadable", BLOCKER, {"name": file_path.name, "reason": reason})
        ) from exc
    return open_network(raw, file_path.name, path=file_path.resolve())


def open_network(raw: bytes, name: str, *, path: Path | None = None) -> Project:
    """Open a network from its bytes (.inp text or .net binary, whatever the extension says)."""
    if not raw.strip(b"\0 \t\r\n"):
        raise ProjectError(Issue("file_empty", BLOCKER, {"name": name}))

    was_net = b"<EPANET2>" in raw[:32]
    issues: list[Issue] = []
    if was_net:
        try:
            text, encoding = net_bytes_to_inp_text(raw), "cp1252"
        except Exception as exc:
            raise ProjectError(Issue("file_net_damaged", BLOCKER)) from exc
        issues.append(Issue("net_quality_dropped", INFO))
    else:
        text, encoding = _decode(raw)
        if "\n" not in text:  # line ends of old Mac programs, which EPANET cannot read
            text = text.replace("\r", "\n")
    upper = text.upper()
    if any(section in upper for section in _SWMM_SECTIONS):
        raise ProjectError(Issue("file_swmm", BLOCKER, {"name": name}))
    if not re.search(r"^\s*\[(JUNC|PIPE|RESE|TANK)", upper, flags=re.MULTILINE):
        raise ProjectError(Issue("file_not_epanet", BLOCKER, {"name": name}))

    inp = text.encode(encoding, errors="replace")
    probe = probe_network(inp)
    problem = _probe_issue(probe)
    unsolvable = problem is not None and problem.code == "epanet_no_solution"
    if problem is not None and not unsolvable:
        raise ProjectError(problem)

    try:
        wn = _parse_model(text)
    except Exception as first:
        try:  # EPANET understood the file: ask it to rewrite it in its standard layout
            with EpanetSession(inp) as session:
                wn = _parse_model(_decode(session.normalized_inp())[0])
        except Exception:
            raise ProjectError(
                Issue("model_not_readable", BLOCKER, {"reason": _first_cause(first)})
            ) from first

    project = Project(name, inp, wn, path, encoding, was_net, issues=issues)
    if problem is not None:
        project.issues.insert(0, problem)
    else:
        try:
            with EpanetSession(inp) as session:
                project.baseline = session.run()
        except EpanetError as exc:
            project.issues.insert(0, epanet_issue(exc.code, exc.details))
    return project


def project_from_model(wn: wntr.network.WaterNetworkModel, name: str = "network.inp") -> Project:
    """Wrap a network built in Python (the sample, tests) as if it had been read from a file."""
    return Project(name, model_to_inp(wn), wn)


def model_to_inp(wn: wntr.network.WaterNetworkModel) -> bytes:
    """EPANET text of a WNTR model."""
    path = workspace() / f"model_{uuid.uuid4().hex[:8]}.inp"
    try:
        units = wn.options.hydraulic.inpfile_units
        wntr.network.write_inpfile(wn, str(path), units=units)
        return path.read_bytes()
    finally:
        path.unlink(missing_ok=True)


# ----------------------------------------------------------------------
# Saving
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class PipeChange:
    """New values of one pipe, in SI units."""

    diameter_m: float
    tag: str
    roughness: float | None = None  # H-W coefficient, or metres for D-W


def _replace_fields(line: str, values: dict[int, str]) -> str:
    """Replace whitespace-separated fields of a line, keeping its layout and comment."""
    body, mark, comment = line.partition(";")
    spans = [m.span() for m in re.finditer(r"\S+", body)]
    for position in sorted(values, reverse=True):
        if position < len(spans):
            start, end = spans[position]
            body = body[:start] + values[position] + body[end:]
    return body + mark + comment


def release_tank_reserve(inp: bytes) -> bytes:
    """The same network, whose tanks can be emptied to the bottom.

    EPANET's functions cannot do this safely: when they change a minimum volume, they count the
    altitude of the tank as water. Tanks with a volume curve keep the range their curve gives.
    """
    text = inp.decode("latin-1")  # reversible for any file: only ASCII numbers are touched
    out, section = [], ""
    for line in _NEWLINE.split(text):
        stripped = line.strip()
        if stripped.startswith("["):
            section = stripped.upper()
        elif section.startswith("[TANK") and stripped and not stripped.startswith(";"):
            fields = stripped.split(";", 1)[0].split()
            has_curve = len(fields) > 7 and fields[7] != "*"
            if len(fields) >= 6 and not has_curve:  # shorter lines are reservoirs or virtual tanks
                line = _replace_fields(line, {3: "0", 6: "0"})
        out.append(line)
    return "\n".join(out).encode("latin-1")


def apply_changes(inp: bytes, encoding: str, changes: dict[str, PipeChange]) -> bytes:
    """Return the user's file with only the sizes, roughness and tags of `changes` replaced."""
    with EpanetSession(inp) as session:
        us_units = session.flow_units in ("CFS", "GPM", "MGD", "IMGD", "AFD")
        darcy = session.headloss == "D-W"
    diameter_unit = 0.0254 if us_units else 1e-3
    roughness_unit = 0.3048e-3 if us_units else 1e-3

    text = inp.decode(encoding, errors="replace")
    newline = "\r\n" if "\r\n" in text else "\n"
    out: list[str] = []
    section = ""
    pending_tags = dict(changes)
    tag_end: int | None = None  # where new tag lines go
    for line in _NEWLINE.split(text):
        stripped = line.strip()
        if stripped.startswith("["):
            section = stripped.upper()
        elif stripped and not stripped.startswith(";"):
            fields = stripped.split(";", 1)[0].split()
            if section.startswith("[PIPE") and fields[0] in changes:
                change = changes[fields[0]]
                values = {4: f"{change.diameter_m / diameter_unit:.6g}"}
                if change.roughness is not None:
                    rough = change.roughness / roughness_unit if darcy else change.roughness
                    values[5] = f"{rough:.6g}"
                line = _replace_fields(line, values)
            elif section.startswith("[TAG") and len(fields) >= 2 and fields[0].upper() == "LINK":
                if fields[1] in changes:
                    line = f" LINK\t{fields[1]}\t{changes[fields[1]].tag}"
                    pending_tags.pop(fields[1], None)
        out.append(line)
        if section.startswith("[TAG") and stripped:
            tag_end = len(out)

    tag_lines = [f" LINK\t{pipe}\t{change.tag}" for pipe, change in pending_tags.items()]
    if tag_lines:
        if tag_end is None:
            tag_lines = ["[TAGS]", *tag_lines, ""]
            ends = [i for i, ln in enumerate(out) if ln.strip().upper().startswith("[END")]
            tag_end = ends[0] if ends else len(out)
            if not ends:
                tag_lines.insert(0, "")
        out[tag_end:tag_end] = tag_lines
    return newline.join(out).encode(encoding, errors="replace")


def next_backup_path(dest: Path) -> Path:
    """First unused backup name: `x.inp.bak` holds the original, then `.bak.1`, `.bak.2`..."""
    candidate = dest.with_name(dest.name + ".bak")
    number = 0
    while candidate.exists():
        number += 1
        candidate = dest.with_name(f"{dest.name}.bak.{number}")
    return candidate


def write_file(target: str | Path, data: bytes) -> Path | None:
    """Write safely: back up an existing file, and never leave a half-written one."""
    dest = Path(target)
    temporary = dest.with_name(f".{dest.name}.{uuid.uuid4().hex[:6]}.tmp")
    backup: Path | None = None
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_bytes(data)
        if dest.exists():
            backup = next_backup_path(dest)
            shutil.copy2(dest, backup)
        os.replace(temporary, dest)
    except OSError as exc:
        raise ProjectError(Issue("save_denied", PROBLEM, {"name": str(dest)})) from exc
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
    return backup


def sized_inp(project: Project, result: "SizingResult") -> bytes:
    """The user's file with the sizes found by the tool."""
    return apply_changes(project.inp, project.encoding, result.changes)


def verify_sized(content: bytes, result: "SizingResult") -> Issue | None:
    """Simulate a file ready to be used: an issue when it does not match the calculation."""
    difference = float("inf")
    try:
        with EpanetSession(content) as session:
            again = session.run()
        reference = result.series
        if again.head.shape == reference.head.shape:
            # Cut-off nodes have arbitrary heads, so they cannot be compared
            real = (np.abs(reference.pressure) < 1e4) | (np.abs(again.pressure) < 1e4)
            gaps = np.abs(again.head - reference.head)[real]
            difference = float(gaps.max()) if gaps.size else 0.0
    except (EpanetError, OSError):
        pass
    return None if difference < 0.05 else Issue("save_mismatch", BLOCKER, {"difference": min(difference, 9999.0)})


def save_result(project: Project, result: "SizingResult", target: str | Path) -> SaveReport:
    """Save the sized network, then simulate the saved file to prove it matches the calculation."""
    dest = Path(target)
    backup = write_file(dest, sized_inp(project, result))
    issue = verify_sized(dest.read_bytes(), result)
    return SaveReport(dest, backup, issue is None, issue)
