"""Run locally trained 48-point cat facial landmark regressors on a face crop.

Supports both:
- `ml/` multiscale / spatial Ridge checkpoints (`model_state`, e.g. `research/coco-v1/weights/multiscale/best.pt`)
- legacy CatFLW spatial/linear checkpoints (`state_dict`, e.g. `catflw-crop-v4.pt`)

This model has no face detector, quality verifier, or pain classifier.
"""

import math
from pathlib import Path

from .local_vision import CATFLW_V1, CATFLW_V2, ML_LANDMARK_V1, ML_LANDMARK_V2, _UnifiedLandmarkModel


class CatFLWLandmarks:
    def __init__(self, checkpoint_path):
        import torch
        from torch import nn
        from torchvision.models import mobilenet_v3_small
        from petmind.ai.catflw_model import ARCHITECTURE, make_model

        checkpoint_path = Path(checkpoint_path)
        if not checkpoint_path.is_file():
            raise FileNotFoundError(checkpoint_path)
        state = torch.load(checkpoint_path, map_location="cpu", weights_only=True)
        architecture = state.get("architecture")
        if architecture in (ML_LANDMARK_V1, ML_LANDMARK_V2):
            self._unified = _UnifiedLandmarkModel(checkpoint_path, device="cpu")
            self.model = self._unified.model
            self.image_size = self._unified.image_size
            return
        if architecture not in (CATFLW_V1, ARCHITECTURE, CATFLW_V2):
            raise ValueError("unsupported CatFLW checkpoint architecture")
        image_size = state.get("image_size")
        if not isinstance(image_size, int) or image_size < 64:
            raise ValueError("invalid CatFLW checkpoint image size")
        if architecture == ARCHITECTURE:
            model = make_model(pretrained=False)
        else:
            model = mobilenet_v3_small(weights=None)
            model.classifier[-1] = nn.Linear(model.classifier[-1].in_features, 96)
        model.load_state_dict(state["state_dict"])
        self._unified = None
        self.model = model.eval()
        self.image_size = image_size

    def predict_points(self, image, box):
        """Return 48 points normalized to the supplied face box, with no confidence."""
        import torch
        from PIL import Image
        from torchvision import transforms

        if not isinstance(image, Image.Image):
            raise TypeError("image must be a PIL image")
        if len(box) != 4 or not all(math.isfinite(value) for value in box):
            raise ValueError("invalid face box")
        x1, y1, x2, y2 = box
        if not (0 <= x1 < x2 <= image.width and 0 <= y1 < y2 <= image.height):
            raise ValueError("face box outside image")

        unified = getattr(self, "_unified", None)
        if unified is not None:
            _, points_norm = unified.predict(image, box)
            return tuple((float(px), float(py)) for px, py in points_norm)

        crop_box = (math.floor(x1), math.floor(y1), math.ceil(x2), math.ceil(y2))
        crop = image.convert("RGB").crop(crop_box)
        transform = transforms.Compose([
            transforms.Resize((self.image_size, self.image_size)),
            transforms.ToTensor(),
            transforms.Normalize(mean=(0.485, 0.456, 0.406), std=(0.229, 0.224, 0.225)),
        ])
        with torch.no_grad():
            logits = self.model(transform(crop).unsqueeze(0))
            if logits.shape != (1, 96):
                raise ValueError("invalid landmark model output shape")
            if not torch.isfinite(logits).all():
                raise ValueError("non-finite landmark model output")
            coordinates = torch.sigmoid(logits).reshape(48, 2).tolist()
        # Training targets use the integer crop boundary; convert back to the caller's box.
        crop_width = crop_box[2] - crop_box[0]
        crop_height = crop_box[3] - crop_box[1]
        points = tuple(
            ((crop_box[0] + x * crop_width - x1) / (x2 - x1),
             (crop_box[1] + y * crop_height - y1) / (y2 - y1))
            for x, y in coordinates
        )
        if not all(0 <= value <= 1 for point in points for value in point):
            raise ValueError("predicted landmark outside supplied face box")
        return points
