"""Optional Annual Finals history for the rolling statistics, with frozen rankers."""
from functools import lru_cache
from pathlib import Path

from .experiment_v7 import file_info, fingerprint, read
from .features_v8_1 import Features
from .live_recommender import STAGES
from .prediction_v8_1 import records
from .rolling_history_v8_3 import RollingHistory


DIRECTORY = Path('outputs/bp-research-20261109/annual-finals-rolling-history')
PREDICTOR = 'ban_residual_recent'
LABEL = '年总实验 Ban 重排（更新历史）'


@lru_cache(maxsize=2)
def history(root, bundle):
    root = Path(root)
    manifest = read(root / DIRECTORY / 'history-manifest.json')
    source = root / DIRECTORY / 'games.jsonl'
    if file_info(root, source) != manifest['gamesFile']:
        raise ValueError('年度总决赛历史文件与审计清单不一致')
    games = records(source)
    if len(games) != manifest['games'] or len({g['battle'] for g in games}) != len(games):
        raise ValueError('年度总决赛历史记录数量不一致')
    summer = [g for g in bundle.games if g['league'] == '20260003']
    combined = sorted(summer + games, key=lambda g: (g['date'], g['series'], g['game']))
    return RollingHistory(combined, bundle.cat), fingerprint(manifest)


def builder(bundle, rolling, request):
    _, kind, count = STAGES[len(request.get('actions', []))]
    cfg = bundle.manifest['kindConfigurations']['double' if count == 2 else 'single' if kind == 'pick' else 'ban']
    # The explicit source list contains only Summer and the audited Annual Finals.
    with bundle.history_lock:
        snapshot = rolling.snapshot(dict(cfg, scope='C'), request['draftDate'])
    return Features(bundle.cat, snapshot, request)
