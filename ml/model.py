"""Small transfer-learning model; frozen ImageNet features and trained XY head."""
from __future__ import annotations

import numpy as np
from PIL import Image
import torch
from torch import nn
from torchvision.models import MobileNet_V3_Small_Weights, mobilenet_v3_small

FEATURE_DIM = 576 * 3 * 3
ARCHITECTURE = 'mobilenet_v3_small_spatial3_linear48_v1'


MULTISCALE_ARCHITECTURE = 'mobilenet_v3_small_multiscale7_linear48_v2'


class LandmarkModel(nn.Module):
    def __init__(self, pretrained: bool = True, architecture: str = ARCHITECTURE):
        super().__init__()
        self.architecture = architecture
        dim = (24 + 48 + 96) * 7 * 7 if architecture == MULTISCALE_ARCHITECTURE else FEATURE_DIM
        backbone = mobilenet_v3_small(weights=MobileNet_V3_Small_Weights.DEFAULT if pretrained else None)
        self.backbone = backbone.features
        self.pool = nn.AdaptiveAvgPool2d((3, 3))
        self.dropout = nn.Dropout(.15)
        self.head = nn.Linear(dim, 96)
        self.register_buffer('feature_mean', torch.zeros(dim))
        self.register_buffer('feature_std', torch.ones(dim))
        nn.init.zeros_(self.head.weight)
        nn.init.constant_(self.head.bias, .5)
        for param in self.backbone.parameters():
            param.requires_grad = False

    def extract_features(self, images: torch.Tensor) -> torch.Tensor:
        if self.architecture == MULTISCALE_ARCHITECTURE:
            values = []
            for index, layer in enumerate(self.backbone):
                images = layer(images)
                if index in (3, 8, 11):
                    values.append(torch.nn.functional.adaptive_avg_pool2d(images, (7, 7)).flatten(1))
                if index == 11:
                    break
            return torch.cat(values, dim=1)
        features = self.backbone(images)
        # MPS adaptive pooling requires divisible spatial sizes on some versions.
        if features.device.type == 'mps' and (features.shape[-1] % 3 or features.shape[-2] % 3):
            return self.pool(features.cpu()).to(features.device).flatten(1)
        return self.pool(features).flatten(1)

    def predict_features(self, features: torch.Tensor) -> torch.Tensor:
        values = (features - self.feature_mean) / self.feature_std
        return self.head(self.dropout(values)).reshape(-1, 48, 2)

    def forward(self, images: torch.Tensor) -> torch.Tensor:
        return self.predict_features(self.extract_features(images))


def image_tensor(image: Image.Image, size: int = 160) -> torch.Tensor:
    image = image.convert('RGB').resize((size, size), Image.Resampling.BILINEAR)
    array = np.array(image, dtype=np.float32) / 255.0
    tensor = torch.from_numpy(array).permute(2, 0, 1)
    mean = torch.tensor([.485, .456, .406])[:, None, None]
    std = torch.tensor([.229, .224, .225])[:, None, None]
    return (tensor - mean) / std


def resolve_device(requested: str) -> torch.device:
    if requested == 'auto':
        requested = 'mps' if torch.backends.mps.is_available() else ('cuda' if torch.cuda.is_available() else 'cpu')
    if requested == 'mps' and not torch.backends.mps.is_available():
        raise ValueError('MPS is unavailable; select --device cpu')
    if requested == 'cuda' and not torch.cuda.is_available():
        raise ValueError('CUDA is unavailable; select --device cpu')
    return torch.device(requested)
