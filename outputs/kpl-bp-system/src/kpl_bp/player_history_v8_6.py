"""Time-safe public player experience from 2022+, independently of old BP rules."""
from collections import Counter, defaultdict, OrderedDict
import csv
from datetime import date
import hashlib
import json
from pathlib import Path
import unicodedata

CONFIG = 'config/player_history_v8_6.json'
FOLDER = 'outputs/player-history-v8_6_r2'
ROLES = {'对抗路', '打野', '中路', '发育路', '游走'}


def norm(value):
    return unicodedata.normalize('NFKC', str(value)).strip().casefold()


def nickname(value):
    # No fuzzy matches or removal of potentially meaningful parts of a nickname.
    return norm(value).rsplit('.', 1)[-1]


def identity(team_id, player):
    return 'team:'+str(team_id)+':name:'+nickname(player)


def file_record(root, path):
    return dict(path=path.relative_to(root).as_posix(), sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def csv_rows(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return [dict(row, _line=i) for i, row in enumerate(csv.DictReader(stream), 2)]


def extract(root, cat, cfg):
    """Read originals only. Preserve source locations; dedupe or quarantine conflicts."""
    root = Path(root)
    source = root/cfg['source_directory']
    hero_names = {str(v): k for k, v in cat.ids.items()}
    rows, rejected, sources = [], [], []
    inventory = defaultdict(Counter)
    seen_battles = {}
    for path in sorted(source.glob('official_20??_*_players.csv')):
        stem = path.name[:-len('players.csv')]
        match_file, battle_file = source/(stem+'matches.csv'), source/(stem+'battles.csv')
        if not match_file.exists() or not battle_file.exists():
            raise ValueError('选手数据缺少比赛日期或小局结果来源：'+path.name)
        sources += [file_record(root,p) for p in (path,match_file,battle_file)]
        matches = {r['match_id']:r for r in csv_rows(match_file)}
        battles = {r['battle_id']:r for r in csv_rows(battle_file)}
        grouped = defaultdict(list)
        for r in csv_rows(path):
            grouped[r['battle_id']].append(r)
            inventory[r['league_id']]['source_player_rows'] += 1
        for battle_id, players in grouped.items():
            first = players[0]
            league = first['league_id']
            inv = inventory[league]
            inv['source_games'] += 1
            battle, match = battles.get(battle_id), matches.get(first['match_id'])
            reason = None
            day = match['start_time'][:10] if match else ''
            try:
                if date.fromisoformat(day).isoformat() != day: raise ValueError()
            except ValueError:
                reason = 'missing_or_invalid_match_date'
            if not reason and not cfg['first_date'] <= day <= cfg['data_through']: reason = 'outside_date_window'
            if not reason and league not in cfg['source_leagues']: reason = 'outside_registered_event_list'
            if not reason and (not battle or battle.get('win_camp') not in ('1','2')): reason = 'unknown_game_result'
            unique = {}
            for r in players:
                key = (r['camp'], r['team_id'], nickname(r['player_name']))
                if key in unique:
                    if {k:v for k,v in r.items() if k!='_line'} != {k:v for k,v in unique[key].items() if k!='_line'}:
                        reason = reason or 'conflicting_duplicate_player'
                    else: inv['exact_duplicate_player_rows'] += 1
                else: unique[key] = r
            players = list(unique.values())
            if not reason and (len(players)!=10 or any(sum(r['camp']==s for r in players)!=5 for s in ('1','2'))): reason='incomplete_game_players'
            if not reason and any(len({r['team_id'] for r in players if r['camp']==s})!=1 for s in ('1','2')): reason='mixed_team_in_camp'
            if not reason and len({r['team_id'] for r in players})!=2: reason='same_team_both_sides'
            if not reason and any(not nickname(r['player_name']) or not r['team_id'] for r in players): reason='unknown_identity'
            if not reason and any(r['hero_id'] not in hero_names for r in players): reason='unknown_hero_id'
            if not reason and any(r['match_id']!=first['match_id'] or r['league_id']!=league for r in players): reason='inconsistent_match_join'
            if not reason and battle.get('match_id') != first['match_id']: reason='inconsistent_battle_join'
            signature = sorted((r['camp'],r['team_id'],norm(r['player_name']),r['hero_id'],r['position_desc']) for r in players)
            dedupe_key = (league,battle_id)
            if dedupe_key in seen_battles:
                if signature != seen_battles[dedupe_key]: raise ValueError('跨文件同一小局内容冲突，停止导入')
                reason = reason or 'duplicate_game_file'
            if reason:
                inv['excluded_games'] += 1
                rejected.append(dict(league=league, battle=battle_id, reason=reason, path=path.relative_to(root).as_posix(), line=first['_line']))
                continue
            seen_battles[dedupe_key] = signature
            inv['retained_games'] += 1
            for r in players:
                role_known={p['position_desc'] for p in players if p['camp']==r['camp']}==ROLES
                if not role_known:inv['unknown_role_observations']+=1
                rows.append(dict(date=day, league=league, match=r['match_id'], battle=battle_id,
                    camp=r['camp'], teamId=r['team_id'], team=r['team_name'], player=r['player_name'],
                    identity=identity(r['team_id'],r['player_name']), role=r['position_desc'] if role_known else None,
                    sourceRole=r['position_desc'],roleVerified=role_known,
                    hero=hero_names[r['hero_id']], heroId=int(r['hero_id']), won=r['camp']==battle['win_camp'],
                    source=dict(path=path.relative_to(root).as_posix(), line=r['_line'],
                        url=f"https://pvp.qq.com/matchdata/scheduleDetails.html?league_id={league}&match_id={r['match_id']}")))
    rows.sort(key=lambda r:(r['date'],r['league'],r['match'],r['battle'],r['camp'],r['role']))
    report = dict(observations=len(rows), games=len({(r['league'],r['battle']) for r in rows}),
                  fromDate=min((r['date'] for r in rows),default=None), throughDate=max((r['date'] for r in rows),default=None),
                  perYear=dict(Counter(r['date'][:4] for r in rows)), inventory={k:dict(v) for k,v in inventory.items()},
                  excludedReasons=dict(Counter(r['reason'] for r in rejected)), sources=sources,
                  identityPolicy=cfg['identity_policy'], notice=cfg['notice'])
    return rows, rejected, report


class PlayerSnapshot:
    def __init__(self, rows, as_of, cfg):
        self.as_of = as_of
        now = date.fromisoformat(as_of)
        if now.isoformat()!=as_of: raise ValueError('日期必须为YYYY-MM-DD')
        self.cfg = cfg
        self.aliases, self.team_nicks = defaultdict(set), defaultdict(set)
        self.raw, self.recent90, self.wins = Counter(), Counter(), Counter()
        self.raw_total, self.long_total, self.recent_total = Counter(), Counter(), Counter()
        self.long, self.recent, self.last, self.sources = Counter(), Counter(), {}, defaultdict(list)
        self.cutoff = None
        self.links = [x for x in cfg.get('verified_player_links',[]) if x.get('verified') is True and
                      x.get('source') and x.get('knownBefore','9999')<as_of]
        self.link_map = {}
        for x in self.links:
            for member in x['members']:
                if member in self.link_map and self.link_map[member]!=x['id']: raise ValueError('选手身份映射冲突')
                self.link_map[member]=x['id']
        for r in rows:
            if r['date'] >= as_of: continue
            age=(now-date.fromisoformat(r['date'])).days
            key=self.link_map.get(r['identity'],r['identity']);role=r['role'];h=r['hero']
            self.aliases[(norm(r['team']),norm(r['player']))].add(key)
            self.team_nicks[(norm(r['team']),nickname(r['player']))].add(key)
            a,b=2**(-age/cfg['long_half_life_days']),2**(-age/cfg['recent_half_life_days'])
            for bucket in ('*',role) if role in ROLES else ('*','unknown'):
                self.raw[(key,bucket,h)]+=1; self.raw_total[(key,bucket)]+=1
                self.long[(key,bucket,h)]+=a; self.long_total[(key,bucket)]+=a
                self.recent[(key,bucket,h)]+=b; self.recent_total[(key,bucket)]+=b
                self.wins[(key,bucket,h)]+=int(r['won'])
                if age<=90:self.recent90[(key,bucket,h)]+=1
                self.last[(key,bucket,h)]=max(r['date'],self.last.get((key,bucket,h),'0000'))
                if len(self.sources[(key,bucket,h)])<3:self.sources[(key,bucket,h)].append(r['source'])
            self.cutoff=max(self.cutoff or '0000',r['date'])

    def resolve(self, player, team):
        if not player or not team:return None
        keys=self.aliases.get((norm(team),norm(player)),set()) or self.team_nicks.get((norm(team),nickname(player)),set())
        return next(iter(keys)) if len(keys)==1 else None

    def rate(self, h, role, player, team, prior):
        key=self.resolve(player,team)
        if not key or not self.raw_total[(key,'*')]:return None
        a=self.cfg['long_prior_games'];b=self.cfg['recent_prior_games']
        long_rate=(self.long[(key,'*',h)]+a*prior)/(self.long_total[(key,'*')]+a)
        return (self.recent[(key,role,h)]+b*long_rate)/(self.recent_total[(key,role)]+b)

    def evidence(self, player, team, role, h):
        key=self.resolve(player,team)
        total=self.raw_total[(key,role)] if key else 0
        n=self.raw[(key,'*',h)] if key else 0
        return dict(player=player, team=team, role=role, hero=h, identity=key,
                    status='observed' if n else 'hero_unobserved' if key else 'player_unknown',
                    roleGames=total, games=n, roleHeroGames=self.raw[(key,role,h)] if key else 0,
                    unknownRoleHeroGames=self.raw[(key,'unknown',h)] if key else 0,
                    recent90=self.recent90[(key,'*',h)] if key else 0,
                    lastUsed=self.last.get((key,'*',h)), wins=self.wins[(key,'*',h)] if key else 0,
                    smoothedPublicWinRate=(self.wins[(key,'*',h)]+5)/(n+10) if n else None,
                    cutoff=self.cutoff, asOf=self.as_of, sources=self.sources.get((key,'*',h),[]),
                    notice='公开使用经验，不是训练赛熟练度；胜率未校正队友/对手，仅作描述，不用于此次排序。')


class PlayerHistory:
    def __init__(self, root=None, *, rows=None, cfg=None):
        if rows is None:
            root=Path(root);cfg=json.loads((root/CONFIG).read_text(encoding='utf-8'))
            folder=root/FOLDER
            lock=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
            if lock['configuration']!=cfg:raise ValueError('选手画像配置已改变，请新建实验版本。')
            if file_record(root,folder/'observations.jsonl')!=lock['observations']:raise ValueError('选手历史数据指纹不符')
            if file_record(root,Path(__file__))!=lock['implementation']:raise ValueError('选手画像实现与数据版本不一致')
            rows=[json.loads(line) for line in (folder/'observations.jsonl').read_text(encoding='utf-8').splitlines() if line]
            self.manifest=lock
        self.rows=rows;self.cfg=cfg;self.cache=OrderedDict()

    def snapshot(self, as_of):
        if as_of not in self.cache:
            self.cache[as_of]=PlayerSnapshot(self.rows,as_of,self.cfg)
            if len(self.cache)>6:self.cache.popitem(last=False)
        self.cache.move_to_end(as_of)
        return self.cache[as_of]


class ExtendedSnapshot:
    """Only player features change; base stage/role/team/BP statistics stay intact."""
    def __init__(self, base, profiles, roster, team):
        self.base=base;self.profiles=profiles;self.profile_team=team
        self.player_games=Counter(base.player_games)
        for role, player in roster.items():
            key=profiles.resolve(player,team)
            if key and profiles.raw_total[(key,role)]:
                self.player_games[(player,role)]=profiles.recent_total[(key,role)]

    def __getattr__(self, name):return getattr(self.base,name)

    def rate(self,h,role,player,names):
        prior=(self.base.role[(role,h)]+.5)/(self.base.role_total[role]+.5*names)
        value=self.profiles.rate(h,role,player,self.profile_team,prior)
        return self.base.rate(h,role,player,names) if value is None else value


def builder(cat, base, request, history, as_of=None):
    from .features_v8_1 import Features
    from .live_recommender import STAGES, other
    side,typ,_=STAGES[len(request.get('actions',[]))]
    target=side if typ=='pick' else other(side)
    team=request['teams'][target]
    roster=request.get('rosters',{}).get(target,{}) or base.rosters.get(team,{})
    snap=ExtendedSnapshot(base,history.snapshot(as_of or request['draftDate']),roster,team)
    return Features(cat,snap,request)


def action_evidence(b, heroes):
    profiles=b.snap.profiles;team=b.snap.profile_team
    assignment=b.assignment(b.own+tuple(heroes)) if b.typ=='pick' else {}
    facts=[]
    for h in heroes:
        roles=[assignment[h]] if h in assignment else sorted(b.snap.roles[h])
        for role in roles:
            facts.append(profiles.evidence(b.roster.get(role),team,role,h))
    return facts
