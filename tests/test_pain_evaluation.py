import pytest
from research.evaluate_pain import evaluate


def reference(image):
 return {'cat_id':'cat-'+image,'rater_id':'rater-1','image':{'sha256':image},'manual_assessment':{'source':'manual','scores':dict(ear=2,eye=2,muzzle=2,whisker=2,head=2),'reasons':{}}}

def test_missing_predictions_are_unresolved_not_dropped():
 prediction={'source':'deepseek_api','image_sha256':'a','pain_estimate':{'source':'model_unvalidated','status':'estimated','scores':dict(ear=2,eye=2,muzzle=2,whisker=2,head=2),'ratio':1}}
 r=evaluate([reference('a'),reference('b')],[prediction])
 assert r['reference_assessments']==2 and r['prediction_coverage']==.5
 assert r['missing_prediction_assessments']==1
 assert r['reference_threshold_missed_or_unresolved']==1
 assert r['unit_mae_on_scored_pairs']==0

def test_model_outputs_cannot_be_reference():
 r=reference('a');r['manual_assessment']['source']='model_unvalidated'
 with pytest.raises(ValueError):evaluate([r],[])
 with pytest.raises(ValueError):evaluate([],[])

def test_provider_ratio_cannot_override_actual_unit_scores():
 p={'source':'deepseek_api','image_sha256':'a','pain_estimate':{'source':'model_unvalidated','status':'estimated','scores':dict(ear=0,eye=0,muzzle=0,whisker=0,head=0),'ratio':1}}
 r=evaluate([reference('a')],[p])
 assert r['reference_threshold_missed_or_unresolved']==1
