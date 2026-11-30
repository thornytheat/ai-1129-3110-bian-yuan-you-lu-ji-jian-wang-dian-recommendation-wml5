import json

from fastapi.testclient import TestClient

from parcelpath import api
from parcelpath.cli import main


def test_handoff_decides_when_seed_labels_are_complete(tmp_path, monkeypatch):
    journal_file = tmp_path / 'primary.jsonl'
    monkeypatch.setattr(api, 'review_journal_path', lambda key: journal_file)
    client = TestClient(api.app)

    first = client.get('/api/v1/cases/primary/handoff?quota=2')
    assert first.status_code == 200
    payload = first.json()
    assert payload['trial_order'] == ['W-11', 'W-27', 'W-13']
    assert payload['baseline_order'] == payload['trial_order']
    assert len(payload['supplement_plan']['selected']) <= 2
    # primary 已有完整人工标注，首发即可裁定，不缺标。
    assert payload['verdict']['unjudged'] == []
    assert payload['verdict']['decision'] == '试跑接班'

    # 对一个已签发网点再补评必须被拒，原结论保持可查。
    conflict = client.post('/api/v1/cases/primary/supplement',
                           json={'batch_id': 'late', 'ratings': {'W-11': 0}})
    assert conflict.status_code == 409
    history = client.get('/api/v1/cases/primary/handoff').json()
    assert history['verdict']['decision'] == '试跑接班'


def test_supplement_records_and_readjudicates(tmp_path, monkeypatch):
    journal_file = tmp_path / 'secondary.jsonl'
    monkeypatch.setattr(api, 'review_journal_path', lambda key: journal_file)
    # 首发只标 W-27，W-13 留待补评，制造真实缺标场景。
    monkeypatch.setattr(api, 'seed_judgments_for', lambda key: {'W-27': 3})
    client = TestClient(api.app)

    pending = client.get('/api/v1/cases/secondary/handoff').json()
    assert pending['verdict']['unjudged'] == ['W-13']
    target = pending['supplement_plan']['selected'][0]
    assert target == 'W-13'

    response = client.post('/api/v1/cases/secondary/supplement',
                           json={'batch_id': 'b1', 'ratings': {target: 2}})
    assert response.status_code == 200
    body = response.json()
    assert body['appended'] == [{'id': target, 'grade': 2}]
    assert any(item['id'] == target for item in body['history'])
    assert body['verdict']['unjudged'] == []
    # seed 与补评两条事件各自成行，台账只追加。
    assert len(journal_file.read_text(encoding='utf-8').splitlines()) == 2


def test_handoff_unknown_case_is_404(tmp_path, monkeypatch):
    monkeypatch.setattr(api, 'review_journal_path', lambda key: tmp_path / f'{key}.jsonl')
    client = TestClient(api.app)
    assert client.get('/api/v1/cases/missing/handoff').status_code == 404


def test_cli_handoff_and_supplement(tmp_path, capsys, monkeypatch):
    import parcelpath.cli as cli
    monkeypatch.setattr(cli, 'seed_judgments_for', lambda key: {'W-27': 3})
    journal = tmp_path / 'journal.jsonl'
    assert main(['handoff', 'secondary', '--quota', '1', '--journal', str(journal)]) == 0
    plan = json.loads(capsys.readouterr().out)
    target = plan['supplement_plan']['selected'][0]
    assert target == 'W-13'

    payload = tmp_path / 'extra.json'
    payload.write_text(json.dumps({'batch_id': 'b1', 'ratings': {target: 2}}, ensure_ascii=False),
                       encoding='utf-8')
    assert main(['supplement', 'secondary', str(payload), '--journal', str(journal)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['appended'] == [{'id': target, 'grade': 2}]

    # 重复补评同一网点以非零码失败，且不追加。
    duplicate = tmp_path / 'dup.json'
    duplicate.write_text(json.dumps({'batch_id': 'b2', 'ratings': {target: 0}}, ensure_ascii=False),
                         encoding='utf-8')
    assert main(['supplement', 'secondary', str(duplicate), '--journal', str(journal)]) == 2
    error = json.loads(capsys.readouterr().err)
    assert error['code'] == 'OPERATION_FAILED'
    assert len(journal.read_text(encoding='utf-8').splitlines()) == 2
