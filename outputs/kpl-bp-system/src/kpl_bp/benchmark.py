"""Independent, provenance-preserving audit and series-grouped evaluation.

CSV row order is checked against configured groups, never sorted by `position`.
Source files are not edited. Flags do not claim video-level verification.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import random
from collections import Counter, defaultdict
from datetime import datetime
from itertools import combinations
from pathlib import Path

from .live_recommender import Adviser, Evidence, STAGES, ROLES

OLD_STAGES = STAGES[:12] + STAGES[14:]


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        return [dict(r, _line=i) for i, r in enumerate(csv.DictReader(stream), 2)]


def number(value, default=-1):
    try:
        return int(value)
    except (ValueError, TypeError):
        return default


def grouped_actions(bp, stages=STAGES):
    """Validate every row including camp/type, uniqueness, and no ban/pick overlap."""
    if len(bp) != sum(s[2] for s in stages):
        raise ValueError("bp_row_count")
    offset, actions, seen = 0, [], set()
    for side, typ, count in stages:
        group = bp[offset:offset+count]
        offset += count
        if any(r.get("camp") != ("1" if side == "blue" else "2") or
               r.get("action_type") != typ for r in group):
            raise ValueError("bp_camp_type_order")
        ids = [r.get("hero_id", "") for r in group]
        names = [r.get("hero_name", "") for r in group]
        if any(not x for x in ids+names) or len(set(ids)) != count or seen.intersection(ids):
            raise ValueError("bp_duplicate_or_empty_hero")
        seen.update(ids)
        # Simultaneous action's internal order is intentionally discarded.
        actions.append(sorted(names))
    return actions


def audit_battle(match, battle, players, bp, catalog):
    errors, warnings = [], []
    camps = {c: [r for r in players if r.get("camp") == c] for c in ("1", "2")}
    if len(players) != 10 or any(len(ps) != 5 for ps in camps.values()):
        errors.append("player_count")
    if battle.get("win_camp") not in camps:
        errors.append("result_camp")
    for c, ps in camps.items():
        if len({r.get('hero_id') for r in ps}) != 5:
            errors.append("duplicate_lineup_hero")
        if len({r.get('player_name') for r in ps}) != 5:
            errors.append("duplicate_player")
        if len({r.get('team_name') for r in ps}) != 1 or len({r.get('team_id') for r in ps}) != 1:
            errors.append("ambiguous_team_identity")
        if set(r.get('position_desc') for r in ps) != set(ROLES):
            warnings.append("nonstandard_observed_roles")
        if ps and ps[0].get('team_name') != battle.get('camp'+c+'_team'):
            warnings.append("battle_team_label_differs_from_player_join")
    for r in players + bp:
        if r.get('battle_id') != battle.get('battle_id') or r.get('match_id') != battle.get('match_id'):
            errors.append('foreign_key_mismatch')
        if r.get('battle_seq') != battle.get('battle_seq'):
            errors.append('battle_sequence_mismatch')
        if r.get('hero_name') not in catalog:
            warnings.append('hero_outside_current_catalog')
    teams = {c: ps[0].get('team_name', '') if ps else '' for c, ps in camps.items()}
    if len(set(teams.values())) != 2 or not all(teams.values()):
        errors.append('missing_or_same_teams')
    if any('?' in t or '\ufffd' in t for t in teams.values()):
        errors.append('unreadable_player_team_name')
    if set(teams.values()) != {match.get('team_a'), match.get('team_b')}:
        errors.append('match_team_join_mismatch')
    bans = sum(r.get('action_type') == 'ban' for r in bp)
    picks = sum(r.get('action_type') == 'pick' for r in bp)
    kind = 'normal_10ban' if (bans, picks) == (10, 10) else 'historical_8ban' if (bans, picks) == (8, 10) else 'incomplete_bp'
    # Do not infer ordinary global restrictions for a special blind final game.
    if bans == 0 and number(match.get('bo')) == 7 and number(battle.get('battle_seq')) == 7:
        kind = 'game7_no_ban_special'
    actions = None
    if kind in ('normal_10ban', 'historical_8ban'):
        try:
            actions = grouped_actions(bp, STAGES if bans == 10 else OLD_STAGES)
        except ValueError as exc:
            errors.append(str(exc))
        if any({r['hero_id'] for r in bp if r['camp'] == c and r['action_type'] == 'pick'} !=
               {r['hero_id'] for r in camps[c]} for c in camps):
            errors.append('bp_lineup_mismatch')
    elif kind == 'incomplete_bp':
        errors.append('incomplete_bp')
    if kind != 'game7_no_ban_special' and set(r.get('hero_id') for r in camps['1']) & set(r.get('hero_id') for r in camps['2']):
        errors.append('same_hero_both_sides_normal')
    return dict(kind=kind, errors=sorted(set(errors)), warnings=sorted(set(warnings)),
                teams={'blue': teams['1'], 'red': teams['2']}, actions=actions,
                winner=teams.get(battle.get('win_camp')), camps=camps, bp=bp,
                ban_count=bans, pick_count=picks)


def check_series(match, games):
    errors, warnings = [], []
    bo = number(match.get('bo'))
    seqs = [g['seq'] for g in games]
    if bo not in (3,5,7): errors.append('unsupported_bo')
    if seqs != list(range(1,len(games)+1)): errors.append('noncontiguous_games')
    if number(match.get('battle_count')) != len(games): errors.append('declared_game_count_mismatch')
    if number(match.get('score_a')) + number(match.get('score_b')) != len(games): errors.append('score_game_count_mismatch')
    wins, used = Counter(), defaultdict(set)
    for g in games:
        if g['errors']: errors.append('invalid_battle_in_series')
        if max(wins.values(),default=0) >= bo//2+1: errors.append('game_after_series_clinch')
        if not g['winner']: errors.append('missing_game_winner')
        else: wins[g['winner']] += 1
        if g['kind'] == 'game7_no_ban_special':
            warnings.append('special_final_excluded_from_normal_bp')
            continue
        for side,c in [('blue','1'),('red','2')]:
            team=g['teams'][side]
            heroes={r['hero_id'] for r in g['camps'][c]}
            if used[team] & heroes: errors.append('same_team_reused_hero_across_games')
            enemy=g['teams']['red' if side=='blue' else 'blue']
            banned={r['hero_id'] for r in g['bp'] if r['camp']==c and r['action_type']=='ban'}
            if used[enemy] & banned:
                warnings.append('observed_ban_of_opponent_used_hero')
        # Update only after both sides have been checked.
        for side,c in [('blue','1'),('red','2')]:
            used[g['teams'][side]].update(r['hero_id'] for r in g['camps'][c])
    if wins[match.get('team_a')] != number(match.get('score_a')) or wins[match.get('team_b')] != number(match.get('score_b')):
        errors.append('series_score_mismatch')
    if max(wins.values(),default=0) != bo//2+1: errors.append('series_not_completed')
    return sorted(set(errors)), sorted(set(warnings))


def partition(date, protocol):
    if date < protocol['train_before']: return 'train'
    if date < protocol['validation_before']: return 'validation'
    return 'historical_regression'


def audit_dataset(root, protocol):
    root=Path(root)
    source=root/'outputs/kpl-bp-system/data/normalized_fixed16_rebuilt'
    lanes=json.loads((root/'site/bp_user_lanes.json').read_text(encoding='utf-8'))
    catalog={h for names in lanes.values() for h in names.split('|')}
    files, records, series, issues = [], [], [], []
    seen_battles, seen_matches, season_counts = {}, set(), defaultdict(Counter)
    for mf in sorted(source.glob('official_*_matches.csv')):
        stem=str(mf).removesuffix('matches.csv')
        tables={kind: read_csv(stem+kind+'.csv') for kind in ['matches','battles','players','bp']}
        for kind, rs in tables.items():
            path=Path(stem+kind+'.csv')
            files.append(dict(path=path.relative_to(root).as_posix(), sha256=digest(path),rows=len(rs)))
        matches={}
        for m in tables['matches']:
            key=(m['league_id'],m['match_id'])
            if key in seen_matches:
                issues.append(dict(code='duplicate_match_key', file=mf.name,line=m['_line'],key=list(key)))
            seen_matches.add(key)
            matches[m['match_id']]=m
        players, bp, battles_by_match = defaultdict(list),defaultdict(list),defaultdict(list)
        ids={r['battle_id'] for r in tables['battles']}
        for kind,target in [('players',players),('bp',bp)]:
            for r in tables[kind]:
                target[r['battle_id']].append(r)
                if r['battle_id'] not in ids:
                    issues.append(dict(code='orphan_'+kind, file=Path(stem+kind+'.csv').name,line=r['_line'],battle=r['battle_id']))
        for b in tables['battles']:
            bid=b['battle_id']; league=b['league_id']
            season_counts[league]['raw_battle_rows']+=1
            if bid in seen_battles:
                issues.append(dict(code='duplicate_battle_id',battle=bid,file=Path(stem+'battles.csv').name,line=b['_line'],first=seen_battles[bid]))
                season_counts[league]['duplicate_battle_rows']+=1
                continue
            seen_battles[bid]=dict(file=Path(stem+'battles.csv').name,line=b['_line'])
            m=matches.get(b['match_id'],{})
            r=audit_battle(m,b,players[bid],bp[bid],catalog)
            if not m: r['errors'].append('missing_match')
            date=m.get('start_time','')[:10]
            try: datetime.fromisoformat(date)
            except ValueError: r['errors'].append('invalid_match_date')
            r.update(battle=bid,match=b['match_id'],league=league,date=date,seq=number(b['battle_seq']),
                     source_file=Path(stem+'battles.csv').relative_to(root).as_posix(),source_line=b['_line'],
                     season=m.get('league_name',''),won=b['win_camp'],reliable=not r['errors'] and r['kind']=='normal_10ban')
            season_counts[league][r['kind']]+=1
            season_counts[league]['invalid_battles']+=bool(r['errors'])
            records.append(r); battles_by_match[b['match_id']].append(r)
        for mid,m in matches.items():
            games=sorted(battles_by_match[mid],key=lambda g:g['seq'])
            errors,warnings=check_series(m,games)
            date=m['start_time'][:10]
            eligible=not errors and all(g['kind'] in ('normal_10ban','game7_no_ban_special') for g in games)
            entry=dict(key=m['league_id']+':'+mid,league=m['league_id'],match=mid,date=date,
                       bo=number(m['bo']),teams=[m['team_a'],m['team_b']],
                       battles=[g['battle'] for g in games],errors=errors,warnings=warnings,
                       eligible_10ban=eligible,partition=partition(date,protocol))
            series.append(entry)
    target=[s for s in series if s['league']==protocol['league_id'] and s['date']<=protocol['data_through']]
    selected=[s for s in target if s['eligible_10ban']]
    partitions={p:[s['key'] for s in selected if s['partition']==p] for p in ['train','validation','historical_regression']}
    sets=[set(v) for v in partitions.values()]
    assert all(not (a & b) for a,b in combinations(sets,2))
    summary=dict(source_files=len(files), raw_battle_rows=sum(v['raw_battle_rows'] for v in season_counts.values()),
                 unique_battles=len(records),file_level_issues=issues,
                 seasons={k:dict(v) for k,v in season_counts.items()},target_league=protocol['league_id'],
                 target_series=len(target),target_battles=sum(len(s['battles']) for s in target),
                 eligible_series=len(selected),quarantined_series=len(target)-len(selected),
                 series_error_counts=dict(Counter(e for s in target for e in s['errors'])),
                 battle_error_counts=dict(Counter(e for g in records if g['league']==protocol['league_id'] for e in g['errors'])),
                 battle_warning_counts=dict(Counter(w for g in records if g['league']==protocol['league_id'] for w in g['warnings'])),
                 series_warning_counts=dict(Counter(w for s in target for w in s['warnings'])),
                 partition_summary={p:dict(series=len(v),games=sum(len(s['battles']) for s in selected if s['partition']==p),
                     date_min=min((s['date'] for s in selected if s['partition']==p),default=None),
                     date_max=max((s['date'] for s in selected if s['partition']==p),default=None)) for p,v in partitions.items()},
                 checks=dict(series_partition_disjoint=True,source_files_unchanged=all(digest(root/f['path'])==f['sha256'] for f in files)))
    return dict(summary=summary,files=files,series=series,records=records)


def cohort_samples(audit, protocol, part='train'):
    ids={bid for s in audit['series'] if s['league']==protocol['league_id'] and s['date']<=protocol['data_through'] and
         s['eligible_10ban'] and s['partition']==part for bid in s['battles']}
    # No special blind drafts are used to learn normal-draft preferences.
    return [r for r in audit['records'] if r['battle'] in ids and r['kind']=='normal_10ban']


def evaluation_cases(audit, protocol, training):
    by_id={r['battle']:r for r in audit['records']}
    cases, skipped=[],[]
    for s in audit['series']:
        if s['league']!=protocol['league_id'] or not s['eligible_10ban'] or s['partition']!=protocol['evaluation_partition'] or s['date']>protocol['data_through']:
            continue
        games=[by_id[bid] for bid in s['battles']]
        normal=[g for g in games if g['kind']=='normal_10ban']
        selected=sorted(normal,key=lambda g:hashlib.sha256(f"{protocol['seed']}:{s['key']}:{g['battle']}".encode()).hexdigest())[:protocol['games_per_series']]
        for g in selected:
            history=[dict(teams=prev['teams'],actions=prev['actions'],winner=prev['winner']) for prev in games if prev['seq']<g['seq']]
            for stage in protocol['stages_zero_based']:
                request=dict(bo=s['bo'],teams=g['teams'],history=history,actions=g['actions'][:stage])
                key=f"{s['key']}:{g['seq']}:{stage}"
                try:
                    adviser=Adviser(training,request)
                    adviser.apply(adviser.position,tuple(g['actions'][stage]))
                except (ValueError,KeyError,TypeError) as exc:
                    skipped.append(dict(case=key,reason=str(exc),category='unreplayable_under_ui_constraints'))
                    continue
                cases.append(dict(case=key,series=s['key'],battle=g['battle'],game=g['seq'],stage=stage,
                                  date=s['date'],request=request,expected=g['actions'][stage],
                                  kind='ban' if STAGES[stage][1]=='ban' else 'double' if STAGES[stage][2]==2 else 'single'))
    return cases,skipped


def popularity_actions(adviser, limit):
    """Same action budget AND lane feasibility as the other two baselines."""
    p=adviser.position;side,typ,count=STAGES[p.stage]
    d=adviser.data
    def frequency(h):
        return d.bans[h] if typ=='ban' else d.hero.get(h,(0,0))[0]
    names=sorted(adviser.legal(p),key=lambda h:(-frequency(h),h))
    if count==1:
        groups=[(h,) for h in names]
    else:
        groups=sorted(combinations(sorted(names),2),key=lambda hs:(-sum(frequency(h) for h in hs),hs))
    chosen=[]
    for hs in groups:
        if typ=='pick' and adviser.assignment(p.picks(side)+hs,side) is None: continue
        chosen.append(list(hs))
        if len(chosen)==limit: break
    return chosen


def score_options(adviser, options, expected, k):
    target=frozenset(expected);groups=[frozenset(x) for x in options]
    rank=next((i+1 for i,g in enumerate(groups) if g==target),None)
    legal=0;roles=0
    side,typ,_=STAGES[adviser.position.stage]
    for hs in options:
        try:
            adviser.apply(adviser.position,tuple(hs));legal+=1
        except ValueError: pass
        roles+=typ=='ban' or adviser.assignment(adviser.position.picks(side)+tuple(hs),side) is not None
    covered=set().union(*groups) if groups else set()
    return dict(hit1=int(rank==1),hitk=int(rank is not None),reciprocal_rank=1/rank if rank else 0,
                hero_recall=len(target & covered)/len(target),candidate_count=len(options),
                legal_count=legal,role_feasible_count=roles,unique_heroes=len(covered),budget=k,
                duplicate_groups=len(groups)-len(set(groups)))


def cluster_interval(rows, field, resamples=1000, seed=20261013):
    """Percentile interval resamples BOs, not correlated per-stage rows."""
    clustered=defaultdict(list)
    for r in rows: clustered[r['series']].append(r[field])
    keys=sorted(clustered)
    if len(keys)<2: return None
    rng=random.Random(seed);values=[]
    for _ in range(resamples):
        sample=[v for key in rng.choices(keys,k=len(keys)) for v in clustered[key]]
        values.append(sum(sample)/len(sample))
    values.sort()
    return [values[int(.025*(resamples-1))],values[int(.975*(resamples-1))]]


def summarize_results(rows, protocol):
    result=[]
    for method in protocol['methods']:
        for kind in ['ban','single','double','all']:
            rs=[r for r in rows if r['method']==method and (r['kind']==kind or kind=='all')]
            if not rs: continue
            total=sum(r['candidate_count'] for r in rs)
            latency=sorted(r['latency_ms'] for r in rs)
            result.append(dict(method=method,kind=kind,states=len(rs),series=len({r['series'] for r in rs}),
                hit1=sum(r['hit1'] for r in rs)/len(rs),hitk=sum(r['hitk'] for r in rs)/len(rs),
                hitk_count=sum(r['hitk'] for r in rs),
                hitk_cluster_95=cluster_interval(rs,'hitk',protocol['bootstrap_series_resamples'],protocol['seed']),
                mrr=sum(r['reciprocal_rank'] for r in rs)/len(rs),hero_recall=sum(r['hero_recall'] for r in rs)/len(rs),
                legal_rate=sum(r['legal_count'] for r in rs)/total if total else None,
                role_feasible_rate=sum(r['role_feasible_count'] for r in rs)/total if total else None,
                mean_candidates=total/len(rs),mean_unique_heroes=sum(r['unique_heroes'] for r in rs)/len(rs),
                latency_mean_ms=sum(latency)/len(rs),latency_p95_ms=latency[max(0,math.ceil(len(rs)*.95)-1)]))
    return result
