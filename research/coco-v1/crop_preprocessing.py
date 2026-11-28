"""Shared preprocessing for training and evaluation of face crops."""
from torchvision.models import MobileNet_V3_Small_Weights
from torchvision.transforms import Compose, Resize
from torchvision.transforms.functional import pad


def pad_to_square(image):
    width, height = image.size
    size = max(width, height)
    left, top = (size-width)//2, (size-height)//2
    return pad(image, [left, top, size-width-left, size-height-top], padding_mode='edge')


def crop_transform(stretch=False, letterbox=False):
    standard = MobileNet_V3_Small_Weights.DEFAULT.transforms()
    if letterbox:
        return Compose([pad_to_square, standard])
    if stretch:
        return Compose([Resize((224, 224), interpolation=standard.interpolation), standard])
    return standard
