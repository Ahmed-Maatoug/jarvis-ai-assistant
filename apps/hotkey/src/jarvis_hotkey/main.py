"""Global hotkey process — Ctrl+Alt+Space triggers listen-now event to voice.

Phase 1: simple beep + prints. Phase 2 wires this into apps/voice via a local
socket to force-open the mic and skip wake word.
"""

from __future__ import annotations

import sys

try:
    from pynput import keyboard  # type: ignore
except ImportError:
    print("pynput not installed", file=sys.stderr)
    sys.exit(1)


def _on_activate() -> None:
    print("[hotkey] listen-now")


def main() -> None:
    combo = keyboard.HotKey.parse("<ctrl>+<alt>+<space>")
    hotkey = keyboard.HotKey(combo, _on_activate)

    def _for_canonical(f):
        return lambda k: f(listener.canonical(k))

    with keyboard.Listener(
        on_press=_for_canonical(hotkey.press),
        on_release=_for_canonical(hotkey.release),
    ) as listener:
        print("[hotkey] Ctrl+Alt+Space armed. Ctrl+C to quit.", flush=True)
        try:
            listener.join()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
