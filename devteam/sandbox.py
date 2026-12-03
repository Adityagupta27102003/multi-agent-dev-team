"""Runs the generated project's test suite in isolation.

Two modes (set DEVTEAM_SANDBOX):
  * "docker"     - recommended. Runs pytest in a throwaway container with no network,
                   capped memory/CPU. Build the image once: docker build -t devteam-sandbox -f Dockerfile.sandbox .
  * "subprocess" - default. Runs pytest in a temp dir with a stripped environment and a timeout.
                   Convenient, but NOT a security boundary: only use it with code you are willing to run.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

MAX_OUTPUT_CHARS = 6000


class UnsafePathError(ValueError):
    pass


@dataclass
class TestResult:
    passed: bool
    output: str


def safe_relpath(path: str) -> str:
    """Reject absolute paths and directory traversal coming from the model."""
    p = PurePosixPath(path.replace("\\", "/"))
    if p.is_absolute() or ".." in p.parts or not p.parts or ":" in p.parts[0]:
        raise UnsafePathError(f"Refusing unsafe path from model: {path!r}")
    return str(p)


def write_files(root: Path, files: dict[str, str]) -> None:
    for rel, content in files.items():
        target = root / safe_relpath(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


def _truncate(text: str) -> str:
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    half = MAX_OUTPUT_CHARS // 2
    return text[:half] + "\n... [output truncated] ...\n" + text[-half:]


def run_tests(files: dict[str, str], timeout: int = 120) -> TestResult:
    mode = os.getenv("DEVTEAM_SANDBOX", "subprocess")
    with tempfile.TemporaryDirectory(prefix="devteam-") as tmp:
        root = Path(tmp)
        write_files(root, files)
        if mode == "docker":
            cmd = [
                "docker", "run", "--rm", "--network", "none", "--memory", "512m", "--cpus", "1",
                "-v", f"{root}:/work", "-w", "/work", "devteam-sandbox",
                "python", "-m", "pytest", "-q", "-p", "no:cacheprovider",
            ]
            env = None
        else:
            cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
            keep = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "USERPROFILE")
            env = {k: v for k, v in os.environ.items() if k in keep}
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["PYTHONPATH"] = str(root)
        try:
            proc = subprocess.run(cmd, cwd=root, env=env, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return TestResult(False, f"Tests timed out after {timeout}s (infinite loop or blocking I/O?)")
        output = _truncate((proc.stdout + "\n" + proc.stderr).strip())
        if proc.returncode == 5:
            return TestResult(False, "No tests were collected. Add pytest tests under tests/.\n" + output)
        return TestResult(proc.returncode == 0, output)
