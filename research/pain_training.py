"""FGS research baseline. Real labels are required; models are never auto-deployed."""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import random

import joblib
import numpy as np
from sklearn.ensemble import RandomForestRegressor

AUS = ('ear', 'eye', 'muzzle', 'whisker', 'head')
SCHEMA = 'petmind.fgs.annotation.v1'


def validate_annotation(row):
    if not isinstance(row, dict) or row.get('schema_version') != SCHEMA:
        raise ValueError(f'schema_version must be {SCHEMA}; CatFLW alone has no pain targets')
    for name in ('cat_id', 'image_id', 'rater_id'):
        if not isinstance(row.get(name), str) or not row[name].strip():
            raise ValueError(f'{name} is required')
    if row.get('keypoint_source') not in ('model', 'reviewed'):
        raise ValueError('keypoint_source must be model or reviewed')
    if row['keypoint_source'] == 'model' and not row.get('model_version'):
        raise ValueError('model_version is required for predicted keypoints')
    box = row.get('bbox')
    points = row.get('keypoints')
    if not isinstance(box, list) or len(box) != 4 or any(type(v) not in (int, float) or not math.isfinite(v) for v in box):
        raise ValueError('bbox must be four finite numbers')
    if box[0] < 0 or box[1] < 0 or box[2] <= box[0] or box[3] <= box[1]:
        raise ValueError('bbox must have positive size')
    if not isinstance(points, list) or len(points) != 48 or any(not isinstance(p, list) or len(p) != 2 or any(type(v) not in (int, float) or not math.isfinite(v) for v in p) for p in points):
        raise ValueError('keypoints must be 48 finite coordinate pairs')
    units = row.get('action_units')
    if not isinstance(units, dict) or set(units) != set(AUS):
        raise ValueError('action_units must contain the five human scores')
    for key, unit in units.items():
        if not isinstance(unit, dict) or 'score' not in unit:
            raise ValueError(f'{key}: score required')
        score = unit['score']
        if score is not None and (type(score) is not int or score not in (0, 1, 2)):
            raise ValueError(f'{key}: score must be 0,1,2 or null')
        if score is None and (not isinstance(unit.get('reason'), str) or not unit['reason'].strip()):
            raise ValueError(f'{key}: missing score requires reason')
    return json.loads(json.dumps(row, allow_nan=False))


def read_annotations(path):
    path = Path(path)
    if path.suffix == '.jsonl':
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    else:
        data = json.loads(path.read_text())
        if isinstance(data, dict):
            rows = data.get('annotations', [])
        elif isinstance(data, list):
            rows = data
        else:
            raise ValueError('Expected annotations array or JSONL')
    if not isinstance(rows, list):
        raise ValueError('annotations must be an array')
    return [validate_annotation(row) for row in rows]


def aggregate_annotations(annotations):
    frames, observations, image_cats = {}, {}, {}
    for raw in annotations:
        row = validate_annotation(raw)
        cat, image, rater = (row[name].strip() for name in ('cat_id','image_id','rater_id'))
        if image in image_cats and image_cats[image] != cat:
            raise ValueError('Same image assigned to different cat IDs')
        image_cats[image] = cat
        identity = (cat, image, rater)
        if identity in observations:
            if observations[identity] != row:
                raise ValueError('conflict: duplicate image/rater labels differ')
            continue
        observations[identity] = row
        frame = frames.setdefault((cat, image), {'cat_id':cat,'image_id':image,'bbox':row['bbox'],
            'keypoints':row['keypoints'], 'keypoint_source':row['keypoint_source'], 'raters':{}})
        if frame['bbox'] != row['bbox'] or frame['keypoints'] != row['keypoints']:
            raise ValueError('conflict: one image has different keypoints; review before aggregation')
        frame['raters'][rater] = row['action_units']
    result = []
    for identity in sorted(frames):
        frame = frames[identity]
        frame['targets'], frame['ratings'] = {}, {}
        for au in AUS:
            values = [frame['raters'][r][au]['score'] for r in sorted(frame['raters']) if frame['raters'][r][au]['score'] is not None]
            frame['targets'][au] = float(np.mean(values)) if values else None
            frame['ratings'][au] = {'values':values,'range':max(values)-min(values) if values else None,
                                    'missing_count':len(frame['raters'])-len(values)}
        result.append(frame)
    return result


def split_by_cat(rows, seed=42):
    cats = sorted({row['cat_id'] for row in rows})
    if len(cats) < 10:
        raise ValueError('At least 10 independent cat IDs required for an exploratory train/holdout baseline; not a clinical sample-size guarantee')
    random.Random(seed).shuffle(cats)
    test_cats = set(cats[:max(2, round(len(cats) * .2))])
    ordered = sorted(rows, key=lambda row:(row['cat_id'],row['image_id']))
    return ([row for row in ordered if row['cat_id'] not in test_cats],
            [row for row in ordered if row['cat_id'] in test_cats])


def features(rows):
    # Normalize per crop, retaining shape. No deterministic geometry-to-pain rule.
    return np.stack([((np.array(row['keypoints']) - np.array(row['bbox'][:2])) /
                      (np.array(row['bbox'][2:]) - np.array(row['bbox'][:2]))).reshape(-1) for row in rows])


def train_research(annotations, out, seed=42):
    raw = [validate_annotation(row) for row in annotations]
    if not raw:
        raise ValueError('No real human FGS annotations supplied; no pain model will be written')
    rows = aggregate_annotations(raw)
    train, test = split_by_cat(rows, seed)
    models, results = {}, {}
    for au in AUS:
        training = [row for row in train if row['targets'][au] is not None]
        heldout = [row for row in test if row['targets'][au] is not None]
        if len({row['cat_id'] for row in training}) < 3 or not heldout:
            raise ValueError(f'{au}: at least 3 training cats and real held-out labels are required; missing is not zero')
        x = features(training); y = np.array([row['targets'][au] for row in training])
        model = RandomForestRegressor(n_estimators=100, max_depth=4, min_samples_leaf=2, random_state=seed, n_jobs=2)
        model.fit(x, y)
        target = np.array([row['targets'][au] for row in heldout])
        predicted = np.clip(model.predict(features(heldout)), 0, 2)
        models[au] = model
        errors = np.abs(predicted-target)
        per_cat = [float(np.mean([error for row,error in zip(heldout,errors) if row['cat_id']==cat])) for cat in sorted({r['cat_id'] for r in heldout})]
        results[au] = {'mae':float(errors.mean()),'cat_macro_mae':float(np.mean(per_cat)),
                      'baseline_mae':float(np.abs(target-y.mean()).mean()), 'train_samples':len(training),
                      'test_samples':len(heldout),'test_cats':len(per_cat),'label_coverage':len(heldout)/len(test)}
    fingerprint = hashlib.sha256(json.dumps(raw,sort_keys=True).encode()).hexdigest()
    report = {'status':'research_only','clinical_validation':False,'seed':seed,'data_sha256':fingerprint,
              'counts':{'annotations':len(raw),'images':len(rows),'cats':len({r['cat_id'] for r in rows})},
              'split':{'train_cat_ids':sorted({r['cat_id'] for r in train}), 'test_cat_ids':sorted({r['cat_id'] for r in test})},
              'action_units':results,'target_aggregation':'Mean of available human scores per image/AU; raw rater disagreements preserved',
              'limitations':['Research baseline only; not deployed by the observation service.',
                'Labels are human FGS observations, not a diagnosis or independent clinical pain truth.',
                'Missing AU values are masked, not zero; no ability to predict scorability is claimed.',
                'At least 10 cat IDs is a software floor, not a sufficient clinical sample size.',
                'No external validation, confidence calibration or clinical decision thresholds.']}
    out = Path(out); out.mkdir(parents=True,exist_ok=True)
    joblib.dump({'schema_version':1,'models':models,'report':report},out/'pain_research.joblib')
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    (out/'annotations.jsonl').write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in raw))
    (out/'aggregated.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))
    return report


def predict_research(model_path, keypoints, bbox):
    path = Path(model_path)
    if not path.is_file():
        raise ValueError('No pain model; real human labels and training are required first')
    points = np.asarray(keypoints,dtype=float)
    box = np.asarray(bbox,dtype=float)
    if points.shape != (48,2) or box.shape != (4,) or not np.isfinite(points).all() or not np.isfinite(box).all() or (box[2:] <= box[:2]).any():
        raise ValueError('Prediction requires 48 finite points and a valid face box')
    # Load only your own locally trained joblib artifact; never download arbitrary weights.
    artifact = joblib.load(path)
    if artifact.get('schema_version') != 1 or artifact['report'].get('status') != 'research_only':
        raise ValueError('Unsupported research model')
    x = features([{'keypoints':points,'bbox':box}])
    scores = {au:float(np.clip(model.predict(x)[0],0,2)) for au,model in artifact['models'].items()}
    return {'status':'research_only','source':'model','clinical_validation':False,'action_units':scores,
            'pain_probability':None,'data_sha256':artifact['report']['data_sha256'],
            'message':'Predicted human AU ratings only; unvalidated, not for clinical decisions. Scorability is not predicted.'}


def main():
    parser = argparse.ArgumentParser(description='Train FGS research model from real human JSON/JSONL labels')
    parser.add_argument('--annotations',required=True,nargs='+')
    parser.add_argument('--out',default='artifacts/pain-research')
    parser.add_argument('--seed',type=int,default=42)
    parser.add_argument('--validate-only',action='store_true')
    args = parser.parse_args()
    try:
        records = [row for path in args.annotations for row in read_annotations(path)]
        if not records:
            raise ValueError('No human FGS annotations: automatic pain training awaits labels')
        report = ({'valid_annotations':len(records),'images':len(aggregate_annotations(records))}
                  if args.validate_only else train_research(records,args.out,args.seed))
        print(json.dumps(report,ensure_ascii=False,indent=2))
    except (ValueError,OSError,json.JSONDecodeError) as exc:
        parser.exit(2,f'FGS training not started: {exc}\n')


if __name__ == '__main__':
    main()
