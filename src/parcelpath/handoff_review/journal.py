import json
from pathlib import Path

from .contracts import GradeBook


class ReviewJournal:
    """只追加的评注台账。

    每条补评以独立事件追加到 JSONL，历史条目永不改写；重复提交同一网点会被
    拒绝而不是覆盖，原结论始终能按原样查回。
    """

    def __init__(self, path):
        self.path = Path(path)

    def _read(self):
        book = None
        if not self.path.exists():
            return None
        for line_number, line in enumerate(self.path.read_text(encoding='utf-8').splitlines(), 1):
            if not line.strip():
                continue
            event = json.loads(line)
            if book is None:
                book = GradeBook(event['case_key'])
            if event['case_key'] != book.case_key:
                raise ValueError(f'第 {line_number} 行单据标识与台账不一致')
            book = book.issue(event['batch_id'], event['ratings'])
        return book

    def load(self, case_key):
        return self._read() or GradeBook(case_key)

    def append(self, case_key, batch_id, ratings):
        book = self.load(case_key)
        updated = book.issue(batch_id, ratings)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        event = {'case_key': case_key, 'batch_id': batch_id, 'ratings': ratings}
        with self.path.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + '\n')
        return updated

    def history(self, case_key):
        book = self.load(case_key)
        return [{'batch_id': batch_id, 'id': identifier, 'grade': grade}
                for batch_id, identifier, grade in book.entries]
