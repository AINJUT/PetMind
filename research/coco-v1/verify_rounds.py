"""Recompute eight historical holdout reports without training or modifying artifacts."""
import csv
import json
import math
from pathlib import Path
import sys


def verify(directory):
    def report(name):
        return json.loads((directory / name).read_text())

    first = report("results.json")
    second = report("results_round2.json")
    third = report("results_round3.json")
    final = report("results_rounds4_8.json")
    runs = final["rounds"]
    if [run["round"] for run in runs] != list(range(4, 9)):
        raise ValueError("Expected ordered validation results for rounds 4 through 8")
    for run in runs:
        if not (0 <= run["val_precision"] <= 1 and .65 <= run["val_recall"] <= 1):
            raise ValueError(f"Invalid validation metrics for round {run['round']}")
    selected = max(runs, key=lambda run: (run["val_precision"], run["val_recall"]))["round"]
    if selected != final["selected_by_validation"]:
        raise ValueError("Validation selection does not match reported round")

    with (directory / "holdout_rounds4_8.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    counts = [first["test_boxes"], second["holdout_boxes"], third["holdout"], final["holdout_boxes"]]
    if not rows or any(count != len(rows) for count in counts):
        raise ValueError("Holdout sample count mismatch")

    for number, expected in enumerate([first, second["holdout"], third, *runs], start=1):
        column = "margin" if number == 1 else f"round{number}_margin"
        matrix = dict(tp=0, fp=0, tn=0, fn=0)
        for row in rows:
            margin = float(row[column])
            if not math.isfinite(margin) or row["label"] not in ("pain", "no_pain"):
                raise ValueError(f"Invalid score or label in {column} for {row['image']}")
            positive = margin >= 0
            correct = positive == (row["label"] == "pain")
            key = ("t" if correct else "f") + ("p" if positive else "n")
            matrix[key] += 1
        if any(matrix[key] != expected[key] for key in matrix):
            raise ValueError(f"Round {number} confusion matrix disagrees with report: {matrix}")
        filename = "face_crop_classifier.pt" if number == 1 else f"face_crop_round{number}.pt"
        weight = directory / filename
        if not weight.is_file() or weight.stat().st_size == 0:
            raise ValueError(f"Missing or empty model: {filename}")
        print(f"round {number}: {matrix}")
    print(f"Verified {len(rows)} holdout boxes and 8 reports; validation selected round {selected}.")


if __name__ == "__main__":
    try:
        verify(Path(__file__).resolve().parent)
    except (OSError, ValueError, KeyError, TypeError, csv.Error) as error:
        sys.exit(f"Verification failed: {error}")
