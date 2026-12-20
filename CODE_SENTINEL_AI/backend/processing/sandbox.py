"""Docker sandbox for untrusted code. Never executes anything on the host.
Container limits: no network, read-only filesystem, no capabilities, low memory/CPU/PIDs, hard timeout."""
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

IMAGES = {"python": "python:3.12-slim", "javascript": "node:20-slim"}
CHECK_COMMANDS = {"python": ["python", "-m", "py_compile", "main.py"], "javascript": ["node", "--check", "main.js"]}
TEST_COMMANDS = {"python": ["python", "-m", "unittest", "discover", "-v"], "javascript": ["node", "--test"]}
FILE_NAMES = {"python": "main.py", "javascript": "main.js"}
MAX_OUTPUT = 4000


@dataclass
class SandboxResult:
    status: str          # "ok" | "failed" | "timeout" | "unavailable" | "unsupported"
    output: str = ""
    exit_code: int | None = None


def build_docker_command(workdir: Path, image: str, command: list[str], name: str,
                         memory: str = "128m", cpus: str = "0.5", pids: int = 64) -> list[str]:
    return ["docker", "run", "--rm", "--name", name,
            "--network", "none", "--read-only", "--tmpfs", "/tmp:rw,size=16m",
            "--memory", memory, "--memory-swap", memory, "--cpus", cpus, "--pids-limit", str(pids),
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", "65534:65534",
            "-v", f"{workdir}:/work:ro", "-w", "/work", image] + command


def docker_available() -> bool:
    return shutil.which("docker") is not None


def run_in_sandbox(language: str, files: dict[str, str], command: list[str], timeout: int = 20) -> SandboxResult:
    if language not in IMAGES:
        return SandboxResult("unsupported", f"Sandbox does not support '{language}' yet.")
    if not docker_available():
        return SandboxResult("unavailable", "Docker is not installed or not on PATH.")
    name = f"sentinel-{uuid.uuid4().hex[:12]}"
    with tempfile.TemporaryDirectory(prefix="sentinel_sbx_") as d:
        root = Path(d)
        for fname, content in files.items():
            target = (root / Path(fname).name)   # flat layout only: no subdirectories, no traversal
            target.write_text(content, encoding="utf-8")
        cmd = build_docker_command(root, IMAGES[language], command, name)
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, shell=False,
                               encoding="utf-8", errors="replace")
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=15)
            return SandboxResult("timeout", f"Stopped after {timeout}s.")
        except OSError as e:
            return SandboxResult("unavailable", f"Could not start Docker: {e}")
    out = ((p.stdout or "") + (p.stderr or ""))[:MAX_OUTPUT]
    return SandboxResult("ok" if p.returncode == 0 else "failed", out, p.returncode)


def check_fix_in_sandbox(language: str, code: str, timeout: int = 20) -> SandboxResult:
    """Compile/syntax-check a snippet inside the sandbox (does not run it)."""
    if language not in CHECK_COMMANDS:
        return SandboxResult("unsupported", f"No sandbox check for '{language}'.")
    return run_in_sandbox(language, {FILE_NAMES[language]: code}, CHECK_COMMANDS[language], timeout)


def run_tests_in_sandbox(language: str, files: dict[str, str], timeout: int = 30) -> SandboxResult:
    """Run user-supplied tests (unittest / node --test) against code, fully inside the sandbox."""
    if language not in TEST_COMMANDS:
        return SandboxResult("unsupported", f"No sandbox test runner for '{language}'.")
    return run_in_sandbox(language, files, TEST_COMMANDS[language], timeout)
