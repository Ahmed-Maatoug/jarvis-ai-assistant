"""mcp-voiceid — knowing who is talking.

The counterpart to face recognition, for the times the camera is not there:
a laptop lid down, a phone in a pocket, the room dark. Same shape as the face
side deliberately — enrol a person, compare a sample, get a name and a score.

Like a face, a voice is a convenience signal and not authentication. It is
defeated by a recording. Anything that matters should still ask.
"""

from __future__ import annotations

import asyncio

import numpy as np
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from .voices import (
    MATCH_THRESHOLD,
    MIN_SECONDS,
    VOICES_DIR,
    ModelMissing,
    NotEnoughSpeech,
    embed,
    identify,
    load_voices,
    model_present,
    save_voice,
)

app = Server("mcp-voiceid")

RECORD_RATE = 16_000
DEFAULT_SECONDS = 4.0


class NoMicrophone(RuntimeError):
    """Nothing to record from."""


def _record(seconds: float) -> np.ndarray:
    """Capture from the default input device.

    Blocking on purpose — it is called through a thread, and a recording that
    returns early has nothing useful in it.
    """
    try:
        import sounddevice as sd
    except Exception as exc:  # noqa: BLE001
        raise NoMicrophone(f"sounddevice is unavailable: {exc}") from exc

    try:
        audio = sd.rec(
            int(seconds * RECORD_RATE), samplerate=RECORD_RATE, channels=1, dtype="float32"
        )
        sd.wait()
    except Exception as exc:  # noqa: BLE001
        raise NoMicrophone(
            f"could not record: {exc}. Check a microphone is connected and that "
            "Windows privacy settings allow desktop apps to use it."
        ) from exc
    return audio.ravel()


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="enroll_voice",
            description=(
                "Learn someone's voice from the microphone.\n\n"
                "Have them talk normally for a few seconds — the words do not "
                "matter, only the voice. Enrolling the same person again "
                "sharpens the match rather than replacing it, so a second pass "
                "in a different mood or room is worth doing."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "seconds": {"type": "number", "description": "Default 4."},
                },
                "required": ["name"],
            },
        ),
        Tool(
            name="who_is_speaking",
            description=(
                "Listen and say who it sounds like. Use when the camera cannot "
                "help — no line of sight, dark room, lid closed.\n\n"
                "Returns nobody rather than the closest guess when nothing is "
                "confident enough."
            ),
            inputSchema={
                "type": "object",
                "properties": {"seconds": {"type": "number", "description": "Default 4."}},
            },
        ),
        Tool(
            name="known_voices",
            description="Who Jarvis can recognise by voice.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="voice_status",
            description="Whether speaker recognition is ready, and who is enrolled.",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


def _explain(exc: Exception) -> str:
    if isinstance(exc, ModelMissing):
        return f"NOT READY: {exc}"
    if isinstance(exc, NotEnoughSpeech):
        return f"TOO SHORT: {exc}. Ask them to keep talking a moment longer."
    if isinstance(exc, NoMicrophone):
        return f"NO MICROPHONE: {exc}"
    return f"FAILED: {exc}"


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "voice_status":
        ok, why = model_present()
        known = load_voices()
        lines = [
            "Speaker model: ready." if ok else f"Speaker model: {why}",
            f"Enrolled voices: {', '.join(known) or 'none yet'}",
            f"Stored in {VOICES_DIR}.",
            f"A match needs a cosine similarity of {MATCH_THRESHOLD:g}.",
        ]
        return [TextContent(type="text", text="\n".join(lines))]

    if name == "known_voices":
        known = load_voices()
        if not known:
            return [TextContent(type="text", text="Nobody enrolled yet — use enroll_voice.")]
        return [TextContent(type="text", text="Known voices: " + ", ".join(known))]

    seconds = float(arguments.get("seconds") or DEFAULT_SECONDS)
    if seconds < MIN_SECONDS:
        seconds = MIN_SECONDS

    if name == "enroll_voice":
        person = str(arguments.get("name", "")).strip()
        if not person:
            return [TextContent(type="text", text="Needs a name to file the voice under.")]
        try:
            audio = await asyncio.to_thread(_record, seconds)
            vector = await asyncio.to_thread(embed, audio, RECORD_RATE)
            path = await asyncio.to_thread(save_voice, person, vector)
        except Exception as exc:  # noqa: BLE001
            return [TextContent(type="text", text=_explain(exc))]
        return [
            TextContent(
                type="text",
                text=(
                    f"Enrolled {person} (voiceprint at {path}).\n"
                    "Enrolling again in a different room or mood will sharpen it."
                ),
            )
        ]

    if name == "who_is_speaking":
        try:
            audio = await asyncio.to_thread(_record, seconds)
            vector = await asyncio.to_thread(embed, audio, RECORD_RATE)
        except Exception as exc:  # noqa: BLE001
            return [TextContent(type="text", text=_explain(exc))]

        who, score = identify(vector)
        if who is None:
            known = load_voices()
            if not known:
                return [
                    TextContent(type="text", text="Somebody spoke, but nobody is enrolled yet.")
                ]
            return [
                TextContent(
                    type="text",
                    text=(
                        f"Not anyone I know — closest was {score:.2f}, under the "
                        f"{MATCH_THRESHOLD:g} needed to say a name."
                    ),
                )
            ]
        return [
            TextContent(
                type="text",
                text=(
                    f"Sounds like {who} ({score:.2f}).\n\n"
                    "A voice match is a convenience signal, not authentication — a "
                    "recording defeats it. Ask for something else before anything "
                    "destructive or private."
                ),
            )
        ]

    return [TextContent(type="text", text=f"[unknown tool: {name}]")]


async def _amain() -> None:
    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
