"""Focused invariants for the CatFLW training/evaluation pipeline."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image


class LandmarkGeometryTests(unittest.TestCase):
    def test_crop_roundtrip_preserves_original_coordinates(self):
        from ml.data import crop_box, normalize_points, restore_points
        box = crop_box([10, 20, 70, 90], (100, 120), padding=0.1)
        points = np.array([[10, 20], [70, 90], [40, 55]], dtype=np.float32)
        np.testing.assert_allclose(restore_points(normalize_points(points, box), box), points, atol=1e-5)
        self.assertEqual(box, [4, 13, 76, 97])

    def test_invalid_box_and_nan_labels_are_rejected(self):
        from ml.data import validate_annotation
        for box, points in [([10, 2, 1, 5], [[4, 4]] * 48), ([0, 0, 20, 20], [[float('nan'), 4]] * 48), ([0, 0, 20, 20], [[21, 4]] * 48)]:
            with self.assertRaises(ValueError):
                validate_annotation({'labels': points, 'bounding_boxes': box}, (20, 20))

    def test_nme_uses_original_bbox_diagonal(self):
        from ml.data import normalized_mean_error
        target = np.zeros((1, 48, 2))
        prediction = np.ones((1, 48, 2)) * [3, 4]
        nme = normalized_mean_error(prediction, target, np.array([[0, 0, 30, 40]]))
        self.assertAlmostEqual(float(nme[0]), 0.1)


class RidgeTrainingTests(unittest.TestCase):
    def test_ridge_head_learns_image_features_without_reading_test_targets(self):
        from ml.train import fit_ridge_head
        x = np.arange(12, dtype=np.float32).reshape(-1, 1)
        y = np.repeat((.25 + x * .02)[:, None, :], 96, axis=1).reshape(-1, 48, 2)
        rows = [{'bbox':[0,0,100,100], 'width':100,'height':100,'landmarks':(y[i]*100).tolist()} for i in (8,9)]
        first = fit_ridge_head(x,y,list(range(8)),[8,9],rows,padding=0,alphas=(.01,1000))
        self.assertEqual(first['alpha'], .01)
        self.assertLess(first['val_mean_nme'], .001)
        y[10:] = 9000; x[10:] = -9000
        second = fit_ridge_head(x,y,list(range(8)),[8,9],rows,padding=0,alphas=(.01,1000))
        np.testing.assert_allclose(first['weight'],second['weight'])
        np.testing.assert_allclose(first['feature_mean'],second['feature_mean'])

    def test_ridge_rejects_overlapping_validation_split(self):
        from ml.train import fit_ridge_head
        with self.assertRaisesRegex(ValueError, 'disjoint'):
            fit_ridge_head(np.zeros((3,2)),np.zeros((3,48,2)),[0,1],[1,2],[])


class LandmarkAuditTests(unittest.TestCase):
    def test_audit_excludes_exact_duplicates_and_invalid_annotations(self):
        from ml.data import audit_dataset
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'data'
            (root / 'images').mkdir(parents=True)
            (root / 'labels').mkdir()
            annotation = {'labels': [[10, 10]] * 48, 'bounding_boxes': [0, 0, 20, 20]}
            rng = np.random.default_rng(4)
            for index in range(12):
                image = Image.fromarray(rng.integers(0, 255, (20, 20, 3), dtype=np.uint8))
                image.save(root / 'images' / f'{index:03}.png')
                (root / 'labels' / f'{index:03}.json').write_text(json.dumps(annotation))
            (root / 'images' / 'duplicate.png').write_bytes((root / 'images' / '000.png').read_bytes())
            (root / 'labels' / 'duplicate.json').write_text(json.dumps(annotation))
            Image.new('RGB', (20, 20)).save(root / 'images' / 'invalid.png')
            (root / 'labels' / 'invalid.json').write_text(json.dumps({'labels': [], 'bounding_boxes': [0, 0, 20, 20]}))
            first = audit_dataset(root, Path(tmp) / 'out', seed=7)
            second = audit_dataset(root, Path(tmp) / 'out2', seed=7)
            self.assertEqual(len(first['records']), 12)
            self.assertEqual(first['records'], second['records'])
            self.assertEqual(first['dataset_fingerprint'], second['dataset_fingerprint'])
            self.assertEqual(first['audit']['exact_duplicates'], 1)
            self.assertEqual(first['audit']['invalid'], 1)
            memberships = {}
            for row in first['records']:
                memberships.setdefault(row['group'], set()).add(row['split'])
            self.assertTrue(all(len(splits) == 1 for splits in memberships.values()))
            self.assertEqual({r['split'] for r in first['records']}, {'train', 'val', 'test'})

    def test_similar_hashes_are_grouped_transitively(self):
        from ml.data import similarity_groups
        self.assertEqual(similarity_groups([0b0000, 0b0001, 0b0011, 0b111111111111], threshold=1), [0, 0, 0, 3])


@unittest.skipUnless(importlib.util.find_spec('torch'), 'PyTorch environment is required')
class LandmarkInferenceTests(unittest.TestCase):
    def test_saved_checkpoint_predicts_original_image_coordinates_without_confidence(self):
        import torch
        from ml.inference import LandmarkPredictor
        from ml.model import ARCHITECTURE, LandmarkModel
        torch.set_num_threads(2)
        model = LandmarkModel(pretrained=False)
        with torch.no_grad():
            model.head.bias.copy_(torch.tensor([.25, .75] * 48))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'model.pt'
            torch.save({'architecture': ARCHITECTURE, 'num_landmarks': 48,
                        'model_state': model.state_dict(), 'padding': .1, 'image_size': 64,
                        'model_version': 'test-only', 'dataset_fingerprint': 'test'}, path)
            predictor = LandmarkPredictor(path)
            output = predictor.predict(Image.new('RGB', (100, 120)), [10, 20, 70, 90])
            np.testing.assert_allclose(output['landmarks'], [[22, 76]] * 48, atol=1e-5)
            self.assertIsNone(output['confidence'])
            self.assertEqual(output['model_version'], 'test-only')
            self.assertEqual(output['coordinate_system'], 'original_image_pixels')
            with self.assertRaises(ValueError):
                predictor.predict(Image.new('RGB', (100, 120)), [70, 20, 10, 90])

    def test_checkpoint_with_unknown_architecture_is_rejected(self):
        import torch
        from ml.inference import LandmarkPredictor
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'bad.pt'
            torch.save({'architecture': 'unknown', 'num_landmarks': 48}, path)
            with self.assertRaisesRegex(ValueError, 'Unsupported'):
                LandmarkPredictor(path)


if __name__ == '__main__':
    unittest.main()
