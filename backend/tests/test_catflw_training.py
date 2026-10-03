import json

import pytest

from petmind.ai.catflw_training import load_records, normalize_points, split_records


def make_record(root, stem, *, n=48):
    (root / "images").mkdir(exist_ok=True)
    (root / "labels").mkdir(exist_ok=True)
    (root / "images" / (stem + ".png")).write_bytes(b"png")
    (root / "labels" / (stem + ".json")).write_text(json.dumps({
        "bounding_boxes": [10, 20, 110, 220],
        "labels": [[60, 120] for _ in range(n)],
    }))


def test_catflw_loader_normalizes_48_points_to_face_box(tmp_path):
    make_record(tmp_path, "00000001_000")
    records = load_records(tmp_path)
    assert len(records) == 1
    assert records[0].group == "00000001"
    assert records[0].points == ((0.5, 0.5),) * 48


def test_catflw_loader_rejects_incomplete_landmarks(tmp_path):
    make_record(tmp_path, "00000001_000", n=47)
    with pytest.raises(ValueError, match="48"):
        load_records(tmp_path)


def test_split_keeps_filename_families_out_of_other_partitions(tmp_path):
    for group in range(100):
        for frame in range(2):
            make_record(tmp_path, f"{group:08d}_{frame:03d}")
    partitions = split_records(load_records(tmp_path))
    assert set(partitions) == {"train", "val", "test"}
    groups = {name: {item.group for item in records} for name, records in partitions.items()}
    assert groups["train"].isdisjoint(groups["val"] | groups["test"])
    assert groups["val"].isdisjoint(groups["test"])
    assert sum(len(items) for items in partitions.values()) == 200


def test_normalization_rejects_landmarks_outside_face_box():
    with pytest.raises(ValueError, match="outside"):
        normalize_points([(120, 120)] * 48, (10, 20, 110, 220))


def test_frozen_backbone_statistics_stay_fixed_during_finetuning():
    torch = pytest.importorskip("torch")
    from petmind.ai.catflw_model import make_model, set_finetuning_mode
    model = make_model(pretrained=False)
    set_finetuning_mode(model)
    frozen_bn = [module for block in list(model.features.children())[:-3]
                 for module in block.modules() if isinstance(module, torch.nn.BatchNorm2d)]
    before = [module.running_mean.clone() for module in frozen_bn]
    model(torch.rand(2, 3, 64, 64)).sum().backward()
    assert all(torch.equal(module.running_mean, expected) for module, expected in zip(frozen_bn, before))
    assert all(parameter.grad is None for block in list(model.features.children())[:-3] for parameter in block.parameters())
    assert any(parameter.grad is not None for parameter in model.head.parameters())


def test_training_and_baseline_use_integer_crop_coordinates():
    from pathlib import Path
    from petmind.ai.catflw_training import CatFLWRecord, crop_target
    record = CatFLWRecord(Path("unused.png"), "one", (0.5, 1.5, 10.5, 11.5),
                         ((3.0, 4.0),) * 48, ((0.25, 0.25),) * 48)
    box, points = crop_target(record)
    assert box == (0, 1, 11, 12)
    assert points == ((3 / 11, 3 / 11),) * 48


def test_finetuning_keeps_a_loadable_checkpoint_no_worse_than_initial_validation(tmp_path):
    torch = pytest.importorskip("torch")
    from PIL import Image
    from petmind.ai.catflw_model import ARCHITECTURE, make_model
    from petmind.ai.catflw_training import train
    from petmind.ai.catflw_inference import CatFLWLandmarks

    torch.set_num_threads(2)
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    for index in range(30):
        stem = f"{index:08d}_000"
        make_record(dataset, stem)
        Image.new("RGB", (120, 230), "gray").save(dataset / "images" / (stem + ".png"))
    initial = tmp_path / "initial.pt"
    torch.save({"state_dict": make_model(pretrained=False).state_dict(),
                "architecture": ARCHITECTURE, "image_size": 64}, initial)
    report = train(dataset, tmp_path / "output", epochs=1, batch_size=16,
                   image_size=64, initial_checkpoint=initial)
    assert report["validation"]["mean_normalized_point_error"] <= report["initial_validation"]["mean_normalized_point_error"]
    assert len(report["initial_checkpoint_sha256"]) == 64
    assert report["mean_face_baseline_test_error"] == 0
    model = CatFLWLandmarks(tmp_path / "output" / "catflw_landmarks.pt")
    points = model.predict_points(Image.new("RGB", (120, 230)), (10, 20, 110, 220))
    assert len(points) == 48
    assert all(0 <= value <= 1 for point in points for value in point)
