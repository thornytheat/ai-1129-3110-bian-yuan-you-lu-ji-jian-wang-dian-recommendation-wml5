import pytest

from parcelpath.handoff_review.contracts import CandidateFacts, GradeBook, RankingPair
from parcelpath.handoff_review.ranking import decide, ndcg_bounds, plan_supplements, shared_ideal


def facts(trial, baseline, drives=None, last_mile=None):
    drives = drives or {}
    last_mile = last_mile or {}
    table = {}
    for position, key in enumerate(trial, 1):
        table[key] = CandidateFacts(key, position, None, drives.get(key), last_mile.get(key))
    for position, key in enumerate(baseline, 1):
        current = table.get(key)
        table[key] = CandidateFacts(key, current.trial_rank if current else None, position,
                                    drives.get(key), last_mile.get(key))
    return table


def make_pair(trial, baseline, drives=None, last_mile=None, case_key='C1'):
    return RankingPair(case_key, tuple(trial), tuple(baseline),
                       facts(trial, baseline, drives, last_mile))


def book(case_key, grades):
    return GradeBook(case_key).issue('seed', grades)


def test_missing_labels_keep_score_gap_as_interval():
    # 同一单只有一版推荐到的网点也参与计算；缺标按 0 到 3 级保留分差区间。
    pair = make_pair(['a', 'b'], ['a', 'c'])
    grades = book('C1', {'a': 3})
    ideal = shared_ideal(pair, grades)
    lower, upper = ndcg_bounds(pair.trial, grades, ideal)
    base_lower, base_upper = ndcg_bounds(pair.baseline, grades, ideal)
    assert lower < upper and base_lower < base_upper
    verdict = decide(pair, grades)
    assert verdict.decision == '暂缓接班'
    assert set(verdict.unjudged) == {'b', 'c'}
    assert verdict.exclusive_to_trial == ('b',)
    assert verdict.exclusive_to_baseline == ('c',)


def test_conservative_trial_win_allows_handoff():
    pair = make_pair(['a', 'b'], ['b', 'a'])
    grades = book('C1', {'a': 3, 'b': 1})
    verdict = decide(pair, grades)
    assert verdict.decision == '试跑接班'
    assert verdict.delta_lower > 0
    assert verdict.unjudged == ()


def test_optimistic_trial_loss_keeps_incumbent():
    pair = make_pair(['b', 'a'], ['a', 'b'])
    grades = book('C1', {'a': 3, 'b': 1})
    verdict = decide(pair, grades)
    assert verdict.decision == '维持现网'
    assert verdict.delta_upper < 0


def test_no_known_positive_is_deferred_not_crash():
    pair = make_pair(['a'], ['a'])
    verdict = decide(pair, GradeBook('C1'))
    assert verdict.decision == '暂缓接班'
    assert verdict.trial_ndcg_lower is None
    assert '无已知正例' in ''.join(verdict.reasons)


def test_remote_unjudged_risk_blocks_handoff_even_when_known_labels_win():
    # 已知标签上试跑已胜出，但偏远网点缺标且试跑把它顶到更高位，仍须暂缓接班。
    pair = make_pair(['r', 'a'], ['a', 'r'],
                     drives={'r': 60, 'a': 12}, last_mile={'r': '客运', 'a': '乡邮'})
    grades = book('C1', {'a': 3})
    verdict = decide(pair, grades)
    assert verdict.decision == '暂缓接班'
    assert verdict.degradation_risks == ('r',)
    assert 'r' in ''.join(verdict.reasons)


def test_remote_risk_clears_after_label_arrives():
    pair = make_pair(['r', 'a'], ['a', 'r'], drives={'r': 60, 'a': 12})
    grades = book('C1', {'a': 3})
    plan = plan_supplements(pair, grades, 1)
    assert plan.selected == ('r',)
    updated = grades.issue('b1', {'r': 3})
    verdict = decide(pair, updated)
    assert verdict.degradation_risks == ()
    assert verdict.decision in {'试跑接班', '维持现网', '暂缓接班'}


def test_supplement_quota_prefers_high_positions_and_flags_blockers():
    # r1 名次最高且为退化阻塞点；r2 是试跑版独有的偏远网点，名额外仍阻塞接班。
    pair = make_pair(['r1', 'x', 'r2'], ['x'],
                     drives={'r1': 50, 'r2': 55, 'x': 10})
    grades = GradeBook('C1')
    plan = plan_supplements(pair, grades, 2)
    assert plan.selected[0] == 'r1'
    assert plan.unresolved_blockers == ('r2',)
    blocker_rows = {row['id']: row['blocker'] for row in plan.pool}
    assert blocker_rows['r1'] is True and blocker_rows['x'] is False


def test_quota_smaller_than_blockers_keeps_handoff_deferred():
    pair = make_pair(['r1', 'r2'], ['r1'], drives={'r1': 50, 'r2': 55})
    grades = GradeBook('C1')
    plan = plan_supplements(pair, grades, 1)
    assert set(plan.unresolved_blockers) == {'r2'}
    assert decide(pair, grades).decision == '暂缓接班'


def test_grade_book_is_append_only_and_rejects_overwrite():
    original = GradeBook('C1').issue('seed', {'a': 2})
    updated = original.issue('b1', {'b': 3})
    assert original.current() == {'a': 2}
    assert updated.current() == {'a': 2, 'b': 3}
    assert [entry[0] for entry in updated.entries] == ['seed', 'b1']
    with pytest.raises(ValueError, match='不得覆盖'):
        updated.issue('b2', {'a': 0})


def test_invalid_grade_and_empty_batch_are_rejected():
    with pytest.raises(ValueError):
        GradeBook('C1').issue('seed', {'a': 4})
    with pytest.raises(ValueError):
        GradeBook('C1').issue('seed', {})
