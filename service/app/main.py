from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from .auth import Auth
from .database import Experiment, database_url
from .inference import Predictor
from .routes import api


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.auth = Auth()
    app.state.predictor = Predictor()
    engine = create_engine(database_url(), pool_pre_ping=True)
    app.state.session_factory = sessionmaker(engine, expire_on_commit=False)
    try:
        with app.state.session_factory.begin() as db:
            for result in app.state.predictor.experiments:
                db.merge(Experiment(id=result.id, model=result.model, feature_set=result.feature_set,
                                    dataset_version=result.dataset_version,
                                    parameter=result.parameter, value=result.value,
                                    validation_brier=result.validation.brier,
                                    validation_ap=result.validation.average_precision,
                                    test_brier=result.test.brier, test_ap=result.test.average_precision))
        yield
    finally:
        engine.dispose()


app = FastAPI(title='Text utility for forecasting', version='1.0', lifespan=lifespan,
              description='Compare text corpora for one forecasting task and review benchmark results.')
app.include_router(api)
