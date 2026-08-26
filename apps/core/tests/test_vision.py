"""Tests for webcam sight and face identity.

Hardware is not exercised here — there is no camera in CI and a test that needs
someone to sit in front of one is not a test. What is checked is the reasoning
around the hardware: that a missing model is reported rather than being
reported as an empty room, and that identity is only claimed above threshold.
"""

from __future__ import annotations

import numpy as np
import pytest
from mcp_vision import camera as C


# ---------------------------------------------------------------- model absence


def test_missing_detector_raises_rather_than_reporting_an_empty_room(tmp_path, monkeypatch):
    # "No faces" and "the detector is broken" must never look the same, or a
    # question about who is present gets a confident wrong answer.
    monkeypatch.setattr(C, "YUNET", tmp_path / "absent.onnx")
    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    with pytest.raises(C.DetectorUnavailable, match="not a missing model|not found"):
        C.detect_faces(frame)


def test_models_present_names_what_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "YUNET", tmp_path / "yunet.onnx")
    monkeypatch.setattr(C, "SFACE", tmp_path / "sface.onnx")
    ok, why = C.models_present()
    assert ok is False
    assert "yunet.onnx" in why and "sface.onnx" in why


def test_models_present_is_happy_when_both_exist(tmp_path, monkeypatch):
    for attr in ("YUNET", "SFACE"):
        p = tmp_path / f"{attr}.onnx"
        p.write_bytes(b"x")
        monkeypatch.setattr(C, attr, p)
    assert C.models_present() == (True, "")


def test_missing_recogniser_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "SFACE", tmp_path / "absent.onnx")
    with pytest.raises(C.DetectorUnavailable):
        C._recognizer()


# ---------------------------------------------------------------- similarity


def test_identical_vectors_are_maximally_similar():
    v = np.array([1.0, 2.0, 3.0])
    assert C.similarity(v, v) == pytest.approx(1.0)


def test_orthogonal_vectors_score_zero():
    assert C.similarity(np.array([1.0, 0.0]), np.array([0.0, 1.0])) == pytest.approx(0.0)


def test_zero_vector_does_not_divide_by_zero():
    assert C.similarity(np.zeros(3), np.array([1.0, 2.0, 3.0])) == 0.0


# ---------------------------------------------------------------- identity


@pytest.fixture
def faces(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "FACES_DIR", tmp_path)
    return tmp_path


def test_no_enrolled_faces_means_no_match(faces):
    assert C.identify(np.array([1.0, 0.0, 0.0])) == (None, 0.0)


def test_a_close_enough_match_is_named(faces):
    C.save_embedding("ahmed", np.array([1.0, 0.0, 0.0]))
    who, score = C.identify(np.array([1.0, 0.02, 0.0]))
    assert who == "ahmed"
    assert score > C.SAME_PERSON_COSINE


def test_a_stranger_is_not_named_but_the_score_is_returned(faces):
    # Below threshold must return None — reporting the nearest enrolled person
    # regardless of distance is how face systems misidentify people.
    C.save_embedding("ahmed", np.array([1.0, 0.0, 0.0]))
    who, score = C.identify(np.array([0.0, 1.0, 0.0]))
    assert who is None
    assert score < C.SAME_PERSON_COSINE


def test_the_best_of_several_enrolled_faces_wins(faces):
    C.save_embedding("ahmed", np.array([1.0, 0.0, 0.0]))
    C.save_embedding("sam", np.array([0.0, 1.0, 0.0]))
    who, _ = C.identify(np.array([0.1, 1.0, 0.0]))
    assert who == "sam"


def test_embeddings_round_trip(faces):
    C.save_embedding("ahmed", np.array([0.5, 0.25, 0.125]))
    loaded = C.load_embeddings()
    assert "ahmed" in loaded
    assert loaded["ahmed"] == pytest.approx([0.5, 0.25, 0.125])


def test_corrupt_embedding_is_skipped_not_fatal(faces):
    C.save_embedding("good", np.array([1.0, 0.0]))
    (faces / "broken.npy").write_bytes(b"not a numpy file")
    assert list(C.load_embeddings()) == ["good"]


def test_threshold_is_the_documented_sface_value():
    # Pinned deliberately: a threshold that drifts silently is a security bug.
    assert C.SAME_PERSON_COSINE == pytest.approx(0.363)


# ---------------------------------------------------------------- geometry


def test_crop_stays_inside_the_frame():
    frame = np.zeros((100, 100, 3), dtype=np.uint8)
    face = C.Face(x=0, y=0, w=20, h=20, score=0.9, row=np.zeros(15))
    out = C.crop(frame, face, pad=1.0)
    assert out.shape[0] > 0 and out.shape[1] > 0


def test_face_area():
    assert C.Face(x=0, y=0, w=4, h=5, score=1.0, row=np.zeros(15)).area == 20


# ------------------------------------------------------------- resolution

# The camera was capturing at the driver default of 640x480 while the tools
# claimed to do face recognition. A face needs roughly 100px across to
# identify, so 480p ran out at about two metres — close enough to look broken.


def test_the_requested_mode_is_720p_by_default(monkeypatch):
    monkeypatch.delenv("JARVIS_CAMERA_WIDTH", raising=False)
    monkeypatch.delenv("JARVIS_CAMERA_HEIGHT", raising=False)
    assert C.default_resolution() == (1280, 720)


def test_a_configured_mode_is_honoured(monkeypatch):
    monkeypatch.setenv("JARVIS_CAMERA_WIDTH", "1920")
    monkeypatch.setenv("JARVIS_CAMERA_HEIGHT", "1080")
    assert C.default_resolution() == (1920, 1080)


@pytest.mark.parametrize(
    "width,height",
    [("0", "0"), ("", ""), ("nonsense", "720"), ("1280", "")],
)
def test_a_broken_setting_falls_back_rather_than_crashing(monkeypatch, width, height):
    # A typo in .env should not stop the camera working entirely.
    monkeypatch.setenv("JARVIS_CAMERA_WIDTH", width)
    monkeypatch.setenv("JARVIS_CAMERA_HEIGHT", height)
    assert C.default_resolution() == C.FALLBACK_RESOLUTION


def test_resolution_is_measured_from_the_frame():
    # Asking the driver is not the same as asking the picture: a camera will
    # accept a mode it cannot deliver and hand back something smaller.
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    assert C.resolution_of(frame) == (1280, 720)


def test_a_downgraded_frame_reports_its_real_size():
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    assert C.resolution_of(frame) == (640, 480)


# ------------------------------------------------------- detection scale

# YuNet is trained on modest face sizes. Someone sitting close at 720p fills
# 400px or more, and the same face scored 0.43 on one frame and 0.82 on the
# next — while at 640px wide it scores 0.93 every time. Detection runs on a
# downscaled proxy; the coordinates have to come back to full-resolution space
# or every crop after it is wrong.


class FakeDetector:
    """Reports one face at a fixed spot in whatever it was shown."""

    def __init__(self, box=(100.0, 50.0, 80.0, 90.0)):
        self.box = box
        self.saw = None

    def setInputSize(self, size):
        self.size = size

    def detect(self, image):
        self.saw = image.shape[:2]
        row = np.array([*self.box, *[7.0] * 10, 0.95], dtype=np.float32)
        return 1, np.array([row])


@pytest.fixture
def fake_detector(monkeypatch):
    det = FakeDetector()
    monkeypatch.setattr(C, "_detector", lambda w, h: det)
    return det


def test_a_wide_frame_is_downscaled_before_detection(fake_detector):
    C.detect_faces(np.zeros((720, 1280, 3), dtype=np.uint8))
    height, width = fake_detector.saw
    assert width == C.DETECT_MAX_WIDTH
    assert height == 360


def test_a_small_frame_is_left_alone(fake_detector):
    C.detect_faces(np.zeros((240, 320, 3), dtype=np.uint8))
    assert fake_detector.saw == (240, 320)


def test_coordinates_come_back_in_full_resolution_space(fake_detector):
    # Detected at half scale, so everything doubles on the way out.
    face = C.detect_faces(np.zeros((720, 1280, 3), dtype=np.uint8))[0]
    assert (face.x, face.y, face.w, face.h) == (200, 100, 160, 180)


def test_landmarks_are_scaled_too(fake_detector):
    # SFace aligns from the landmarks, so leaving them in proxy space makes
    # every embedding subtly wrong rather than obviously broken.
    face = C.detect_faces(np.zeros((720, 1280, 3), dtype=np.uint8))[0]
    assert face.row[4:-1] == pytest.approx(14.0)


def test_the_score_is_not_scaled(fake_detector):
    face = C.detect_faces(np.zeros((720, 1280, 3), dtype=np.uint8))[0]
    assert face.score == pytest.approx(0.95)


def test_an_unscaled_frame_keeps_its_coordinates(fake_detector):
    face = C.detect_faces(np.zeros((240, 320, 3), dtype=np.uint8))[0]
    assert (face.x, face.y, face.w, face.h) == (100, 50, 80, 90)


def test_the_confidence_gate_admits_a_real_face():
    # A real face measured 0.93 on this camera; the old 0.85 gate rejected the
    # same face whenever the frame was slightly worse.
    assert C._DETECT_CONFIDENCE <= 0.8
