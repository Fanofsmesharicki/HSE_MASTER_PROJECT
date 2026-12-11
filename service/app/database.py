import os
from datetime import date, datetime, timezone

from sqlalchemy import Date, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


DEFAULT_URL = 'sqlite:///./service.sqlite'


def database_url() -> str:
    return os.environ.get('DATABASE_URL', DEFAULT_URL)


class Base(DeclarativeBase):
    pass


class PredictionRun(Base):
    __tablename__ = 'prediction_runs'

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    as_of: Mapped[date] = mapped_column(Date)
    region: Mapped[str] = mapped_column(String(12))
    family: Mapped[str] = mapped_column(String(24))
    horizon_days: Mapped[int] = mapped_column(Integer)
    model: Mapped[str] = mapped_column(String(24))
    model_version: Mapped[str] = mapped_column(String(64))
    gain_threshold_pct: Mapped[float] = mapped_column(Float)
    observations_used: Mapped[int] = mapped_column(Integer)
    scores: Mapped[list['PredictionScore']] = relationship(cascade='all, delete-orphan', order_by='PredictionScore.id')


class PredictionScore(Base):
    __tablename__ = 'prediction_scores'

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey('prediction_runs.id', ondelete='CASCADE'), index=True)
    corpus: Mapped[str] = mapped_column(String(24))
    probability: Mapped[float | None] = mapped_column(Float)
    rank: Mapped[int | None] = mapped_column(Integer)
    documents_used: Mapped[int] = mapped_column(Integer)
    topics: Mapped[str] = mapped_column(String(128))


class Experiment(Base):
    __tablename__ = 'experiments'

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    model: Mapped[str] = mapped_column(String(24))
    feature_set: Mapped[str] = mapped_column(String(32))
    dataset_version: Mapped[str] = mapped_column(String(64))
    parameter: Mapped[str | None] = mapped_column(String(24))
    value: Mapped[float | None] = mapped_column(Float)
    validation_brier: Mapped[float] = mapped_column(Float)
    validation_ap: Mapped[float] = mapped_column(Float)
    test_brier: Mapped[float] = mapped_column(Float)
    test_ap: Mapped[float] = mapped_column(Float)
