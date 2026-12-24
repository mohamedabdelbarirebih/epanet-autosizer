"""Try a network in a separate process first.

A few malformed files crash or freeze the EPANET library itself, which no `try` can catch. Running
the first simulation in a child process means such a file ends the child, never the user's window.
"""

from __future__ import annotations

import json
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path

PROBE_FLAG = "--probe"
TIME_LIMIT_S = 180


@dataclass
class ProbeResult:
    """`status` is ok, error (EPANET explained why), crashed, timeout, or skipped (no child process)."""

    status: str
    code: int = 0
    details: list[str] | None = None
    time_s: int | None = None
    steps: int = 0


def probe_command(source: Path, answer: Path) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, PROBE_FLAG, str(source), str(answer)]
    return [sys.executable, str(Path(__file__).resolve()), PROBE_FLAG, str(source), str(answer)]


def probe_network(inp: bytes, time_limit_s: float = TIME_LIMIT_S) -> ProbeResult:
    """Open and simulate `inp` in a child process and report what happened."""
    from engine.hydraulics import workspace

    base = workspace() / f"probe_{uuid.uuid4().hex[:8]}"
    source, answer = base.with_suffix(".inp"), base.with_suffix(".json")
    source.write_bytes(inp)
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            subprocess.run(
                probe_command(source, answer), timeout=time_limit_s, creationflags=flags,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            return ProbeResult("timeout")
        except OSError:
            return ProbeResult("skipped")
        if not answer.exists():
            return ProbeResult("crashed")
        reply = json.loads(answer.read_text(encoding="utf-8"))
        # A probe that starts but does not finish writing "done" died inside EPANET
        return ProbeResult(**reply) if reply.get("status") != "started" else ProbeResult("crashed")
    finally:
        for path in (source, answer):
            path.unlink(missing_ok=True)


def run_probe(argv: list[str]) -> int:
    """Child process side: `--probe <network.inp> <answer.json>`."""
    source, answer = Path(argv[-2]), Path(argv[-1])

    def reply(**values: object) -> None:
        answer.write_text(json.dumps(values), encoding="utf-8")

    from engine.hydraulics import EpanetError, EpanetSession

    try:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002)  # no Windows crash dialog
        reply(status="started")
        with EpanetSession(source.read_bytes()) as session:
            reply(status="ok", steps=len(session.run().times))
    except EpanetError as exc:
        reply(status="error", code=exc.code, details=exc.details, time_s=exc.time_s)
    except Exception as exc:  # the parent decides what to do with an unexpected failure
        reply(status="error", code=0, details=[f"{type(exc).__name__}: {exc}"])
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    raise SystemExit(run_probe(sys.argv))
