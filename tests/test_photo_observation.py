"""Regression tests for the local observation gate."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research" / "coco-v1"))
from predict_image import PhotoPredictor


class PhotoObservationTest(unittest.TestCase):
    def setUp(self):
        self.predictor = PhotoPredictor.__new__(PhotoPredictor)
        self.predictor.landmarks = None
        self.predictor.model_path = Path("fixture.pt")
        self.predictor.model = Mock()
        self.predictor.model.return_value.item.return_value = 0.5
        self.predictor.transform = Mock()
        self.image = Image.new("RGB", (200, 100))
        draw = ImageDraw.Draw(self.image)
        for x in range(0, 200, 10):
            draw.rectangle((x, 0, x + 4, 99), fill="white")

    def test_no_face(self):
        self.predictor.detect = Mock(return_value=[])
        result = self.predictor.predict(self.image, quality_gate=True)
        self.assertEqual(result["status"], "no_face_detected")
        self.predictor.model.assert_not_called()

    def test_multiple_faces_keep_separate_results(self):
        self.predictor.detect = Mock(return_value=[[0, 0, 100, 100], [100, 0, 200, 100]])
        result = self.predictor.predict(self.image, quality_gate=True)
        self.assertEqual(result["status"], "multiple_faces")
        self.assertEqual([face["label"] for face in result["faces"]], ["pain", "pain"])

    def test_quality_failures_skip_classifier(self):
        for size, color, issue in [
            (40, 120, "face_too_small"), (100, 5, "too_dark"),
            (100, 250, "too_bright"), (100, 120, "low_detail"),
        ]:
            with self.subTest(issue=issue):
                self.predictor.detect = Mock(return_value=[[0, 0, size, size]])
                result = self.predictor.predict(Image.new("L", (size, size), color), quality_gate=True)
                self.assertEqual(result["status"], "poor_quality")
                self.assertEqual(result["faces"][0]["issue"], issue)
        self.predictor.model.assert_not_called()

    def test_blurry_gradient(self):
        image = Image.linear_gradient("L").resize((160, 160))
        self.predictor.detect = Mock(return_value=[[0, 0, 160, 160]])
        result = self.predictor.predict(image, quality_gate=True)
        self.assertEqual(result["faces"][0]["issue"], "blurry")
        self.predictor.model.assert_not_called()

    def test_large_uniform_region_skips_classifier(self):
        image = self.image.copy()
        image.paste((125, 125, 125), (0, 0, 80, 100))
        self.predictor.detect = Mock(return_value=[[0, 0, 200, 100]])
        result = self.predictor.predict(image, quality_gate=True)
        self.assertEqual(result["faces"][0]["issue"], "face_region_missing_detail")
        self.predictor.model.assert_not_called()
