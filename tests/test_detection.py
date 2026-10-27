import numpy as np
from PIL import Image
import torch
from ml.detection import CatFaceDetector
from ml.model import LandmarkModel, MULTISCALE_ARCHITECTURE

def test_blank_has_no_face():
    assert CatFaceDetector().detect(Image.new('RGB',(300,300),'white')) == []

def test_multiscale_preserves_48_points():
    model=LandmarkModel(pretrained=False, architecture=MULTISCALE_ARCHITECTURE).eval()
    with torch.inference_mode():
        output=model(torch.zeros(1,3,224,224))
    assert output.shape==(1,48,2)
    assert torch.isfinite(output).all()


def test_box_alignment_clips_to_image_and_requires_finite_offsets():
    import pytest
    from ml.detection import align_box
    assert align_box([20,20,80,80],[-.5,-.5,.5,.5],(100,100))==[0,0,100,100]
    with pytest.raises(ValueError):
        align_box([20,20,80,80],[float('nan'),0,0,0],(100,100))
