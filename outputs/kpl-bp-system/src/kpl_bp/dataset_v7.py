"""Dated, auditable V7 development cohort; observed lineups are labels/history only."""
from collections import Counter, defaultdict
from .benchmark import audit_dataset, read_csv
from .catalog_v6 import Catalog
from .experiment_v7 import read, fingerprint
from .live_recommender import STAGES


def catalog(root):
    roles = defaultdict(set)
    for role, names in read(root/'site/bp_user_lanes.json').items():
        for h in names.split('|'): roles[h].add(role)
    return Catalog(root, roles)


def load_games(root, league='20260003'):
    protocol = read(root/'config/benchmark_protocol_v1.json')
    audit = audit_dataset(root, protocol)
    series = {s['key']:s for s in audit['series']}
    source = root/'outputs/kpl-bp-system/data/normalized_fixed16_rebuilt'
    matches = {r['league_id']+':'+r['match_id']:r for f in sorted(source.glob('official_*_matches.csv')) for r in read_csv(f)}
    games, excluded = [], []
    for raw in audit['records']:
        key = raw['league']+':'+raw['match']
        s = series[key]
        reason = (['outside_target_league'] if raw['league'] != league else
                  s['errors'] or (['unsupported_series_order'] if not s['eligible_10ban'] else []) or
                  raw['errors'] or (['special_or_non_10ban'] if raw['kind'] != 'normal_10ban' else []))
        if reason:
            excluded.append(dict(series=key, battle=raw['battle'], reasons=reason)); continue
        m = matches[key]
        games.append(dict(series=key, league=raw['league'], match=raw['match'], battle=raw['battle'],
            date=raw['date'], start=m['start_time'], game=raw['seq'], bo=s['bo'], teams=raw['teams'],
            actions=raw['actions'], winner=raw['winner'],
            observedPlayers={side:[dict(player=r['player_name'], role=r['position_desc'], hero=r['hero_name'])
                for r in raw['camps'][camp]] for side,camp in [('blue','1'),('red','2')]},
            roster={}, rosterStatus='unknown_before_draft', patch='unknown',
            ruleProfile='observed_10ban', ruleStatus='observed_order_not_officially_verified',
            source=dict(path=raw['source_file'], line=raw['source_line'],
                url=f"https://pvp.qq.com/matchdata/scheduleDetails.html?league_id={raw['league']}&match_id={raw['match']}")))
    games.sort(key=lambda g:(g['date'],g['series'],g['game']))
    return games, excluded, audit


def states(games, seed=20261020, games_per_series=1):
    """Select games by ID hash before reading any prediction label/ranking."""
    by_series = defaultdict(list)
    for g in games: by_series[g['series']].append(g)
    result = []
    for key, all_games in sorted(by_series.items()):
        chosen = sorted(all_games, key=lambda g:fingerprint([seed,key,g['battle']]))[:games_per_series]
        for g in sorted(chosen,key=lambda x:x['game']):
            previous = sorted((p for p in all_games if p['game'] < g['game']),key=lambda x:x['game'])
            if [p['game'] for p in previous] != list(range(1,g['game'])):
                continue
            history = [dict(teams=p['teams'],actions=p['actions'],winner=p['winner']) for p in previous]
            # Public completed earlier games can inform likely players. The
            # CURRENT game's observedPlayers never enter this request.
            known = {}
            for p in previous:
                for side, team in p['teams'].items():
                    known[team] = {r['role']:r['player'] for r in p['observedPlayers'][side]}
            for stage in range(len(STAGES)):
                request = dict(bo=g['bo'],teams=g['teams'],history=history,actions=g['actions'][:stage],
                    draftDate=g['date'],ruleProfile='observed_10ban',yuanliuPolicy='legacy',
                    rosters={side:known.get(team,{}) for side,team in g['teams'].items()})
                result.append(dict(case=f"{key}:{g['game']}:{stage}",series=key,date=g['date'],battle=g['battle'],
                    game=g['game'],stage=stage,kind='ban' if STAGES[stage][1]=='ban' else 'double' if STAGES[stage][2]==2 else 'single',
                    request=request,expected=sorted(g['actions'][stage]),
                    rosterStatus='previous_completed_game' if known else 'unknown_before_draft'))
    return result


def split_folds(records, protocol):
    dates = sorted({r['date'] for r in records})
    if len(dates) < 10: raise ValueError('At least ten distinct development dates required')
    folds = []
    for i,(start,end) in enumerate(protocol['folds'],1):
        first = dates[int(len(dates)*start)]
        last = dates[int(len(dates)*end)] if end < 1 else '9999-12-31'
        train_dates = [d for d in dates if d < first]
        stop = train_dates[max(1,int(len(train_dates)*(1-protocol['inner_stop_fraction'])))]
        parts = dict(train=[r['case'] for r in records if r['date']<stop],
            stop=[r['case'] for r in records if stop<=r['date']<first],
            validation=[r['case'] for r in records if first<=r['date']<last])
        sets = [set(r['series'] for r in records if r['case'] in set(ids)) for ids in parts.values()]
        if any(a&b for n,a in enumerate(sets) for b in sets[n+1:]): raise ValueError('BO split leakage')
        folds.append(dict(fold=i,trainBefore=stop,validationFrom=first,validationBefore=last,parts=parts))
    return folds
