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
