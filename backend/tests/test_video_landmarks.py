from dataclasses import dataclass
from typing import Optional
from types import SimpleNamespace
import sys

import pytest

from petmind.ai.video_landmarks import (
    FaceBox,
    Frame,
    LandmarkPrediction,
    YoloCatFaceDetector,
    analyze_frames,
    analyze_video,
    frames_from_capture,
    sample_frames,
)


POINTS = tuple((0.5, 0.5) for _ in range(48))


@dataclass
class FaceDetector:
    faces: list[FaceBox]

    def detect(self, image):
        return self.faces


@dataclass
class LandmarkDetector:
    prediction: Optional[LandmarkPrediction]

    def detect(self, image, face):
        return self.prediction


def test_video_frames_are_sampled_at_three_fps():
    frames = [Frame(i / 6, object()) for i in range(7)]
    assert [round(frame.time_seconds, 3) for frame in sample_frames(frames, fps=3)] == [0, 0.333, 0.667, 1.0]


def test_single_good_face_yields_48_landmarks_without_pain_claim():
    face = FaceBox(10, 20, 110, 120, confidence=0.9)
    result = analyze_frames(
        [Frame(0, object())], FaceDetector([face]),
        LandmarkDetector(LandmarkPrediction(POINTS, confidence=0.92)),
    )
    assert result.status == "landmarks_ready"
    assert result.failure_code is None
    assert len(result.accepted_frames) == 1
    assert len(result.accepted_frames[0].landmarks) == 48
    assert not hasattr(result, "pain_score")


@pytest.mark.parametrize(
    ("faces", "prediction", "failure_code"),
    [
        ([], LandmarkPrediction(POINTS, 0.9), "face_not_present"),
        ([FaceBox(0, 0, 10, 10, 0.24)], LandmarkPrediction(POINTS, 0.9), "face_not_present"),
        ([FaceBox(0, 0, 10, 10, 0.9), FaceBox(20, 0, 30, 10, 0.9)], LandmarkPrediction(POINTS, 0.9), "multiple_cat_faces"),
        ([FaceBox(0, 0, 10, 10, 0.9)], LandmarkPrediction(POINTS, 0.58), "landmark_confidence_low"),
        ([FaceBox(0, 0, 10, 10, 0.9)], LandmarkPrediction(POINTS[:-1], 0.9), "landmark_shape_invalid"),
        ([FaceBox(0, 0, 10, 10, 0.9)], LandmarkPrediction(((float("nan"), 0.5),) + POINTS[1:], 0.9), "landmark_shape_invalid"),
        ([FaceBox(0, 0, 10, 10, 0.9)], LandmarkPrediction(POINTS, 1.1), "landmark_confidence_low"),
        ([FaceBox(0, 0, 10, 10, 0.9)], None, "landmark_shape_invalid"),
        ([FaceBox(0, 0, 10, 10, 0.9)], LandmarkPrediction((None,) + POINTS[1:], 0.9), "landmark_shape_invalid"),
        ([FaceBox(0, 0, 10, 10, 0.9)], LandmarkPrediction(((1.2, 0.5),) + POINTS[1:], 0.9), "landmark_shape_invalid"),
    ],
)
def test_low_quality_frames_are_rejected_without_inventing_landmarks(faces, prediction, failure_code):
    result = analyze_frames(
        [Frame(0, object())], FaceDetector(faces), LandmarkDetector(prediction)
    )
    assert result.status == "unable"
    assert result.failure_code == failure_code
    assert result.accepted_frames == ()


def test_yolo_adapter_accepts_only_a_cat_face_model_and_converts_boxes():
    class Values:
        def __init__(self, values):
            self.values = values

        def tolist(self):
            return self.values

    class Model:
        names = {0: "cat_face"}

        def predict(self, image, **kwargs):
            assert kwargs["conf"] == 0.25
            return [type("Result", (), {"boxes": type("Boxes", (), {
                "xyxy": Values([[10, 20, 110, 120]]), "conf": Values([0.9]),
                "cls": Values([0]),
            })()})()]

    assert YoloCatFaceDetector(model=Model()).detect(object()) == [FaceBox(10, 20, 110, 120, 0.9)]
    Model.names = {0: "person"}
    with pytest.raises(ValueError, match="cat_face"):
        YoloCatFaceDetector(model=Model())


def test_video_capture_frames_keep_timestamps_and_release_resource():
    class Capture:
        released = False
        remaining = [object(), object(), object()]

        def read(self):
            return (True, self.remaining.pop()) if self.remaining else (False, None)

        def release(self):
            self.released = True

    capture = Capture()
    frames = list(frames_from_capture(capture, source_fps=6))
    assert [frame.time_seconds for frame in frames] == [0, 1 / 6, 2 / 6]
    assert capture.released


def test_video_capture_is_released_when_sampling_settings_are_invalid(monkeypatch):
    class Capture:
        released = False

        def isOpened(self):
            return True

        def get(self, prop):
            return 30

        def release(self):
            self.released = True

    capture = Capture()
    monkeypatch.setitem(sys.modules, "cv2", SimpleNamespace(VideoCapture=lambda path: capture, CAP_PROP_FPS=5))
    with pytest.raises(ValueError, match="fps"):
        analyze_video("cat.mp4", FaceDetector([]), LandmarkDetector(None), fps=0)
    assert capture.released


def test_video_pipeline_samples_and_preserves_accepted_frame_timestamps(monkeypatch):
    class Capture:
        def __init__(self):
            self.remaining = [object() for _ in range(7)]
            self.released = False

        def isOpened(self):
            return True

        def get(self, prop):
            return 6

        def read(self):
            return (True, self.remaining.pop()) if self.remaining else (False, None)

        def release(self):
            self.released = True

    capture = Capture()
    monkeypatch.setitem(sys.modules, "cv2", SimpleNamespace(VideoCapture=lambda path: capture, CAP_PROP_FPS=5))
    result = analyze_video(
        "cat.mp4", FaceDetector([FaceBox(0, 0, 10, 10, 0.9)]),
        LandmarkDetector(LandmarkPrediction(POINTS, 0.9)), fps=3,
    )
    assert result.status == "landmarks_ready"
    assert result.total_frames == 4
    assert [round(frame.time_seconds, 3) for frame in result.accepted_frames] == [0, 0.333, 0.667, 1.0]
    assert capture.released
