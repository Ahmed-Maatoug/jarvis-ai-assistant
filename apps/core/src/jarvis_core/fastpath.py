"""Answer the commands you say most often without involving a language model.

"Open Notepad" does not need reasoning. Routing it through the model costs
~1.8s; matching it here and calling the tool directly costs under 200ms, and
that difference is most of what separates an assistant that feels instant from
one that feels merely quick.

Deliberately narrow. Every pattern here is unambiguous and non-destructive —
launching an app, reading the clock, changing volume. Anything with room for
interpretation falls through to the model, because a fast wrong answer is worse
than a slow right one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Awaitable, Callable

from . import logging as jlog

log = jlog.get(__name__)


@dataclass(slots=True)
class FastPathResult:
    """A resolved command: what to say, and optionally a tool to run."""

    speech: str
    tool: str | None = None
    args: dict = field(default_factory=dict)
    intent: str = ""


# Apps we are willing to launch by name. An allowlist rather than passing
# arbitrary strings to the shell — this path bypasses the model, so it must not
# become a way to execute anything that rhymes with an app name.
_APPS: dict[str, str] = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "files": "explorer.exe",
    "task manager": "taskmgr.exe",
    "terminal": "wt.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "powershell": "powershell.exe",
    "chrome": "chrome.exe",
    "browser": "chrome.exe",
    "firefox": "firefox.exe",
    "edge": "msedge.exe",
    "discord": "discord.exe",
    "spotify": "spotify.exe",
    "steam": "steam.exe",
    "vscode": "code.exe",
    "code": "code.exe",
    "settings": "ms-settings:",
}

# Volume/media keys, driven through a tiny PowerShell WScript call so we don't
# need an extra dependency for something this small.
_MEDIA_KEYS = {
    "volume_up": "$(New-Object -ComObject WScript.Shell).SendKeys([char]175)",
    "volume_down": "$(New-Object -ComObject WScript.Shell).SendKeys([char]174)",
    "mute": "$(New-Object -ComObject WScript.Shell).SendKeys([char]173)",
    "play_pause": "$(New-Object -ComObject WScript.Shell).SendKeys([char]179)",
    "next_track": "$(New-Object -ComObject WScript.Shell).SendKeys([char]176)",
    "prev_track": "$(New-Object -ComObject WScript.Shell).SendKeys([char]177)",
}

_OPEN_VERBS = r"(?:open|launch|start|run|fire up)"
_AR_OPEN = r"(?:افتح|شغل)"


def _clean(text: str) -> str:
    t = text.strip().lower()
    t = re.sub(r"^(?:hey |ok |okay )?jarvis[,\s]+", "", t)
    return re.sub(r"[.!?]+$", "", t).strip()


def _spoken_time(now: datetime, locale: str) -> str:
    hhmm = now.strftime("%I:%M %p").lstrip("0")
    if locale.startswith("ar"):
        return f"الساعة {now.strftime('%H:%M')}"
    if locale.startswith("fr"):
        return f"Il est {now.strftime('%H:%M')}"
    if locale.startswith("es"):
        return f"Son las {now.strftime('%H:%M')}"
    if locale.startswith("de"):
        return f"Es ist {now.strftime('%H:%M')}"
    return f"It's {hhmm}."


def _spoken_date(now: datetime, locale: str) -> str:
    if locale.startswith("ar"):
        return now.strftime("%Y-%m-%d")
    return now.strftime("It's %A, %d %B %Y.").replace(" 0", " ")


def match(text: str, locale: str = "en") -> FastPathResult | None:
    """Resolve a command locally, or return None to let the model handle it."""
    t = _clean(text)
    if not t or len(t) > 80:
        return None

    # --- clock ---
    if re.fullmatch(r"(?:what(?:'s| is) the )?time(?: is it)?|what time is it|كم الساعة|quelle heure est-il", t):
        return FastPathResult(_spoken_time(datetime.now(), locale), intent="time")

    if re.fullmatch(r"(?:what(?:'s| is) (?:the |today'?s )?date|what day is it|ما هو التاريخ)", t):
        return FastPathResult(_spoken_date(datetime.now(), locale), intent="date")

    # --- launch an app ---
    m = re.fullmatch(rf"{_OPEN_VERBS}\s+(?:the\s+)?(.+)", t) or re.fullmatch(rf"{_AR_OPEN}\s+(.+)", t)
    if m:
        name = m.group(1).strip()
        target = _APPS.get(name)
        if target:
            return FastPathResult(
                speech=_ack_open(name, locale),
                tool="open_path",
                args={"path": target},
                intent="open_app",
            )
        return None  # unknown app — let the model work out what was meant

    # --- volume and media ---
    for intent, pattern in (
        ("volume_up", r"(?:turn |)volume up|louder|ارفع الصوت"),
        ("volume_down", r"(?:turn |)volume down|quieter|turn it down|اخفض الصوت"),
        ("mute", r"mute|unmute|silence|اكتم"),
        ("play_pause", r"play|pause|resume"),
        ("next_track", r"next(?: track| song)?|skip"),
        ("prev_track", r"(?:previous|last)(?: track| song)?|go back a track"),
    ):
        if re.fullmatch(pattern, t):
            return FastPathResult(
                speech=_ack_media(intent, locale),
                tool="run_shell",
                args={"command": f'powershell -NoProfile -Command "{_MEDIA_KEYS[intent]}"'},
                intent=intent,
            )

    # --- lock the machine ---
    if re.fullmatch(r"lock(?: the)?(?: screen| pc| computer)?|اقفل الشاشة", t):
        return FastPathResult(
            speech="Locking up." if not locale.startswith("ar") else "جارٍ القفل.",
            tool="run_shell",
            args={"command": "rundll32.exe user32.dll,LockWorkStation"},
            intent="lock",
        )

    return None


def _ack_open(name: str, locale: str) -> str:
    if locale.startswith("ar"):
        return f"جارٍ فتح {name}."
    if locale.startswith("fr"):
        return f"J'ouvre {name}."
    if locale.startswith("es"):
        return f"Abriendo {name}."
    if locale.startswith("de"):
        return f"Öffne {name}."
    return f"Opening {name}."


def _ack_media(intent: str, locale: str) -> str:
    english = {
        "volume_up": "Volume up.",
        "volume_down": "Volume down.",
        "mute": "Muted.",
        "play_pause": "Done.",
        "next_track": "Skipping.",
        "prev_track": "Going back.",
    }[intent]
    if locale.startswith("ar"):
        return {"volume_up": "تم رفع الصوت.", "volume_down": "تم خفض الصوت."}.get(intent, "تم.")
    return english


ToolRunner = Callable[[str, dict], Awaitable[tuple[str, bool]]]


async def execute(result: FastPathResult, run_tool: ToolRunner) -> str:
    """Run the matched command. Returns what Jarvis should say."""
    if not result.tool:
        return result.speech
    try:
        _out, is_error = await run_tool(result.tool, result.args)
    except Exception as exc:  # noqa: BLE001
        log.warning("fastpath.tool_failed", intent=result.intent, error=str(exc)[:200])
        return "That didn't work."
    if is_error:
        return "That didn't work."
    return result.speech
