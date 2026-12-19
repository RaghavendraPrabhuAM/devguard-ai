"""Run scanner tools against PR code safely.

The PR's files are written into a fresh temporary workspace (text only, safe relative paths),
and the scanners read them there. Scanners only *read* code; nothing in the workspace is ever
executed. Two isolation levels:

docker (preferred) - a throwaway container with:
    --network none            no internet: rules are bundled, nothing can phone home
    --read-only + tmpfs       the container filesystem can't be modified
    -v workspace:/src:ro      the PR code is mounted read-only
    --cap-drop ALL, no-new-privileges, non-root user, pids/memory/CPU limits, timeout

local (fallback when Docker isn't available) - a subprocess with:
    no shell, an argument list, a minimal environment (no secrets inherited from our process),
    the workspace as working directory, and a hard timeout.
"""

import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache
from pathlib import Path, PurePosixPath

from app.core.config import Settings

logger = logging.getLogger(__name__)

RULES_DIR = Path(__file__).parent / "rules"


class UnsafePath(ValueError):
    pass


@dataclass
class ToolResult:
    returncode: int
    stdout: str
    stderr: str
    duration_ms: int
    timed_out: bool = False


def safe_relative_path(path: str) -> PurePosixPath:
    """Reject anything that could escape the workspace: absolute paths, '..', drive letters,
    backslashes, NUL bytes."""
    if not path or "\x00" in path or "\\" in path or ":" in path:
        raise UnsafePath(path)
    p = PurePosixPath(path)
    if p.is_absolute() or any(part in ("..", "") for part in p.parts):
        raise UnsafePath(path)
    return p


@contextmanager
def workspace(files: dict[str, str]):
    """Create a temp dir holding the given files; deleted afterwards, even on error."""
    root = Path(tempfile.mkdtemp(prefix="devguard-scan-"))
    try:
        for rel, content in files.items():
            target = root.joinpath(*safe_relative_path(rel).parts)
            if root.resolve() not in target.resolve().parents:
                raise UnsafePath(rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8", newline="")
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


@cache
def docker_available(image: str) -> bool:
    docker = shutil.which("docker")
    if not docker:
        return False
    try:
        result = subprocess.run(  # noqa: S603  fixed argv, no shell
            [docker, "image", "inspect", image], capture_output=True, timeout=15
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def resolve_mode(settings: Settings) -> str:
    if settings.scanner_mode != "auto":
        return settings.scanner_mode
    return "docker" if docker_available(settings.scanner_image) else "local"


def _local_tool(name: str) -> str | None:
    """Prefer the tool installed next to our Python (the venv), then PATH."""
    scripts = Path(sys.executable).parent
    for candidate in (scripts / f"{name}.exe", scripts / name):
        if candidate.exists():
            return str(candidate)
    return shutil.which(name)


def _minimal_env(home: Path) -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(home),
        "USERPROFILE": str(home),
        "TEMP": str(home),
        "TMP": str(home),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "SEMGREP_SEND_METRICS": "off",
        "SEMGREP_ENABLE_VERSION_CHECK": "0",
        "NO_COLOR": "1",
    }
    for key in ("SYSTEMROOT", "WINDIR", "COMSPEC", "LANG", "LC_ALL"):  # needed on Windows
        if key in os.environ:
            env[key] = os.environ[key]
    return env


def run_tool(
    settings: Settings, mode: str, ws: Path, tool: str, args: list[str], uses_rules: bool = False
) -> ToolResult:
    timeout = settings.scanner_timeout_seconds
    if mode == "docker":
        argv = [
            shutil.which("docker") or "docker", "run", "--rm",
            "--network", "none",
            "--read-only", "--tmpfs", "/tmp:rw,noexec,nosuid,size=256m",  # noqa: S108  in-container tmpfs
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--pids-limit", "256", "--memory", "1g", "--cpus", "1",
            "--user", "10001:10001", "-e", "HOME=/tmp", "-e", "SEMGREP_SEND_METRICS=off",
            "-v", f"{ws}:/src:ro", "-w", "/src",
        ]  # fmt: skip
        if uses_rules:
            argv += ["-v", f"{RULES_DIR}:/rules:ro"]
        argv += [settings.scanner_image, tool, *args]
        cwd, env = None, None
    else:
        exe = _local_tool(tool)
        if exe is None:
            return ToolResult(127, "", f"{tool} is not installed", 0)
        home = ws.parent / f"{ws.name}-home"
        home.mkdir(exist_ok=True)
        argv = [exe, *[a.replace("/rules", str(RULES_DIR)) for a in args]]
        cwd, env = str(ws), _minimal_env(home)

    started = time.monotonic()
    try:
        proc = subprocess.run(  # noqa: S603  argv list, shell=False, no user-controlled exe
            argv, cwd=cwd, env=env, capture_output=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired:
        return ToolResult(-1, "", "timeout", int(timeout * 1000), timed_out=True)
    finally:
        if mode != "docker":
            shutil.rmtree(ws.parent / f"{ws.name}-home", ignore_errors=True)
    elapsed = int((time.monotonic() - started) * 1000)
    return ToolResult(
        proc.returncode,
        proc.stdout.decode("utf-8", "replace"),
        proc.stderr.decode("utf-8", "replace")[-2000:],
        elapsed,
    )
