"""Rebuild the small inference artifacts using the data embedded in ML.ipynb."""

import base64
import gzip
import hashlib
import json
from io import BytesIO
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss
from sklearn.model_selection import GroupShuffleSplit
from sklearn.naive_bayes import GaussianNB
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from app.features import series_features


SERVICE = Path(__file__).resolve().parent
OPTIONS = {
    'logistic': (LogisticRegression, 'C', [.01, .1, 1., 10.]),
    'naive_bayes': (GaussianNB, 'var_smoothing', [1e-9, .01, .1, 1.]),
}


def load_examples(snapshot):
    bench = gzip.decompress(base64.b64decode(snapshot['benchmark_snapshot']))
    history = gzip.decompress(base64.b64decode(snapshot['daily_history']))
    version = hashlib.sha256(bench + history).hexdigest()[:12]
    data = pd.read_csv(BytesIO(bench))
    daily = pd.read_csv(BytesIO(history), index_col='issue', parse_dates=['issue']).asfreq('D')
    data['series'] = data['task_id'].str.rsplit(' / ', n=1).str[0]
    data['useful'] = data['gain_pct'].ge(3).astype(int)
    rows = []
    for year in sorted(data['year'].unique()):
        cutoff = pd.Timestamp(f'{year}-01-01')
        days = pd.date_range(cutoff - pd.Timedelta(days=365), cutoff - pd.Timedelta(days=4))
        for series, values in daily.reindex(days).items():
            rows.append({'year': year, 'series': series, **series_features(values)})
    features = pd.DataFrame(rows)
    return data.merge(features, on=['year', 'series'], validate='many_to_one'), features.columns[2:].tolist(), version


def divide(frame):
    split = GroupShuffleSplit(n_splits=1, test_size=.25, random_state=42)
    left, right = next(split.split(frame, groups=frame['series_id']))
    return frame.iloc[left], frame.iloc[right]


def pipeline(model, parameter, value, columns):
    numerical = make_pipeline(SimpleImputer(strategy='median'), StandardScaler())
    categorical = OneHotEncoder(handle_unknown='ignore', sparse_output=False)
    features = ColumnTransformer([('numeric', numerical, columns), ('category', categorical, ['family', 'corpus'])])
    return make_pipeline(features, model(**{parameter: value}))


def metrics(y, probability):
    return {'brier': brier_score_loss(y, probability), 'average_precision': average_precision_score(y, probability)}


def main():
    notebook = json.loads((SERVICE.parent / 'ML.ipynb').read_text(encoding='utf-8'))
    data, series_columns, version = load_examples(notebook['metadata'])
    groups = data[['series_id']].drop_duplicates().sort_values('series_id')
    development_groups, test_groups = divide(groups)
    development = data.loc[data['year'].eq(2025) & data['series_id'].isin(development_groups['series_id'])]
    test = data.loc[data['year'].eq(2026) & data['series_id'].isin(test_groups['series_id'])]
    train, validation = divide(development)
    text_columns = ['log_documents', 'log_sources', 'active_days'] + [col for col in data if col.startswith('topic_')]
    shared = ['horizon_days']
    feature_sets = {'setup': shared, 'setup-text': shared + text_columns, 'setup-series': shared + series_columns,
                    'setup-series-text': shared + series_columns + text_columns}
    experiments = [{
        'id': 'prior', 'model': 'prior', 'feature_set': 'constant', 'dataset_version': version,
        'validation': metrics(validation.useful, np.full(len(validation), train.useful.mean())),
        'test': metrics(test.useful, np.full(len(test), development.useful.mean())),
    }]
    exported = {}
    for name, (model, parameter, values) in OPTIONS.items():
        for feature_set, columns in feature_sets.items():
            candidates = []
            for value in values:
                fitted = pipeline(model, parameter, value, columns).fit(train, train.useful)
                validation_metrics = metrics(validation.useful, fitted.predict_proba(validation)[:, 1])
                candidates.append((validation_metrics, value))
            validation_metrics, value = min(candidates, key=lambda row: row[0]['brier'])
            fitted = pipeline(model, parameter, value, columns).fit(development, development.useful)
            experiments.append({'id': f'{name}-{feature_set}', 'model': name, 'feature_set': feature_set,
                                'dataset_version': version, 'parameter': parameter, 'value': value,
                                'validation': validation_metrics,
                                'test': metrics(test.useful, fitted.predict_proba(test)[:, 1])})
            if feature_set == 'setup-series-text':
                exported[name] = fitted

    manifest = {'model_version': f'checkpoint3-{version}-v1', 'gain_threshold_pct': 3., 'experiments': experiments,
                'models': [{'id': key, 'name': spec[0].__name__, 'experiment_id': f'{key}-setup-series-text'}
                           for key, spec in OPTIONS.items()]}
    output = SERVICE / 'artifacts'
    output.mkdir(exist_ok=True)
    (output / 'evaluation.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    joblib.dump(exported, output / 'models.joblib', compress=3)
    print(pd.DataFrame([{'id': row['id'], **row['test']} for row in experiments]).to_string(index=False))


if __name__ == '__main__':
    main()
