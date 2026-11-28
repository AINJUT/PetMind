"""Check counting of abstentions and localization mistakes in external evaluation."""
import csv
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research" / "coco-v1"))
from evaluate_observation import evaluate


class ExternalEvaluationTest(unittest.TestCase):
    def test_counts_refusals_and_wrong_face_in_denominator(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            manifest = root / "labels.csv"
            with manifest.open("w", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(["image", "box", "label", "cat_id"])
                for index, label in enumerate(("pain", "pain", "no_pain", "no_pain", "pain")):
                    name = f"{index}.png"
                    Image.new("RGB", (100, 100)).save(root / name)
                    writer.writerow([name, "[0, 0, 50, 50]", label, f"cat-{0 if index == 4 else index}"])
            predictor = Mock()
            predictor.predict.side_effect = [
                {"status": "classified", "faces": [{"label": "pain", "box": [0, 0, 50, 50]}]},
                {"status": "poor_quality", "faces": [{"issue": "face_turned"}]},
                {"status": "classified", "faces": [{"label": "no_pain", "box": [50, 50, 100, 100]}]},
                {"status": "multiple_faces", "faces": [{}, {}]},
                {"status": "no_face_detected", "faces": []},
            ]
            with patch("evaluate_observation.check_external_overlap") as overlap:
                report = evaluate(root, manifest, root / "development", predictor)
            overlap.assert_called_once()
            self.assertEqual(report["cats"], 4)
            self.assertEqual(report["by_reference_label"]["pain"], {"pain": 1, "face_turned": 1, "no_face_detected": 1})
            self.assertEqual(report["by_reference_label"]["no_pain"], {"wrong_face": 1, "multiple_faces": 1})
            self.assertAlmostEqual(report["balanced_accuracy_including_unable"], 1 / 6)
            self.assertEqual(report["cats_per_label"], {"pain": 2, "no_pain": 2})
            self.assertEqual(report["cat_macro_balanced_accuracy_including_unable"], .125)
