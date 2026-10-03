import pytest


def predictor(output):
    torch = pytest.importorskip("torch")
    from petmind.ai.catflw_inference import CatFLWLandmarks

    class FixedOutput(torch.nn.Module):
        def forward(self, batch):
            return torch.tensor([output], dtype=torch.float32)

    instance = CatFLWLandmarks.__new__(CatFLWLandmarks)
    instance.model = FixedOutput()
    instance.image_size = 64
    return instance


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_nonfinite_model_output_is_rejected(value):
    from PIL import Image
    model = predictor([value] + [0.0] * 95)
    with pytest.raises(ValueError, match="non-finite"):
        model.predict_points(Image.new("RGB", (64, 64)), (0, 0, 64, 64))


def test_fractional_crop_output_outside_supplied_face_box_is_rejected():
    from PIL import Image
    model = predictor([-100.0] * 96)
    with pytest.raises(ValueError, match="outside"):
        model.predict_points(Image.new("RGB", (64, 64)), (0.5, 0.5, 63.5, 63.5))


def test_fractional_crop_coordinates_are_mapped_to_supplied_box():
    from PIL import Image
    model = predictor([0.0] * 96)
    points = model.predict_points(Image.new("RGB", (64, 64)), (0.5, 0.5, 63.5, 63.5))
    assert points == ((0.5, 0.5),) * 48


@pytest.mark.parametrize("size", [94, 98, 192])
def test_wrong_output_shape_is_rejected(size):
    from PIL import Image
    with pytest.raises(ValueError, match="shape"):
        predictor([0.0] * size).predict_points(Image.new("RGB", (64, 64)), (0, 0, 64, 64))
