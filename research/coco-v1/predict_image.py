"""Run research-only cat face detection and binary classification on a whole photograph."""
import argparse
import json
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps, ImageStat
import numpy as np
import torch
from torchvision.models import MobileNet_V3_Small_Weights



DEFAULT_MODEL = Path(__file__).with_name("face_crop_round5.pt")


class PhotoPredictor:
    def __init__(self, model_path=DEFAULT_MODEL, detector_checkpoint=None, landmark_checkpoint=None):
        if detector_checkpoint is None:
            from auto_boxes import detect_boxes
            self.detect = detect_boxes
        else:
            from ml.ssd_detector import SSDCatFaceDetector
            self.detect = SSDCatFaceDetector(detector_checkpoint).detect
        self.landmarks = None
        if landmark_checkpoint is not None:
            from ml.inference import LandmarkPredictor
            self.landmarks = LandmarkPredictor(landmark_checkpoint)
        self.model_path = Path(model_path)
        self.model = torch.jit.load(str(self.model_path), map_location="cpu").eval()
        self.transform = MobileNet_V3_Small_Weights.DEFAULT.transforms()

    @staticmethod
    def quality_issue(crop):
        if min(crop.size) < 64:
            return "face_too_small"
        gray = ImageOps.grayscale(crop)
        gray.thumbnail((160, 160))
        stats = ImageStat.Stat(gray)
        if stats.mean[0] < 30:
            return "too_dark"
        if stats.mean[0] > 240:
            return "too_bright"
        if stats.stddev[0] < 8:
            return "low_detail"
        edges = gray.filter(ImageFilter.Kernel((3, 3), (0, 1, 0, 1, -4, 1, 0, 1, 0), scale=1, offset=128))
        interior = edges.crop((1, 1, edges.width - 1, edges.height - 1))
        if ImageStat.Stat(interior).stddev[0] < 3:
            return "blurry"
        width, height = crop.size
        flat_tiles = set()
        for y in range(3):
            for x in range(3):
                tile = crop.crop((x * width // 3, y * height // 3,
                                  (x + 1) * width // 3, (y + 1) * height // 3))
                if all(high - low <= 3 for low, high in tile.getextrema()):
                    flat_tiles.add((x, y))
        if any((x + 1, y) in flat_tiles or (x, y + 1) in flat_tiles for x, y in flat_tiles):
            return "face_region_missing_detail"
        return None

    def clearly_turned(self, image, box):
        if self.landmarks is None:
            return False
        points = np.asarray(self.landmarks.predict(image, box)["landmarks"])
        left, right = points[[4, 5]].mean(0), points[[8, 9]].mean(0)
        eye_axis = right - left
        distance_squared = np.dot(eye_axis, eye_axis)
        nose = points[[12, 13, 14, 15]].mean(0)
        widths = sorted(np.linalg.norm(points[a] - points[b]) for a, b in ((4, 5), (8, 9)))
        if distance_squared <= 0 or widths[1] <= 0:
            return False
        offset = abs(np.dot(nose - (left + right) / 2, eye_axis) / distance_squared)
        return offset >= .24 and widths[0] / widths[1] <= .75

    @torch.inference_mode()
    def predict(self, image, *, quality_gate=False):
        image = ImageOps.exif_transpose(image).convert("RGB")
        boxes = self.detect(image)
        result = {
            "research_only": True,
            "model": self.model_path.name,
            "image_size": list(image.size),
            "coordinates": "exif_oriented_pixels_xyxy",
            "status": "classified" if boxes else "no_face_detected",
            "faces": [],
        }
        if quality_gate and len(boxes) > 1:
            result["status"] = "multiple_faces"
        for box in boxes:
            face = image.crop(tuple(box))
            issue = self.quality_issue(face) if quality_gate else None
            if quality_gate and not issue and self.clearly_turned(image, box):
                issue = "face_turned"
            if issue:
                result["faces"].append({"box": box, "issue": issue})
                if len(boxes) == 1:
                    result["status"] = "poor_quality"
                continue
            crop = self.transform(face).unsqueeze(0)
            score = self.model(crop).item()
            result["faces"].append({
                "box": box,
                "label": "pain" if score >= 0 else "no_pain",
                "margin": score,
            })
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--detector-checkpoint", type=Path)
    args = parser.parse_args()
    predictor = PhotoPredictor(args.model, args.detector_checkpoint)
    with Image.open(args.image) as image:
        result = predictor.predict(image)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
