from datetime import date, datetime
from typing import Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


Corpus = Literal['news', 'government', 'energy', 'weather']
Family = Literal['load', 'generation', 'interchange']
ModelName = Literal['logistic', 'naive_bayes']
Region = Literal['BE', 'DE_LU', 'FR', 'GB', 'IT', 'NL', 'PL', 'US48']
Horizon = Literal[1, 7, 30]


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Observation(Input):
    day: date
    value_mw: float = Field(ge=-1e9, le=1e9, allow_inf_nan=False)


class Document(Input):
    available_at: AwareDatetime
    source: str = Field(min_length=1, max_length=128)
    title: str = Field(default='', max_length=500)
    text: str = Field(min_length=1, max_length=20_000, description='The encoder uses the first 3200 characters')


class TextCorpus(Input):
    corpus: Corpus
    documents: list[Document] = Field(max_length=1000)


class ForwardRequest(Input):
    as_of: date = Field(description='Forecast issue date, at midnight UTC')
    region: Region
    family: Family
    horizon_days: Horizon
    model: ModelName = 'logistic'
    history: list[Observation] = Field(min_length=56, max_length=400)
    corpora: list[TextCorpus] = Field(min_length=1, max_length=4)

    @model_validator(mode='after')
    def unique_inputs(self) -> Self:
        if len({point.day for point in self.history}) != len(self.history):
            raise ValueError('History dates must be unique')
        if len({group.corpus for group in self.corpora}) != len(self.corpora):
            raise ValueError('Each corpus can appear once per request')
        return self


class CorpusScore(BaseModel):
    corpus: Corpus
    probability: float | None
    rank: int | None
    documents_used: int
    common_topics: list[str]


class Summary(BaseModel):
    id: int
    created_at: datetime
    as_of: date
    region: Region
    family: Family
    horizon_days: Horizon
    model: ModelName
    model_version: str
    observations_used: int


class ForwardResult(Summary):
    gain_threshold_pct: float
    results: list[CorpusScore]


class HistoryPage(BaseModel):
    items: list[ForwardResult]
    total: int
    limit: int
    offset: int


class Metrics(BaseModel):
    brier: float
    average_precision: float


class ExperimentInfo(BaseModel):
    id: str
    model: str
    feature_set: str
    dataset_version: str
    parameter: str | None = None
    value: float | None = None
    status: Literal['completed'] = 'completed'


class ExperimentResult(ExperimentInfo):
    validation: Metrics
    test: Metrics


class ExperimentPage(BaseModel):
    items: list[ExperimentInfo]
    total: int
    limit: int
    offset: int


class ModelInfo(BaseModel):
    id: ModelName
    name: str
    experiment_id: str


class ServiceInfo(BaseModel):
    purpose: str
    model_version: str
    gain_threshold_pct: float
    evaluation_note: str
    models: list[ModelInfo]


class Health(BaseModel):
    status: Literal['ready'] = 'ready'


class Token(BaseModel):
    access_token: str
    token_type: Literal['bearer'] = 'bearer'
