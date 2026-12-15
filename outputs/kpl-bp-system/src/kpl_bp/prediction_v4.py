"""Learned mixture of public-history NEXT-ACTION evidence. No outcome labels.

Weights are fitted offline on a later slice of TRAINING BOs, using statistics
from strictly earlier dates. Runtime inference needs only the standard library.
"""
from collections import Counter,defaultdict
import hashlib
import json
import math
from pathlib import Path

from .strategy_v3 import Evidence as V3Evidence,Adviser as V3Adviser
from .live_recommender import Position,STAGES,other
from .benchmark import grouped_actions

COMPONENTS=('baseline','stage','team','association','neighbours')
LABELS=('旧版阶段预测','阶段组合频次','战队选择偏好','已公开阵容关系','相似历史BP')
MODEL_PATH='config/prediction_v4_model.json'
VERSION='learned-next-action-v4'


def kind(stage):
    return 'ban' if STAGES[stage][1]=='ban' else 'double' if STAGES[stage][2]==2 else 'single'


def normalized(values):
    total=sum(values)
    if total<=0 or not math.isfinite(total):raise ValueError('Invalid prediction distribution')
    return [v/total for v in values]


def fit_mixture(rows,prior_samples=12,iterations=250):
    """Each row contains component probability of the observed action only."""
    if not rows:return [1.,0.,0.,0.,0.]
    weights=[.6,.1,.1,.1,.1]
    for _ in range(iterations):
        totals=[float(prior_samples),0.,0.,0.,0.]
        for row in rows:
            den=sum(w*p for w,p in zip(weights,row))
            for j in range(len(weights)):totals[j]+=weights[j]*row[j]/max(den,1e-300)
        updated=normalized(totals)
        if max(abs(x-y) for x,y in zip(weights,updated))<1e-10:
            weights=updated;break
        weights=updated
    return weights


class Evidence(V3Evidence):
    def _aggregate(self):
        super()._aggregate()
        self.choice_heroes=defaultdict(Counter)
        self.choice_groups=defaultdict(Counter)
        self.pick_uses=Counter();self.ally_uses=Counter();self.enemy_uses=Counter()
        self.prediction_contexts=defaultdict(list)
        for sample in self.latest:
            groups=grouped_actions(sample['bp'])
            teams={s:sample['camps'][c][0]['team_name'] for s,c in [('blue','1'),('red','2')]}
            all_picks={s:tuple(h for i,hs in enumerate(groups) if STAGES[i][:2]==(s,'pick') for h in hs) for s in teams}
            for side in teams:
                for h in all_picks[side]:
                    self.pick_uses[h]+=1
                    self.ally_uses.update((h,x) for x in all_picks[side] if x!=h)
                    self.enemy_uses.update((h,x) for x in all_picks[other(side)])
            p=Position()
            for stage,hs in enumerate(groups):
                side,typ,count=STAGES[stage];hs=tuple(sorted(hs))
                self.choice_heroes[(teams[side],typ)].update(hs)
                self.choice_groups[(teams[side],typ,count)][hs]+=1
                self.prediction_contexts[stage].append(dict(team=teams[side],opponent=teams[other(side)],
                    own=frozenset(p.picks(side)),enemy=frozenset(p.picks(other(side))),
                    bans=frozenset(p.bans()),heroes=hs,date=sample['date'],match=sample['match']))
                p=Position(p.actions+((side,typ,hs),))
        self.predictor_model=None
        model_file=self.root/MODEL_PATH
        if model_file.exists():
            bundle=json.loads(model_file.read_text(encoding='utf-8'))
            if bundle.get('version')!=VERSION or tuple(bundle.get('components',[]))!=COMPONENTS:
                raise ValueError('预测模型格式不匹配，请重新运行训练脚本')
            for typ in ('ban','single','double'):
                ws=bundle['weights'][typ]
                if len(ws)!=len(COMPONENTS) or any(not isinstance(x,(int,float)) or not math.isfinite(x) or x<0 for x in ws) or abs(sum(ws)-1)>1e-6:
                    raise ValueError('预测模型权重无效')
            self.predictor_model=bundle
        model_bytes=json.dumps(self.predictor_model,sort_keys=True,ensure_ascii=False).encode()
        code=b''.join((Path(__file__).parent/name).read_bytes() for name in ('prediction_v4.py','strategy_v4.py'))
        self.v4_code_fingerprint=hashlib.sha256(code).hexdigest()
        self.v4_model_fingerprint=hashlib.sha256((self.model_fingerprint+self.v4_code_fingerprint).encode()+model_bytes).hexdigest()

    def metadata(self):
        meta=super().metadata()
        bundle=self.predictor_model or {}
        meta.update(model=VERSION,modelFingerprint=self.v4_model_fingerprint,
                    implementationFingerprint=self.v4_code_fingerprint,
                    predictorReady=bool(bundle),predictorFit=bundle.get('fit',{}),
                    behaviour='训练期时间隔离学习五种预测证据权重；只预测下一阶段选择，比例未校准',
                    predictionStatus='学习型预测' if bundle else '模型未训练，使用旧版预测')
        return meta


class Predictor(V3Adviser):
    def __init__(self,data,request):
        super().__init__(data,request)
        self.component_cache={}

    def components(self,p):
        if p in self.component_cache:return self.component_cache[p]
        base=V3Adviser.behaviour(self,p)
        if not base:return [],[]
        groups=[hs for hs,_ in base];baseline=[v for _,v in base]
        side,typ,count=STAGES[p.stage];d=self.data;team=self.teams[side];opponent=self.teams[other(side)]
        own,enemy=set(p.picks(side)),set(p.picks(other(side)))
        roster=self.rosters.get(side if typ=='pick' else other(side)) or d.rosters.get(team if typ=='pick' else opponent,{})
        total=sum(d.stage_hero[p.stage].values())+.5*len(d.names)
        rates={h:(d.stage_hero[p.stage][h]+.5)/total for h in d.names}
        team_counts=d.choice_heroes[(team,typ)]
        group_counts=d.choice_groups[(team,typ,count)]
        assoc={};preferences={}
        for h in {h for hs in groups for h in hs}:
            global_rate=(d.pick_uses[h]+1)/(2*len(d.latest)+len(d.names))
            relation=0.
            if typ=='pick':
                for revealed,table,coefficient in [(own,d.ally_uses,.6),(enemy,d.enemy_uses,.4)]:
                    if revealed:
                        ratios=[math.log(max(1e-12,(table[(h,x)]+4*global_rate)/(d.pick_uses[x]+4))/global_rate) for x in revealed]
                        relation+=coefficient*sum(max(-2.,min(2.,v)) for v in ratios)/len(ratios)
            assoc[h]=rates[h]*math.exp(relation)
            familiarity=max((d.player_uses[(roster.get(r),h)]/max(1.,d.player_games[roster.get(r)]) for r in d.roles[h]),default=0.)
            preferences[h]=(team_counts[h]+4*rates[h])*(1+familiarity)
        def jaccard(a,b):return len(a&b)/len(a|b) if a or b else 0.
        neighbours=[];current_bans=set(p.bans())
        allowed=set(groups)
        for row in d.prediction_contexts[p.stage]:
            if row['heroes'] not in allowed:continue
            similarity=4*jaccard(own,row['own'])+3*jaccard(enemy,row['enemy'])+1.5*jaccard(current_bans,row['bans'])
            similarity+=math.log(2.)*(row['team']==team)+math.log(1.5)*(row['opponent']==opponent)
            neighbours.append((similarity,row['date'],row['match'],row['heroes']))
        neighbours.sort(key=lambda x:(-x[0],x[1],x[2],x[3]))
        votes=Counter()
        for score,_,_,hs in neighbours[:32]:votes[hs]+=math.exp(score)
        stage_values=[];team_values=[];association_values=[];neighbour_values=[]
        preference_total=sum(preferences.values())
        for i,hs in enumerate(groups):
            independent=math.prod(rates[h] for h in hs)
            stage_values.append(d.stage_group[p.stage][hs]+12*independent)
            team_values.append(group_counts[hs]+12*math.prod(preferences[h]/preference_total for h in hs))
            association_values.append(math.prod(assoc[h] for h in hs))
            neighbour_values.append(votes[hs]+.1*baseline[i])
        result=(groups,[baseline,normalized(stage_values),normalized(team_values),normalized(association_values),normalized(neighbour_values)])
        self.component_cache[p]=result
        return result

    def learned_distribution(self,p,mode='learned'):
        groups,components=self.components(p)
        if not groups:return []
        model=self.data.predictor_model
        weights=model['weights'][kind(p.stage)] if model and mode=='learned' else [1.,0.,0.,0.,0.]
        values=[sum(w*column[i] for w,column in zip(weights,components)) for i in range(len(groups))]
        return sorted(zip(groups,values),key=lambda x:(-x[1],x[0]))
