import argparse
from dataclasses import dataclass
import json
import sys
from pathlib import Path

from .flow import replay,run_search,sample_case
from .settings import TITLE,WORKBENCH,case_records,read_json,source_records
from .dispatch_request.contracts import RequestError
from .handoff_review.service import build_pair,readjudicate,request_supplements
from .handoff_review.journal import ReviewJournal

STAGES=('request','snapshot','recall','eligibility','ranking','audit')


@dataclass(frozen=True)
class Operation:
    name: str
    help: str
    flags: tuple

    def declare(self,subs):
        sub=subs.add_parser(self.name,help=self.help)
        for name,settings in self.flags:
            sub.add_argument(name,**settings)


LEDGER=('--ledger',{'help':'覆盖台账文件'})
STAGE=('--stage',{'choices':STAGES,'default':'audit'})
OPERATIONS=(Operation('cases','查看内置单据',()),
            Operation('search','查询示例单据',(('case',{'nargs':'?','default':'primary'}),LEDGER,STAGE)),
            Operation('inspect','核对请求文件',(('request',{}),LEDGER,STAGE)),
            Operation('evaluate','复盘推荐排序',(LEDGER,('--cutoff',{'type':int,'default':5}))),
            Operation('handoff','试跑接班裁定与补评名额规划',(('case',{'nargs':'?','default':'primary'}),LEDGER,
                ('--quota',{'type':int,'default':3}),('--journal',{'help':'补评台账文件，默认 workbench 下按单据存档'}))),
            Operation('supplement','提交补评并重新裁定',(('case',{}),('file',{'help':'补评标注 JSON，形如 {"batch_id":"b1","ratings":{"W-13":2}}'}),
                LEDGER,('--journal',{'help':'补评台账文件，默认 workbench 下按单据存档'}))))


def _case_index():
    return {doc['key']:doc for doc in case_records()}


def _journal_path(case_key, override):
    return Path(override) if override else WORKBENCH/f'review_{case_key}.jsonl'


def seed_judgments_for(case_key):
    return _case_index().get(case_key, {}).get('judgments') or {}


def _handoff(options):
    entry=_case_index()[options.case]
    catalog=source_records(options.ledger)
    pair=build_pair(run_search(entry['request'],catalog),options.case)
    journal=ReviewJournal(_journal_path(options.case,options.journal))
    book=journal.load(options.case)
    if not book.entries and seed_judgments_for(options.case):
        # 首发人工标注作为只追加批次落盘，之后晚到补评不得覆盖。
        book=journal.append(options.case,'seed',seed_judgments_for(options.case))
    plan=request_supplements(pair,book,options.quota)
    verdict=readjudicate(pair,book)
    return {'case_key':options.case,'label':entry['label'],'journal':str(_journal_path(options.case,options.journal)),
            'trial_order':list(pair.trial),'baseline_order':list(pair.baseline),
            'verdict':verdict.as_receipt(),'supplement_plan':plan.as_receipt()}


def _supplement(options):
    entry=_case_index()[options.case]
    payload=read_json(options.file)
    batch_id=payload.get('batch_id'); ratings=payload.get('ratings')
    if not isinstance(batch_id,str) or not batch_id.strip():
        raise ValueError('补评批次号 batch_id 缺失')
    catalog=source_records(options.ledger)
    pair=build_pair(run_search(entry['request'],catalog),options.case)
    journal=ReviewJournal(_journal_path(options.case,options.journal))
    if not journal.load(options.case).entries and seed_judgments_for(options.case):
        journal.append(options.case,'seed',seed_judgments_for(options.case))
    updated=journal.append(options.case,batch_id,ratings)
    verdict=readjudicate(pair,updated)
    return {'case_key':options.case,'appended':[{'id':key,'grade':grade} for key,grade in ratings.items()],
            'verdict':verdict.as_receipt(),'history':journal.history(options.case)}


def execute(options):
    if options.op=='cases':
        return [{k:v for k,v in doc.items() if k!='judgments'} for doc in case_records()]
    catalog=source_records(options.ledger)
    if options.op=='evaluate':
        return replay(case_records(),catalog,options.cutoff)
    if options.op=='handoff':
        return _handoff(options)
    if options.op=='supplement':
        return _supplement(options)
    payload=sample_case(options.case)['request'] if options.op=='search' else read_json(options.request)
    return run_search(payload,catalog).stage(options.stage)


def main(argv=None):
    parser=argparse.ArgumentParser(prog='parcelpath',description=TITLE)
    commands=parser.add_subparsers(dest='op',required=True)
    for tool in OPERATIONS:
        tool.declare(commands)
    try:
        data=execute(parser.parse_args(argv))
    except RequestError as error:
        data=dict(code='REQUEST_INVALID',fields=error.errors)
    except (ValueError,OSError,KeyError) as error:
        data=dict(code='OPERATION_FAILED',reason=str(error))
    error=isinstance(data,dict) and 'code' in data
    stream=sys.stderr if error else sys.stdout
    json.dump(data,stream,ensure_ascii=False,indent=None if error else 2,allow_nan=False)
    print(file=stream)
    return int(error)*2


if __name__=='__main__':
    raise SystemExit(main())
