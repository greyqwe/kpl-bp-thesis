"""Time-cut features with full actions, decay, observed-role uncertainty and opportunity correction."""
from collections import Counter, defaultdict
from datetime import date
from itertools import combinations
import math
from types import SimpleNamespace
import numpy as np

from .candidates_v7 import State
from .features_v7 import FEATURES as OLD_FEATURES, Features as OldFeatures, identity
from .live_recommender import STAGES, ROLES, TAGS, other

FEATURES = OLD_FEATURES + [dict(name=n, block=b, categorical=False) for n,b in (
    ('opportunityGlobal_mean',2),('opportunityGlobal_min',2),('opportunityGlobal_max',2),
    ('opportunityTeam_mean',2),('opportunityTeam_min',2),('opportunityTeam_max',2),
    ('enemyRoleFit',3),('ownRoleFit',3),('unobservedHeroCount',2),('historicalRoleUnknownCount',2))]
EXPOSURES = {}


class FullState(State):
    def groups(self):
        names = self.legal()
        if self.stage >= 17:return []
        if STAGES[self.stage][2] == 1:return [(h,) for h in names]
        return [(a,b) for a,b in combinations(names,2)
                if not (self.limit and self.cat.family[a] == self.cat.family[b] == 'yuanliu')]


def exposures(g, games, cat):
    key = (g['series'], g['battle'], cat.fingerprint)
    if key in EXPOSURES:return EXPOSURES[key]
    names = sorted(cat.roles)
    own_used = {t:set() for t in g['teams'].values()}
    for previous in games:
        if previous['series'] == g['series'] and previous['game'] < g['game']:
            for stage, hs in enumerate(previous['actions']):
                side, typ, _ = STAGES[stage]
                if typ == 'pick':own_used[previous['teams'][side]].update(hs)
    by_team = {t:np.zeros((2,len(names)), dtype=np.float32) for t in g['teams'].values()}
    used = set()
    for stage, hs in enumerate(g['actions']):
        side,typ,_ = STAGES[stage]
        blocked = used | (own_used[g['teams'][side]] if typ == 'pick' else set())
        by_team[g['teams'][side]][int(typ == 'pick')] += np.fromiter(
            (h not in blocked and cat.additions.get(h,{}).get('releaseDate','0000') <= g['date'] for h in names),
            dtype=np.float32, count=len(names))
        used.update(hs)
    global_exp = sum(by_team.values())
    EXPOSURES[key] = global_exp, by_team
    return EXPOSURES[key]


class Snapshot:
    def __init__(self, games, as_of, cat, halflife=0, smoothing=15, patch_events=(), patch_weight=1):
        self.as_of = as_of
        self.games = [g for g in games if g['date'] < as_of]
        self.cutoff = max((g['date'] for g in self.games), default=None)
        self.smoothing = smoothing
        self.action = {w:Counter() for w in (14,30,90,0)}
        self.action_total = {w:Counter() for w in (14,30,90,0)}
        self.team = {w:Counter() for w in (30,0)}
        self.team_total = {w:Counter() for w in (30,0)}
        for name in ('stage','stage_total','team_stage','team_stage_total','player','player_games',
                     'role','role_total','pair','team_pair','stage_pair','ally','enemy','pick_count'):
            setattr(self,name,Counter())
        self.last, self.rosters, self.examples = {}, {}, defaultdict(list)
        self.names = sorted(cat.roles)
        exp = np.zeros((2,len(self.names)), dtype=np.float64)
        team_exp = defaultdict(lambda: np.zeros_like(exp))
        current = date.fromisoformat(as_of)
        active_events = [e for e in patch_events if e.get('verified') is True and
                         e.get('publishedAt','9999') < as_of and e.get('effectiveAt','9999') < as_of]
        self.patch_known = bool(active_events)
        for g in self.games:
            age = (current-date.fromisoformat(g['date'])).days
            weight = 2 ** (-age/halflife) if halflife else 1.
            def hw(h):
                return weight * (patch_weight if any(h in e.get('heroes',[]) and g['date'] < e['effectiveAt'] for e in active_events) else 1.)
            ge,te = exposures(g,games,cat)
            exp += weight*ge
            for t,values in te.items():team_exp[t] += weight*values
            for side,team in g['teams'].items():
                rows = g['observedPlayers'][side]
                self.rosters[team] = {r['role']:r['player'] for r in rows if r['role'] in ROLES}
                heroes = [r['hero'] for r in rows]
                enemies = [r['hero'] for r in g['observedPlayers'][other(side)]]
                for r in rows:
                    h,role,player = r['hero'],r['role'],r['player']
                    if role not in ROLES:continue
                    w = hw(h)
                    self.player[(player,role,h)] += w; self.player_games[(player,role)] += w
                    self.role[(role,h)] += w; self.role_total[role] += w
                    self.pick_count[h] += w; self.last[h] = g['date']
                for a,b in combinations(sorted(heroes),2):
                    w = math.sqrt(hw(a)*hw(b))
                    self.pair[(a,b)] += w; self.team_pair[(team,a,b)] += w
                for h in heroes:
                    for x in heroes:
                        if h != x:self.ally[(h,x)] += math.sqrt(hw(h)*hw(x))
                    for x in enemies:self.enemy[(h,x)] += math.sqrt(hw(h)*hw(x))
            for stage,hs in enumerate(g['actions']):
                side,typ,_ = STAGES[stage]; team = g['teams'][side]
                self.examples[(stage,tuple(hs))].append(g)
                self.stage_pair[(stage,tuple(hs))] += sum(hw(h) for h in hs)/len(hs)
                for h in hs:
                    w = hw(h)
                    self.stage[(stage,h)] += w; self.team_stage[(team,stage,h)] += w
                    self.stage_total[stage] += w; self.team_stage_total[(team,stage)] += w
                    for window in self.action:
                        if not window or age <= window:
                            self.action[window][(typ,h)] += w; self.action_total[window][typ] += w
                    for window in self.team:
                        if not window or age <= window:
                            self.team[window][(team,typ,h)] += w; self.team_total[window][(team,typ)] += w
        self.opportunities = {(typ,h):float(exp[i,j]) for i,typ in enumerate(('ban','pick')) for j,h in enumerate(self.names)}
        self.team_opportunities = {(t,typ,h):float(values[i,j]) for t,values in team_exp.items()
                                   for i,typ in enumerate(('ban','pick')) for j,h in enumerate(self.names)}
        # Role tags are features learned only from earlier records. Unknowns can
        # occupy any lane and never delete a real action from the candidate set.
        self.role_unknown = {h for h in self.names if not any(self.role[(r,h)] for r in ROLES)}
        self.roles = {h:({r for r in ROLES if self.role[(r,h)] > 0} or set(ROLES)) for h in self.names}

    def rate(self,h,role,player,names):
        prior = (self.role[(role,h)]+.5)/(self.role_total[role]+.5*names)
        return (self.player[(player,role,h)]+self.smoothing*prior)/(self.player_games[(player,role)]+self.smoothing)


class Features(OldFeatures):
    def __init__(self, cat, snapshot, request):
        self.source_cat = cat
        self.cat = SimpleNamespace(roles=snapshot.roles, ids=cat.ids, additions=cat.additions,
                                   family=cat.family, fingerprint=cat.fingerprint)
        self.snap, self.request = snapshot, request
        self.state = FullState(self.cat, request)
        if self.state.stage >= 17:raise ValueError('No next stage')
        self.side,self.typ,self.count = STAGES[self.state.stage]
        self.team = self.state.teams[self.side]; self.opponent = self.state.teams[other(self.side)]
        target = self.side if self.typ == 'pick' else other(self.side)
        supplied = request.get('rosters',{}).get(target,{})
        self.roster = supplied or snapshot.rosters.get(self.state.teams[target],{})
        self.roster_missing = not bool(supplied)
        self.own = self.state.picks(self.side); self.enemy = self.state.picks(other(self.side))
        self.role_rate = {(h,r):snapshot.rate(h,r,self.roster.get(r),len(self.cat.roles)) for h in self.cat.roles for r in self.cat.roles[h]}
        self.values = {h:self.hero_values(h) for h in self.cat.roles}
        self.fixed_dp = self.advance_fixed(self.own) if self.typ == 'pick' else {0:1.}
        self.prefix = [self.state.stage,int(self.side=='red'),identity(self.team),identity(self.opponent)]
        self.bo_features = [self.state.game,self.state.bo,self.state.wins[self.team],self.state.wins[self.opponent],
                            len(self.state.used[self.team]),len(self.state.used[self.opponent])]
        available = set(self.cat.roles)-self.state.used[self.team]-set(self.state.banned()+self.own+self.enemy)
        self.remaining = [math.log1p(sum(snapshot.team[0][(self.team,'pick',h)] for h in available if role in self.cat.roles[h])) for role in ROLES]
        self.metrics = ('globalAll','teamAll','stageAll','teamStage','allyRelation','enemyRelation',
                        'global14','global30','global90','team30','opponent30','playerRate','playerGames','daysSinceUse')

    def matrix(self, groups):
        n = len(groups)
        if not n:return np.empty((0,len(FEATURES)),dtype=np.float32)
        names = sorted(self.cat.roles); indices = {h:i for i,h in enumerate(names)}
        ia = np.array([indices[hs[0]] for hs in groups]); ib = np.array([indices[hs[-1]] for hs in groups])
        x = np.zeros((n,len(FEATURES)),dtype=np.float32)
        x[:,:4] = self.prefix
        x[:,4] = [self.cat.ids[hs[0]] for hs in groups]
        x[:,5] = [self.cat.ids[hs[1]] if len(hs)==2 else 0 for hs in groups]
        x[:,6] = 0 if self.typ=='ban' else self.count
        col = 7
        for name in self.metrics:
            values = np.asarray([self.values[h][name] for h in names])
            a,b = values[ia],values[ib]
            x[:,col:col+3] = np.stack([(a+b)/2,np.minimum(a,b),np.maximum(a,b)],axis=1); col += 3
        dp_values = []
        for hs in groups:
            dp = self.fixed_dp
            for h in hs:dp = self.advance(dp,h)
            dp_values.append((math.log(max(sum(dp.values()),1e-30)),math.log1p(len(dp))))
        x[:,col] = [r[0] for r in dp_values]
        x[:,col+1:col+4] = [float(self.roster_missing),math.log1p(len(self.snap.games)),float(not self.snap.patch_known)]
        col += 4
        for i,hs in enumerate(groups):
            pair = hs if len(hs)==2 else ('','')
            x[i,col:col+5] = [math.log1p(self.snap.pair[pair]),math.log1p(self.snap.team_pair[(self.team,*pair)]),
                              math.log1p(self.snap.stage_pair[(self.state.stage,hs)]),dp_values[i][1],
                              len(self.cat.roles[hs[0]]&self.cat.roles[hs[-1]]) if len(hs)==2 else 0]
        col += 5
        for tag in ('前排','开团','保护','清线','持续输出','续航'):
            x[:,col] = [sum(h in TAGS[tag] for h in self.own+hs) if self.typ=='pick' else 0 for hs in groups]; col += 1
        x[:,col:col+6] = self.bo_features; col += 6
        x[:,col] = [sum(h in self.state.used[self.opponent] for h in hs) for hs in groups]; col += 1
        x[:,col:col+5] = self.remaining; col += 5
        alpha = self.snap.smoothing
        for table, counts, key in [(self.snap.opportunities,self.snap.action[0],lambda h:(self.typ,h)),
                                   (self.snap.team_opportunities,self.snap.team[0],lambda h:(self.team,self.typ,h))]:
            vals = np.asarray([(counts[key(h)]+alpha/len(names))/(table.get(key(h),0)+alpha) for h in names])
            a,b = vals[ia],vals[ib]
            x[:,col:col+3] = np.stack([(a+b)/2,np.minimum(a,b),np.maximum(a,b)],axis=1); col += 3
        # Role feasibility is soft, including for Ban; it never changes legality.
        for context in (self.enemy,self.own):
            possible = self.advance_fixed(context)
            x[:,col] = [int(bool(self.advance_fixed(context+hs))) for hs in groups] if len(context) < 5 else 0
            col += 1
        x[:,col] = [sum(h not in self.snap.last for h in hs) for hs in groups]; col += 1
        x[:,col] = [sum(h in self.snap.role_unknown for h in hs) for hs in groups]; col += 1
        if col != len(FEATURES) or not np.isfinite(x).all():raise ValueError('Invalid V8.1 feature matrix')
        return x

    def components(self, groups, x=None):
        # Mixture fitting needs full-pool normalized probabilities, but not the
        # expensive complete ranker matrix for every older training state.
        names = sorted(self.cat.roles); lookup = {h:i for i,h in enumerate(names)}
        ia = np.array([lookup[hs[0]] for hs in groups]); ib = np.array([lookup[hs[-1]] for hs in groups])
        columns = []
        for feature in ('globalAll','stageAll','teamStage','playerRate'):
            values = np.asarray([self.values[h][feature] for h in names])
            columns.append(values[ia]*values[ib] if self.count==2 else values[ia])
        columns.append(np.asarray([self.snap.stage_pair[(self.state.stage,hs)]+.001 for hs in groups]))
        relations = np.asarray([self.values[h]['allyRelation']+self.values[h]['enemyRelation'] for h in names])
        relation = (relations[ia]+relations[ib])/2
        columns.append(np.exp(np.clip(relation,-12,12))*np.maximum(columns[1],1e-20))
        first = np.zeros((len(names),32)); allowed = np.zeros_like(first)
        for i,h in enumerate(names):
            for mask,value in self.advance(self.fixed_dp,h).items():first[i,mask] = value
            for mask in range(32):
                allowed[i,mask] = sum(self.role_rate[(h,r)] for r in self.cat.roles[h] if not mask&(1<<ROLES.index(r)))
        mass = first@allowed.T if self.count==2 else None
        columns.append(np.maximum(mass[ia,ib] if self.count==2 else first.sum(axis=1)[ia],1e-30))
        alpha = self.snap.smoothing
        opportunity = np.asarray([(self.snap.team[0][(self.team,self.typ,h)]+alpha/len(names))/
                                  (self.snap.team_opportunities.get((self.team,self.typ,h),0)+alpha) for h in names])
        columns.append(np.maximum(opportunity[ia]*opportunity[ib] if self.count==2 else opportunity[ia],1e-20))
        array = np.column_stack(columns).astype(np.float64)
        return array/np.maximum(array.sum(axis=0,keepdims=True),1e-300)
