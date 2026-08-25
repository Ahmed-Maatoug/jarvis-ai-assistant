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
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from .direct import Production, direct, placement, pose_for
from .render import Camera, Prop, Scene as World, frame
from .rig import ease_in_out, solve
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
# Default scenery per theme, so no scene is bare.
_AMBIENT = {
    "night": ("rock", "rock", "tree"),
    "day": ("tree", "tree", "building"),
    "sunset": ("rock", "tree", "rock"),
    "void": ("box", "box", "box"),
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

    # Named props win; otherwise the theme supplies scenery. Only dressing
    # the scenes that happen to say "tree" left most of a film standing on an
    # empty plain, which reads as unfinished rather than minimal.
    named = _match(beat, _PROP_WORDS)
    kinds = [named] * 3 if named else _AMBIENT.get(s.theme, ("rock", "rock", "tree"))
    s.props = [
        Prop(kind=kinds[0], x=180, scale=0.9, depth=1.6),
        Prop(kind=kinds[1], x=1180, scale=1.1, depth=2.2),
        Prop(kind=kinds[2], x=1720, scale=0.75, depth=2.8),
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


def envelope_of(audio: Path, fps: int) -> list[float]:
    """Per-frame loudness of a narration track, 0..1.

    The rig has always documented gesture as following the voice; it was being
    handed a constant, so a figure gestured identically through speech and
    silence. This closes that gap: RMS per frame, softened so a plosive does
    not throw the arms, and normalised against the track's own peak so a quiet
    read animates as much as a loud one.
    """
    import numpy as np

    try:
        import av

        with av.open(str(audio)) as container:
            stream = container.streams.audio[0]
            rate = stream.rate or 24000
            samples = []
            for frame in container.decode(stream):
                arr = frame.to_ndarray().astype(np.float32)
                samples.append(arr.mean(axis=0) if arr.ndim > 1 else arr)
        if not samples:
            return []
        signal = np.concatenate(samples)
    except Exception:  # noqa: BLE001
        return []

    if np.max(np.abs(signal)) > 1.5:
        signal = signal / 32768.0

    per_frame = max(1, int(rate / fps))
    usable = (len(signal) // per_frame) * per_frame
    if usable == 0:
        return []
    blocks = signal[:usable].reshape(-1, per_frame)
    rms = np.sqrt(np.mean(blocks**2, axis=1))

    peak = float(np.max(rms)) or 1.0
    level = np.clip(rms / peak, 0.0, 1.0)

    # Smooth over ~4 frames: speech is bursty and unsmoothed RMS reads as a
    # twitch rather than emphasis.
    kernel = np.ones(4) / 4.0
    return np.convolve(level, kernel, mode="same").tolist()


@dataclass(slots=True)
class SceneAudio:
    scene: Scene
    audio: Path
    seconds: float
    words: list[tuple[str, float, float]]
    envelope: list[float] = field(default_factory=list)


async def voice_scenes(script: Script, work: Path, cast: dict[str, str] | None,
                       transcriber=None, fps: int = 30) -> list[SceneAudio]:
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

        out.append(SceneAudio(scene, joined, _duration(joined), words,
                              envelope_of(joined, fps)))
    return out


def render_scene(sa: SceneAudio, sink, size: tuple[int, int], fps: int,
                 production: Production, previous_frame=None):
    """Draw one scene straight into the encoder.

    Frames are written to ffmpeg's stdin rather than to disk: eighteen thousand
    PNGs is four and a half gigabytes of temporary files for a ten-minute film,
    and none of it is wanted once encoded.

    Returns the last frame, so the next scene can dissolve out of it.
    """
    shots = direct(sa.scene, sa.seconds, production, stage)
    speakers = [line.speaker for line in sa.scene.spoken] or ["Narrator"]
    on_stage = production.cast(speakers)

    elapsed = 0.0
    last = previous_frame

    for shot in shots:
        frames = max(1, int(shot.seconds * fps))
        for i in range(frames):
            local = i / fps
            progress = min(1.0, local / max(0.1, shot.seconds))
            t = elapsed + local

            # Only the speaker of this shot gestures; the rest listen.
            for figure in on_stage:
                figure.speaking = figure.name == shot.speaker

            # Gesture follows the voice, as the rig has always described.
            frame_index = int((elapsed + local) * fps)
            loudness = (sa.envelope[frame_index]
                        if frame_index < len(sa.envelope) else 0.5)
            zoom = shot.zoom_from + (shot.zoom_to - shot.zoom_from) * ease_in_out(progress)
            camera = Camera(x=shot.pan * t, zoom=zoom)
            world = World(theme=shot.theme, props=shot.props)

            figures = []
            for figure in on_stage:
                fx, fy, fscale = placement(shot, figure, progress)
                pose = pose_for(shot, figure, local, loudness)
                figures.append((solve(pose), fx, fy, fscale, figure.facing))

            img = frame(size, world, camera, t, figures=figures, words=sa.words)

            if shot.on_screen_text:
                _stamp(img, shot.on_screen_text, local, shot.seconds)

            # Dissolve into the shot from whatever was on screen before it.
            if shot.dissolve_in and last is not None and local < shot.dissolve_in:
                k = local / shot.dissolve_in
                img = Image.blend(last, img, ease_in_out(k))

            sink.write(img.tobytes())
            last = img

        elapsed += frames / fps

    return last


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


def _open_encoder(size: tuple[int, int], fps: int, audio: Path, out: Path, crf: int = 18):
    """An ffmpeg process taking raw frames on stdin.

    Piping avoids writing every frame to disk. It also means a failed render
    leaves nothing behind to clean up.
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error",
         "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{size[0]}x{size[1]}", "-r", str(fps), "-i", "pipe:0",
         "-i", str(audio),
         "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
         "-pix_fmt", "yuv420p", "-profile:v", "high",
         "-c:a", "aac", "-b:a", "192k", "-shortest", str(out)],
        stdin=subprocess.PIPE,
    )


async def produce(script: Script, name: str, size: tuple[int, int] = (1920, 1080),
                  fps: int = 30, cast: dict[str, str] | None = None,
                  transcriber=None, progress=None) -> dict:
    """Run the whole pipeline and return what was made."""
    work = Path(tempfile.mkdtemp(prefix="jarvis_video_"))
    try:
        if progress:
            progress("narrating")
        scenes = await voice_scenes(script, work, cast, transcriber, fps)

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
            progress("rendering")

        out = OUT / f"{name}.mp4"
        encoder = _open_encoder(size, fps, track, out)

        # One Production for the whole film: figures keep their position,
        # facing and stance across every cut, which is what makes it read as
        # one continuous piece rather than a reel of separate clips.
        production = Production()
        frames = 0
        last = None
        try:
            for sa in scenes:
                # Rendering is heavy synchronous CPU work. Run on the event
                # loop it stalls everything core is doing — voice, the console,
                # every other tool — for the whole render. A sixteen-minute
                # freeze is not a background job.
                last = await asyncio.to_thread(
                    render_scene, sa, encoder.stdin, size, fps, production, last
                )
                frames += max(1, int(sa.seconds * fps))
        finally:
            if encoder.stdin:
                encoder.stdin.close()

        if progress:
            progress("encoding")
        if encoder.wait() != 0:
            raise RuntimeError("ffmpeg failed while encoding")

        return {
            "path": str(out),
            "scenes": len(scenes),
            "frames": frames,
            "seconds": round(sum(sa.seconds for sa in scenes), 2),
            "size": f"{size[0]}x{size[1]}",
            "fps": fps,
            "bytes": out.stat().st_size,
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)
