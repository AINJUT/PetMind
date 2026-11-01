"""Measure agreement against separately entered human references, never against model labels."""
import argparse
import json
from pathlib import Path
from server.pain import Assessment,Scores,assess,ACTION_UNITS


def evaluate(references,predictions):
    if not references:raise ValueError('No human reference observations; accuracy cannot be measured')
    lookup={}
    for p in predictions:
        if p.get('source')!='deepseek_api' or p.get('pain_estimate',{}).get('source')!='model_unvalidated':raise ValueError('Invalid prediction provenance')
        key=p.get('image_sha256')
        if not key or key in lookup:raise ValueError('Duplicate or missing prediction image identifier')
        estimate=dict(p['pain_estimate'])
        if estimate.get('status') not in ('estimated','unable'):raise ValueError('Invalid prediction status')
        scores=Scores.model_validate(estimate['scores']).model_dump()
        values=[v for v in scores.values() if v is not None]
        if estimate['status']=='estimated' and len(values)<4:raise ValueError('Insufficient scored units')
        estimate['scores']=scores;estimate['ratio']=sum(values)/(2*len(values)) if estimate['status']=='estimated' else None
        lookup[key]=estimate
    errors=[];ratio_errors=[];missing=unable=covered=reference_flagged=unresolved_flagged=0;seen=set();images=set();cats=set()
    for r in references:
        human=r['manual_assessment']
        if human.get('source')!='manual':raise ValueError('Model labels cannot be human reference')
        a=Assessment(cat_id=r['cat_id'],rater_id=r['rater_id'],scores=human['scores'],reasons=human.get('reasons',{}))
        ref=assess(a);image=r['image']['sha256'];key=(image,a.rater_id)
        if not image or key in seen:raise ValueError('Duplicate or missing reference identifier')
        seen.add(key);images.add(image);cats.add(a.cat_id)
        pred=lookup.get(image)
        if pred is None:missing+=1
        elif pred.get('status')!='estimated':unable+=1
        else:
            covered+=1
            for unit in ACTION_UNITS:
                x,y=ref['scores'][unit],pred['scores'].get(unit)
                if y is not None and (type(y) is not int or y not in (0,1,2)):raise ValueError('Invalid model unit score')
                if x is not None and y is not None:errors.append(abs(x-y))
            # Compare normalized totals only when the exact same units are observable.
            if ref['ratio'] is not None and all((ref['scores'][u] is None)==(pred['scores'].get(u) is None) for u in ACTION_UNITS):
                values=[v for v in pred['scores'].values() if v is not None]
                if values:ratio_errors.append(abs(ref['ratio']-sum(values)/(2*len(values))))
        if ref['ratio'] is not None and ref['ratio']>=.4:
            reference_flagged+=1
            if pred is None or pred.get('status')!='estimated' or pred.get('ratio') is None or pred['ratio']<.4:unresolved_flagged+=1
    n=len(references)
    return {'reference_assessments':n,'unique_images':len(images),'unique_cats':len(cats),
     'prediction_coverage':covered/n,'missing_prediction_assessments':missing,'unable_prediction_assessments':unable,
     'scored_unit_pairs':len(errors),'unit_mae_on_scored_pairs':sum(errors)/len(errors) if errors else None,
     'unit_exact_agreement_on_scored_pairs':sum(e==0 for e in errors)/len(errors) if errors else None,
     'comparable_ratio_pairs':len(ratio_errors),'ratio_mae_same_visible_units':sum(ratio_errors)/len(ratio_errors) if ratio_errors else None,
     'reference_at_or_above_0_4':reference_flagged,'reference_threshold_missed_or_unresolved':unresolved_flagged,
     'clinical_validation':False,'limitations':['Human references require independent qualified review; manual entry alone is not a clinical gold standard.',
      'Missing or unable outputs remain in coverage and missed/unresolved reference-threshold counts.',
      'Per-unit agreement excludes missing pairs and must be read together with coverage.',
      'The .4 reference cutoff is for agreement auditing, not a validated chatbot treatment or severity threshold.']}


def load(paths,reference=False):
    items=[]
    for path in paths:
        data=json.loads(Path(path).read_text())
        if reference:
            if not isinstance(data,dict) or not isinstance(data.get('observations'),list):raise ValueError('References must be exported manual observation records')
            items.extend(data['observations'])
        else:
            row=data.get('result',data.get('response',data))
            items.append(row)
    return items

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--references',nargs='+',required=True);p.add_argument('--predictions',nargs='+',required=True);p.add_argument('--out',default='artifacts/pain-agreement.json');a=p.parse_args()
    try:
        report=evaluate(load(a.references,True),load(a.predictions));dest=Path(a.out);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False,indent=2))
    except (ValueError,KeyError,TypeError,OSError) as exc:p.exit(2,str(exc)+'\n')
