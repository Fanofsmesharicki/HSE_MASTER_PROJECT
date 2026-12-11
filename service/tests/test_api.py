import json
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.database import PredictionRun, PredictionScore
from app.main import app


SERVICE = Path(__file__).resolve().parents[1]


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv('DATABASE_URL', f'sqlite:///{(tmp_path / "test.db").as_posix()}')
    monkeypatch.setenv('SERVICE_USERNAME', 'tester')
    monkeypatch.setenv('SERVICE_PASSWORD', 'test-only-password')
    monkeypatch.setenv('JWT_SECRET', 'test-only-secret-40-characters-at-least')
    command.upgrade(Config(str(SERVICE / 'alembic.ini')), 'head')
    with TestClient(app) as service:
        yield service


@pytest.fixture()
def payload():
    return json.loads((SERVICE / 'examples/request.json').read_text(encoding='utf-8'))


@pytest.fixture()
def token(client):
    response = client.post('/token', data={'username': 'tester', 'password': 'test-only-password'})
    assert response.status_code == 200
    return {'Authorization': f'Bearer {response.json()["access_token"]}'}


def test_info_and_health(client):
    response = client.get('/info')
    assert response.status_code == 200
    assert response.json()['gain_threshold_pct'] == 3
    assert {model['id'] for model in response.json()['models']} == {'logistic', 'naive_bayes'}
    assert client.get('/health').json() == {'status': 'ready'}
    schema = client.get('/openapi.json').json()
    assert 'OAuth2PasswordBearer' in schema['components']['securitySchemes']
    assert 'compare' in schema['paths']['/forward']['post']['requestBody']['content']['application/json']['examples']


@pytest.mark.parametrize('bad_field', ['horizon', 'duplicate_corpus', 'duplicate_day'])
def test_invalid_request(client, payload, bad_field):
    if bad_field == 'horizon':
        payload['horizon_days'] = 13
    elif bad_field == 'duplicate_corpus':
        payload['corpora'][0]['corpus'] = payload['corpora'][1]['corpus']
    else:
        payload['history'][0]['day'] = payload['history'][1]['day']
    assert client.post('/forward', json=payload).status_code == 422


def test_old_history_cannot_be_used(client, payload):
    payload['as_of'] = '2027-01-01'
    assert client.post('/forward', json=payload).status_code == 400


def test_rank_ignores_future_documents(client, payload):
    response = client.post('/forward', json=payload)
    assert response.status_code == 201
    body = response.json()
    ranked = body['results'][:3]
    assert [row['rank'] for row in ranked] == [1, 2, 3]
    scores = [row['probability'] for row in ranked]
    assert scores == sorted(scores, reverse=True)
    assert {row['corpus']: row['documents_used'] for row in ranked} == {'news': 2, 'energy': 2, 'weather': 2}
    assert body['results'][-1] == {'corpus': 'government', 'probability': None, 'rank': None,
                                    'documents_used': 0, 'common_topics': []}
    assert body['observations_used'] == 90
    payload['model'] = 'naive_bayes'
    second = client.post('/forward', json=payload)
    assert second.status_code == 201
    assert second.json()['model'] == 'naive_bayes'


def test_jwt_history_and_delete(client, payload, token, monkeypatch):
    entry = client.post('/forward', json=payload).json()
    route = f'/history/{entry["id"]}'
    assert client.get('/history').status_code == 401
    assert client.delete(route).status_code == 401
    assert client.delete(route, headers={'Authorization': 'Bearer invalid'}).status_code == 401
    assert client.post('/token', data={'username': 'tester', 'password': 'wrong'}).status_code == 401
    listed = client.get('/history?region=FR&horizon_days=7&limit=1', headers=token)
    assert listed.status_code == 200
    assert listed.json()['items'] == [entry]
    assert client.get('/history?offset=1', headers=token).json()['items'] == []
    assert client.get('/history?region=PL', headers=token).json()['total'] == 0
    assert client.delete(route, headers=token).status_code == 204
    assert client.delete(route, headers=token).status_code == 404
    from app.database import database_url
    with Session(create_engine(database_url())) as db:
        assert db.scalar(select(func.count()).select_from(PredictionRun)) == 0
        assert db.scalar(select(func.count()).select_from(PredictionScore)) == 0


def test_experiment_results_from_notebook(client):
    listing = client.get('/experiments?model=logistic&limit=2&offset=1').json()
    assert listing['total'] == 4
    assert len(listing['items']) == 2
    full = client.get('/experiments/logistic-setup-series-text/metrics').json()
    assert full['value'] == .1
    assert full['test']['average_precision'] == pytest.approx(.188689, abs=1e-6)
    assert client.get('/experiments/missing/metrics').status_code == 404
    compare = client.get('/models/compare?sort=ap').json()
    assert len(compare) == 9
    scores = [row['test']['average_precision'] for row in compare]
    assert scores == sorted(scores, reverse=True)
