from dataclasses import dataclass, field
from typing import Any


# 偏远邮路的路程判定阈值（分钟）。低于该值视为近郊，高于等于该值需提防排序退化。
REMOTE_DRIVE_MINUTES = 45
# 乐观界定时，缺标候选可能取得的最高人工等级（0-3 级标签的上限）。
MISSING_GRADE_CEILING = 3


@dataclass(frozen=True, slots=True)
class CandidateFacts:
    """候选网点在两版排序下的位置与可解释证据。"""
    key: str
    trial_rank: int | None
    baseline_rank: int | None
    drive_minutes: int | None
    last_mile: str | None

    @property
    def remote(self):
        return self.drive_minutes is not None and self.drive_minutes >= REMOTE_DRIVE_MINUTES

    @property
    def best_rank(self):
        known = [rank for rank in (self.trial_rank, self.baseline_rank) if rank is not None]
        return min(known) if known else None


@dataclass(frozen=True, slots=True)
class RankingPair:
    """同一单的两版排序与候选证据，顺序即排序顺序。"""
    case_key: str
    trial: tuple[str, ...]
    baseline: tuple[str, ...]
    facts: dict[str, CandidateFacts]

    def candidates(self):
        ordered = list(self.trial)
        for key in self.baseline:
            if key not in ordered:
                ordered.append(key)
        return ordered


@dataclass(frozen=True, slots=True)
class HandoffVerdict:
    """接班裁定结果与全部判定证据。"""
    case_key: str
    decision: str
    delta_lower: float | None
    delta_upper: float | None
    trial_ndcg_lower: float | None
    trial_ndcg_upper: float | None
    baseline_ndcg_lower: float | None
    baseline_ndcg_upper: float | None
    unjudged: tuple[str, ...]
    exclusive_to_trial: tuple[str, ...]
    exclusive_to_baseline: tuple[str, ...]
    degradation_risks: tuple[str, ...]
    reasons: tuple[str, ...]

    def as_receipt(self):
        return {
            'case_key': self.case_key,
            'decision': self.decision,
            'score_gap': {
                'delta_lower': None if self.delta_lower is None else round(self.delta_lower, 6),
                'delta_upper': None if self.delta_upper is None else round(self.delta_upper, 6),
                'trial_ndcg_lower': None if self.trial_ndcg_lower is None else round(self.trial_ndcg_lower, 6),
                'trial_ndcg_upper': None if self.trial_ndcg_upper is None else round(self.trial_ndcg_upper, 6),
                'baseline_ndcg_lower': None if self.baseline_ndcg_lower is None else round(self.baseline_ndcg_lower, 6),
                'baseline_ndcg_upper': None if self.baseline_ndcg_upper is None else round(self.baseline_ndcg_upper, 6),
            },
            'unjudged': list(self.unjudged),
            'exclusive_to_trial': list(self.exclusive_to_trial),
            'exclusive_to_baseline': list(self.exclusive_to_baseline),
            'degradation_risks': list(self.degradation_risks),
            'reasons': list(self.reasons),
        }


@dataclass(frozen=True, slots=True)
class SupplementPlan:
    """一批补评名额的规划结果。"""
    case_key: str
    quota: int
    pool: tuple[dict[str, Any], ...]
    selected: tuple[str, ...]
    unresolved_blockers: tuple[str, ...]

    def as_receipt(self):
        return {
            'case_key': self.case_key,
            'quota': self.quota,
            'selected': list(self.selected),
            'unresolved_blockers': list(self.unresolved_blockers),
            'pool': list(self.pool),
        }


@dataclass(frozen=True, slots=True)
class GradeBook:
    """只追加的人工评注台账。晚到的补评只能新增条目，不能覆盖已签发等级。"""
    case_key: str
    entries: tuple[tuple[str, str, int], ...] = field(default=())

    def current(self):
        grades = {}
        for _, identifier, grade in self.entries:
            grades[identifier] = grade
        return grades

    def judged(self):
        return frozenset(self.current())

    def issue(self, batch_id, ratings):
        if not isinstance(ratings, dict) or not ratings:
            raise ValueError('补评标注映射不能为空')
        additions = []
        for identifier, grade in ratings.items():
            if type(identifier) is not str or not identifier.strip():
                raise ValueError('网点标识非法')
            if type(grade) is not int or grade not in range(4):
                raise ValueError('相关性等级非法')
            if identifier in self.judged():
                raise ValueError(f'{identifier} 已签发评注，补评不得覆盖原结论')
            additions.append((batch_id, identifier, grade))
        return GradeBook(self.case_key, self.entries + tuple(additions))
