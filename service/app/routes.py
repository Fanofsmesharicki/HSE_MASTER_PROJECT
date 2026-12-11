import json
from datetime import timezone
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from .auth import current_user
from .database import Experiment, PredictionRun, PredictionScore
from .schemas import (CorpusScore, ExperimentInfo, ExperimentPage, ExperimentResult, ForwardRequest,
                      ForwardResult, Health, HistoryPage, Metrics, ModelName, Region, ServiceInfo,
                      Summary, Token)


api = APIRouter()
example = Path(__file__).resolve().parents[1] / 'examples/request.json'
ForwardBody = Annotated[ForwardRequest, Body(openapi_examples={
    'compare': {'summary': 'France: compare four corpora for a 7-day load forecast',
                'value': json.loads(example.read_text(encoding='utf-8'))},
})]


def session(request: Request):
    with request.app.state.session_factory() as db:
        yield db


Db = Annotated[Session, Depends(session)]
PageSize = Annotated[int, Query(ge=1, le=50)]
Offset = Annotated[int, Query(ge=0)]


@api.get('/info', tags=['service'])
def info(request: Request) -> ServiceInfo:
    predictor = request.app.state.predictor
    return ServiceInfo(purpose='Rank text corpora by their estimated usefulness for a forecasting task',
                       model_version=predictor.version, gain_threshold_pct=predictor.threshold,
                       models=predictor.models,
                       evaluation_note='The score estimates the chance of at least the stated MAE reduction. '
                                       'Checkpoint results support ranking more than probability calibration.')


@api.get('/health', tags=['service'], responses={503: {'description': 'Database unavailable'}})
def health(db: Db) -> Health:
    try:
        db.execute(text('SELECT 1'))
    except SQLAlchemyError as exc:
        raise HTTPException(503, 'Database unavailable') from exc
    return Health()


@api.post('/token', tags=['auth'], responses={401: {'description': 'Incorrect credentials'}})
def token(request: Request, form: Annotated[OAuth2PasswordRequestForm, Depends()]) -> Token:
    return request.app.state.auth.login(form.username, form.password)


def show_run(row: PredictionRun) -> ForwardResult:
    columns = {name: getattr(row, name) for name in Summary.model_fields}
    if row.created_at.tzinfo is None:
        columns['created_at'] = row.created_at.replace(tzinfo=timezone.utc)
    results = [CorpusScore(corpus=score.corpus, probability=score.probability, rank=score.rank,
                           documents_used=score.documents_used, common_topics=score.topics.split())
               for score in row.scores]
    return ForwardResult(**columns, gain_threshold_pct=row.gain_threshold_pct, results=results)


@api.post('/forward', status_code=201, tags=['predictions'], responses={400: {'description': 'Too little eligible history'}})
def forward(payload: ForwardBody, request: Request, db: Db) -> ForwardResult:
    predictor = request.app.state.predictor
    try:
        ranked, count = predictor.forward(payload)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    row = PredictionRun(as_of=payload.as_of, region=payload.region, family=payload.family,
                        horizon_days=payload.horizon_days, model=payload.model, model_version=predictor.version,
                        observations_used=count, gain_threshold_pct=predictor.threshold)
    row.scores = [PredictionScore(corpus=score.corpus, probability=score.probability, rank=score.rank,
                                  documents_used=score.documents_used, topics=' '.join(score.common_topics))
                  for score in ranked]
    db.add(row)
    db.commit()
    return show_run(row)


@api.get('/history', tags=['predictions'], dependencies=[Depends(current_user)],
         responses={401: {'description': 'Bearer token required'}})
def history(db: Db, limit: PageSize = 10, offset: Offset = 0, region: Region | None = None,
            model: ModelName | None = None, horizon_days: Annotated[int | None, Query(ge=1, le=30)] = None) -> HistoryPage:
    where = []
    if region is not None:
        where.append(PredictionRun.region == region)
    if model is not None:
        where.append(PredictionRun.model == model)
    if horizon_days is not None:
        where.append(PredictionRun.horizon_days == horizon_days)
    total = db.scalar(select(func.count()).select_from(PredictionRun).where(*where))
    rows = db.scalars(select(PredictionRun).where(*where).options(selectinload(PredictionRun.scores))
                      .order_by(PredictionRun.id.desc()).offset(offset).limit(limit))
    return HistoryPage(items=[show_run(row) for row in rows], total=total or 0, limit=limit, offset=offset)


@api.delete('/history/{prediction_id}', status_code=204, tags=['predictions'], dependencies=[Depends(current_user)],
            responses={401: {'description': 'Bearer token required'}, 404: {'description': 'Prediction not found'}})
def delete_prediction(prediction_id: int, db: Db) -> Response:
    prediction = db.get(PredictionRun, prediction_id)
    if prediction is None:
        raise HTTPException(404, 'Prediction not found')
    db.delete(prediction)
    db.commit()
    return Response(status_code=204)


def show_experiment(row: Experiment) -> ExperimentResult:
    return ExperimentResult(id=row.id, model=row.model, feature_set=row.feature_set, dataset_version=row.dataset_version,
                            parameter=row.parameter, value=row.value,
                            validation=Metrics(brier=row.validation_brier, average_precision=row.validation_ap),
                            test=Metrics(brier=row.test_brier, average_precision=row.test_ap))


@api.get('/experiments', tags=['research'])
def experiments(db: Db, limit: PageSize = 10, offset: Offset = 0,
                model: Literal['prior', 'logistic', 'naive_bayes'] | None = None) -> ExperimentPage:
    where = [Experiment.model == model] if model is not None else []
    total = db.scalar(select(func.count()).select_from(Experiment).where(*where))
    rows = db.scalars(select(Experiment).where(*where).order_by(Experiment.id).offset(offset).limit(limit))
    items = [ExperimentInfo(id=row.id, model=row.model, feature_set=row.feature_set, dataset_version=row.dataset_version,
                            parameter=row.parameter, value=row.value)
             for row in rows]
    return ExperimentPage(items=items, total=total or 0, limit=limit, offset=offset)


@api.get('/experiments/{experiment_id}/metrics', tags=['research'],
         responses={404: {'description': 'Experiment not found'}})
def experiment_metrics(experiment_id: str, db: Db) -> ExperimentResult:
    experiment = db.get(Experiment, experiment_id)
    if experiment is None:
        raise HTTPException(404, 'Experiment not found')
    return show_experiment(experiment)


@api.get('/models/compare', tags=['research'])
def compare_models(db: Db, sort: Literal['brier', 'ap'] = 'brier') -> list[ExperimentResult]:
    metric = Experiment.test_brier.asc() if sort == 'brier' else Experiment.test_ap.desc()
    rows = db.scalars(select(Experiment).order_by(metric, Experiment.id))
    return [show_experiment(row) for row in rows]
