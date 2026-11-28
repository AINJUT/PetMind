"""Predict the community label for an already cropped cat face image."""
import argparse
from pathlib import Path

from PIL import Image
import torch
from torchvision.models import MobileNet_V3_Small_Weights

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('image', type=Path)
parser.add_argument('--box', nargs=4, type=int, metavar=('LEFT', 'TOP', 'RIGHT', 'BOTTOM'))
parser.add_argument('--model', type=Path, default=Path(__file__).with_name('face_crop_classifier.pt'))
args = parser.parse_args()
model = torch.jit.load(str(args.model)).eval()
transform = MobileNet_V3_Small_Weights.DEFAULT.transforms()
with Image.open(args.image) as im, torch.inference_mode():
    im = im.convert('RGB')
    if args.box:
        l,t,r,b = args.box
        if not (0 <= l < r <= im.width and 0 <= t < b <= im.height):
            parser.error('box must be inside the image')
        im = im.crop(args.box)
    margin = model(transform(im)[None]).item()
print('pain' if margin >= 0 else 'no_pain', f'margin={margin:.4f}')
