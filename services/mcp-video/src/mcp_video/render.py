"""Drawing a frame: the world behind the figure, the figure, and the captions.

Stick figures have no face and no clothing, so everything that carries meaning
has to come from silhouette, staging and the world around them. That makes the
background do real work rather than decorate — a horizon line and a couple of
parallax layers give depth and motion that the figure alone cannot.

Rendering is deliberately plain PIL. Every frame is drawn from numbers with no
external assets, so a video is reproducible from its script alone and there is
nothing to lose track of.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .rig import Skeleton, solve

Colour = tuple[int, int, int]


@dataclass(slots=True)
class Theme:
    sky_top: Colour = (10, 14, 22)
    sky_bottom: Colour = (22, 34, 48)
    ground: Colour = (16, 24, 34)
    horizon: Colour = (38, 58, 74)
    far: Colour = (24, 36, 50)
    near: Colour = (30, 46, 62)
    ink: Colour = (238, 246, 252)
    accent: Colour = (0, 217, 255)
    caption: Colour = (255, 255, 255)
    caption_active: Colour = (0, 217, 255)
    caption_box: Colour = (8, 12, 18)


THEMES: dict[str, Theme] = {
    "night": Theme(),
    "day": Theme(
        sky_top=(150, 196, 228), sky_bottom=(206, 228, 240), ground=(196, 206, 196),
        horizon=(140, 160, 156), far=(168, 186, 186), near=(150, 172, 170),
        ink=(24, 28, 34), accent=(220, 76, 60),
        caption=(255, 255, 255), caption_box=(18, 22, 28),
    ),
    "void": Theme(
        sky_top=(0, 0, 0), sky_bottom=(8, 8, 12), ground=(6, 6, 10),
        horizon=(40, 40, 48), far=(14, 14, 20), near=(20, 20, 28),
    ),
    "sunset": Theme(
        sky_top=(38, 22, 54), sky_bottom=(190, 92, 70), ground=(28, 18, 32),
        horizon=(120, 62, 66), far=(58, 32, 52), near=(42, 24, 42),
        accent=(255, 196, 92),
    ),
}


@dataclass(slots=True)
class Camera:
    """Where the world sits behind the figure.

    x pans, zoom scales. Both are eased by the caller, so a push-in is a value
    change rather than a special case in here.
    """

    x: float = 0.0
    zoom: float = 1.0
    shake: float = 0.0


@dataclass(slots=True)
class Prop:
    """Something standing in the world, at a depth that decides its parallax."""

    kind: str          # box | tree | building | rock | sign
    x: float
    scale: float = 1.0
    depth: float = 1.0  # 1 = with the figure, higher = further away


@dataclass(slots=True)
class Scene:
    theme: str = "night"
    props: list[Prop] = field(default_factory=list)
    ground_y: float = 0.78     # fraction of frame height
    caption_safe: float = 0.84


_GRADIENTS: dict[tuple[int, int, Colour, Colour], Image.Image] = {}


def _vertical_gradient(size: tuple[int, int], top: Colour, bottom: Colour) -> Image.Image:
    """A gradient built one row at a time, then stretched.

    Drawing a full-width line per row of a 1080p frame is thousands of draw
    calls; building a 1-pixel-wide strip and resizing is the same picture for a
    fraction of the cost, and it is done once per frame.
    """
    # Cached: the sky never changes within a theme, and rebuilding it per
    # frame was pure waste at eighteen thousand frames a film.
    key = (size[0], size[1], top, bottom)
    if (hit := _GRADIENTS.get(key)) is not None:
        return hit

    w, h = size
    strip = Image.new("RGB", (1, h))
    px = strip.load()
    for y in range(h):
        t = y / max(1, h - 1)
        px[0, y] = (
            int(top[0] + (bottom[0] - top[0]) * t),
            int(top[1] + (bottom[1] - top[1]) * t),
            int(top[2] + (bottom[2] - top[2]) * t),
        )
    gradient = strip.resize(size, Image.BILINEAR)
    _GRADIENTS[key] = gradient
    return gradient


def _draw_prop(d: ImageDraw.ImageDraw, prop: Prop, x: float, ground: float,
               theme: Theme, unit: float) -> None:
    colour = theme.far if prop.depth > 1.4 else theme.near
    s = unit * prop.scale / prop.depth

    if prop.kind == "tree":
        d.line([(x, ground), (x, ground - 90 * s)], fill=colour, width=max(2, int(7 * s)))
        d.ellipse([x - 46 * s, ground - 160 * s, x + 46 * s, ground - 70 * s], fill=colour)
    elif prop.kind == "building":
        h = 210 * s
        d.rectangle([x - 46 * s, ground - h, x + 46 * s, ground], fill=colour)
        for row in range(int(h // (26 * s))):
            for col in (-1, 1):
                wx = x + col * 20 * s
                wy = ground - h + 18 * s + row * 26 * s
                d.rectangle([wx - 7 * s, wy - 7 * s, wx + 7 * s, wy + 7 * s], fill=theme.horizon)
    elif prop.kind == "box":
        d.rectangle([x - 30 * s, ground - 58 * s, x + 30 * s, ground], fill=colour)
    elif prop.kind == "rock":
        d.polygon(
            [(x - 40 * s, ground), (x - 16 * s, ground - 34 * s),
             (x + 14 * s, ground - 40 * s), (x + 42 * s, ground)],
            fill=colour,
        )
    elif prop.kind == "sign":
        d.line([(x, ground), (x, ground - 96 * s)], fill=colour, width=max(2, int(6 * s)))
        d.rectangle([x - 44 * s, ground - 148 * s, x + 44 * s, ground - 92 * s], fill=colour)


def draw_world(img: Image.Image, scene: Scene, camera: Camera, t: float) -> None:
    w, h = img.size
    theme = THEMES.get(scene.theme, THEMES["night"])
    ground = h * scene.ground_y

    img.paste(_vertical_gradient((w, int(ground)), theme.sky_top, theme.sky_bottom), (0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle([0, ground, w, h], fill=theme.ground)
    d.line([(0, ground), (w, ground)], fill=theme.horizon, width=3)

    unit = h / 1080.0 * camera.zoom

    # Parallax: further layers move less, which is the whole illusion of depth.
    #
    # Drawn as rolling terrain rather than blocks. The first version stamped
    # rectangles, which gave depth but read as a crude cityscape in every
    # scene — wrong for a polar plain or a desert. A silhouette built from a
    # couple of out-of-phase sines costs the same and reads as landscape,
    # and the seed makes each layer's shape stable across frames so it
    # scrolls rather than boils.
    for depth, amp, period, colour in (
        (2.8, 46, 620, theme.far),
        (1.8, 78, 430, theme.near),
    ):
        offset = camera.x / depth
        points = [(0.0, float(h))]
        step = 14
        for px in range(0, w + step, step):
            phase = (px + offset) / period
            y = ground - (
                amp * unit * (0.55 + 0.45 * math.sin(phase * 2.0 * math.pi))
                + amp * 0.35 * unit * math.sin(phase * 5.3 * math.pi + depth)
            )
            points.append((float(px), y))
        points.append((float(w), float(h)))
        d.polygon(points, fill=colour)

    for prop in sorted(scene.props, key=lambda p: -p.depth):
        _draw_prop(d, prop, prop.x - camera.x / prop.depth, ground, theme, unit)


def draw_figure(img: Image.Image, skeleton: Skeleton, cx: float, cy: float,
                theme: Theme, unit: float, accent_arm: bool = True,
                facing: int = 1) -> None:
    """Draw a solved skeleton at a screen position.

    Joints get a dot as well as a line so limbs read as connected rather than
    as loose sticks that happen to touch — cheap, and it is most of what makes
    a stick figure look drawn rather than plotted.
    """
    d = ImageDraw.Draw(img)
    lw = max(3, int(7 * unit))

    def P(p: tuple[float, float]) -> tuple[float, float]:
        # Facing was tracked but never drawn, so a figure walking left still
        # faced right. Mirroring about its own centre costs one sign.
        return (cx + p[0] * unit * facing, cy + p[1] * unit)

    s = skeleton
    d.line([P(s.hip), P(s.neck)], fill=theme.ink, width=lw)
    d.line([P(s.l_shoulder), P(s.r_shoulder)], fill=theme.ink, width=lw)

    for a, b, colour in (
        (s.l_shoulder, s.l_elbow, theme.ink), (s.l_elbow, s.l_hand, theme.ink),
        (s.r_shoulder, s.r_elbow, theme.accent if accent_arm else theme.ink),
        (s.r_elbow, s.r_hand, theme.accent if accent_arm else theme.ink),
        (s.hip, s.l_knee, theme.ink), (s.l_knee, s.l_foot, theme.ink),
        (s.hip, s.r_knee, theme.ink), (s.r_knee, s.r_foot, theme.ink),
    ):
        d.line([P(a), P(b)], fill=colour, width=lw)

    for joint in (s.l_elbow, s.r_elbow, s.l_knee, s.r_knee, s.hip):
        x, y = P(joint)
        r = lw * 0.5
        d.ellipse([x - r, y - r, x + r, y + r], fill=theme.ink)

    hx, hy = P(s.head)
    r = 20 * unit
    d.ellipse([hx - r, hy - r, hx + r, hy + r], outline=theme.ink, width=lw)


_FONTS: dict[int, ImageFont.FreeTypeFont] = {}


def caption_font(size: int) -> ImageFont.FreeTypeFont:
    if size not in _FONTS:
        for name in ("segoeuib.ttf", "arialbd.ttf", "seguisb.ttf", "DejaVuSans-Bold.ttf"):
            try:
                _FONTS[size] = ImageFont.truetype(name, size)
                break
            except OSError:
                continue
        else:
            _FONTS[size] = ImageFont.load_default()
    return _FONTS[size]


def draw_caption(img: Image.Image, words: list[tuple[str, float, float]], t: float,
                 theme: Theme, y_frac: float = 0.84, window: int = 7) -> None:
    """Karaoke captions: a short window of words, the current one lit.

    A window rather than the whole line, because a wall of text pulls the eye
    off the animation, and because the highlight is only legible if there is
    little enough text to find it in.
    """
    active = next((w for w in words if w[1] <= t <= w[2] + 0.10), None)
    if active is None:
        return

    i = words.index(active)
    half = window // 2
    chunk = words[max(0, i - half): i + half + 1]

    w, h = img.size
    size = max(28, int(h * 0.052))
    font = caption_font(size)
    d = ImageDraw.Draw(img)

    text = " ".join(x[0] for x in chunk)
    total = d.textlength(text, font=font)
    x = (w - total) / 2
    y = h * y_frac

    pad = size * 0.45
    d.rectangle([x - pad, y - pad * 0.5, x + total + pad, y + size * 1.35],
                fill=theme.caption_box)

    for word in chunk:
        piece = word[0] + " "
        lit = word is active
        # A subtle shadow keeps captions legible over any background.
        d.text((x + 2, y + 2), word[0], font=font, fill=(0, 0, 0))
        d.text((x, y), word[0], font=font,
               fill=theme.caption_active if lit else theme.caption)
        x += d.textlength(piece, font=font)


def frame(size: tuple[int, int], scene: Scene, camera: Camera, t: float,
          figures: list[tuple[Skeleton, float, float, float]],
          words: list[tuple[str, float, float]] | None = None,
          glow: bool = True) -> Image.Image:
    """Compose one frame: world, figures, captions.

    `figures` is (skeleton, x, y, scale) in screen fractions, so staging is
    resolution-independent — the same scene renders at 720p or 4K unchanged.
    """
    w, h = size
    theme = THEMES.get(scene.theme, THEMES["night"])
    img = Image.new("RGB", size, theme.sky_top)

    draw_world(img, scene, camera, t)

    unit = h / 1080.0 * camera.zoom
    for entry in figures:
        skeleton, fx, fy, fscale = entry[:4]
        facing = entry[4] if len(entry) > 4 else 1
        draw_figure(img, skeleton, w * fx, h * fy, theme, unit * fscale, facing=facing)

    if glow and theme.accent != theme.ink:
        # A soft bloom so accent limbs carry. BoxBlur is several times faster
        # than Gaussian and indistinguishable once blended back at 18%.
        blurred = img.filter(ImageFilter.BoxBlur(radius=max(2, h // 300)))
        img = Image.blend(img, blurred, 0.18)

    if words:
        draw_caption(img, words, t, theme, scene.caption_safe)
    return img


def shake_offset(amount: float, t: float) -> tuple[float, float]:
    """Deterministic camera shake, so a re-render is identical."""
    if amount <= 0:
        return (0.0, 0.0)
    return (math.sin(t * 47.0) * amount, math.cos(t * 39.0) * amount)


def pose_at(skeleton_source, t: float) -> Skeleton:
    """Convenience for callers that hand in a pose function of time."""
    return solve(skeleton_source(t))
