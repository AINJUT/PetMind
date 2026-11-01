"""Checkpoint inference with explicit original-image face-box coordinates."""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
from PIL import Image
import torch

from .data import crop_box, restore_points
from .model import ARCHITECTURE, MULTISCALE_ARCHITECTURE, LandmarkModel, image_tensor, resolve_device


class LandmarkPredictor:
    def __init__(self, checkpoint_path: str | Path, device: str = 'cpu'):
        path = Path(checkpoint_path)
        self.device = resolve_device(device)
        checkpoint = torch.load(path, map_location='cpu', weights_only=True)
        if checkpoint.get('architecture') not in (ARCHITECTURE, MULTISCALE_ARCHITECTURE) or checkpoint.get('num_landmarks') != 48:
            raise ValueError('Unsupported landmark checkpoint schema')
        self.model = LandmarkModel(pretrained=False, architecture=checkpoint['architecture'])
        self.model.load_state_dict(checkpoint['model_state'])
        self.model.to(self.device).eval()
        self.padding = checkpoint['padding']
        self.image_size = checkpoint['image_size']
        self.model_version = checkpoint['model_version']
        self.checkpoint_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        self.training_fingerprint = checkpoint['dataset_fingerprint']

    @torch.inference_mode()
    def predict(self, image: Image.Image, bbox: list[float]) -> dict:
        if not isinstance(image, Image.Image):
            raise ValueError('image must be a PIL image')
        image = image.convert('RGB')
        box = crop_box(bbox, image.size, self.padding)
        tensor = image_tensor(image.crop(box), self.image_size).unsqueeze(0).to(self.device)
        points = self.model(tensor)[0].cpu().numpy()
        if not np.isfinite(points).all():
            raise ValueError('Model produced non-finite landmarks')
        full_points = restore_points(points, box)
        warnings = ['Research landmark model; no pain or FGS prediction.',
                    'Face box is supplied by the caller; automatic face detection is not included.',
                    'No calibrated confidence is available.']
        if (full_points[:, 0] < 0).any() or (full_points[:, 0] > image.width).any() or (full_points[:, 1] < 0).any() or (full_points[:, 1] > image.height).any():
            warnings.append('Some predicted landmarks are outside the image; manual review is required.')
        return {'landmarks': full_points.tolist(), 'model_version': self.model_version,
                'checkpoint_sha256': self.checkpoint_sha256, 'bbox': [float(v) for v in bbox],
                'crop_bbox': box, 'coordinate_system': 'original_image_pixels',
                'confidence': None, 'warnings': warnings}
