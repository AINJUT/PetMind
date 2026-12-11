import pytest
from petmind.observation import ObservationReport


def make(scores):
    names=['ears','eyes','muzzle','whiskers','head']
    return ObservationReport.model_validate({'image_usable':True,'summary':'观察参考',
      'units':{key:{'score':score,'evidence':'可见表现','unscorable_reason':'不可见' if score is None else None} for key,score in zip(names,scores)},
      'next_steps':['记录变化'],'limitations':['单张照片']})


@pytest.mark.parametrize('scores,code,text',[
 ([2,0,0,None,None],'information_insufficient','信息不足，无法汇总'),
 ([0,0,0,0,None],'no_visible_signs','可见项目未见明显相关表现'),
 ([0,1,0,0,None],'some_signs','存在部分相关表现'),
 ([0,2,0,0,None],'marked_signs','存在较明显相关表现'),
 ([0,0,0,0,2],'marked_signs','存在较明显相关表现')])
def test_marker_rule_prioritizes_missing_before_single_unit(scores,code,text):
    summary=make(scores).reference_summary
    assert summary['marker_code']==code and summary['marker_text']==text
    assert summary['marker_version']=='facial-signs-v1'


def test_understanding_feedback_is_optional_and_strict():
    from petmind.schemas import FeedbackIn
    assert FeedbackIn(agreement='uncertain',understands_result=True).understands_result is True
    from pydantic import ValidationError
    with pytest.raises(ValidationError):FeedbackIn(agreement='agree',understands_result='yes')
