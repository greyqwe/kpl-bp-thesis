"""Time-cut numeric/categorical features for observed grouped BP decisions."""
from collections import Counter, defaultdict
from datetime import date
import hashlib
import math
from itertools import combinations
from .live_recommender import STAGES, ROLES, TAGS, other
from .candidates_v7 import State

FEATURES = []


def feature(name, block, categorical=False):
    FEATURES.append(dict(name=name,block=block,categorical=categorical))


for name in ('stage','side','team','opponent','heroA','heroB','kind'): feature(name,1,True)
for metric in ('globalAll','teamAll','stageAll','teamStage','allyRelation','enemyRelation'):
    for aggregate in ('mean','min','max'): feature(metric+'_'+aggregate,1)
for metric in ('global14','global30','global90','team30','opponent30','playerRate','playerGames','daysSinceUse'):
    for aggregate in ('mean','min','max'): feature(metric+'_'+aggregate,2)
feature('rolePlayerLogMass',2)
feature('rosterMissing',2)
feature('historyGames',2)
feature('patchUnknown',2)
for name in ('pairGlobal','pairTeam','pairStage','roleAssignments','pairRoleOverlap'): feature(name,3)
for tag in ('前排','开团','保护','清线','持续输出','续航'): feature('function_'+tag,3)
for name in ('gameNumber','boLength','ownWins','enemyWins','ownUsed','enemyUsed','candidateEnemyUsed'): feature(name,4)
for role in ROLES: feature('remaining_'+role,4)


def columns(variant='M4'):
    level = int(variant[1:])
    return [i for i,f in enumerate(FEATURES) if f['block']<=level]


def identity(name):
    return int.from_bytes(hashlib.sha256(name.encode()).digest()[:3],'big')


class Snapshot:
    def __init__(self,games,as_of):
        self.as_of=as_of
        self.games=[g for g in games if g['date']<as_of]
        self.cutoff=max((g['date'] for g in self.games),default=None)
        self.action={w:Counter() for w in (14,30,90,0)}
        self.action_total={w:Counter() for w in (14,30,90,0)}
        self.team={w:Counter() for w in (30,0)}
        self.team_total={w:Counter() for w in (30,0)}
        self.stage=Counter();self.stage_total=Counter();self.team_stage=Counter();self.team_stage_total=Counter()
        self.player=Counter();self.player_games=Counter();self.role=Counter();self.role_total=Counter()
        self.pair=Counter();self.team_pair=Counter();self.stage_pair=Counter();self.ally=Counter();self.enemy=Counter()
        self.pick_count=Counter();self.last={};self.rosters={};self.examples=defaultdict(list)
        current=date.fromisoformat(as_of)
        for g in self.games:
            age=(current-date.fromisoformat(g['date'])).days
            for side,team in g['teams'].items():
                rows=g['observedPlayers'][side]
                self.rosters[team]={r['role']:r['player'] for r in rows if r['role'] in ROLES}
                heroes=[r['hero'] for r in rows]
                enemies=[r['hero'] for r in g['observedPlayers'][other(side)]]
                for r in rows:
                    h,role,player=r['hero'],r['role'],r['player']
                    self.player[(player,role,h)]+=1;self.player_games[(player,role)]+=1
                    self.role[(role,h)]+=1;self.role_total[role]+=1
                    self.pick_count[h]+=1;self.last[h]=g['date']
                for a,b in combinations(sorted(heroes),2):
                    self.pair[(a,b)]+=1;self.team_pair[(team,a,b)]+=1
                for h in heroes:
                    for x in heroes:
                        if h!=x:self.ally[(h,x)]+=1
                    for x in enemies:self.enemy[(h,x)]+=1
            for stage,hs in enumerate(g['actions']):
                side,typ,_=STAGES[stage];team=g['teams'][side]
                self.stage_total[stage]+=len(hs);self.team_stage_total[(team,stage)]+=len(hs)
                self.stage_pair[(stage,tuple(hs))]+=1
                self.examples[(stage,tuple(hs))].append(g)
                for w in self.action:
                    if not w or age<=w:
                        self.action[w].update((typ,h) for h in hs);self.action_total[w][typ]+=len(hs)
                for w in self.team:
                    if not w or age<=w:
                        self.team[w].update((team,typ,h) for h in hs);self.team_total[w][(team,typ)]+=len(hs)
                self.stage.update((stage,h) for h in hs);self.team_stage.update((team,stage,h) for h in hs)

    def rate(self,h,role,player,names):
        prior=(self.role[(role,h)]+.5)/(self.role_total[role]+.5*names)
        return (self.player[(player,role,h)]+12*prior)/(self.player_games[(player,role)]+12)


class Features:
    def __init__(self,cat,snapshot,request):
        self.cat,self.snap,self.request=cat,snapshot,request
        self.state=State(cat,request)
        if self.state.stage>=17:raise ValueError('No next stage')
        self.side,self.typ,self.count=STAGES[self.state.stage]
        self.team=self.state.teams[self.side];self.opponent=self.state.teams[other(self.side)]
        target_side=self.side if self.typ=='pick' else other(self.side)
        target_team=self.state.teams[target_side]
        supplied=request.get('rosters',{}).get(target_side,{})
        self.roster=supplied or snapshot.rosters.get(target_team,{})
        self.roster_missing=not bool(supplied)
        self.own=self.state.picks(self.side);self.enemy=self.state.picks(other(self.side))
        self.role_rate={(h,r):snapshot.rate(h,r,self.roster.get(r),len(cat.roles)) for h in cat.roles for r in cat.roles[h]}
        self.values={h:self.hero_values(h) for h in cat.roles}
        self.fixed_dp=self.advance_fixed(self.own) if self.typ=='pick' else {0:1.}
        self.prefix=[self.state.stage,int(self.side=='red'),identity(self.team),identity(self.opponent)]
        self.bo_features=[self.state.game,self.state.bo,self.state.wins[self.team],self.state.wins[self.opponent],
            len(self.state.used[self.team]),len(self.state.used[self.opponent])]
        available=set(cat.roles)-self.state.used[self.team]-set(self.state.banned()+self.own+self.enemy)
        self.remaining=[math.log1p(sum(snapshot.team[0][(self.team,'pick',h)] for h in available if role in cat.roles[h])) for role in ROLES]

    def hero_values(self,h):
        d=self.snap;s=self.state;typ=self.typ;n=len(self.cat.roles)
        global_rate=(d.action[0][(typ,h)]+.5)/(d.action_total[0][typ]+.5*n)
        result={}
        for w,label in [(0,'All'),(14,'14'),(30,'30'),(90,'90')]:
            result['global'+label]=(d.action[w][(typ,h)]+.5)/(d.action_total[w][typ]+.5*n)
        for w,label in [(0,'All'),(30,'30')]:
            result['team'+label]=(d.team[w][(self.team,typ,h)]+12*global_rate)/(d.team_total[w][(self.team,typ)]+12)
        result['stageAll']=(d.stage[(s.stage,h)]+12*global_rate)/(d.stage_total[s.stage]+12)
        result['teamStage']=(d.team_stage[(self.team,s.stage,h)]+12*result['stageAll'])/(d.team_stage_total[(self.team,s.stage)]+12)
        result['opponent30']=(d.team[30][(self.opponent,'pick',h)]+.5)/(d.team_total[30][(self.opponent,'pick')]+.5*n)
        available_roles=set(self.cat.roles[h])
        rates=[self.role_rate[(h,r)] for r in available_roles]
        result['playerRate']=sum(rates)/max(1,len(rates))
        result['playerGames']=math.log1p(sum(d.player_games[(self.roster.get(r),r)] for r in available_roles))
        result['daysSinceUse']=min(365,(date.fromisoformat(s.date)-date.fromisoformat(d.last[h])).days) if h in d.last else 365
        pick_prior=(d.pick_count[h]+.5)/(2*len(d.games)+.5*n)
        for label,context,table in [('allyRelation',self.own,d.ally),('enemyRelation',self.enemy,d.enemy)]:
            relations=[math.log(max(1e-10,(table[(h,x)]+8*pick_prior)/(d.pick_count[x]+8)/pick_prior)) for x in context if x!=h]
            result[label]=sum(relations)/max(1,len(relations)) if typ=='pick' else 0.
        return result

    def advance(self,dp,h):
        nxt=defaultdict(float)
        for mask,mass in dp.items():
            for role in self.cat.roles[h]:
                bit=1<<ROLES.index(role)
                if not mask&bit:nxt[mask|bit]+=mass*self.role_rate[(h,role)]
        return dict(nxt)

    def advance_fixed(self,heroes):
        dp={0:1.}
        for h in heroes:dp=self.advance(dp,h)
        return dp

    def vector(self,heroes):
        hs=tuple(sorted(heroes));d=self.snap
        row=self.prefix+[self.cat.ids[hs[0]],self.cat.ids[hs[1]] if len(hs)==2 else 0,0 if self.typ=='ban' else len(hs)]
        for name in ('globalAll','teamAll','stageAll','teamStage','allyRelation','enemyRelation',
                     'global14','global30','global90','team30','opponent30','playerRate','playerGames','daysSinceUse'):
            vals=[self.values[h][name] for h in hs]
            row.extend([sum(vals)/len(vals),min(vals),max(vals)])
        dp=self.fixed_dp
        for h in hs:dp=self.advance(dp,h)
        row.extend([math.log(max(sum(dp.values()),1e-30)),float(self.roster_missing),math.log1p(len(d.games)),1.])
        pair=hs if len(hs)==2 else ('','')
        row.extend([math.log1p(d.pair[pair]),math.log1p(d.team_pair[(self.team,*pair)]),
                    math.log1p(d.stage_pair[(self.state.stage,hs)]),math.log1p(len(dp)),
                    len(self.cat.roles[hs[0]]&self.cat.roles[hs[1]]) if len(hs)==2 else 0])
        for tag in ('前排','开团','保护','清线','持续输出','续航'):
            row.append(sum(h in TAGS[tag] for h in self.own+hs) if self.typ=='pick' else 0)
        row.extend(self.bo_features+[sum(h in self.state.used[self.opponent] for h in hs)]+self.remaining)
        if len(row)!=len(FEATURES):raise AssertionError('Feature schema mismatch')
        return row

    def matrix(self,groups):
        import numpy as np
        return np.asarray([self.vector(hs) for hs in groups],dtype=np.float32)

    def assignment(self,heroes):
        dp={0:(0.,{})}
        for h in sorted(heroes):
            nxt={}
            for mask,(score,mapping) in dp.items():
                for r in self.cat.roles[h]:
                    bit=1<<ROLES.index(r)
                    if mask&bit:continue
                    proposal=(score+math.log(max(1e-30,self.role_rate[(h,r)])),dict(mapping,**{h:r}))
                    if mask|bit not in nxt or proposal[0]>nxt[mask|bit][0]:nxt[mask|bit]=proposal
            dp=nxt
        return max(dp.values(),key=lambda x:x[0])[1] if dp else {}

    def explain(self,heroes):
        d=self.snap
        reasons=[]
        for h in heroes:
            count=d.team_stage[(self.team,self.state.stage,h)]
            reasons.append(f'{self.team}在该提交阶段使用/禁用{h}有{count}次公开记录；最近30日全联赛该类动作{d.action[30][(self.typ,h)]}次。')
        if len(heroes)==2:
            reasons.append(f'两名英雄在既有完整阵容中同队出现{d.pair[tuple(sorted(heroes))]}次；共现仅是搭配线索。')
        reasons.append(f'当前第{self.state.game}局，本队此前已用{len(self.state.used[self.team])}名英雄；历史统计截至{d.cutoff or "无历史"}。')
        if self.typ=='pick':
            mapping=self.assignment(self.own+tuple(heroes))
            for h in heroes:
                role=mapping.get(h);player=self.roster.get(role)
                count=d.player[(player,role,h)]
                reasons.append(f'{h}可分配至{role or "待确认"}；{player or "名单未知"}对应分路公开使用{count}次。')
        return reasons
