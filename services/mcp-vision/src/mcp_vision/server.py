"""mcp-vision — Jarvis can see.

The high-value tool here is `look`: grab a frame and hand it back as an image
so the model can actually look at the room, the desk, the screen, the part you
are holding up. That single capability covers most of what people mean by "it
can see".

Face handling is deliberately split. `who_is_there` answers whether a person is
present, which is cheap and reliable. Identity is returned as a picture for the
model to judge against an enrolled reference rather than as a confident yes -
a face check is defeated by a printed photograph, so it is a convenience signal
and is never presented as an authentication result.
"""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timezone
from pathlib import Path

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import ImageContent, TextContent, Tool

from .camera import (
    FACES_DIR,
    SAME_PERSON_COSINE,
    CameraUnavailable,
    DetectorUnavailable,
    annotate,
    capture,
    load_embeddings,
    resolution_of,
    crop,
    detect_faces,
    embed,
    identify,
    largest_face,
    list_cameras,
    models_present,
    save_embedding,
    save_jpeg,
)

app = Server("mcp-vision")
SHOTS = Path("data/vision")


def _image(jpeg: bytes) -> ImageContent:
    return ImageContent(
        type="image", data=base64.b64encode(jpeg).decode(), mimeType="image/jpeg"
    )


def _encode(frame) -> bytes:
    import cv2

    ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    if not ok:
        raise RuntimeError("failed to encode frame")
    return buf.tobytes()


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="look",
            description=(
                "Take a photo with the webcam and look at it.\n\n"
                "Use this whenever the answer depends on the physical world: what is on "
                "the desk, whether something is plugged in, what the part in front of the "
                "camera looks like, whether anyone is in the room.\n\n"
                "The image comes back for you to examine directly - describe what you "
                "actually see, not what you expect to see."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "camera": {"type": "integer", "description": "Camera index, default 0."},
                    "save": {"type": "boolean", "description": "Keep a copy under data/vision."},
                },
            },
        ),
        Tool(
            name="who_is_there",
            description=(
                "Check whether a person is in front of the camera.\n\n"
                "Returns how many faces were found and an annotated image. This detects "
                "presence, not identity - do not treat it as authentication."
            ),
            inputSchema={
                "type": "object",
                "properties": {"camera": {"type": "integer"}},
            },
        ),
        Tool(
            name="enroll_face",
            description=(
                "Save a reference photo of a face under a name, so you can recognise "
                "that person later by comparing a fresh look against it."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "camera": {"type": "integer"},
                },
                "required": ["name"],
            },
        ),
        Tool(
            name="known_faces",
            description="Who has a reference photo enrolled.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="camera_status",
            description="Which cameras are available.",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list:
    index = int(arguments.get("camera", 0))

    if name == "look":
        try:
            frame = await asyncio.to_thread(capture, index)
        except CameraUnavailable as exc:
            return [TextContent(type="text", text=str(exc))]

        note = "Live view from the webcam."
        if arguments.get("save"):
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            path = await asyncio.to_thread(save_jpeg, frame, SHOTS / f"{stamp}.jpg")
            note += f" Saved to {path}."
        return [TextContent(type="text", text=note), _image(_encode(frame))]

    if name == "who_is_there":
        try:
            frame = await asyncio.to_thread(capture, index)
        except CameraUnavailable as exc:
            return [TextContent(type="text", text=str(exc))]

        try:
            faces = await asyncio.to_thread(detect_faces, frame)
        except DetectorUnavailable as exc:
            # Never answer "nobody there" when the detector is broken: that is
            # indistinguishable from an empty room and confidently wrong.
            return [TextContent(type="text", text=f"Cannot check: {exc}")]

        if not faces:
            return [
                TextContent(type="text", text="Nobody detected in front of the camera."),
                _image(_encode(frame)),
            ]

        labels: list[str] = []
        for face in faces:
            try:
                who, score = identify(await asyncio.to_thread(embed, frame, face))
            except DetectorUnavailable:
                who, score = None, 0.0
            labels.append(f"{who} {score:.2f}" if who else f"unknown {score:.2f}")

        marked = annotate(frame, faces, labels)
        plural = "face" if len(faces) == 1 else "faces"
        named = [lbl for lbl in labels if not lbl.startswith("unknown")]
        summary = f"{len(faces)} {plural} detected: {', '.join(labels)}."
        if named:
            summary += (
                "\n\nA face match is a convenience signal, not authentication - it is "
                "defeated by a printed photo. Ask for something spoken before anything "
                "destructive or private."
            )
        return [TextContent(type="text", text=summary), _image(_encode(marked))]

    if name == "enroll_face":
        raw = arguments["name"]
        person = "".join(c for c in raw if c.isalnum() or c in "-_ ").strip()
        if not person:
            return [TextContent(type="text", text="Give a name to enrol under.")]
        try:
            frame = await asyncio.to_thread(capture, index)
        except CameraUnavailable as exc:
            return [TextContent(type="text", text=str(exc))]

        try:
            face = await asyncio.to_thread(largest_face, frame)
        except DetectorUnavailable as exc:
            return [TextContent(type="text", text=f"Cannot enrol: {exc}")]

        if face is None:
            return [
                TextContent(
                    type="text",
                    text="No face found - look at the camera, with the room reasonably lit.",
                ),
                _image(_encode(frame)),
            ]

        cut = crop(frame, face)
        await asyncio.to_thread(save_jpeg, cut, FACES_DIR / f"{person}.jpg")
        try:
            vector = await asyncio.to_thread(embed, frame, face)
        except DetectorUnavailable as exc:
            return [TextContent(type="text", text=f"Saved a photo but cannot embed it: {exc}")]

        path = await asyncio.to_thread(save_embedding, person, vector)
        return [
            TextContent(
                type="text",
                text=(
                    f"Enrolled {person} (embedding at {path}). "
                    f"Recognition needs a cosine similarity of {SAME_PERSON_COSINE} to match."
                ),
            ),
            _image(_encode(cut)),
        ]

    if name == "known_faces":
        if not FACES_DIR.is_dir():
            return [TextContent(type="text", text="Nobody enrolled yet.")]
        names = sorted(p.stem for p in FACES_DIR.glob("*.npy"))
        text = "Enrolled: " + ", ".join(names) if names else "Nobody enrolled yet."
        return [TextContent(type="text", text=text)]

    if name == "camera_status":
        found = await asyncio.to_thread(list_cameras)
        ok, why = models_present()
        lines = [
            f"Cameras available at index: {found}"
            if found
            else (
                "No camera available. Check it is plugged in and that Windows "
                "camera privacy settings allow desktop apps to use it."
            ),
            "Face models: ready." if ok else f"Face models: {why}",
        ]
        if found:
            # Report what a frame actually measures rather than what was asked
            # for: a camera will accept a mode it cannot deliver and quietly
            # hand back a smaller one.
            try:
                frame = await asyncio.to_thread(capture, found[0])
                width, height = resolution_of(frame)
                lines.append(f"Capturing at {width}x{height}.")
                if width < 1280:
                    lines.append(
                        "  Below 720p a face further than about two metres is "
                        "too small to identify."
                    )
            except CameraUnavailable as exc:
                lines.append(f"Could not read a frame: {exc}")
        known = load_embeddings()
        lines.append("Enrolled faces: " + (", ".join(known) if known else "none yet"))
        return [TextContent(type="text", text="\n".join(lines))]

    return [TextContent(type="text", text=f"[unknown tool: {name}]")]


async def _amain() -> None:
    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
