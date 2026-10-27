"""Research labels must remain human observations and cat holdout must be real.

All labels in this file are artificial test fixtures, never training data shipped
to users or evidence for model performance.
"""
import copy
import json
from pathlib import Path
import tempfile
import unittest


def annotation(cat_id="cat-0", image_id=None, rater_id="rater-1", score=1):
    return {
        "schema_version": "petmind.fgs.annotation.v1",
        "cat_id": cat_id,
        "image_id": image_id or cat_id + "-frame-0",
        "rater_id": rater_id,
        "bbox": [10, 20, 110, 120],
        "keypoints": [[20 + i % 8 * 10, 30 + i // 8 * 10] for i in range(48)],
        "keypoint_source": "model",
        "model_version": "test-fixture-only",
        "action_units": {
            name: {"score": score, "reason": "occluded" if score is None else ""}
            for name in ("ear", "eye", "muzzle", "whisker", "head")
        },
    }


class PainAnnotationTests(unittest.TestCase):
    def test_raw_catflw_has_no_pain_targets(self):
        from research.pain_training import validate_annotation
        with self.assertRaisesRegex(ValueError, "cat_id|schema_version"):
            validate_annotation({"labels": [[1, 2]] * 48, "bounding_boxes": [0, 0, 10, 10]})

    def test_invalid_score_and_null_without_reason_are_rejected(self):
        from research.pain_training import validate_annotation
        for invalid in (3, -1, 0.5, True, "1"):
            row = annotation(score=invalid)
            with self.subTest(score=invalid), self.assertRaises(ValueError):
                validate_annotation(row)
        row = annotation(score=None)
        row["action_units"]["eye"]["reason"] = " "
        with self.assertRaisesRegex(ValueError, "reason"):
            validate_annotation(row)

    def test_null_is_masked_and_rater_disagreement_is_preserved(self):
        from research.pain_training import aggregate_annotations
        first, second = annotation(score=0), annotation(rater_id="rater-2", score=2)
        first["action_units"]["eye"] = {"score": None, "reason": "occluded"}
        second["action_units"]["whisker"] = {"score": None, "reason": "blur"}
        first["action_units"]["whisker"] = {"score": None, "reason": "occluded"}
        rows = aggregate_annotations([first, second])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["targets"]["ear"], 1.0)
        self.assertEqual(rows[0]["targets"]["eye"], 2.0)
        self.assertIsNone(rows[0]["targets"]["whisker"])
        self.assertEqual(rows[0]["ratings"]["ear"]["values"], [0, 2])
        self.assertEqual(rows[0]["ratings"]["ear"]["range"], 2)
        self.assertEqual(rows[0]["ratings"]["whisker"]["missing_count"], 2)

    def test_conflicting_duplicate_and_image_identity_are_rejected(self):
        from research.pain_training import aggregate_annotations
        row = annotation()
        self.assertEqual(len(aggregate_annotations([row, copy.deepcopy(row)])), 1)
        conflicting = copy.deepcopy(row)
        conflicting["action_units"]["ear"]["score"] = 2
        with self.assertRaisesRegex(ValueError, "conflict"):
            aggregate_annotations([row, conflicting])
        other_cat = copy.deepcopy(row)
        other_cat["cat_id"] = "different-cat"
        with self.assertRaisesRegex(ValueError, "cat"):
            aggregate_annotations([row, other_cat])

    def test_ui_json_and_jsonl_are_accepted(self):
        from research.pain_training import read_annotations
        row = annotation()
        with tempfile.TemporaryDirectory() as tmp:
            for filename, content in (
                ("records.jsonl", json.dumps(row) + "\n"),
                ("ui.json", json.dumps({"annotations": [row], "observations": []})),
            ):
                path = Path(tmp) / filename
                path.write_text(content)
                self.assertEqual(read_annotations(path)[0]["cat_id"], "cat-0")


class PainResearchTrainingTests(unittest.TestCase):
    def test_cats_never_cross_train_holdout_and_split_is_reproducible(self):
        from research.pain_training import aggregate_annotations, split_by_cat
        records = [annotation(f"cat-{cat}", f"frame-{cat}-{frame}") for cat in range(10) for frame in range(3)]
        rows = aggregate_annotations(records)
        train, test = split_by_cat(rows, seed=7)
        train_cats, test_cats = {r["cat_id"] for r in train}, {r["cat_id"] for r in test}
        self.assertEqual(len(test_cats), 2)
        self.assertFalse(train_cats & test_cats)
        self.assertEqual(len(train) + len(test), 30)
        self.assertEqual((train, test), split_by_cat(list(reversed(rows)), seed=7))

    def test_no_labels_and_too_few_cats_do_not_write_model(self):
        from research.pain_training import train_research
        with tempfile.TemporaryDirectory() as tmp:
            for records in ([], [annotation(score=None)], [annotation(f"cat-{i}") for i in range(9)]):
                with self.assertRaises(ValueError):
                    train_research(records, Path(tmp))
            self.assertFalse((Path(tmp) / "pain_research.joblib").exists())

    def test_research_model_reports_holdout_baseline_and_is_not_deployed(self):
        from research.pain_training import train_research
        records = [annotation(f"fixture-cat-{i}", score=i % 3) for i in range(10)]
        with tempfile.TemporaryDirectory() as tmp:
            report = train_research(records, Path(tmp), seed=7)
            self.assertEqual(report["status"], "research_only")
            self.assertFalse(report["clinical_validation"])
            self.assertEqual(report["counts"]["cats"], 10)
            self.assertFalse(set(report["split"]["train_cat_ids"]) & set(report["split"]["test_cat_ids"]))
            for metrics in report["action_units"].values():
                self.assertIn("mae", metrics)
                self.assertIn("baseline_mae", metrics)
                self.assertEqual(metrics["test_cats"], 2)
            self.assertTrue((Path(tmp) / "pain_research.joblib").exists())
            self.assertTrue((Path(tmp) / "annotations.jsonl").exists())
            self.assertTrue((Path(tmp) / "report.json").exists())

    def test_research_prediction_is_marked_unvalidated_and_missing_model_refuses(self):
        from research.pain_training import train_research, predict_research
        records = [annotation(f"fixture-cat-{i}", score=i % 3) for i in range(10)]
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / 'missing.joblib'
            with self.assertRaisesRegex(ValueError, 'labels|model'):
                predict_research(missing, records[0]['keypoints'], records[0]['bbox'])
            train_research(records, Path(tmp), seed=7)
            output = predict_research(Path(tmp)/'pain_research.joblib', records[0]['keypoints'], records[0]['bbox'])
            self.assertEqual(output['status'],'research_only')
            self.assertFalse(output['clinical_validation'])
            self.assertEqual(set(output['action_units']),set(records[0]['action_units']))
            self.assertTrue(all(0 <= value <= 2 for value in output['action_units'].values()))
            self.assertIsNone(output['pain_probability'])


if __name__ == "__main__":
    unittest.main()
