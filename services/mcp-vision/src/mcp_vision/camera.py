"""Getting a picture out of the webcam, finding faces, and telling them apart.

Camera access is deliberately short-lived: open, grab, release. Holding the
device open would mean nothing else on the machine could use it, and a webcam
that silently belongs to Jarvis forever is worse behaviour than one that takes
an extra 200ms per look. The first frames off a sensor are usually black or
badly exposed, so a few are discarded before the one that gets kept.

Faces use YuNet for detection and SFace for identity, both from the OpenCV Zoo.
OpenCV 5 stopped bundling the old Haar cascades, and these are better anyway:
Haar misses profiles and false-positives on patterned backgrounds, while YuNet
returns landmarks that SFace needs to align a crop before comparing it.

The important behaviour here is what happens when a model is missing. Returning
"no faces" would be indistinguishable from an empty room, which is a confident
wrong answer to a question about who is present. It raises instead.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

FACES_DIR = Path(os.environ.get("JARVIS_FACES_DIR", "data/faces"))
MODELS_DIR = Path(os.environ.get("JARVIS_MODELS_DIR", "data/models"))

YUNET = MODELS_DIR / "face_detection_yunet_2023mar.onnx"
SFACE = MODELS_DIR / "face_recognition_sface_2021dec.onnx"

# SFace cosine similarity above this means "same person" per the model card.
# Deliberately not tunable from a tool call: a threshold that can be argued
# down on request is not a threshold.
SAME_PERSON_COSINE = 0.363

_WARMUP_FRAMES = 5
_DETECT_CONFIDENCE = 0.7

#: Detection runs on a copy no wider than this. See detect_faces for why.
DETECT_MAX_WIDTH = 640


class CameraUnavailable(RuntimeError):
    """No camera could be opened."""


class DetectorUnavailable(RuntimeError):
    """A face model is missing, so presence cannot be determined."""


@dataclass(slots=True)
class Face:
    x: int
    y: int
    w: int
    h: int
    score: float
    row: np.ndarray  # raw YuNet detection, needed by SFace for alignment

    @property
    def area(self) -> int:
        return self.w * self.h


#: What to ask the camera for. Left at the driver default a webcam hands back
#: 640x480, which for face work is the difference between recognising someone
#: across the room and only when they lean in — a face needs roughly 100px
#: across to identify, and at 480p that runs out at about two metres.
#:
#: Overridable because the right answer is per-camera: measured on the LifeCam
#: HD-3000, 1280x720 is its native ceiling and runs at the same 15.5fps as
#: 640x480, so the extra pixels are free. MJPG was measured too and changed
#: nothing on this hardware, so the format is left alone.
FALLBACK_RESOLUTION = (1280, 720)


def default_resolution() -> tuple[int, int]:
    """The mode to request, read when it is needed rather than at import.

    Core exports .env into the environment as it starts, which can land after
    this module is first imported; reading at call time means a configured
    value is never missed because of import order.
    """
    try:
        width = int(os.environ.get("JARVIS_CAMERA_WIDTH") or 0)
        height = int(os.environ.get("JARVIS_CAMERA_HEIGHT") or 0)
    except ValueError:
        return FALLBACK_RESOLUTION
    if width > 0 and height > 0:
        return width, height
    return FALLBACK_RESOLUTION


def _open(index: int, width: int = 0, height: int = 0):
    # CAP_DSHOW avoids the multi-second MSMF initialisation stall on Windows,
    # but is not always able to capture by index — fall back rather than fail.
    backends = [cv2.CAP_DSHOW, cv2.CAP_ANY] if os.name == "nt" else [cv2.CAP_ANY]
    for backend in backends:
        cap = cv2.VideoCapture(index, backend)
        if cap.isOpened():
            # Before the first read, never after: changing resolution mid-stream
            # crashes the MSMF backend outright.
            want_w, want_h = default_resolution()
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, width or want_w)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height or want_h)
            return cap
        cap.release()
    raise CameraUnavailable(
        f"could not open camera {index}. It may be in use by another application, "
        "or blocked by Windows camera privacy settings."
    )


def resolution_of(frame) -> tuple[int, int]:
    """Width and height of a captured frame.

    Read from the frame rather than asked of the driver: a camera will happily
    accept a mode it cannot deliver and quietly hand back a smaller one.
    """
    height, width = frame.shape[:2]
    return width, height


def capture(index: int = 0):
    """Grab one settled frame. Returns a BGR numpy array."""
    cap = _open(index)
    try:
        frame = None
        for _ in range(_WARMUP_FRAMES):
            ok, candidate = cap.read()
            if ok:
                frame = candidate
        if frame is None:
            raise CameraUnavailable(f"camera {index} opened but returned no frames")
        return frame
    finally:
        cap.release()


def save_jpeg(frame, path: Path, quality: int = 85) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise RuntimeError("failed to encode frame as JPEG")
    path.write_bytes(buffer.tobytes())
    return path


def models_present() -> tuple[bool, str]:
    missing = [p.name for p in (YUNET, SFACE) if not p.exists()]
    if missing:
        return False, (
            "missing face model(s): "
            + ", ".join(missing)
            + f". Expected in {MODELS_DIR.resolve()} — download from the OpenCV Zoo."
        )
    return True, ""


def _detector(width: int, height: int):
    if not YUNET.exists():
        raise DetectorUnavailable(
            f"face detector model not found at {YUNET}. Cannot tell whether anyone "
            "is present — this is a missing model, not an empty room."
        )
    det = cv2.FaceDetectorYN.create(str(YUNET), "", (width, height))
    det.setScoreThreshold(_DETECT_CONFIDENCE)
    return det


def detect_faces(frame) -> list[Face]:
    """Find faces with YuNet. Raises if the model is unavailable.

    Detection runs on a downscaled copy and the coordinates are scaled back.
    YuNet is trained on modest face sizes, and someone sitting close at 720p
    fills 400px or more of the frame — far enough outside that range that the
    same face scored 0.43 on one frame and 0.82 on the next, while at 640px
    wide it scores 0.91 every time. Measured, not assumed.

    The full-resolution frame is still what gets cropped for recognition, so
    the extra pixels go where they matter and detection gets a proxy it can
    actually read.
    """
    height, width = frame.shape[:2]
    scale = min(1.0, DETECT_MAX_WIDTH / width) if width else 1.0

    if scale < 1.0:
        small = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    else:
        small = frame
    sh, sw = small.shape[:2]

    det = _detector(sw, sh)
    det.setInputSize((sw, sh))
    _, raw = det.detect(small)
    if raw is None:
        return []

    out: list[Face] = []
    for row in raw:
        if scale < 1.0:
            # Everything but the trailing score is a coordinate, landmarks
            # included — SFace aligns from those, so they have to come back to
            # full-resolution space too or the crop is subtly wrong.
            row = row.copy()
            row[:-1] = row[:-1] / scale
        x, y, w, h = (int(v) for v in row[:4])
        out.append(Face(x=x, y=y, w=w, h=h, score=float(row[-1]), row=row))
    return out


def largest_face(frame) -> Face | None:
    """The nearest face, which is the one a person is presenting to the camera."""
    faces = detect_faces(frame)
    return max(faces, key=lambda f: f.area) if faces else None


def crop(frame, face: Face, pad: float = 0.25):
    """Cut a face out with margin, so hair and chin survive the crop."""
    h, w = frame.shape[:2]
    dx, dy = int(face.w * pad), int(face.h * pad)
    x0, y0 = max(0, face.x - dx), max(0, face.y - dy)
    x1, y1 = min(w, face.x + face.w + dx), min(h, face.y + face.h + dy)
    return frame[y0:y1, x0:x1]


def annotate(frame, faces: list[Face], labels: list[str] | None = None):
    """Draw boxes, so a returned image shows what was actually detected."""
    out = frame.copy()
    for i, f in enumerate(faces):
        cv2.rectangle(out, (f.x, f.y), (f.x + f.w, f.y + f.h), (255, 179, 64), 2)
        if labels and i < len(labels):
            cv2.putText(
                out, labels[i], (f.x, max(18, f.y - 8)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 179, 64), 2, cv2.LINE_AA,
            )
    return out


# ------------------------------------------------------------------ identity


def _recognizer():
    if not SFACE.exists():
        raise DetectorUnavailable(f"face recognition model not found at {SFACE}")
    return cv2.FaceRecognizerSF.create(str(SFACE), "")


def embed(frame, face: Face) -> np.ndarray:
    """A face's feature vector, aligned first using YuNet's landmarks."""
    rec = _recognizer()
    aligned = rec.alignCrop(frame, face.row)
    return rec.feature(aligned).flatten().copy()


def similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Cosine similarity between two face embeddings."""
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    return float(np.dot(a, b) / denom) if denom else 0.0


def save_embedding(name: str, vector: np.ndarray) -> Path:
    FACES_DIR.mkdir(parents=True, exist_ok=True)
    path = FACES_DIR / f"{name}.npy"
    np.save(path, vector)
    return path


def load_embeddings() -> dict[str, np.ndarray]:
    if not FACES_DIR.is_dir():
        return {}
    out: dict[str, np.ndarray] = {}
    for path in sorted(FACES_DIR.glob("*.npy")):
        try:
            out[path.stem] = np.load(path)
        except (OSError, ValueError):
            continue
    return out


def identify(vector: np.ndarray) -> tuple[str | None, float]:
    """Best enrolled match, or (None, best_score) if nobody is close enough."""
    known = load_embeddings()
    if not known:
        return None, 0.0
    name, score = max(
        ((n, similarity(vector, v)) for n, v in known.items()), key=lambda p: p[1]
    )
    return (name, score) if score >= SAME_PERSON_COSINE else (None, score)


def list_cameras(limit: int = 4) -> list[int]:
    """Indices that actually open. Probing is the only reliable way on Windows."""
    found: list[int] = []
    for i in range(limit):
        try:
            cap = _open(i)
        except CameraUnavailable:
            continue
        found.append(i)
        cap.release()
    return found
