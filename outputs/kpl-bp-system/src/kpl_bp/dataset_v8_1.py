"""Multi-event, all-normal-game data. No new event imports or current-game labels as inputs."""
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path

from .benchmark import audit_dataset, read_csv
from .dataset_v7 import catalog, states as old_states
from .experiment_v7 import read, write, file_info, fingerprint, verify_frozen


def load(root, protocol):
    audit = audit_dataset(root, read(root / 'config/benchmark_protocol_v1.json'))
    series = {s['key']: s for s in audit['series']}
    source = root / protocol['source_directory']
    matches = {r['league_id'] + ':' + r['match_id']: r
               for p in sorted(source.glob('official_*_matches.csv')) for r in read_csv(p)}
    cat = catalog(root)
    names_by_id = {str(v): k for k, v in cat.ids.items()}
    games, excluded, inventory = [], [], defaultdict(Counter)
    aliases = Counter()
    for raw in audit['records']:
        key = raw['league'] + ':' + raw['match']
        s, m = series[key], matches[key]
        inv = inventory[raw['league']]
        inv['raw_games'] += 1
        inv[raw['kind']] += 1
        reason = (['outside_training_whitelist'] if raw['league'] not in protocol['training_leagues'] else
                  ['after_authorized_cutoff'] if raw['date'] > protocol['data_through'] else
                  s['errors'] or (['unsupported_series_order'] if not s['eligible_10ban'] else []) or
                  raw['errors'] or (['special_or_non_10ban'] if raw['kind'] != 'normal_10ban' else []))
        mapping = {}
        for row in raw['bp']:
            canonical = names_by_id.get(row['hero_id'])
            if canonical:
                mapping[row['hero_name']] = canonical
                if canonical != row['hero_name']:
                    aliases[(row['hero_name'], canonical, row['hero_id'])] += 1
        if not reason and any(h not in mapping for hs in raw['actions'] for h in hs):
            reason = ['unsupported_hero_identity']
        if reason:
            inv['excluded'] += 1
            excluded.append(dict(series=key, battle=raw['battle'], league=raw['league'], reasons=reason))
            continue
        inv['retained'] += 1
        players = {side: [dict(player=r['player_name'], role=r['position_desc'],
                                hero=names_by_id.get(r['hero_id'], mapping.get(r['hero_name'], r['hero_name'])))
                         for r in raw['camps'][camp]]
                   for side, camp in [('blue', '1'), ('red', '2')]}
        games.append(dict(series=key, league=raw['league'], match=raw['match'], battle=raw['battle'],
                          date=raw['date'], start=m['start_time'], game=raw['seq'], bo=s['bo'],
                          teams=raw['teams'], actions=[sorted(mapping[h] for h in hs) for hs in raw['actions']],
                          winner=raw['winner'], observedPlayers=players,
                          roster={}, rosterStatus='unknown_before_draft', patch='unknown',
                          ruleProfile='observed_10ban', ruleStatus=protocol['rule_status'],
                          source=dict(path=raw['source_file'], line=raw['source_line'],
                                      url=f"https://pvp.qq.com/matchdata/scheduleDetails.html?league_id={raw['league']}&match_id={raw['match']}")))
    games.sort(key=lambda g: (g['date'], g['series'], g['game']))
    for league, inv in inventory.items():
        ms = [v for k, v in matches.items() if k.startswith(league + ':')]
        inv['raw_series'] = len(ms)
        inv['retained_series'] = len({g['series'] for g in games if g['league'] == league})
    details = {league: dict(counts, league=league,
                            name=next((m['league_name'] for k, m in matches.items() if k.startswith(league + ':')), league))
               for league, counts in sorted(inventory.items())}
    return games, excluded, audit, details, [dict(old=a, canonical=b, bpId=c, rows=n) for (a,b,c),n in aliases.items()]


def make_states(games, seed, sampled=False):
    # ID-based one-game sampling is retained only for comparison A.
    return old_states(games, seed=seed, games_per_series=1 if sampled else 100)


def split(games, protocol):
    target = [g for g in games if g['league'] == protocol['target_league']]
    days = defaultdict(set)
    for g in target:
        days[g['date']].add(g['series'])
    dates = sorted(days)
    need_check = protocol['calibration_check_BO_target']
    need_fit = protocol['calibration_fit_BO_target']
    check, fitting = [], []
    while dates and sum(len(days[d]) for d in check) < need_check:
        check.insert(0, dates.pop())
    while dates and sum(len(days[d]) for d in fitting) < need_fit:
        fitting.insert(0, dates.pop())
    if len(dates) < 12 or not fitting or not check:
        raise ValueError('Insufficient complete dates: revise protocol before any training')
    initial = max(3, int(len(dates) * protocol['development_initial_fraction']))
    boundaries = [initial + (len(dates) - initial) * i // protocol['development_folds'] for i in range(4)]
    folds = []
    for i in range(3):
        first = dates[boundaries[i]]
        end = dates[boundaries[i+1]] if i < 2 else fitting[0]
        train_dates = [d for d in dates if d < first]
        stop = train_dates[min(len(train_dates)-1, max(1, int(len(train_dates)*(1-protocol['inner_stop_fraction']))))]
        folds.append(dict(fold=i+1, trainBefore=stop, validationFrom=first, validationBefore=end,
                          validationSeries=sorted(s for d in dates if first <= d < end for s in days[d])))
    return dict(folds=folds, finalTrainBefore=fitting[0],
                calibrationFit=dict(fromDate=fitting[0], beforeDate=check[0],
                                    series=sorted(s for d in fitting for s in days[d])),
                calibrationCheck=dict(fromDate=check[0], beforeDate='9999-12-31',
                                      series=sorted(s for d in check for s in days[d])),
                developmentSeries=sorted(s for d in dates for s in days[d]),
                notice='Whole-date/whole-BO development; prior inspected history is not an independent new test. Calibration reserve may exceed target counts to keep dates whole.')


def jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8') as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + '\n')


def build(root):
    protocol = read(root / 'config/prediction_protocol_v8_1.json')
    frozen = verify_frozen(root)
    games, excluded, audit, inventory, aliases = load(root, protocol)
    out = root / 'outputs/bp-data-v8_1'
    out.mkdir(parents=True, exist_ok=True)
    manifest = split(games, protocol)
    states = make_states(games, protocol['seed'])
    identity = dict(protocol=protocol, sourceFiles=audit['files'], catalog=catalog(root).fingerprint,
                    builder=file_info(root, Path(__file__)), frozen=frozen)
    identity['fingerprint'] = fingerprint(identity)
    lock = out / 'experiment.lock.json'
    if lock.exists() and read(lock) != identity:
        raise ValueError('V8.1 source/implementation changed; retain old run and use a new version before rebuilding')
    write(lock, identity)
    jsonl(out / 'games.jsonl', games)
    jsonl(out / 'states.jsonl', states)
    jsonl(out / 'quarantine.jsonl', excluded)
    jsonl(out / 'sources.jsonl', audit['files'])
    write(out / 'split_manifest.json', manifest)
    write(out / 'event_inventory.json', inventory)
    write(out / 'identity_aliases.json', aliases)
    write(out / 'missing_sources.json', dict(patch='unknown', currentStartingRoster='unverified',
          officialCompleteRules='unverified', historicalHeroEligibility='unverified',
          privateScrimProficiency='unavailable', paidAI='not_configured_or_not_tested',
          note='These missing fields are flagged; none is fabricated as a current-season strength score.'))
    ordered = sorted({g['series'] for g in games}, key=lambda s: fingerprint([protocol['seed'], s]))[:10]
    jsonl(out / 'manual_review_samples.jsonl', [g for g in games if g['series'] in ordered])
    report = dict(version=protocol['version'], fingerprint=identity['fingerprint'], rawGames=len(audit['records']),
                  games=len(games), series=len({g['series'] for g in games}), states=len(states),
                  byKind=dict(Counter(s['kind'] for s in states)),
                  excludedGames=len(excluded), inventory=inventory, aliases=aliases,
                  calibrationFitBO=len(manifest['calibrationFit']['series']),
                  calibrationCheckBO=len(manifest['calibrationCheck']['series']),
                  targetDevelopmentBO=len(manifest['developmentSeries']),
                  dateFrom=min(g['date'] for g in games), dateThrough=max(g['date'] for g in games),
                  newEventRead=False, independentTest=False)
    write(out / 'quality_report.json', report)
    lines = ['# V8.1数据盘点与隔离', '',
             f"原始审计{report['rawGames']}局；白名单内清洗保留{report['games']}局、{report['series']}场BO，生成{report['states']}个完整提交阶段。", '',
             f"目标旧赛事开发{report['targetDevelopmentBO']}场BO；置信度拟合{report['calibrationFitBO']}场、检查{report['calibrationCheckBO']}场，按完整日期隔离。", '',
             '没有导入新赛事。旧资料此前已被查看，本报告属于开发资料，不能称独立新测试。', '',
             '|赛事|名称|原始局|保留局|保留BO|', '|---|---|---:|---:|---:|']
    lines += [f"|{key}|{row['name']}|{row['raw_games']}|{row.get('retained',0)}|{row['retained_series']}|" for key,row in inventory.items()]
    lines += ['', '来源与缺失：比赛服版本、当前首发、完整赛事条款与历史英雄准入仍未独立核验；未据此伪造强度。',
              'manual_review_samples列10场固定抽样BO，需对照外部来源人工核验；自动校验不能替代录像/公告核验。', '']
    (out / 'coverage.md').write_text('\n'.join(lines), encoding='utf-8')
    return report
