from .contracts import CandidateFacts, GradeBook, RankingPair
from .journal import ReviewJournal
from .ranking import decide, plan_supplements


def _facts_from_receipt(receipt):
    facts = {}
    for row in receipt['results'] + receipt['alternatives']:
        evidence = row['evidence']
        facts[row['id']] = CandidateFacts(
            key=row['id'],
            trial_rank=row['rank'],
            baseline_rank=None,
            drive_minutes=evidence.get('drive_minutes'),
            last_mile=evidence.get('last_mile'),
        )
    for position, key in enumerate(receipt['baseline'], 1):
        if key in facts:
            current = facts[key]
            facts[key] = CandidateFacts(key, current.trial_rank, position,
                                        current.drive_minutes, current.last_mile)
    return facts


def build_pair(session, case_key):
    """从一次回放会话构造两版排序对比，基线为纯关键词排序。"""
    receipt = session.receipt()
    trial = tuple(row['id'] for row in receipt['results'])
    baseline = tuple(receipt['baseline'])
    facts = _facts_from_receipt(receipt)
    missing = [key for key in (*trial, *baseline) if key not in facts]
    if missing:
        raise ValueError(f'候选缺少裁决证据：{"、".join(missing)}')
    return RankingPair(case_key, trial, baseline, facts)


def seed_book(pair, seed_judgments):
    """以人工初始标注建立首发评注台账（batch_id 固定为 seed，可原样查回）。"""
    book = GradeBook(pair.case_key)
    if seed_judgments:
        book = book.issue('seed', dict(seed_judgments))
    return book


def review(session, case_key, seed_judgments):
    """一次性返回两版排序、首发裁定与全部候选证据。"""
    pair = build_pair(session, case_key)
    book = seed_book(pair, seed_judgments)
    return pair, book, decide(pair, book)


def request_supplements(pair, book, quota):
    return plan_supplements(pair, book, quota)


def readjudicate(pair, book):
    """收到补评后用更新后的台账重新裁定，历史结论不被改动。"""
    return decide(pair, book)


def open_journal(path):
    return ReviewJournal(path)
