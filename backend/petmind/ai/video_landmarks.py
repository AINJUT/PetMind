"""Paper-inspired video frame filtering for cat facial landmarks.

This module stops at verified landmarks. It does not infer pain or FGS scores.
Model implementations are injected so unlicensed research weights are never
silently downloaded or represented as part of PetMind.
"""

import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional, Protocol, Sequence, Tuple


FACE_CONFIDENCE_MIN = 0.25
LANDMARK_CONFIDENCE_MIN = 0.58
LANDMARK_COUNT = 48


@dataclass(frozen=True)
class Frame:
    time_seconds: float
    image: Any


@dataclass(frozen=True)
class FaceBox:
    x1: float
    y1: float
    x2: float
    y2: float
    confidence: float


@dataclass(frozen=True)
class LandmarkPrediction:
    # Coordinates are normalized to the detected face box, in the paper's
    # 48-point order. The confidence comes from a separate quality verifier.
    points: Tuple[Tuple[float, float], ...]
    confidence: float


@dataclass(frozen=True)
class AcceptedFrame:
    time_seconds: float
    face: FaceBox
    landmarks: Tuple[Tuple[float, float], ...]
    landmark_confidence: float


@dataclass(frozen=True)
class LandmarkSequence:
    status: str
    failure_code: Optional[str]
    accepted_frames: Tuple[AcceptedFrame, ...]
    total_frames: int
    rejected_frames: dict


class FaceDetector(Protocol):
    def detect(self, image: Any) -> Sequence[FaceBox]:
        ...


class LandmarkDetector(Protocol):
    def detect(self, image: Any, face: FaceBox) -> LandmarkPrediction:
        ...


class YoloCatFaceDetector:
    """Run a locally supplied YOLOv8 model trained for the cat_face class."""

    def __init__(self, weights_path=None, *, model=None):
        if model is None:
            path = Path(weights_path) if weights_path else None
            if path is None or not path.is_file():
                raise FileNotFoundError("licensed cat-face model weights are required")
            try:
                from ultralytics import YOLO
            except ImportError as exc:
                raise RuntimeError("install the optional vision dependencies") from exc
            model = YOLO(str(path))
        names = model.names
        label = names.get(0) if isinstance(names, dict) else names[0] if names else None
        if label not in ("cat_face", "cat face", "catface"):
            raise ValueError("model class 0 must be cat_face; a generic cat detector is not a face detector")
        self.model = model

    def detect(self, image: Any) -> Sequence[FaceBox]:
        results = self.model.predict(image, conf=FACE_CONFIDENCE_MIN, verbose=False)
        if not results or results[0].boxes is None:
            return []
        boxes = results[0].boxes
        return [
            FaceBox(*map(float, coords), confidence=float(confidence))
            for coords, confidence, class_id in zip(boxes.xyxy.tolist(), boxes.conf.tolist(), boxes.cls.tolist())
            if int(class_id) == 0
        ]


def sample_frames(frames: Iterable[Frame], fps: float = 3.0) -> Iterable[Frame]:
    """Sample by timestamps, independent of the source video's frame rate."""
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError("fps must be positive and finite")
    interval = 1.0 / fps
    next_time = None
    previous_time = None
    for frame in frames:
        if not math.isfinite(frame.time_seconds) or frame.time_seconds < 0:
            raise ValueError("frame timestamp must be nonnegative and finite")
        if previous_time is not None and frame.time_seconds < previous_time:
            raise ValueError("frame timestamps must be ordered")
        previous_time = frame.time_seconds
        if next_time is None:
            next_time = frame.time_seconds
        if frame.time_seconds + 1e-9 >= next_time:
            yield frame
            while next_time <= frame.time_seconds + 1e-9:
                next_time += interval


def frames_from_capture(capture, source_fps: float) -> Iterable[Frame]:
    """Convert decoded fixed-rate frames to timestamped frames and close capture."""
    try:
        if not math.isfinite(source_fps) or source_fps <= 0:
            raise ValueError("video source fps must be positive and finite")
        index = 0
        while True:
            ok, image = capture.read()
            if not ok:
                return
            yield Frame(index / source_fps, image)
            index += 1
    finally:
        capture.release()


def analyze_video(video_path, face_detector: FaceDetector, landmark_detector: LandmarkDetector, fps: float = 3.0) -> LandmarkSequence:
    """Decode a local fixed-rate video; model weights remain caller supplied."""
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError("install the optional vision dependencies") from exc
    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        capture.release()
        raise ValueError("cannot open video")
    try:
        frames = frames_from_capture(capture, capture.get(cv2.CAP_PROP_FPS))
        return analyze_frames(sample_frames(frames, fps=fps), face_detector, landmark_detector)
    finally:
        capture.release()


def _valid_points(points) -> bool:
    try:
        return len(points) == LANDMARK_COUNT and all(
            len(point) == 2 and all(math.isfinite(value) and 0 <= value <= 1 for value in point)
            for point in points
        )
    except (TypeError, ValueError):
        return False


def analyze_frames(
    frames: Iterable[Frame],
    face_detector: FaceDetector,
    landmark_detector: LandmarkDetector,
) -> LandmarkSequence:
    accepted = []
    rejected = Counter()
    total = 0
    for frame in frames:
        total += 1
        faces = [
            face for face in face_detector.detect(frame.image)
            if math.isfinite(face.confidence) and FACE_CONFIDENCE_MIN <= face.confidence <= 1
        ]
        if not faces:
            rejected["face_not_present"] += 1
            continue
        if len(faces) > 1:
            rejected["multiple_cat_faces"] += 1
            continue
        face = faces[0]
        if not all(map(math.isfinite, (face.x1, face.y1, face.x2, face.y2))) or face.x1 >= face.x2 or face.y1 >= face.y2:
            rejected["face_box_invalid"] += 1
            continue
        prediction = landmark_detector.detect(frame.image, face)
        if prediction is None:
            rejected["landmark_shape_invalid"] += 1
            continue
        if not math.isfinite(prediction.confidence) or not LANDMARK_CONFIDENCE_MIN < prediction.confidence <= 1:
            rejected["landmark_confidence_low"] += 1
            continue
        if not _valid_points(prediction.points):
            rejected["landmark_shape_invalid"] += 1
            continue
        accepted.append(AcceptedFrame(
            time_seconds=frame.time_seconds,
            face=face,
            landmarks=tuple(tuple(point) for point in prediction.points),
            landmark_confidence=prediction.confidence,
        ))
    if accepted:
        return LandmarkSequence("landmarks_ready", None, tuple(accepted), total, dict(rejected))
    failure_code = rejected.most_common(1)[0][0] if rejected else "no_frames"
    return LandmarkSequence("unable", failure_code, (), total, dict(rejected))
