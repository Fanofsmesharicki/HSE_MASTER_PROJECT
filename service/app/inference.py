import json
from pathlib import Path

import joblib
import pandas as pd

from .features import CorpusEncoder, past_history, series_features
from .schemas import CorpusScore, ExperimentResult, ForwardRequest, ModelInfo


ARTIFACTS = Path(__file__).resolve().parents[1] / 'artifacts'


class Predictor:
    def __init__(self, folder: Path = ARTIFACTS):
        self.manifest = json.loads((folder / 'evaluation.json').read_text(encoding='utf-8'))
        self.encoder = CorpusEncoder(json.loads((folder / 'encoder.json').read_text(encoding='utf-8')))
        self.pipelines = joblib.load(folder / 'models.joblib')
        self.models = [ModelInfo.model_validate(item) for item in self.manifest['models']]
        self.experiments = [ExperimentResult.model_validate(item) for item in self.manifest['experiments']]
        self.version = self.manifest['model_version']
        self.threshold = self.manifest['gain_threshold_pct']

    def forward(self, request: ForwardRequest) -> tuple[list[CorpusScore], int]:
        cutoff = pd.Timestamp(request.as_of)
        history = past_history(request.history, cutoff)
        n = int(history.count())
        if n < 56:
            raise ValueError('Provide at least 56 completed daily observations before the issue date')
        history_features = series_features(history)
        rows = []
        ranked, skipped = [], []
        for corpus in request.corpora:
            text_features, n_docs, topics = self.encoder.summarize(corpus, request.region, cutoff)
            outcome = CorpusScore(corpus=corpus.corpus, documents_used=n_docs, common_topics=topics,
                                  probability=None, rank=None)
            if not n_docs:
                skipped.append(outcome)
                continue
            rows.append({'horizon_days': request.horizon_days, 'family': request.family, 'corpus': corpus.corpus,
                         **history_features, **text_features})
            ranked.append(outcome)

        if rows:
            probabilities = self.pipelines[request.model].predict_proba(pd.DataFrame(rows))[:, 1]
            for outcome, probability in zip(ranked, probabilities):
                outcome.probability = float(probability)
            ranked = sorted(ranked, key=lambda outcome: -outcome.probability)
            for rank, outcome in enumerate(ranked, start=1):
                outcome.rank = rank
        return ranked + skipped, n
