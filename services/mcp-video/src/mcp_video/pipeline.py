"""Script to finished film.

The join between everything else: cast the voices, time the words, stage each
beat, draw the frames, encode.

Two decisions shape the whole thing. First, audio is authoritative — a scene
lasts exactly as long as its narration, never a fixed guess, so picture and
voice can never drift apart over a ten-minute run. Second, visual beats drive
*staging* rather than illustration: "the sun churning with orange plasma"
cannot be drawn from stick primitives, but it can decide a theme, a camera
push and what stands in the frame. Trying to illustrate it literally is how a
stickman film ends up looking like a failed attempt at something else, instead
of a style.
"""

from __future__ import annotations

import asyncio
import math
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .render import Camera, Prop, Scene as World, THEMES, frame
from .rig import POSES, Pose, alive, blend, cycle, ease_in_out, solve, talking
from .script import Scene, Script

OUT = Path("data/videos")

# Casting. The narrator gets a measured read; other speakers get distinct
# voices so a two-hander is legible without naming who is talking.
VOICES: dict[str, str] = {
    "narrator": "en-US-AndrewNeural",
    "emma": "en-US-AvaNeural",
    "sam": "en-US-BrianNeural",
    "alex": "en-GB-RyanNeural",
    "maya": "en-GB-SoniaNeural",
}
DEFAULT_VOICE = "en-US-AndrewNeural"
_FALLBACKS = ["en-US-BrianNeural", "en-GB-SoniaNeural", "en-US-AvaNeural", "en-GB-RyanNeural"]


def voice_for(speaker: str, cast: dict[str, str] | None = None) -> str:
    key = speaker.strip().lower()
    if cast and key in cast:
        return cast[key]
    if key in VOICES:
        return VOICES[key]
    # Unnamed extras get a stable voice derived from the name, so the same
    # character sounds the same across scenes without being pre-registered.
    return _FALLBACKS[sum(map(ord, key)) % len(_FALLBACKS)]


# Words in a visual beat that imply staging. Deliberately small: this maps
# language onto the handful of things stick primitives can actually express.
_THEME_WORDS = {
    "night": ("night", "dark", "space", "stars", "black", "deep"),
    "day": ("day", "morning", "bright", "sunlit", "meadow", "office", "classroom"),
    "sunset": ("sunset", "dusk", "sunrise", "orange", "amber", "golden", "fiery", "aurora"),
    "void": ("void", "empty", "nothing", "abstract", "silhouette"),
}
_POSE_WORDS = {
    "walk": ("walk", "walks", "walking", "strolls", "approaches", "crosses"),
    "run": ("run", "runs", "running", "races", "rushes", "sprints"),
    "point": ("point", "points", "gestures at", "indicates", "shows"),
    "wave": ("wave", "waves", "greets", "hello"),
    "think": ("think", "thinks", "wonders", "considers", "puzzled"),
    "cheer": ("cheer", "celebrates", "triumph", "wins", "success", "excited"),
    "shrug": ("shrug", "shrugs", "unsure", "confused"),
    "jump": ("jump", "jumps", "leaps"),
    "crouch": ("crouch", "crouches", "ducks", "kneels"),
    "fall": ("fall", "falls", "collapses", "tumbles"),
}
_PROP_WORDS = {
    "tree": ("tree", "forest", "wood", "park"),
    "building": ("building", "city", "tower", "skyline", "office"),
    "rock": ("rock", "mountain", "cliff", "stone", "boulder"),
    "sign": ("sign", "signpost", "board", "notice"),
    "box": ("box", "crate", "block", "cube", "card"),
}
_PUSH_WORDS = ("closer", "push in", "zoom in", "close up", "tightens")
_PULL_WORDS = ("pulls back", "drifts back", "zoom out", "wide", "shrinks", "away")


def _match(text: str, table: dict[str, tuple[str, ...]]) -> str | None:
    lowered = text.lower()
    for key, needles in table.items():
        if any(n in lowered for n in needles):
            return key
    return None


@dataclass(slots=True)
class Staging:
    """What one beat asks for, reduced to things that can be drawn."""

    theme: str = "night"
    pose: str = "talk"
    props: list[Prop] = field(default_factory=list)
    zoom_from: float = 1.0
    zoom_to: float = 1.0
    pan: float = 0.0


def stage(beat: str, previous: Staging | None = None) -> Staging:
    """Turn a written beat into staging."""
    base = previous.theme if previous else "night"
    s = Staging(theme=_match(beat, _THEME_WORDS) or base,
                pose=_match(beat, _POSE_WORDS) or "talk")

    if (prop := _match(beat, _PROP_WORDS)) is not None:
        s.props = [
            Prop(kind=prop, x=260, scale=1.0, depth=1.5),
            Prop(kind=prop, x=1500, scale=0.8, depth=2.1),
        ]

    lowered = beat.lower()
    if any(w in lowered for w in _PUSH_WORDS):
        s.zoom_from, s.zoom_to = 1.0, 1.28
    elif any(w in lowered for w in _PULL_WORDS):
        s.zoom_from, s.zoom_to = 1.25, 0.95
    s.pan = 240.0 if s.pose in ("walk", "run") else 60.0
    return s


async def _speak(text: str, voice: str, path: Path, rate: str = "+6%") -> None:
    import edge_tts

    comm = edge_tts.Communicate(text, voice, rate=rate)
    buf = bytearray()
    async for chunk in comm.stream():
        if chunk["type"] == "audio":
            buf.extend(chunk["data"])
    path.write_bytes(bytes(buf))


def _duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(out.stdout.strip() or 0.0)


def _word_times(wav: Path, model) -> list[tuple[str, float, float]]:
    segments, _ = model.transcribe(str(wav), word_timestamps=True)
    return [(w.word.strip(), w.start, w.end) for s in segments for w in (s.words or [])]


@dataclass(slots=True)
class SceneAudio:
    scene: Scene
    audio: Path
    seconds: float
    words: list[tuple[str, float, float]]


async def voice_scenes(script: Script, work: Path, cast: dict[str, str] | None,
                       transcriber=None) -> list[SceneAudio]:
    """Narrate every scene and time its words.

    Each spoken line is synthesised separately so speakers keep their own
    voice, then concatenated — the scene's length falls out of the audio rather
    than being decided in advance.
    """
    out: list[SceneAudio] = []

    for scene in script.scenes:
        parts: list[Path] = []
        for i, line in enumerate(scene.spoken):
            piece = work / f"s{scene.index}_l{i}.mp3"
            await _speak(line.text, voice_for(line.speaker, cast), piece)
            parts.append(piece)

        joined = work / f"scene{scene.index}.mp3"
        if not parts:
            # A silent scene still needs a duration, or it vanishes.
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                 "-i", "anullsrc=r=24000:cl=mono", "-t", "2.5", str(joined)],
                check=True,
            )
        elif len(parts) == 1:
            shutil.copyfile(parts[0], joined)
        else:
            listing = work / f"scene{scene.index}.txt"
            listing.write_text(
                "\n".join(f"file '{p.as_posix()}'" for p in parts), encoding="utf-8"
            )
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                 "-i", str(listing), "-c", "copy", str(joined)],
                check=True,
            )

        words: list[tuple[str, float, float]] = []
        if transcriber is not None and scene.spoken:
            wav = work / f"scene{scene.index}.wav"
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-i", str(joined),
                 "-ar", "16000", "-ac", "1", str(wav)],
                check=True,
            )
            words = _word_times(wav, transcriber)

        out.append(SceneAudio(scene, joined, _duration(joined), words))
    return out


def _pose_at(staging: Staging, t: float, seconds: float, loudness: float) -> Pose:
    """The figure's pose partway through a scene."""
    if staging.pose == "walk":
        pose = cycle(POSES["walk_a"], POSES["walk_b"], t * 3.2)
    elif staging.pose == "run":
        pose = cycle(POSES["run_a"], POSES["run_b"], t * 5.0)
    else:
        target = POSES.get(staging.pose, POSES["talk"])
        # Ease into the gesture over the first beat, so it lands rather than
        # appearing fully formed on the cut.
        pose = blend(POSES["idle"], target, min(1.0, t / 0.55))

    pose = alive(pose, t, energy=1.0)
    return talking(pose, t, loudness) if staging.pose in ("talk", "point", "think") else pose


def render_scene(sa: SceneAudio, work: Path, size: tuple[int, int], fps: int,
                 start_index: int, envelope=None) -> int:
    """Draw every frame of one scene. Returns how many were written."""
    beats = sa.scene.beats or ["a plain stage"]
    per_beat = max(0.9, sa.seconds / len(beats))

    stagings: list[Staging] = []
    previous: Staging | None = None
    for beat in beats:
        previous = stage(beat, previous)
        stagings.append(previous)

    total = max(1, int(sa.seconds * fps))
    on_screen = sa.scene.on_screen_text

    for i in range(total):
        t = i / fps
        which = min(len(stagings) - 1, int(t / per_beat))
        staging = stagings[which]
        local = t - which * per_beat
        progress = min(1.0, local / per_beat)

        loudness = envelope(t) if envelope else 0.55
        pose = _pose_at(staging, local, per_beat, loudness)

        zoom = staging.zoom_from + (staging.zoom_to - staging.zoom_from) * ease_in_out(progress)
        camera = Camera(x=staging.pan * t, zoom=zoom)
        world = World(theme=staging.theme, props=staging.props)

        # Walkers travel; everyone else holds centre with a slight drift.
        if staging.pose in ("walk", "run"):
            fx = 0.24 + 0.5 * ease_in_out(min(1.0, t / max(1.0, sa.seconds * 0.85)))
        else:
            fx = 0.5 + math.sin(t * 0.35) * 0.012

        img = frame(size, world, camera, t,
                    figures=[(solve(pose), fx, 0.615, 1.25)],
                    words=sa.words)

        if on_screen:
            _stamp(img, on_screen, t, per_beat * len(stagings))

        img.save(work / f"f{start_index + i:06d}.png")
    return total


def _stamp(img, text: str, t: float, seconds: float) -> None:
    """On-screen text, held for the middle of the shot and eased in and out.

    Kept away from the caption band so the two never collide.
    """
    from PIL import ImageDraw

    show_from, show_to = seconds * 0.18, seconds * 0.82
    if not (show_from <= t <= show_to):
        return
    fade = min(1.0, (t - show_from) / 0.4, (show_to - t) / 0.4)
    if fade <= 0:
        return

    from .render import caption_font

    w, h = img.size
    font = caption_font(max(40, int(h * 0.085)))
    d = ImageDraw.Draw(img)
    tw = d.textlength(text, font=font)
    x, y = (w - tw) / 2, h * 0.17
    shade = int(230 * fade)
    d.text((x + 3, y + 3), text, font=font, fill=(0, 0, 0))
    d.text((x, y), text, font=font, fill=(shade, shade, shade))


def encode(frames_dir: Path, audio: Path, out: Path, fps: int, crf: int = 18) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error",
         "-framerate", str(fps), "-i", str(frames_dir / "f%06d.png"),
         "-i", str(audio),
         "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
         "-pix_fmt", "yuv420p", "-profile:v", "high",
         "-c:a", "aac", "-b:a", "192k", "-shortest", str(out)],
        check=True,
    )
    return out


async def produce(script: Script, name: str, size: tuple[int, int] = (1920, 1080),
                  fps: int = 30, cast: dict[str, str] | None = None,
                  transcriber=None, progress=None) -> dict:
    """Run the whole pipeline and return what was made."""
    work = Path(tempfile.mkdtemp(prefix="jarvis_video_"))
    try:
        if progress:
            progress("narrating")
        scenes = await voice_scenes(script, work, cast, transcriber)

        if progress:
            progress("rendering")
        index = 0
        for sa in scenes:
            index += render_scene(sa, work, size, fps, index)

        listing = work / "all.txt"
        listing.write_text(
            "\n".join(f"file '{sa.audio.as_posix()}'" for sa in scenes), encoding="utf-8"
        )
        track = work / "track.mp3"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
             "-i", str(listing), "-c", "copy", str(track)],
            check=True,
        )

        if progress:
            progress("encoding")
        out = encode(work, track, OUT / f"{name}.mp4", fps)

        return {
            "path": str(out),
            "scenes": len(scenes),
            "frames": index,
            "seconds": round(index / fps, 2),
            "size": f"{size[0]}x{size[1]}",
            "fps": fps,
            "bytes": out.stat().st_size,
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)
