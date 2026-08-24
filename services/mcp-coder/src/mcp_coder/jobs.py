"""Coding jobs: a scratch directory, a subprocess, and a state file.

Every job runs inside its own directory under `data/scratch/`. Nothing it
writes can land anywhere else, because the agent is started with that directory
as its working directory and the only tool that moves files out is a separate,
confirmation-gated step.

State is written to disk as well as held in memory. A tool server can be
restarted between the call that starts a job and the call that asks about it,
and a job whose process we can no longer see is reported as `unknown` rather
than being quietly claimed to have succeeded.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

SCRATCH = Path(os.environ.get("JARVIS_SCRATCH_DIR", "data/scratch"))
STATE = ".job.json"
LOG = ".job.log"

# Directories a finished job must never be delivered into. Jarvis modifying
# itself is selfdev's job, and selfdev refuses to touch the safety files —
# letting the coder write here would route straight around that.
_FORBIDDEN_DESTS = ("apps", "services", "packages", "config", "scripts", ".git", ".venv")


def safe_name(name: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in "-_" else "_" for c in name.strip())
    return (cleaned or "job")[:60]


@dataclass(slots=True)
class Job:
    name: str
    task: str
    status: str = "running"      # running | done | failed | cancelled | unknown
    started: float = field(default_factory=time.time)
    finished: float | None = None
    returncode: int | None = None

    @property
    def directory(self) -> Path:
        return SCRATCH / self.name

    def save(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory / STATE).write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, name: str) -> "Job | None":
        path = SCRATCH / safe_name(name) / STATE
        if not path.exists():
            return None
        try:
            return cls(**json.loads(path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError, TypeError):
            return None

    def log_tail(self, lines: int = 25) -> str:
        path = self.directory / LOG
        if not path.exists():
            return "(no output yet)"
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return "(log unreadable)"
        return "\n".join(text.splitlines()[-lines:])

    def artifacts(self) -> list[str]:
        """Files the job produced, excluding its own bookkeeping."""
        if not self.directory.is_dir():
            return []
        out: list[str] = []
        for p in sorted(self.directory.rglob("*")):
            if p.is_dir() or p.name in {STATE, LOG}:
                continue
            out.append(p.relative_to(self.directory).as_posix())
        return out


class JobRunner:
    """Owns the live subprocesses. One instance per server process."""

    def __init__(self) -> None:
        self._procs: dict[str, subprocess.Popen] = {}

    def start(self, name: str, task: str, cli: str, model: str | None = None) -> Job:
        name = safe_name(name)
        job = Job(name=name, task=task)
        job.directory.mkdir(parents=True, exist_ok=True)

        argv = [cli, "-p", task, "--permission-mode", "acceptEdits"]
        if model:
            argv += ["--model", model]

        log_handle = (job.directory / LOG).open("w", encoding="utf-8")
        # stdin=DEVNULL is essential: this server's own stdin is the MCP
        # protocol pipe. Inherited, the child blocks on it forever.
        proc = subprocess.Popen(
            argv,
            cwd=job.directory,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        self._procs[name] = proc
        job.save()
        return job

    def refresh(self, job: Job) -> Job:
        """Reconcile stored state against the live process."""
        if job.status != "running":
            return job

        proc = self._procs.get(job.name)
        if proc is None:
            # Started by a previous incarnation of this server; we cannot
            # observe it, and guessing "done" would be a lie.
            job.status = "unknown"
            job.save()
            return job

        code = proc.poll()
        if code is None:
            return job

        job.returncode = code
        job.status = "done" if code == 0 else "failed"
        job.finished = time.time()
        job.save()
        return job

    def cancel(self, job: Job) -> bool:
        proc = self._procs.get(job.name)
        if proc is None or proc.poll() is not None:
            return False
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        job.status = "cancelled"
        job.finished = time.time()
        job.save()
        return True

    def list_jobs(self) -> list[Job]:
        if not SCRATCH.is_dir():
            return []
        jobs = [j for d in sorted(SCRATCH.iterdir()) if d.is_dir() and (j := Job.load(d.name))]
        return [self.refresh(j) for j in jobs]


def check_destination(dest: Path, repo_root: Path) -> str | None:
    """Why this destination is unsafe, or None if it is fine.

    Delivery is the only point where generated code leaves the sandbox, so the
    checks live here rather than being spread across the caller.
    """
    try:
        resolved = dest.resolve()
    except OSError as exc:
        return f"cannot resolve destination: {exc}"

    root = repo_root.resolve()
    if resolved == root or root in resolved.parents:
        relative = resolved.relative_to(root).as_posix() if resolved != root else ""
        first = relative.split("/")[0] if relative else ""
        if not relative or first in _FORBIDDEN_DESTS:
            return (
                "refusing to deliver into the Jarvis source tree. Modifying Jarvis "
                "is selfdev's job, which has guardrails this path would bypass."
            )

    if resolved.exists() and any(resolved.iterdir()):
        return f"{resolved} already exists and is not empty"

    return None


def deliver(job: Job, dest: Path) -> str:
    """Copy a finished job's artifacts out of the sandbox."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        job.directory,
        dest,
        ignore=shutil.ignore_patterns(STATE, LOG),
        dirs_exist_ok=True,
    )
    return str(dest)
