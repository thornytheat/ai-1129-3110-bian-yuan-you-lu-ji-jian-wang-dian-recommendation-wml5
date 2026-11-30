from parcelpath.handoff_review.journal import ReviewJournal


def test_journal_appends_and_replays_history(tmp_path):
    path = tmp_path / 'review.jsonl'
    journal = ReviewJournal(path)
    journal.append('C1', 'seed', {'a': 2})
    journal.append('C1', 'b1', {'b': 3})
    reloaded = ReviewJournal(path).load('C1')
    assert reloaded.current() == {'a': 2, 'b': 3}
    history = ReviewJournal(path).history('C1')
    assert history == [{'batch_id': 'seed', 'id': 'a', 'grade': 2},
                       {'batch_id': 'b1', 'id': 'b', 'grade': 3}]
    # 原始文件里两条事件各自成行，没有任何原地改写。
    assert len(path.read_text(encoding='utf-8').splitlines()) == 2


def test_journal_rejects_late_overwrite(tmp_path):
    path = tmp_path / 'review.jsonl'
    journal = ReviewJournal(path)
    journal.append('C1', 'seed', {'a': 2})
    try:
        journal.append('C1', 'late', {'a': 0})
    except ValueError:
        pass
    else:  # pragma: no cover - 防御性断言
        raise AssertionError('晚到补评不应覆盖已签发等级')
    assert ReviewJournal(path).load('C1').current() == {'a': 2}
