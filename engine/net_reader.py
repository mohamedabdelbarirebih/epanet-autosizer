"""Native pure-Python reader for EPANET 2.0 / 2.2 binary project files (.net).

Implements Delphi TReader stream decoding matching USEPA EPANET2.2's
`Ufileio.pas` (`ReadNetFile`) and converts the parsed network directly into
standard EPANET `.inp` text so WNTR / EPANET 2.2 can simulate and size it.
"""

from __future__ import annotations

import math
import struct
from pathlib import Path


# Delphi System.Classes.TValueType tags
_VA_NULL = 0
_VA_LIST = 1
_VA_INT8 = 2
_VA_INT16 = 3
_VA_INT32 = 4
_VA_EXTENDED = 5
_VA_STRING = 6
_VA_IDENT = 7
_VA_FALSE = 8
_VA_TRUE = 9
_VA_LSTRING = 12
_VA_DOUBLE = 15
_VA_SINGLE = 16
_VA_WSTRING = 18
_VA_INT64 = 19
_VA_UTF8STRING = 20

_VERSION_MIN = 20000
_VERSION_MAX = 20300


class _DelphiReader:
    """Minimal Delphi TReader binary stream decoder."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pos = 0
        self._len = len(data)

    def _read_bytes(self, n: int) -> bytes:
        if self._pos + n > self._len:
            raise ValueError("Unexpected end of .net file while decoding Delphi stream.")
        chunk = self._data[self._pos : self._pos + n]
        self._pos += n
        return chunk

    def _peek_byte(self) -> int:
        if self._pos >= self._len:
            raise ValueError("Unexpected end of .net file.")
        return self._data[self._pos]

    def _read_tag(self) -> int:
        return self._read_bytes(1)[0]

    def read_integer(self) -> int:
        tag = self._read_tag()
        if tag == _VA_INT8:
            return struct.unpack("<b", self._read_bytes(1))[0]
        if tag == _VA_INT16:
            return struct.unpack("<h", self._read_bytes(2))[0]
        if tag == _VA_INT32:
            return struct.unpack("<i", self._read_bytes(4))[0]
        if tag == _VA_INT64:
            return struct.unpack("<q", self._read_bytes(8))[0]
        raise ValueError(f"Expected integer tag in .net stream, got tag={tag}")

    def read_boolean(self) -> bool:
        tag = self._read_tag()
        if tag == _VA_TRUE:
            return True
        if tag == _VA_FALSE:
            return False
        raise ValueError(f"Expected boolean tag in .net stream, got tag={tag}")

    def read_float(self) -> float:
        tag = self._read_tag()
        if tag == _VA_EXTENDED:
            raw = self._read_bytes(10)
            mantissa = struct.unpack("<Q", raw[:8])[0]
            se = struct.unpack("<H", raw[8:10])[0]
            sign = -1.0 if (se & 0x8000) else 1.0
            exp = se & 0x7FFF
            if exp == 0 and mantissa == 0:
                return 0.0
            if exp == 0x7FFF:
                return math.nan if (mantissa & 0x7FFFFFFFFFFFFFFF) else sign * math.inf
            return sign * math.ldexp(float(mantissa), exp - 16383 - 63)
        if tag == _VA_DOUBLE:
            return float(struct.unpack("<d", self._read_bytes(8))[0])
        if tag == _VA_SINGLE:
            return float(struct.unpack("<f", self._read_bytes(4))[0])
        if tag == _VA_INT8:
            return float(struct.unpack("<b", self._read_bytes(1))[0])
        if tag == _VA_INT16:
            return float(struct.unpack("<h", self._read_bytes(2))[0])
        if tag == _VA_INT32:
            return float(struct.unpack("<i", self._read_bytes(4))[0])
        if tag == _VA_INT64:
            return float(struct.unpack("<q", self._read_bytes(8))[0])
        raise ValueError(f"Expected float tag in .net stream, got tag={tag}")

    def read_string(self) -> str:
        tag = self._read_tag()
        if tag in (_VA_STRING, _VA_IDENT):
            length = self._read_bytes(1)[0]
            return self._read_bytes(length).decode("cp1252", errors="replace")
        if tag == _VA_LSTRING:
            length = struct.unpack("<I", self._read_bytes(4))[0]
            return self._read_bytes(length).decode("cp1252", errors="replace")
        if tag == _VA_UTF8STRING:
            length = struct.unpack("<I", self._read_bytes(4))[0]
            return self._read_bytes(length).decode("utf-8", errors="replace")
        if tag == _VA_WSTRING:
            count = struct.unpack("<I", self._read_bytes(4))[0]
            return self._read_bytes(count * 2).decode("utf-16-le", errors="replace")
        raise ValueError(f"Expected string tag in .net stream, got tag={tag}")

    def read_list(self) -> list[str]:
        tag = self._read_tag()
        if tag != _VA_LIST:
            raise ValueError(f"Expected vaList tag (1) in .net stream, got tag={tag}")
        items: list[str] = []
        while self._peek_byte() != _VA_NULL:
            items.append(self.read_string())
        self._read_tag()  # consume vaNull
        return items

    def read_array(self) -> list[str]:
        n = self.read_integer()
        return [self.read_string() for _ in range(n)]

    def read_vertices(self) -> list[tuple[float, float]]:
        n = self.read_integer()
        return [(self.read_float(), self.read_float()) for _ in range(n)]


def _get(arr: list[str], idx: int, default: str = "") -> str:
    if 0 <= idx < len(arr):
        val = arr[idx].strip()
        return val if val else default
    return default


def net_bytes_to_inp_text(data: bytes) -> str:
    """Parse EPANET 2.0 / 2.2 .net binary bytes and return standard EPANET .inp text."""
    reader = _DelphiReader(data)

    marker = reader.read_string().strip()
    if marker != "<EPANET2>":
        raise ValueError(
            f"Not a valid EPANET 2 .net file (expected '<EPANET2>' header, got {marker!r})."
        )

    version = reader.read_integer()
    if not (_VERSION_MIN <= version <= _VERSION_MAX):
        raise ValueError(f"Unsupported EPANET .net version ID: {version}")

    # 10 component counts (JUNCS=0 .. CNTRLS=9)
    for _ in range(10):
        reader.read_integer()

    title = reader.read_string()
    notes = reader.read_list()
    options = reader.read_array()
    _auto_length = reader.read_boolean()

    # Patterns
    patterns: list[tuple[str, str, list[str]]] = []
    for _ in range(reader.read_integer()):
        pid = reader.read_string()
        comment = reader.read_string()
        mults = reader.read_list()
        patterns.append((pid, comment, mults))

    # Curves
    curves: list[tuple[str, str, str, list[str], list[str]]] = []
    for _ in range(reader.read_integer()):
        cid = reader.read_string()
        comment = reader.read_string()
        ctype = reader.read_string()
        xdata = reader.read_list()
        ydata = reader.read_list()
        curves.append((cid, comment, ctype, xdata, ydata))

    # Junctions
    junctions: list[tuple[str, float, float, list[str], list[str]]] = []
    for _ in range(reader.read_integer()):
        jid = reader.read_string()
        x = reader.read_float()
        y = reader.read_float()
        jdata = reader.read_array()
        demands = reader.read_list()
        junctions.append((jid, x, y, jdata, demands))

    # Reservoirs
    reservoirs: list[tuple[str, float, float, list[str]]] = []
    for _ in range(reader.read_integer()):
        rid = reader.read_string()
        x = reader.read_float()
        y = reader.read_float()
        rdata = reader.read_array()
        reservoirs.append((rid, x, y, rdata))

    # Tanks
    tanks: list[tuple[str, float, float, list[str]]] = []
    for _ in range(reader.read_integer()):
        tid = reader.read_string()
        x = reader.read_float()
        y = reader.read_float()
        tdata = reader.read_array()
        tanks.append((tid, x, y, tdata))

    # Pipes, Pumps, Valves
    def _read_links() -> list[tuple[str, str, str, list[tuple[float, float]], list[str]]]:
        items = []
        for _ in range(reader.read_integer()):
            lid = reader.read_string()
            n1 = reader.read_string()
            n2 = reader.read_string()
            verts = reader.read_vertices()
            ldata = reader.read_array()
            items.append((lid, n1, n2, verts, ldata))
        return items

    pipes = _read_links()
    pumps = _read_links()
    valves = _read_links()

    simple_controls = reader.read_list()
    rule_controls = reader.read_list()

    # ------------------------------------------------------------------
    # Emit standard EPANET 2.2 .inp text
    # ------------------------------------------------------------------
    out: list[str] = []

    out.append("[TITLE]")
    if title.strip():
        out.append(title.strip())
    for line in notes:
        if line.strip():
            out.append(line.strip())

    # [JUNCTIONS]
    out.append("\n[JUNCTIONS]")
    for jid, _, _, jdata, _ in junctions:
        elev = _get(jdata, 2, "0")
        demand = _get(jdata, 3, "0")
        pat = _get(jdata, 4, "")
        comment = _get(jdata, 0, "")
        line = f" {jid}\t{elev}\t{demand}"
        if pat:
            line += f"\t{pat}"
        if comment:
            line += f"\t;{comment}"
        out.append(line)

    # [RESERVOIRS]
    out.append("\n[RESERVOIRS]")
    for rid, _, _, rdata in reservoirs:
        head = _get(rdata, 2, "0")
        pat = _get(rdata, 3, "")
        comment = _get(rdata, 0, "")
        line = f" {rid}\t{head}"
        if pat:
            line += f"\t{pat}"
        if comment:
            line += f"\t;{comment}"
        out.append(line)

    # [TANKS]
    out.append("\n[TANKS]")
    for tid, _, _, tdata in tanks:
        elev = _get(tdata, 2, "0")
        init_lvl = _get(tdata, 3, "0")
        min_lvl = _get(tdata, 4, "0")
        max_lvl = _get(tdata, 5, "0")
        diam = _get(tdata, 6, "0")
        min_vol = _get(tdata, 7, "0")
        vcurve = _get(tdata, 8, "*")
        overflow = _get(tdata, 16, "")
        line = f" {tid}\t{elev}\t{init_lvl}\t{min_lvl}\t{max_lvl}\t{diam}\t{min_vol}\t{vcurve}"
        if overflow.upper() in ("YES", "NO"):
            line += f"\t{overflow}"
        out.append(line)

    # [PIPES]
    out.append("\n[PIPES]")
    for pid, n1, n2, _, ldata in pipes:
        length = _get(ldata, 2, "100")
        diam = _get(ldata, 3, "100")
        rough = _get(ldata, 4, "100")
        mloss = _get(ldata, 5, "0")
        status = _get(ldata, 6, "Open")
        out.append(f" {pid}\t{n1}\t{n2}\t{length}\t{diam}\t{rough}\t{mloss}\t{status}")

    # [PUMPS]
    if pumps:
        out.append("\n[PUMPS]")
        for pid, n1, n2, _, ldata in pumps:
            params: list[str] = []
            hcurve = _get(ldata, 2, "")
            hp = _get(ldata, 3, "")
            speed = _get(ldata, 4, "")
            pat = _get(ldata, 5, "")
            if hcurve:
                params.append(f"HEAD {hcurve}")
            if hp:
                params.append(f"POWER {hp}")
            if speed:
                params.append(f"SPEED {speed}")
            if pat:
                params.append(f"PATTERN {pat}")
            out.append(f" {pid}\t{n1}\t{n2}\t{' '.join(params)}")

    # [VALVES]
    if valves:
        out.append("\n[VALVES]")
        for vid, n1, n2, _, ldata in valves:
            diam = _get(ldata, 2, "100")
            vtype = _get(ldata, 3, "PRV")
            setting = _get(ldata, 4, "0")
            mloss = _get(ldata, 5, "0")
            out.append(f" {vid}\t{n1}\t{n2}\t{diam}\t{vtype}\t{setting}\t{mloss}")

    # [TAGS]
    tag_lines: list[str] = []
    for jid, _, _, jdata, _ in junctions:
        t = _get(jdata, 1, "")
        if t:
            tag_lines.append(f" NODE\t{jid}\t{t}")
    for rid, _, _, rdata in reservoirs:
        t = _get(rdata, 1, "")
        if t:
            tag_lines.append(f" NODE\t{rid}\t{t}")
    for tid, _, _, tdata in tanks:
        t = _get(tdata, 1, "")
        if t:
            tag_lines.append(f" NODE\t{tid}\t{t}")
    for lid, _, _, _, ldata in pipes + pumps + valves:
        t = _get(ldata, 1, "")
        if t:
            tag_lines.append(f" LINK\t{lid}\t{t}")
    if tag_lines:
        out.append("\n[TAGS]")
        out.extend(tag_lines)

    # [DEMANDS] (multi-category demands)
    demand_lines: list[str] = []
    for jid, _, _, _, demands in junctions:
        if len(demands) > 1:
            for d_entry in demands:
                parts = d_entry.split("\x13")
                base = parts[0].strip() if len(parts) > 0 else "0"
                pat = parts[1].strip() if len(parts) > 1 else ""
                cat = parts[2].strip() if len(parts) > 2 else ""
                line = f" {jid}\t{base}"
                if pat:
                    line += f"\t{pat}"
                if cat:
                    line += f"\t;{cat}"
                demand_lines.append(line)
    if demand_lines:
        out.append("\n[DEMANDS]")
        out.extend(demand_lines)

    # [STATUS] for pumps / valves with non-default status
    status_lines: list[str] = []
    for pid, _, _, _, ldata in pumps:
        st = _get(ldata, 6, "")
        if st and st.upper() != "OPEN":
            status_lines.append(f" {pid}\t{st}")
    for vid, _, _, _, ldata in valves:
        st = _get(ldata, 6, "")
        if st and st.upper() not in ("", "NONE"):
            status_lines.append(f" {vid}\t{st}")
    if status_lines:
        out.append("\n[STATUS]")
        out.extend(status_lines)

    # [PATTERNS]
    if patterns:
        out.append("\n[PATTERNS]")
        for pid, comment, mults in patterns:
            if comment.strip():
                out.append(f";{comment.strip()}")
            for i in range(0, len(mults), 6):
                chunk = "\t".join(m.strip() for m in mults[i : i + 6] if m.strip())
                if chunk:
                    out.append(f" {pid}\t{chunk}")

    # [CURVES]
    if curves:
        out.append("\n[CURVES]")
        for cid, comment, ctype, xdata, ydata in curves:
            header = f";{ctype}: {comment}".strip(": ")
            if header:
                out.append(header)
            for xv, yv in zip(xdata, ydata):
                if xv.strip() and yv.strip():
                    out.append(f" {cid}\t{xv.strip()}\t{yv.strip()}")

    # [CONTROLS] & [RULES]
    if simple_controls:
        out.append("\n[CONTROLS]")
        for line in simple_controls:
            if line.strip():
                out.append(f" {line.strip()}")

    if rule_controls:
        out.append("\n[RULES]")
        for line in rule_controls:
            if line.strip():
                out.append(f" {line.strip()}")

    # [EMITTERS]
    emitter_lines = []
    for jid, _, _, jdata, _ in junctions:
        em = _get(jdata, 6, "")
        if em:
            emitter_lines.append(f" {jid}\t{em}")
    if emitter_lines:
        out.append("\n[EMITTERS]")
        out.extend(emitter_lines)

    # [TIMES]
    out.append("\n[TIMES]")
    time_fields = [
        ("Duration", 23, "0:00"),
        ("Hydraulic Timestep", 24, "1:00"),
        ("Quality Timestep", 25, "0:05"),
        ("Pattern Timestep", 26, "1:00"),
        ("Pattern Start", 27, "0:00"),
        ("Report Timestep", 28, "1:00"),
        ("Report Start", 29, "0:00"),
        ("Start ClockTime", 30, "12 am"),
        ("Statistic", 31, "None"),
    ]
    for label, idx, default in time_fields:
        val = _get(options, idx, default)
        if val:
            out.append(f" {label}\t{val}")

    # [OPTIONS]
    out.append("\n[OPTIONS]")
    opt_fields = [
        ("Units", 0, "LPS"),
        ("Headloss", 1, "H-W"),
        ("Specific Gravity", 2, "1.0"),
        ("Viscosity", 3, "1.0"),
        ("Trials", 4, "40"),
        ("Accuracy", 5, "0.001"),
        ("CHECKFREQ", 36, "2"),
        ("MAXCHECK", 37, "10"),
        ("DAMPLIMIT", 38, "0"),
        ("Unbalanced", 6, "Continue 10"),
        ("Pattern", 7, "1"),
        ("Demand Multiplier", 8, "1.0"),
        ("Emitter Exponent", 9, "0.5"),
        ("Diffusivity", 13, "1.0"),
        ("Tolerance", 15, "0.01"),
    ]
    for label, idx, default in opt_fields:
        val = _get(options, idx, default)
        if val:
            out.append(f" {label}\t{val}")
    quality = _get(options, 11, "None")
    if quality.lower() == "trace":
        node = _get(options, 14, "")
        quality = f"Trace\t{node}" if node else "None"
    elif quality.lower() not in ("none", "age"):
        quality = f"{quality}\t{_get(options, 12, 'mg/L')}"
    out.append(f" Quality\t{quality}")
    if _get(options, 41, "DDA").upper() == "PDA":
        out.append(" Demand Model\tPDA")
        out.append(f" Minimum Pressure\t{_get(options, 42, '0')}")
        out.append(f" Required Pressure\t{_get(options, 43, '0.1')}")
        out.append(f" Pressure Exponent\t{_get(options, 44, '0.5')}")

    # [COORDINATES]
    out.append("\n[COORDINATES]")
    for jid, x, y, _, _ in junctions:
        out.append(f" {jid}\t{x:.10g}\t{y:.10g}")
    for rid, x, y, _ in reservoirs:
        out.append(f" {rid}\t{x:.10g}\t{y:.10g}")
    for tid, x, y, _ in tanks:
        out.append(f" {tid}\t{x:.10g}\t{y:.10g}")

    # [VERTICES]
    vert_lines: list[str] = []
    for lid, _, _, verts, _ in pipes + pumps + valves:
        for vx, vy in verts:
            vert_lines.append(f" {lid}\t{vx:.10g}\t{vy:.10g}")
    if vert_lines:
        out.append("\n[VERTICES]")
        out.extend(vert_lines)

    out.append("\n[END]\n")
    return "\n".join(out)


def convert_net_file_to_inp(net_path: str | Path, inp_path: str | Path) -> Path:
    """Convert an EPANET .net file on disk to an EPANET .inp file."""
    data = Path(net_path).read_bytes()
    inp_text = net_bytes_to_inp_text(data)
    out = Path(inp_path)
    out.write_text(inp_text, encoding="utf-8")
    return out
