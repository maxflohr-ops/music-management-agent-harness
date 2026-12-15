"""The hands: everything that touches the world, kept apart from the brain.

- Boots in a background thread (`warm()`), so the first model call never waits
  on sandbox setup. That is the "brain/hands split" win on time-to-first-token.
- Every path is jailed to the workspace. Commands run with a scrubbed env,
  CPU/memory/file-size limits and a timeout. If `bwrap` exists, commands also
  run in a namespace with no network and a read-only view of the system.
- Output is truncated head+tail so one noisy command can't flood context.
"""
from __future__ import annotations

import os
import resource
import shutil
import subprocess
import threading
from pathlib import Path

MAX_OUT = 12_000


def _clip(s: str, n: int = MAX_OUT) -> str:
    if len(s) <= n:
        return s
    half = n // 2
    return s[:half] + f"\n…[{len(s) - n} chars clipped]…\n" + s[-half:]


class SandboxError(Exception):
    pass


class Hands:
    def __init__(self, workspace: Path, *, timeout: int = 120, allow_network: bool = False,
                 setup_cmd: str | None = None, mem_mb: int = 2048):
        self.ws = Path(workspace).resolve()
        self.ws.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout
        self.allow_network = allow_network
        self.setup_cmd = setup_cmd
        self.mem_mb = mem_mb
        self.bwrap = shutil.which("bwrap")
        self._ready = threading.Event()
        self._boot_error: str | None = None

    # ---- lifecycle -------------------------------------------------------
    def warm(self) -> "Hands":
        threading.Thread(target=self._boot, daemon=True).start()
        return self

    def _boot(self) -> None:
        try:
            if self.setup_cmd:
                r = self._exec(self.setup_cmd, timeout=max(self.timeout, 600))
                if r["exit"] != 0:
                    self._boot_error = f"setup failed: {r['output']}"
        except Exception as e:  # noqa: BLE001
            self._boot_error = f"setup crashed: {e}"
        finally:
            self._ready.set()

    def wait_ready(self, timeout: float = 900) -> None:
        if not self._ready.wait(timeout):
            raise SandboxError("sandbox did not come up in time")
        if self._boot_error:
            raise SandboxError(self._boot_error)

    # ---- jail ------------------------------------------------------------
    def _path(self, rel: str) -> Path:
        p = (self.ws / rel).resolve()
        if p != self.ws and self.ws not in p.parents:
            raise SandboxError(f"path escapes workspace: {rel}")
        return p

    # ---- exec ------------------------------------------------------------
    def _limits(self):
        mem = self.mem_mb * 1024 * 1024

        def apply():
            os.setsid()
            # macOS rejects some limits (RLIMIT_AS in particular); keep the ones the OS accepts.
            for lim, val in ((resource.RLIMIT_AS, mem),
                             (resource.RLIMIT_FSIZE, 512 * 1024 * 1024),
                             (resource.RLIMIT_CPU, self.timeout * 2)):
                try:
                    soft, hard = resource.getrlimit(lim)
                    cap = val if hard == resource.RLIM_INFINITY else min(val, hard)
                except (ValueError, OSError):
                    continue
                for pair in ((cap, cap), (cap, hard)):
                    try:
                        resource.setrlimit(lim, pair)
                        break
                    except (ValueError, OSError):
                        continue
        return apply

    def _argv(self, cmd: str) -> list[str]:
        if not self.bwrap:
            return ["/bin/bash", "-lc", cmd]
        argv = [self.bwrap, "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
                "--tmpfs", "/tmp", "--bind", str(self.ws), str(self.ws),
                "--chdir", str(self.ws), "--die-with-parent"]
        if not self.allow_network:
            argv.append("--unshare-net")
        return argv + ["/bin/bash", "-lc", cmd]

    def _exec(self, cmd: str, timeout: int | None = None) -> dict:
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(self.ws),
               "LANG": "C.UTF-8", "TERM": "dumb",
               # same-second edits of equal size can otherwise run stale .pyc bytecode
               "PYTHONDONTWRITEBYTECODE": "1"}  # no API keys or tokens leak into tools
        try:
            p = subprocess.run(self._argv(cmd), cwd=self.ws, env=env, capture_output=True,
                               text=True, timeout=timeout or self.timeout,
                               preexec_fn=self._limits())
            return {"exit": p.returncode, "output": _clip(p.stdout + p.stderr)}
        except subprocess.TimeoutExpired as e:
            out = (e.stdout or "") + (e.stderr or "") if isinstance(e.stdout, str) else ""
            return {"exit": 124, "output": _clip(out + f"\n[timed out after {timeout or self.timeout}s]")}

    # ---- tools -----------------------------------------------------------
    def bash(self, command: str) -> str:
        r = self._exec(command)
        return f"exit={r['exit']}\n{r['output']}"

    def read_file(self, path: str, offset: int = 0, limit: int = 400) -> str:
        p = self._path(path)
        lines = p.read_text(errors="replace").splitlines()
        chunk = lines[offset:offset + limit]
        body = "\n".join(f"{i + offset + 1:>5}\t{l}" for i, l in enumerate(chunk))
        more = f"\n[{len(lines) - offset - limit} more lines]" if len(lines) > offset + limit else ""
        return _clip(body + more)

    def write_file(self, path: str, content: str) -> str:
        p = self._path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
        return f"wrote {len(content)} chars to {path}"

    def edit_file(self, path: str, old: str, new: str) -> str:
        p = self._path(path)
        text = p.read_text()
        n = text.count(old)
        if n != 1:
            raise SandboxError(f"`old` must match exactly once, matched {n} times")
        p.write_text(text.replace(old, new))
        return f"edited {path}"

    def list_dir(self, path: str = ".") -> str:
        p = self._path(path)
        rows = []
        for c in sorted(p.iterdir()):
            if c.name.startswith(".git"):
                continue
            rows.append(c.name + ("/" if c.is_dir() else f"  ({c.stat().st_size}b)"))
        return "\n".join(rows) or "(empty)"
