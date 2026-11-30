from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from .flow import replay, run_search, sample_case, sample_run
from .settings import TITLE, ROLE, FORM, SCENARIO, WORKBENCH, case_records, source_records
from .dispatch_request.contracts import RequestError
from .dispatch_request.service import FIELD_RULES, describe_request, parse
from .handoff_review.service import build_pair, readjudicate, request_supplements
from .handoff_review.journal import ReviewJournal


class SearchBody(BaseModel):
    model_config=ConfigDict(extra='forbid')
    text: str=Field(default='',max_length=640)
    as_of: str=Field(description='带时区的业务查询时点')
    parcel_requirements: dict[str,Any]=Field(alias="criteria")
    top_k: int=Field(default=8,ge=1,le=30,strict=True)


app=FastAPI(title=TITLE,description=f'{ROLE}依据{FORM}开展检索和候选复核。{SCENARIO}。',version='1.0.0',redoc_url=None)
Stage=Literal['request','snapshot','recall','eligibility','ranking','audit']


@app.exception_handler(RequestError)
async def invalid_query(request:Request,error:RequestError):
    return JSONResponse(status_code=422,content={'code':'REQUEST_INVALID','fields':error.errors})


@app.get('/healthz')
def ready():
    return {'status':'ok','service':TITLE,'records_loaded':len(source_records())}


@app.get('/api/v1/schema')
def query_schema():
    return {'title':TITLE,'form':FORM,'fields':[{'name':name,'type':kind,'label':label} for name,(kind,label) in FIELD_RULES.items()]}


@app.get('/api/v1/cases')
def cases():
    return [{'key':row['key'],'label':row['label'],'request':row['request']} for row in case_records()]


@app.get('/api/v1/cases/{key}/result')
def case_result(key:str,stage:Stage='audit'):
    try:
        return sample_run(key).stage(stage)
    except KeyError as error:
        raise HTTPException(404,detail='查询样例不存在') from error


@app.post('/api/v1/dispatch_request')
def understand(body:SearchBody):
    return describe_request(parse(body.model_dump(by_alias=True)))


@app.post('/api/v1/road_schedule')
def catalog_preview(body:SearchBody):
    from .road_schedule.service import snapshot,snapshot_receipt
    request=parse(body.model_dump(by_alias=True))
    return snapshot_receipt(snapshot(source_records(),request.as_of))


@app.post('/api/v1/route_neighbors')
def candidates(body:SearchBody):
    return run_search(body.model_dump(by_alias=True),source_records()).stage('recall')


@app.post('/api/v1/acceptance_window')
def eligibility(body:SearchBody):
    return run_search(body.model_dump(by_alias=True),source_records()).stage('eligibility')


@app.post('/api/v1/dispatch_value')
def ranking(body:SearchBody):
    return run_search(body.model_dump(by_alias=True),source_records()).stage('ranking')


@app.post('/api/v1/waybill_review')
@app.post('/api/v1/search')
def search(body:SearchBody):
    return run_search(body.model_dump(by_alias=True),source_records()).receipt()


@app.get('/api/v1/evaluate')
def evaluate(cutoff:int=Query(5,ge=1,le=30)):
    return replay(case_records(),source_records(),cutoff)


class SupplementBody(BaseModel):
    model_config=ConfigDict(extra='forbid')
    batch_id: str=Field(min_length=1,max_length=80)
    ratings: dict[str,int]


def _case_or_404(key):
    library={row['key']:row for row in case_records()}
    if key not in library:
        raise HTTPException(404,detail='查询样例不存在')
    return library[key]


def review_journal_path(key):
    return WORKBENCH/f'review_{key}.jsonl'


def seed_judgments_for(key):
    return _case_or_404(key).get('judgments') or {}


@app.get('/api/v1/cases/{key}/handoff')
def handoff_review(key:str, quota:int=Query(3,ge=1,le=30)):
    entry=_case_or_404(key)
    pair=build_pair(sample_run(key),key)
    journal=ReviewJournal(review_journal_path(key))
    book=journal.load(key)
    if not book.entries and seed_judgments_for(key):
        # 首发人工标注作为只追加批次落盘，之后晚到补评不得覆盖。
        book=journal.append(key,'seed',seed_judgments_for(key))
    return {'case_key':key,'label':entry['label'],
            'trial_order':list(pair.trial),'baseline_order':list(pair.baseline),
            'verdict':readjudicate(pair,book).as_receipt(),
            'supplement_plan':request_supplements(pair,book,quota).as_receipt()}


@app.post('/api/v1/cases/{key}/supplement')
def supplement_review(key:str, body:SupplementBody):
    pair=build_pair(sample_run(key),key)
    journal=ReviewJournal(review_journal_path(key))
    if not journal.load(key).entries and seed_judgments_for(key):
        journal.append(key,'seed',seed_judgments_for(key))
    try:
        updated=journal.append(key,body.batch_id,body.ratings)
    except ValueError as error:
        raise HTTPException(409,detail=str(error)) from error
    return {'case_key':key,'appended':[{'id':identifier,'grade':grade} for identifier,grade in body.ratings.items()],
            'verdict':readjudicate(pair,updated).as_receipt(),'history':journal.history(key)}
