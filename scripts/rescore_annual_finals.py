"""Recalculate the thesis cumulative replay table from archived candidate lists."""
import json
from collections import defaultdict
from math import isclose
from pathlib import Path
from statistics import mean


ROOT = Path(__file__).resolve().parents[1] / 'outputs/bp-research-20261109'
ARMS = {
    'ban_residual': ('annual-finals-rule-sensitivity-v2/predictions.json', 'ban_residual'),
    'ban_residual_recent': ('annual-finals-rolling-history/predictions.json', 'recent'),
}


def read(path):
    return json.loads((ROOT / path).read_text(encoding='utf-8'))


def score(rows):
    kinds = defaultdict(lambda: defaultdict(list))
    cases = {}
    for row in rows:
        case = row['case']
        expected = tuple(sorted(row['expected']))
        candidates = [tuple(sorted(action)) for action in row['top8']]
        if case in cases or len(candidates) > 8 or len(set(candidates)) != len(candidates):
            raise ValueError(f'Duplicate case or invalid Top8 list for {case}')
        if row['historyCutoff'] and row['historyCutoff'] >= row['date']:
            raise ValueError(f'History is not strictly prior to the match for {case}')
        rank = candidates.index(expected) + 1 if expected in candidates else 0
        if rank != row['rank']:
            raise ValueError(f'Stored rank does not match the candidate list for {case}')
        cases[case] = (row['series'], row['battle'], row['kind'], row['date'], expected)
        for kind in ('all', row['kind']):
            kinds[kind][row['series']].append(rank)
    metrics = {}
    for kind, series in kinds.items():
        pooled = [rank for ranks in series.values() for rank in ranks]
        metrics[kind] = {
            'states': len(pooled), 'series': len(series),
            'hit8': sum(rank > 0 for rank in pooled),
            'top8': mean(mean(rank > 0 for rank in ranks) for ranks in series.values()),
            'top1': mean(mean(rank == 1 for rank in ranks) for ranks in series.values()),
            'microTop8': mean(rank > 0 for rank in pooled),
        }
    by_series = {name: mean(rank > 0 for rank in ranks) for name, ranks in kinds['all'].items()}
    return cases, metrics, by_series


def main():
    final = read('annual-finals-through-final/final-predictions.json')
    report = read('annual-finals-through-final/comparison.json')
    cumulative = {}
    comparisons = {}
    reference_cases = None
    for arm, (path, key) in ARMS.items():
        cases, metrics, by_series = score(read(path)[key] + final[arm])
        if reference_cases is not None and cases != reference_cases:
            raise ValueError('The two arms do not contain the same cases and observed submissions')
        reference_cases = cases
        for kind, item in metrics.items():
            for metric, value in item.items():
                if not isclose(value, report['combined'][arm][kind][metric], abs_tol=1e-12):
                    raise ValueError(f'Cumulative replay mismatch for {arm}/{kind}/{metric}')
        cumulative[arm] = metrics
        comparisons[arm] = by_series

    prior = comparisons['ban_residual']
    updated = comparisons['ban_residual_recent']
    counts = dict(improved=0, tied=0, declined=0)
    for series, value in updated.items():
        previous = prior[series]
        counts['improved' if value > previous else 'declined' if value < previous else 'tied'] += 1
    games = len({(series, battle) for series, battle, *_ in reference_cases.values()})
    if games != report['totalGames']:
        raise ValueError('The cumulative game count differs from the published replay')
    print(json.dumps(dict(games=games, combined=cumulative, seriesOutcomes=counts), indent=2))


if __name__ == '__main__':
    main()
