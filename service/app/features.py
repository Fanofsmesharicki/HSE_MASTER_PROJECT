import re

import numpy as np
import pandas as pd

from .schemas import Document, Observation, TextCorpus


def lag_corr(values, lag):
    pair = pd.concat([values, values.shift(lag)], axis=1).dropna()
    if pair.nunique().min() < 2:
        return np.nan
    return pair.iloc[:, 0].corr(pair.iloc[:, 1])


def series_features(history):
    typical = history.abs().median() + 1
    changes = history.diff()
    weekend = history.index.dayofweek >= 5
    naive = pd.concat([history - history.shift(1), history - history.shift(7)], axis=1).dropna()
    naive = naive.abs().mean() / typical
    return {
        'log_level': np.log(typical),
        'relative_std': history.std() / typical,
        **{f'acf_{lag}d': lag_corr(history, lag) for lag in (1, 2, 7, 14)},
        'change_acf_1d': lag_corr(changes, 1),
        'change_size': changes.abs().median() / typical,
        'naive_mae_1d': naive.iloc[0],
        'naive_mae_7d': naive.iloc[1],
        'weekend_gap': (history[weekend].mean() - history[~weekend].mean()) / typical,
        'recent_change': (history.iloc[-28:].mean() - history.iloc[-56:-28].mean()) / typical,
    }


def past_history(points: list[Observation], cutoff: pd.Timestamp) -> pd.Series:
    days = pd.date_range(cutoff - pd.Timedelta(days=365), cutoff - pd.Timedelta(days=4))
    values = pd.Series({pd.Timestamp(point.day): point.value_mw for point in points}, dtype=float)
    return values.reindex(days)


def named_patterns(patterns):
    return re.compile(r'(?<!\w)(?:' + '|'.join(f'(?P<{name}>{pattern})' for name, pattern in patterns.items())
                      + r')(?!\w)', re.I)


class CorpusEncoder:
    def __init__(self, settings):
        self.topics = tuple(settings['TOPICS'])
        self.topic_pattern = named_patterns(settings['TOPICS'])
        self.place_pattern = named_patterns(settings['ALIAS_C'])
        self.body_length = settings['body_characters']

    def matches(self, doc: Document) -> tuple[set[str], set[str]]:
        words = doc.title + ' ' + doc.text[:self.body_length]
        topics = {m.lastgroup for m in self.topic_pattern.finditer(words)}
        places = {m.lastgroup for m in self.place_pattern.finditer(doc.title + ' ' + doc.text[:850])}
        return topics, places

    def summarize(self, corpus: TextCorpus, region: str, cutoff: pd.Timestamp):
        mass = dict.fromkeys(self.topics, 0.)
        sources = set()
        days = set()
        count = 0
        start = cutoff - pd.Timedelta(days=365)
        for doc in corpus.documents:
            day = pd.Timestamp(doc.available_at).tz_convert('UTC').tz_localize(None).ceil('D')
            if not start <= day < cutoff:
                continue
            topics, places = self.matches(doc)
            if not topics:
                continue
            count += 1
            sources.add(doc.source)
            days.add(day)
            weight = .55 if corpus.corpus in {'news', 'government'} and places and region not in places else 1.
            for topic in topics:
                mass[topic] += weight

        total = max(sum(mass.values()), 1.)
        columns = {'log_documents': np.log1p(count), 'log_sources': np.log1p(len(sources)),
                   'active_days': len(days) / 365, **{f'topic_{topic}': mass[topic] / total for topic in mass}}
        common_topics = sorted((topic for topic in mass if mass[topic]), key=lambda topic: (-mass[topic], topic))[:3]
        return columns, count, common_topics
