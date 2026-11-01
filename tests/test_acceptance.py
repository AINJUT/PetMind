import pytest
from ml.acceptance import box_iou, summarize

def test_overlap_and_denominator_include_failures():
 assert box_iou([0,0,10,10],[5,0,15,10])==pytest.approx(1/3)
 assert box_iou([0,0,10,10],[20,20,30,30])==0
 rows=[{'candidates':0,'best_iou':0,'latency_ms':10},
       {'candidates':1,'best_iou':.8,'auto_nme':.04,'latency_ms':20},
       {'candidates':2,'best_iou':.9,'latency_ms':30},
       {'candidates':1,'best_iou':.2,'auto_nme':.2,'latency_ms':40}]
 r=summarize(rows)
 assert r['automatic_correct_rate_iou50']==.25
 assert r['target_recall_iou50']==.5
 assert r['single_candidate_rate']==.5
 assert r['automatic_usable_rate']==.25

def test_all_missed_images_do_not_become_empty_success():
 r=summarize([{'candidates':0,'best_iou':0,'latency_ms':10}])
 assert r['automatic_correct_rate_iou50']==0
 assert r['single_candidate_mean_nme'] is None
 assert r['automatic_usable_rate']==0
 with pytest.raises(ValueError):summarize([])
