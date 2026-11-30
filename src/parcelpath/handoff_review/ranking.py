from math import fsum, log2

from .contracts import (
    CandidateFacts,
    GradeBook,
    HandoffVerdict,
    MISSING_GRADE_CEILING,
    RankingPair,
    SupplementPlan,
)


def _dcg(labels):
    return fsum((2 ** value - 1) / log2(slot) for slot, value in enumerate(labels, 2))


def _ideal_dcg(grades, limit):
    return _dcg(sorted(grades, reverse=True)[:limit])


def shared_ideal(pair, book):
    """两版排序共用的理想 DCG 分母。

    已知正例与按最高等级估算的缺标候选一并参与理想排序，长度取两版候选并集；
    两版用同一分母，跨版本的分差才可比较，缺标带来的不确定性也不会因各自归一
    而被抹平。
    """
    grades = book.current()
    known_positive = [grade for grade in grades.values() if grade > 0]
    unknown = sum(1 for key in pair.candidates() if key not in grades)
    ideal_grades = known_positive + [MISSING_GRADE_CEILING] * unknown
    return _ideal_dcg(ideal_grades, len(ideal_grades))


def ndcg_bounds(ranking, book, ideal):
    """对一版排序同时给出保守界与乐观界，共用调用方传入的统一理想分母。

    缺标候选在保守界按 0 计入收益，乐观界按可取得的最高等级计入；无任何已知
    正例时无法裁决，返回 None。
    """
    grades = book.current()
    if not any(grade > 0 for grade in grades.values()):
        return None, None
    observed = [grades.get(key, 0) for key in ranking]
    optimistic = [grades[key] if key in grades else MISSING_GRADE_CEILING for key in ranking]
    if not ideal:
        return None, None
    return _dcg(observed) / ideal, _dcg(optimistic) / ideal


def degradation_risks(pair, book):
    """偏远邮路且在试跑版相对现网没有变差的缺标网点：接班后存在排序退化风险。"""
    risks = []
    for key in pair.candidates():
        if key in book.judged():
            continue
        facts = pair.facts[key]
        if not facts.remote:
            continue
        trial_rank, baseline_rank = facts.trial_rank, facts.baseline_rank
        if trial_rank is None:
            continue
        if baseline_rank is None or trial_rank <= baseline_rank:
            risks.append(key)
    return tuple(sorted(risks))


def decide(pair, book):
    """依据当前评注台账裁定线上推荐使用哪版排序。"""
    ideal = shared_ideal(pair, book)
    trial_lower, trial_upper = ndcg_bounds(pair.trial, book, ideal)
    base_lower, base_upper = ndcg_bounds(pair.baseline, book, ideal)
    unjudged = tuple(key for key in pair.candidates() if key not in book.judged())
    risks = degradation_risks(pair, book)
    exclusive_trial = tuple(key for key in pair.trial if key not in pair.baseline)
    exclusive_base = tuple(key for key in pair.baseline if key not in pair.trial)

    reasons = []
    if risks:
        reasons.append('偏远邮路缺标且试跑排序存在退化风险，暂缓接班：' + '、'.join(risks))
    if unjudged:
        reasons.append('仍有缺标网点，分差区间未收敛：' + '、'.join(unjudged))

    decision = None
    if trial_lower is None:
        decision = '暂缓接班'
        reasons.append('两版排序均无已知正例，无法裁定总体输赢')
    elif risks:
        decision = '暂缓接班'
    else:
        delta_lower = trial_lower - base_upper
        delta_upper = trial_upper - base_lower
        if delta_lower >= 0:
            decision = '试跑接班'
            reasons.append('保守口径下试跑排序仍不劣于现网')
        elif delta_upper <= 0:
            decision = '维持现网'
            reasons.append('乐观口径下试跑排序仍未超过现网')
        else:
            decision = '暂缓接班'
            reasons.append('缺标分差区间跨越零线，补评后再裁定')
        return HandoffVerdict(pair.case_key, decision, delta_lower, delta_upper,
                              trial_lower, trial_upper, base_lower, base_upper,
                              unjudged, exclusive_trial, exclusive_base, risks, tuple(reasons))

    return HandoffVerdict(pair.case_key, decision, None, None,
                          trial_lower, trial_upper, base_lower, base_upper,
                          unjudged, exclusive_trial, exclusive_base, risks, tuple(reasons))


def plan_supplements(pair, book, quota):
    """在有限补评名额下挑选本批先补评的网点。

    候选池按其在两版排序中的最高名次升序（查高位更快看清总体输赢），名次相同
    时先安排带有偏远退化风险的网点，再以标识字典序兜底，保证可复算。
    """
    if type(quota) is not int or quota < 1:
        raise ValueError('补评名额应为正整数')
    risks = set(degradation_risks(pair, book))
    pool = []
    for key in pair.candidates():
        if key in book.judged():
            continue
        facts = pair.facts[key]
        pool.append({
            'id': key,
            'best_rank': facts.best_rank,
            'trial_rank': facts.trial_rank,
            'baseline_rank': facts.baseline_rank,
            'remote': facts.remote,
            'blocker': key in risks,
        })
    pool.sort(key=lambda row: (row['best_rank'], not row['blocker'], row['id']))
    selected = tuple(row['id'] for row in pool[:quota])
    unresolved = tuple(row['id'] for row in pool[quota:] if row['blocker'])
    return SupplementPlan(pair.case_key, quota, tuple(pool), selected, unresolved)
