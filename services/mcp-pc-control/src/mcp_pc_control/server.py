"""mcp-pc-control — Phase 1 MCP server.

Tools:
  - run_shell(command, cwd?) — runs a shell command, returns stdout+stderr
  - open_path(path)           — opens a file/URL/folder with the default app
  - screenshot(monitor?)      — returns a PNG base64 blob + basic metadata
  - list_windows()            — enumerates top-level window titles

The safety gate in jarvis-core is the sole allow/deny authority. This server
does NO filtering — it just executes. Keep it dumb so policy stays in one place.
"""

from __future__ import annotations

import asyncio
import base64
import io
import os
import subprocess
import sys

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import ImageContent, TextContent, Tool

# mss, PIL and pygetwindow are imported inside the tools that need them.
# At module scope they cost ~2s of startup, and this server is re-spawned
# whenever the CLI starts a session — so that was paid on every conversation.

app = Server("mcp-pc-control")


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="run_shell",
            description=(
                "Run a shell command on the user's machine and return stdout + stderr. "
                "Blocking; times out after 60 seconds. Use for building, scripting, "
                "querying system state. NOT for interactive commands."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "The command to run."},
                    "cwd": {"type": "string", "description": "Optional working directory."},
                    "timeout": {"type": "integer", "description": "Timeout in seconds, default 60."},
                },
                "required": ["command"],
            },
        ),
        Tool(
            name="open_path",
            description=(
                "Open a file, folder, URL, or executable with the OS default handler. "
                "On Windows this uses os.startfile. Returns immediately."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path or URL."},
                },
                "required": ["path"],
            },
        ),
        Tool(
            name="screenshot",
            description=(
                "Capture the screen and return it as an image you can look at directly. "
                "Use monitor=0 for the primary monitor."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "monitor": {"type": "integer", "description": "Monitor index (0=primary)."},
                    "max_width": {
                        "type": "integer",
                        "description": "Max width in pixels, default 1280. Lower is faster.",
                    },
                },
            },
        ),
        Tool(
            name="list_windows",
            description="List open top-level window titles (Windows only for now).",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="clipboard",
            description=(
                "Read or write the Windows clipboard. Reading is how you see what the "
                "user just copied; writing hands them something to paste."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["read", "write"]},
                    "text": {"type": "string", "description": "Required when writing."},
                },
                "required": ["action"],
            },
        ),
        Tool(
            name="notify",
            description="Raise a Windows notification. For things worth seeing but not worth interrupting speech for.",
            inputSchema={
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "message": {"type": "string"},
                },
                "required": ["title", "message"],
            },
        ),
        Tool(
            name="focus_window",
            description="Bring a window to the front by part of its title.",
            inputSchema={
                "type": "object",
                "properties": {"title": {"type": "string"}},
                "required": ["title"],
            },
        ),
        Tool(
            name="close_window",
            description="Close a window by part of its title. Unsaved work in it may be lost.",
            inputSchema={
                "type": "object",
                "properties": {"title": {"type": "string"}},
                "required": ["title"],
            },
        ),
        Tool(
            name="list_files",
            description=(
                "List a folder, newest first, with sizes. Use to answer questions about "
                "what is in Downloads, Documents and so on."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "pattern": {"type": "string", "description": "Optional glob, e.g. *.pdf"},
                    "limit": {"type": "integer"},
                },
                "required": ["path"],
            },
        ),
        Tool(
            name="read_text_file",
            description="Read a text file. Truncated to keep replies manageable.",
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "max_chars": {"type": "integer"},
                },
                "required": ["path"],
            },
        ),
        Tool(
            name="system_status",
            description=(
                "Get CPU load, memory, disk, uptime and battery in a single call. "
                "Always prefer this over running separate shell commands for machine "
                "stats — it is one round trip instead of four."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "include_processes": {
                        "type": "boolean",
                        "description": "Also list the heaviest processes. Slower — only when asked what's using memory.",
                    }
                },
            },
        ),
    ]


def _system_status(include_processes: bool = False) -> str:
    """Everything you'd otherwise ask for in four separate shell commands."""
    import shutil as _shutil
    import time as _time

    import psutil

    lines: list[str] = []

    # A short interval is needed for a meaningful reading; without it psutil
    # returns the average since boot, which is close to useless.
    lines.append(f"CPU: {psutil.cpu_percent(interval=0.25):.0f}% over {psutil.cpu_count()} cores")

    mem = psutil.virtual_memory()
    lines.append(
        f"Memory: {mem.percent:.0f}% used, "
        f"{mem.available / 1e9:.1f} GB free of {mem.total / 1e9:.1f} GB"
    )

    try:
        usage = _shutil.disk_usage("C:\\" if sys.platform == "win32" else "/")
        lines.append(f"Disk: {usage.free / 1e9:.0f} GB free of {usage.total / 1e9:.0f} GB")
    except OSError:
        pass

    uptime_h = (_time.time() - psutil.boot_time()) / 3600
    lines.append(f"Uptime: {uptime_h:.1f} hours")

    if (battery := getattr(psutil, "sensors_battery", lambda: None)()) is not None:
        state = "charging" if battery.power_plugged else "on battery"
        lines.append(f"Battery: {battery.percent:.0f}%, {state}")

    # Walking every process and reading its memory costs ~2.5s on a busy
    # machine — far more than everything above combined. Only pay it when the
    # question is actually about what's using memory.
    if include_processes:
        top = sorted(
            (p.info for p in psutil.process_iter(["name", "memory_info"])),
            key=lambda p: getattr(p.get("memory_info"), "rss", 0),
            reverse=True,
        )[:5]
        heavy = ", ".join(
            f"{p['name']} ({getattr(p['memory_info'], 'rss', 0) / 1e9:.1f} GB)"
            for p in top
            if p.get("name")
        )
        if heavy:
            lines.append(f"Heaviest processes: {heavy}")

    return "\n".join(lines)


async def _run_shell(command: str, cwd: str | None, timeout: int) -> str:
    try:
        proc = await asyncio.create_subprocess_shell(
            command,
            cwd=cwd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return f"[TIMEOUT after {timeout}s]"
        out = stdout.decode(errors="replace")
        err = stderr.decode(errors="replace")
        rc = proc.returncode
        body = f"exit_code={rc}\n"
        if out:
            body += f"--- stdout ---\n{out}\n"
        if err:
            body += f"--- stderr ---\n{err}\n"
        return body.strip()
    except Exception as exc:  # noqa: BLE001
        return f"[error: {exc}]"


def _open_path(path: str) -> str:
    import subprocess

    try:
        if sys.platform == "win32":
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
        return f"opened: {path}"
    except Exception as exc:  # noqa: BLE001
        return f"[error opening {path}: {exc}]"


def _screenshot(monitor: int, max_width: int) -> tuple[str, str]:
    """Grab the screen. Returns (base64_data, mime_type).

    Encoded as JPEG, not PNG: a screenshot is photographic enough that JPEG is
    roughly 10x smaller at quality 75, and the payload has to cross a pipe and
    then the network. BILINEAR downscaling is several times faster than LANCZOS
    and the difference is invisible once the model reads it.
    """
    import mss
    from PIL import Image

    with mss.mss() as sct:
        mons = sct.monitors
        idx = monitor + 1 if 0 <= monitor < len(mons) - 1 else 1
        raw = sct.grab(mons[idx])
        img = Image.frombytes("RGB", raw.size, raw.rgb)

    if img.width > max_width:
        ratio = max_width / img.width
        img = img.resize((max_width, int(img.height * ratio)), Image.BILINEAR)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=75, optimize=False)
    return base64.b64encode(buf.getvalue()).decode(), "image/jpeg"


def _list_windows() -> str:
    if sys.platform != "win32":
        return "[list_windows only supported on Windows]"
    try:
        import pygetwindow as gw  # type: ignore
    except ImportError:
        return "[pygetwindow not available]"
    titles = [t for t in gw.getAllTitles() if t and t.strip()]
    return "\n".join(f"- {t}" for t in titles) or "(no windows)"


def _clipboard(action: str, text: str = "") -> str:
    import subprocess

    if action == "write":
        # `clip` is the only dependency-free writer on Windows.
        subprocess.run("clip", input=text.encode("utf-16-le"), shell=True, check=False)
        return f"copied {len(text)} characters to the clipboard"
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
        capture_output=True, text=True, check=False,
    )
    content = (proc.stdout or "").strip()
    return content[:4000] if content else "(clipboard is empty)"


def _notify(title: str, message: str) -> str:
    import subprocess

    # BurntToast isn't installed by default, so drive the WinRT API directly.
    safe_title = title[:60].replace("'", "")
    safe_msg = message[:180].replace("'", "")
    ps = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications,"
        " ContentType=WindowsRuntime] | Out-Null;"
        "$t=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
        "[Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        "$x=$t.GetElementsByTagName('text');"
        "$x.Item(0).AppendChild($t.CreateTextNode('" + safe_title + "')) | Out-Null;"
        "$x.Item(1).AppendChild($t.CreateTextNode('" + safe_msg + "')) | Out-Null;"
        "$n=[Windows.UI.Notifications.ToastNotification]::new($t);"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('JARVIS').Show($n)"
    )
    proc = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)
    return "notification shown" if proc.returncode == 0 else "[notify failed: " + proc.stderr[:150] + "]"


def _window_action(title: str, action: str) -> str:
    try:
        import pygetwindow as gw  # type: ignore
    except ImportError:
        return "[pygetwindow not available]"
    matches = [w for w in gw.getAllWindows() if title.lower() in (w.title or "").lower() and w.title]
    if not matches:
        return "no window matching " + repr(title)
    win = matches[0]
    try:
        if action == "focus":
            if win.isMinimized:
                win.restore()
            win.activate()
            return "focused " + repr(win.title)
        win.close()
        return "closed " + repr(win.title)
    except Exception as exc:  # noqa: BLE001
        return "[could not " + action + " " + repr(win.title) + ": " + str(exc) + "]"


def _list_files(path: str, pattern: str = "*", limit: int = 40) -> str:
    from pathlib import Path as _P

    root = _P(path).expanduser()
    if not root.is_dir():
        return "not a folder: " + path
    entries = []
    for item in root.glob(pattern or "*"):
        try:
            st = item.stat()
            entries.append((st.st_mtime, item.name, st.st_size, item.is_dir()))
        except OSError:
            continue
    entries.sort(reverse=True)
    if not entries:
        return "(nothing matching " + repr(pattern) + " in " + str(root) + ")"
    lines = [str(root) + "  (" + str(len(entries)) + " items)"]
    for _mtime, nm, size, is_dir in entries[:limit]:
        prefix = "  [dir] " if is_dir else "  "
        suffix = "" if is_dir else "  (%.1f MB)" % (size / 1e6)
        lines.append(prefix + nm + suffix)
    return "\n".join(lines)


def _read_text_file(path: str, max_chars: int = 4000) -> str:
    from pathlib import Path as _P

    f = _P(path).expanduser()
    if not f.is_file():
        return "not a file: " + path
    try:
        text = f.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return "[cannot read: " + str(exc) + "]"
    return text[:max_chars] + ("\n... (truncated)" if len(text) > max_chars else "")


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent | ImageContent]:
    if name == "run_shell":
        result = await _run_shell(
            arguments["command"],
            arguments.get("cwd"),
            int(arguments.get("timeout", 60)),
        )
    elif name == "open_path":
        result = _open_path(arguments["path"])
    elif name == "screenshot":
        # Returned as a real image block. Handing back a base64 data: URI as
        # text made the model read ~250k tokens of characters instead of
        # looking at a picture — slow, expensive, and much worse at the task.
        data, mime = await asyncio.to_thread(
            _screenshot,
            int(arguments.get("monitor", 0)),
            int(arguments.get("max_width", 1280)),
        )
        return [ImageContent(type="image", data=data, mimeType=mime)]
    elif name == "list_windows":
        result = _list_windows()
    elif name == "clipboard":
        result = await asyncio.to_thread(_clipboard, arguments["action"], arguments.get("text", ""))
    elif name == "notify":
        result = await asyncio.to_thread(_notify, arguments["title"], arguments["message"])
    elif name == "focus_window":
        result = await asyncio.to_thread(_window_action, arguments["title"], "focus")
    elif name == "close_window":
        result = await asyncio.to_thread(_window_action, arguments["title"], "close")
    elif name == "list_files":
        result = await asyncio.to_thread(
            _list_files, arguments["path"], arguments.get("pattern", "*"), int(arguments.get("limit", 40))
        )
    elif name == "read_text_file":
        result = await asyncio.to_thread(
            _read_text_file, arguments["path"], int(arguments.get("max_chars", 4000))
        )
    elif name == "system_status":
        result = await asyncio.to_thread(
            _system_status, bool(arguments.get("include_processes", False))
        )
    else:
        result = f"[unknown tool: {name}]"
    return [TextContent(type="text", text=result)]


async def _amain() -> None:
    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
