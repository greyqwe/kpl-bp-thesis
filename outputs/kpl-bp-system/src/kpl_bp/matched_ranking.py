"""Runtime for the frozen Annual Finals reference and the two residual models."""
from functools import lru_cache
from pathlib import Path

import numpy as np
from catboost import CatBoostRanker

from .experiment_v7 import file_info, read
from .prediction_v8_1 import feature_pool


ARMS = ('reference', 'ban_residual', 'double_residual')
LABELS = {'reference': '年总回放参考模型', 'ban_residual': '年总实验 Ban 重排',
          'double_residual': '年总实验双选重排'}
DIRECTORY = 'outputs/bp-research-20261109/annual-finals-matched-comparison'


def base_rank(bundle, builder, groups):
    if not groups:
        return []
    scores = bundle.scores(builder, groups)
    weights = np.exp(np.maximum(-700, scores - max(scores)))
    return sorted(((hs, float(score), float(weight)) for hs, score, weight in
                   zip(groups, scores, weights / weights.sum(), strict=True)),
                  key=lambda row: (-row[1], row[0]))


@lru_cache(maxsize=2)
def load(root):
    root = Path(root)
    folder = root / DIRECTORY
    fits = read(folder / 'fits.json')
    plan = read(folder / 'experiment.lock.json')
    report = read(folder / 'comparison.json')
    if report['fingerprint'] != plan['fingerprint'] or report['fits'] != fits:
        raise ValueError('年总实验模型清单与报告不一致')
    models = {}
    for kind, fit in fits.items():
        path = root / fit['model']['path']
        if file_info(root, path) != fit['model'] or fit['lastTrainingDay'] >= plan['trainBefore']:
            raise ValueError('年总重排模型校验失败')
        model = CatBoostRanker()
        model.load_model(str(path))
        models[kind] = model
    recipe = dict(experiment=plan['fingerprint'], fits=fits, arms=list(ARMS),
                  implementation=file_info(root, __file__))
    return models, fits, plan, recipe


def rank(root, bundle, context, builder, base, arm):
    """Rank without using the observed answer. Use strict prior-day S45 availability."""
    models, fits, plan, _ = load(str(root))
    if (bundle.runtime_fingerprint != plan['baseRuntime']
            or context.fingerprint != plan['strengthContext']):
        raise ValueError('年总实验的参考模型或 S45 资料校验失败')
    kind = 'double' if builder.count == 2 else builder.typ
    ranked = base
    if base and arm == kind + '_residual':
        groups = sorted(row[0] for row in base)
        scores = builder.components(groups) @ np.asarray(bundle.weights[str(builder.state.stage)])
        order = np.argsort(-scores, kind='stable')
        if kind == 'double':
            order = order[:plan['doubleCandidateHead']]
        head = [groups[i] for i in order]
        logs = np.log(np.maximum(scores[order], 1e-300))
        delta = models[kind].predict(feature_pool(builder.matrix(head)), thread_count=4)
        corrected = logs - logs[0] + fits[kind]['weight'] * delta
        by_group = {row[0]: row for row in base}
        ranked = [(head[i], float(corrected[i]), by_group[head[i]][2])
                  for i in np.argsort(-corrected, kind='stable')]
        head_groups = set(head)
        ranked.extend(row for row in base if row[0] not in head_groups)
    if ranked and context.available(builder.snap.as_of):
        _, details = context.rerank(ranked, own=builder.own, enemy=builder.enemy, kind=builder.typ)
        # The experiment neutralizes counters and uses rank positions for the first 64.
        cfg = context.cfg
        weights = cfg['kindWeights'][builder.typ]
        weight = cfg['externalWeight']
        head = ranked[:cfg['candidateHead']]
        def adjusted(row):
            evidence = details[row[0]]
            seasonal = sum(w * (.5 if key == 'counter' else evidence['components'][key])
                           for key, w in weights.items())
            return (1 - weight) * evidence['baseRankScore'] + weight * seasonal
        ranked = sorted(((row[0], adjusted(row), row[2]) for row in head),
                        key=lambda row: (-row[1], row[0])) + ranked[len(head):]
    return ranked
