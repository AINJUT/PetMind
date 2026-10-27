"""Human-entered FGS observations; no inference from face geometry."""
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

ACTION_UNITS = ('ear', 'eye', 'muzzle', 'whisker', 'head')
Score = Annotated[StrictInt, Field(ge=0, le=2)] | None


class Scores(BaseModel):
    model_config = ConfigDict(extra='forbid')
    ear: Score
    eye: Score
    muzzle: Score
    whisker: Score
    head: Score


class Assessment(BaseModel):
    model_config = ConfigDict(extra='forbid')
    cat_id: str = Field(min_length=1, max_length=100)
    rater_id: str = Field(min_length=1, max_length=100)
    scores: Scores
    reasons: dict[str, str] = Field(default_factory=dict)

    @field_validator('cat_id', 'rater_id')
    @classmethod
    def identity(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('猫咪编号和观察者编号不能为空')
        return value

    @model_validator(mode='after')
    def missing_reasons(self):
        if set(self.reasons) - set(ACTION_UNITS):
            raise ValueError('未知动作单元')
        for key, value in self.scores.model_dump().items():
            reason = self.reasons.get(key, '').strip()
            if len(reason) > 300:
                raise ValueError('原因长度不能超过 300 字')
            if value is None and not reason:
                raise ValueError(f'{key}: 无法评分必须填写原因')
            if key in self.reasons:
                self.reasons[key] = reason
        return self


def assess(observation: Assessment) -> dict:
    scores = observation.scores.model_dump()
    visible = [value for value in scores.values() if value is not None]
    sufficient = len(visible) >= 4
    total = sum(visible) if sufficient else None
    maximum = len(visible) * 2 if sufficient else None
    return {
        'status': 'scored' if sufficient else 'unable', 'source': 'manual',
        'cat_id': observation.cat_id, 'rater_id': observation.rater_id,
        'scores': scores, 'reasons': observation.reasons,
        'scorable_count': len(visible), 'total': total, 'max_score': maximum,
        'ratio': total / maximum if sufficient else None,
        'message': ('此汇总来自人工填写的观察值，缺失项未计为零；不能据此诊断或决定用药。'
                    if sufficient else '少于四项可评分，保留各项观察及缺失原因，不计算总分。'),
    }
