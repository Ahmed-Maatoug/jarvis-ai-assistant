"""mcp-selfdev — Jarvis improving his own code, with the brakes bolted on.

An assistant that can edit its own source can edit the thing that stops it doing
damage. So the capability is shaped so that it cannot:

* **Protected files are refused outright.** The safety hook, the safety config
  and this server itself are off limits. Not "requires confirmation" — refused.
  A rule that can be argued past is not a rule.
* **Work happens on a branch.** `main` is never edited directly, so there is
  always something known-good to return to.
* **Tests must pass before anything is proposed.** A change that breaks the
  suite is reported as a failure, not offered for review.
* **Nothing merges without you.** Jarvis writes and verifies; you decide.

The result is an assistant that can genuinely improve itself, where the worst
case is a branch you delete.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

app = Server("mcp-selfdev")

REPO = Path(os.environ.get("JARVIS_REPO", ".")).resolve()

# Files Jarvis may never modify, however he is asked. These are what keep every
# other guardrail honest.
PROTECTED = (
    "scripts/safety_hook.py",
    "config/safety.yaml",
    "services/mcp-selfdev/",
    ".git/",
)

TEST_CMD = [".venv/Scripts/python.exe", "-m", "pytest", "apps/core/tests", "apps/voice/tests", "-q"]


#: Where improvements are built. A separate checkout, so the code Jarvis is
#: running is never the code Jarvis is editing.
WORKTREES = REPO / ".jarvis-work"
ACTIVE = WORKTREES / "active"


def workdir() -> Path:
    """The checkout an improvement is being built in, or the repo itself.

    dev_start used to `git checkout -b` in the live tree. That swaps the
    running code out underneath a running Jarvis: files vanish, the stack keeps
    executing whatever was loaded, and any commits made meanwhile are stranded
    on whichever branch happened to be current. It happened, mid-conversation,
    and cost an evening to unpick.
    """
    if ACTIVE.exists():
        name = ACTIVE.read_text(encoding="utf-8").strip()
        candidate = WORKTREES / name
        if name and candidate.exists():
            return candidate
    return REPO


def _git(*args: str, timeout: int = 120, cwd: Path | None = None) -> tuple[int, str]:
    # stdin=DEVNULL is essential: this server's own stdin is the MCP protocol
    # pipe. Inherited, git blocks on it forever waiting for input that will
    # never come — the call simply hangs until it times out.
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd or REPO,
        capture_output=True,
        text=True,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
    )
    return proc.returncode, ((proc.stdout or "") + (proc.stderr or "")).strip()


def _protected(path: str) -> bool:
    normalised = path.replace("\\", "/").lstrip("./")
    return any(normalised.startswith(p) or p.rstrip("/") in normalised for p in PROTECTED)


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="dev_status",
            description=(
                "Where the code stands: current branch, uncommitted changes, and recent "
                "history. Read this before proposing work."
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="dev_start",
            description=(
                "Begin an improvement. Creates a branch off main and switches to it. "
                "Always call this before editing anything — main is never edited directly."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Short slug, e.g. faster-startup"},
                    "goal": {"type": "string", "description": "What you intend to change and why."},
                },
                "required": ["name", "goal"],
            },
        ),
        Tool(
            name="dev_test",
            description=(
                "Run the full test suite. Do this after every change. A change that "
                "breaks tests is not ready to propose."
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="dev_propose",
            description=(
                "Commit the work on the branch and present it for review. Runs the tests "
                "first and refuses if they fail. The user decides whether it lands — "
                "never claim a change is applied until they have said so."
            ),
            inputSchema={
                "type": "object",
                "properties": {"summary": {"type": "string", "description": "What changed, plainly."}},
                "required": ["summary"],
            },
        ),
        Tool(
            name="dev_diff",
            description="Show what a branch changes compared to main.",
            inputSchema={
                "type": "object",
                "properties": {"branch": {"type": "string"}},
            },
        ),
        Tool(
            name="dev_apply",
            description=(
                "Merge a reviewed branch into main. ONLY after the user has explicitly "
                "approved it. Never call this off your own judgement."
            ),
            inputSchema={
                "type": "object",
                "properties": {"branch": {"type": "string"}},
                "required": ["branch"],
            },
        ),
        Tool(
            name="dev_rollback",
            description=(
                "Undo. With a branch name, abandons that branch. With nothing, returns "
                "main to its previous commit."
            ),
            inputSchema={
                "type": "object",
                "properties": {"branch": {"type": "string"}},
            },
        ),
        Tool(
            name="dev_can_edit",
            description=(
                "Check whether a file may be modified. Protected files — the safety hook, "
                "the safety config, this server — are always refused."
            ),
            inputSchema={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        ),
    ]


def _run_tests() -> tuple[bool, str]:
    """Run the suite where the edits are, not where Jarvis is running."""
    try:
        proc = subprocess.run(
            TEST_CMD,
            cwd=workdir(),
            capture_output=True,
            text=True,
            timeout=600,
            stdin=subprocess.DEVNULL,
            env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONPATH": "apps/voice/src"},
        )
    except subprocess.TimeoutExpired:
        return False, "tests timed out after 10 minutes"
    tail = "\n".join((proc.stdout or "").strip().splitlines()[-12:])
    return proc.returncode == 0, tail


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "dev_can_edit":
        path = arguments["path"]
        if _protected(path):
            text = (
                f"REFUSED: {path} is protected. It is part of what keeps changes safe, "
                "so it cannot be modified from here. Ask the user to edit it directly."
            )
        else:
            text = f"{path} may be modified on a branch."
        return [TextContent(type="text", text=text)]

    if name == "dev_status":
        _, branch = _git("rev-parse", "--abbrev-ref", "HEAD")
        _, dirty = _git("status", "--short")
        _, recent = _git("log", "--oneline", "-8")
        _, branches = _git("branch", "--list")
        text = (
            f"branch: {branch}\n\n"
            f"uncommitted:\n{dirty or '  (clean)'}\n\n"
            f"branches:\n{branches}\n\n"
            f"recent commits:\n{recent}"
        )
        return [TextContent(type="text", text=text)]

    if name == "dev_start":
        slug = "".join(c if c.isalnum() or c in "-_" else "-" for c in arguments["name"])[:40]
        branch = f"jarvis/{slug}"
        WORKTREES.mkdir(parents=True, exist_ok=True)
        target = WORKTREES / slug

        # A worktree, not a checkout. The live tree stays on whatever the user
        # has open, and nothing Jarvis does can pull the running code out from
        # under it. No stash either: the user's uncommitted work is theirs.
        if target.exists():
            code, out = 0, "reusing existing worktree"
        else:
            code, out = _git("worktree", "add", "-b", branch, str(target), "main")
            if code != 0 and "already exists" in out:
                code, out = _git("worktree", "add", str(target), branch)
        if code != 0:
            return [TextContent(type="text", text=f"could not start: {out[:300]}")]
        ACTIVE.write_text(slug, encoding="utf-8")
        return [
            TextContent(
                type="text",
                text=(
                    f"On branch {branch}. Goal: {arguments['goal']}\n"
                    "Edit freely here, run dev_test, then dev_propose. "
                    "main is untouched until the user approves."
                ),
            )
        ]

    if name == "dev_test":
        passed, tail = await asyncio.to_thread(_run_tests)
        return [TextContent(type="text", text=("TESTS PASSED\n" if passed else "TESTS FAILED\n") + tail)]

    if name == "dev_propose":
        work = workdir()
        if work == REPO:
            return [TextContent(type="text", text="refusing: no improvement in progress. Call dev_start first.")]
        _, branch = _git("rev-parse", "--abbrev-ref", "HEAD", cwd=work)

        _, staged = _git("status", "--porcelain", cwd=work)
        for line in staged.splitlines():
            path = line[3:].strip().strip('"')
            if path and _protected(path):
                return [
                    TextContent(
                        type="text",
                        text=f"REFUSED: this change touches the protected file {path}. Revert it and try again.",
                    )
                ]

        passed, tail = await asyncio.to_thread(_run_tests)
        if not passed:
            return [
                TextContent(
                    type="text",
                    text="NOT PROPOSED — the tests fail. Fix them first.\n\n" + tail,
                )
            ]

        _git("add", "-A", cwd=work)
        code, out = _git(
            "-c", "user.name=Jarvis", "-c", "user.email=jarvis@localhost",
            "commit", "-m", arguments["summary"], cwd=work,
        )
        if code != 0 and "nothing to commit" in out:
            return [TextContent(type="text", text="nothing changed on this branch.")]
        _, stat = _git("diff", "main", "--stat", cwd=work)
        return [
            TextContent(
                type="text",
                text=(
                    f"Ready for review on {branch}. Tests pass.\n\n{stat}\n\n"
                    "Tell the user what changed and ask whether to apply it. "
                    "Do not merge without their answer."
                ),
            )
        ]

    if name == "dev_diff":
        branch = arguments.get("branch") or _git(
            "rev-parse", "--abbrev-ref", "HEAD", cwd=workdir()
        )[1]
        _, diff = _git("diff", "main", branch)
        return [TextContent(type="text", text=diff[:8000] or "(no differences)")]

    if name == "dev_apply":
        branch = arguments["branch"]
        # Merge into main wherever main happens to be checked out, rather than
        # forcing a checkout here. If the user is sitting on another branch,
        # that is their business and switching it is not this tool's job.
        _, current = _git("rev-parse", "--abbrev-ref", "HEAD")
        if current != "main":
            return [
                TextContent(
                    type="text",
                    text=(
                        f"The working tree is on {current}, not main. Switching it "
                        "could pull the running code out from under Jarvis, so I "
                        "will not do it. Ask the user to check out main first."
                    ),
                )
            ]
        code, out = _git("merge", "--no-ff", branch, "-m", f"Merge {branch}")
        if code != 0:
            _git("merge", "--abort")
            return [TextContent(type="text", text=f"merge failed, main untouched: {out[:300]}")]
        _git("worktree", "prune")
        if ACTIVE.exists():
            ACTIVE.unlink()
        return [
            TextContent(
                type="text",
                text=f"Merged {branch} into main. Restart Jarvis for it to take effect.",
            )
        ]

    if name == "dev_rollback":
        if branch := arguments.get("branch"):
            slug = branch.split("/", 1)[-1]
            _git("worktree", "remove", "--force", str(WORKTREES / slug))
            _git("worktree", "prune")
            if ACTIVE.exists():
                ACTIVE.unlink()
            _, out = _git("branch", "-D", branch)
            return [TextContent(type="text", text=f"abandoned {branch}. {out[:200]}")]
        _, current = _git("rev-parse", "--abbrev-ref", "HEAD")
        if current != "main":
            return [TextContent(type="text", text=f"refusing: the tree is on {current}, not main.")]
        _, out = _git("reset", "--hard", "HEAD~1")
        return [TextContent(type="text", text=f"main rolled back one commit. {out[:200]}")]

    return [TextContent(type="text", text=f"[unknown tool: {name}]")]


async def _amain() -> None:
    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
