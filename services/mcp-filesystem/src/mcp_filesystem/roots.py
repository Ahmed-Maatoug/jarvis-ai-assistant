"""Which directories Jarvis may touch, and the check that keeps him there.

Everything in this server rests on one function. `resolve` is the only way a
caller-supplied path becomes a real path, and it refuses anything that lands
outside the configured roots — so a traversal, a symlink pointing elsewhere, or
an absolute path to somewhere else all fail the same way.

Resolution happens before the check, never after. `Documents/../../.ssh` looks
harmless as a string and is not, and a symlink is only honest once followed.
"""

from __future__ import annotations

import os
from pathlib import Path

# Files that are never readable regardless of where they sit, because reading
# them is how credentials leak into a transcript.
DENY_NAMES = {
    ".env", ".env.local", "id_rsa", "id_ed25519", "credentials.json",
    "token.json", ".npmrc", ".pypirc", ".git-credentials", "Login Data",
}
DENY_SUFFIXES = {".pem", ".key", ".pfx", ".p12", ".keystore"}


class OutsideRoots(PermissionError):
    """The path is not inside anything Jarvis is allowed to touch."""


def default_roots() -> list[Path]:
    home = Path.home()
    configured = os.environ.get("JARVIS_FS_ROOTS", "")
    if configured:
        return [Path(p).expanduser().resolve() for p in configured.split(os.pathsep) if p]
    return [
        (home / "Documents").resolve(),
        (home / "Downloads").resolve(),
        (home / "jarvis").resolve(),
    ]


def resolve(path: str, roots: list[Path] | None = None, *, must_exist: bool = False) -> Path:
    """Turn a caller-supplied path into a real one inside the roots.

    Raises OutsideRoots for anything else. This is the whole security model —
    every read and write goes through it, and nothing else needs to be clever.
    """
    roots = roots or default_roots()
    raw = Path(path).expanduser()

    # A relative path is taken against a root rather than the process working
    # directory, which would otherwise wander with however core was started.
    # If it names a root, use that one: asking for "Downloads" and landing in
    # Documents/Downloads is the kind of surprise that makes a tool feel broken.
    if raw.is_absolute():
        candidate = raw
    else:
        head = raw.parts[0].lower() if raw.parts else ""
        match = next((r for r in roots if r.name.lower() == head), None)
        candidate = (match / Path(*raw.parts[1:])) if match else (roots[0] / raw)

    try:
        real = candidate.resolve()
    except OSError as exc:
        raise OutsideRoots(f"cannot resolve {path}: {exc}") from exc

    if not any(real == root or root in real.parents for root in roots):
        allowed = ", ".join(str(r) for r in roots)
        raise OutsideRoots(f"{real} is outside the allowed roots ({allowed})")

    if real.name in DENY_NAMES or real.suffix.lower() in DENY_SUFFIXES:
        raise OutsideRoots(f"{real.name} holds credentials and is never readable")

    if must_exist and not real.exists():
        raise FileNotFoundError(f"{real} does not exist")
    return real


def describe(path: Path) -> dict:
    """Size, kind and modification time, for listings."""
    try:
        stat = path.stat()
    except OSError:
        return {"name": path.name, "kind": "unknown"}
    return {
        "name": path.name,
        "kind": "dir" if path.is_dir() else "file",
        "bytes": 0 if path.is_dir() else stat.st_size,
        "modified": stat.st_mtime,
    }


def human(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f}{unit}" if unit == "B" else f"{size:.1f}{unit}"
        size /= 1024.0
    return f"{size:.1f}GB"
