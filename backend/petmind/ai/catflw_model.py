"""Spatial landmark regressor shared by CatFLW training and local inference."""


ARCHITECTURE = "mobilenet_v3_small_spatial_48_point_head_v2"


def make_model(*, pretrained=False):
    from torch import nn
    from torchvision.models import MobileNet_V3_Small_Weights, mobilenet_v3_small

    weights = MobileNet_V3_Small_Weights.DEFAULT if pretrained else None
    backbone = mobilenet_v3_small(weights=weights)

    class SpatialLandmarks(nn.Module):
        def __init__(self):
            super().__init__()
            self.features = backbone.features
            self.head = nn.Sequential(
                nn.Conv2d(576, 128, kernel_size=1),
                nn.ReLU(inplace=True),
                nn.AdaptiveAvgPool2d((6, 6)),
                nn.Flatten(),
                nn.Linear(128 * 6 * 6, 96),
            )

        def forward(self, image):
            return self.head(self.features(image))

    return SpatialLandmarks()


def set_finetuning_mode(model):
    """Train the head and last three blocks without drifting frozen BatchNorm stats."""
    model.train()
    model.features.eval()
    for parameter in model.features.parameters():
        parameter.requires_grad = False
    for block in list(model.features.children())[-3:]:
        block.train()
        for parameter in block.parameters():
            parameter.requires_grad = True
