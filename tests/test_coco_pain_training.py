import math
import numpy as np
import torch

from research.coco_pain_training import (
    CatPainMultiTaskNet,
    FaceSample,
    box_iou,
    compute_binary_metrics,
    compute_crop_box,
    differentiable_fgs_geometry,
    find_best_threshold,
    rotate_norm_point,
    stratified_image_folds,
    to_catflw_stem,
)


def test_stem_and_iou_and_rotation():
    assert to_catflw_stem("00000099_008_png.rf.2d70450bcb.jpg") == "00000099_008"
    assert to_catflw_stem("CAT_01_00000138_006_png.rf.abc.jpg") == "CAT_01_00000138_006"
    assert math.isclose(box_iou((0, 0, 10, 10), (0, 0, 10, 10)), 1.0)
    assert box_iou((0, 0, 10, 10), (20, 20, 30, 30)) == 0.0
    rx, ry = rotate_norm_point(1.0, 0.5, 90.0)
    assert math.isclose(rx, 0.5, abs_tol=1e-6) and math.isclose(ry, 0.0, abs_tol=1e-6)


def test_crop_box_clamps_to_image():
    x1, y1, x2, y2 = compute_crop_box((0, 0, 100, 100), 120, 120, padding=0.2)
    assert x1 == 0.0 and y1 == 0.0 and x2 == 120.0 and y2 == 120.0


def test_multitask_network_forward_and_fgs_geometry():
    net = CatPainMultiTaskNet("mobilenet_v3_small", pretrained=False)
    x = torch.randn(2, 3, 160, 160)
    logits, lm = net(x)
    assert logits.shape == (2,)
    assert lm.shape == (2, 96)
    assert float(lm.detach().min()) >= 0.0 and float(lm.detach().max()) <= 1.0
    geo = differentiable_fgs_geometry(lm)
    assert geo.shape == (2, 14)
    assert torch.isfinite(geo).all()


def test_metrics_and_threshold_and_grouped_folds():
    y_true = np.array([0, 0, 0, 0, 1, 1])
    y_prob = np.array([0.1, 0.2, 0.3, 0.4, 0.8, 0.9])
    m = compute_binary_metrics(y_true, y_prob, threshold=0.5)
    assert m["accuracy"] == 1.0
    assert m["roc_auc"] == 1.0
    assert m["pr_auc"] == 1.0
    th = find_best_threshold(y_true, y_prob, metric="accuracy")
    assert 0.4 <= th <= 0.8

    samples = [
        FaceSample("a.jpg", "a", "train", (0, 0, 10, 10), 1 if i < 4 else 0, None, image_id=i // 2, ann_id=i)
        for i in range(12)
    ]
    folds = stratified_image_folds(samples, n_folds=3, seed=42)
    for tr, va in folds:
        assert not ({s.image_id for s in tr} & {s.image_id for s in va})
