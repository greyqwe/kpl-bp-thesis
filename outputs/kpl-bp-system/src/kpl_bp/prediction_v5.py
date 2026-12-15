"""Role-marginalized and conditional pair prediction; frozen V4 untouched."""
from collections import Counter,defaultdict
import hashlib
import json
import math
from pathlib import Path

from .prediction_v4 import Evidence as V4Evidence,normalized,kind
from .live_recommender import ROLES,STAGES

VERSION='role-conditional-next-action-v5'
MODEL_PATH='config/prediction_v5_model.json'
PROTOCOL_PATH='config/prediction_protocol_v5.json'
COMPONENTS=('baseline','stage','team','association','neighbours','roles','conditional')
LABELS=('旧阶段模型','阶段组合频次','战队选择偏好','公开阵容关系','相似历史BP','可行分路与对应选手','条件双选搭配')
VARIANTS=('baseline','role_only','stage_only','conditional_only','combined')


def fit_weights(rows,prior,iterations=250):
    if not rows:return normalized(prior)
    size=len(prior);weights=normalized([p+1 for p in prior])
    for _ in range(iterations):
        totals=list(prior)
        for row in rows:
            den=max(1e-300,sum(w*p for w,p in zip(weights,row)))
            for j in range(size):totals[j]+=weights[j]*row[j]/den
        new=normalized(totals)
        if max(abs(x-y) for x,y in zip(weights,new))<1e-10:return new
        weights=new
    return weights


def fit_variants(rows,base_weights,protocol):
    """Produce seven-component coefficients for every ablation and stage."""
    by_kind={k:[r for r in rows if kind(r['stage'])==k] for k in ('ban','single','double')}
    models={v:{} for v in VARIANTS}
    def base_prob(row):return sum(w*p for w,p in zip(base_weights[kind(row['stage'])],row['probabilities'][:5]))
    shared={}
    for k,rs in by_kind.items():
        shared[k]={}
        for v,indices in [('role_only',[5]),('conditional_only',[6]),('combined',[5,6])]:
            inputs=[[base_prob(r)]+[r['probabilities'][i] for i in indices] for r in rs]
            shared[k][v]=fit_weights(inputs,[protocol['kind_prior_samples']]+[0.]*len(indices),protocol['iterations'])
    for stage in range(len(STAGES)):
        k=kind(stage);rs=[r for r in rows if r['stage']==stage];base=list(base_weights[k])
        models['baseline'][str(stage)]=base+[0.,0.]
        models['stage_only'][str(stage)]=fit_weights([r['probabilities'][:5] for r in rs],
            [protocol['stage_prior_samples']*w for w in base],protocol['iterations'])+[0.,0.]
        for v,indices in [('role_only',[5]),('conditional_only',[6]),('combined',[5,6])]:
            blend=shared[k][v]
            if v=='combined':
                inputs=[[base_prob(r)]+[r['probabilities'][i] for i in indices] for r in rs]
                blend=fit_weights(inputs,[protocol['stage_prior_samples']*w for w in blend],protocol['iterations'])
            coeff=[blend[0]*w for w in base]+[0.,0.]
            for weight,index in zip(blend[1:],indices):coeff[index]=weight
            models[v][str(stage)]=coeff
    return models


class Evidence(V4Evidence):
    def _aggregate(self):
        super()._aggregate()
        self.role_player_uses=Counter();self.role_player_games=Counter();self.role_totals=Counter()
        for sample in self.latest:
            for players in sample['camps'].values():
                for row in players:
                    r=row['position_desc'];player=row['player_name'];h=row['hero_name']
                    self.role_player_uses[(player,r,h)]+=1
                    self.role_player_games[(player,r)]+=1;self.role_totals[r]+=1
        self.v5_protocol=json.loads((self.root/PROTOCOL_PATH).read_text(encoding='utf-8'))
        path=self.root/MODEL_PATH;self.v5_model=json.loads(path.read_text(encoding='utf-8')) if path.exists() else None
        if self.v5_model:
            if self.v5_model.get('version')!=VERSION:raise ValueError('V5模型版本不匹配')
            for variant in VARIANTS:
                for stage in range(len(STAGES)):
                    ws=self.v5_model['variants'][variant][str(stage)]
                    if len(ws)!=7 or any(not math.isfinite(w) or w<0 for w in ws) or abs(sum(ws)-1)>1e-6:
                        raise ValueError('V5预测权重无效')
            if any(v not in VARIANTS for v in self.v5_model['selected'].values()):raise ValueError('阶段选择无效')
        code=b''.join((Path(__file__).parent/name).read_bytes() for name in ('prediction_v5.py','strategy_v5.py'))
        self.v5_code_fingerprint=hashlib.sha256(code).hexdigest()
        bundle=json.dumps(self.v5_model,sort_keys=True,ensure_ascii=False).encode()
        self.v5_model_fingerprint=hashlib.sha256((self.v4_model_fingerprint+self.v5_code_fingerprint).encode()+bundle+(self.root/PROTOCOL_PATH).read_bytes()).hexdigest()

    def metadata(self):
        meta=super().metadata();bundle=self.v5_model or {}
        meta.update(model=VERSION,modelFingerprint=self.v5_model_fingerprint,
            implementationFingerprint=self.v5_code_fingerprint,predictorReady=bool(bundle),
            predictorFit=bundle.get('fit',{}),stagePolicies=bundle.get('selected',{}),
            predictionStatus='V5 分阶段预测' if bundle else 'V5尚未训练，使用V4',
            behaviour='按可行分路匹配选手；条件双选合并两种计算顺序；阶段策略仅在训练期内部选择，比例未校准')
        return meta


class Features:
    """No outcome features. Sum over feasible role assignments, never max across unrelated players."""
    def __init__(self,adviser,p):
        self.a=adviser;self.p=p;self.d=adviser.data
        self.side=STAGES[p.stage][0];self.team=adviser.teams[self.side]
        self.roster=adviser.rosters.get(self.side) or self.d.rosters.get(self.team,{})
        self.score_cache={}

    def role_score(self,h,role):
        key=(h,role)
        if key not in self.score_cache:
            player=self.roster.get(role);cfg=self.d.v5_protocol
            n=sum(role in self.d.roles[x] for x in self.d.names)
            prior=(self.d.role_uses[(h,role)]+cfg['role_global_pseudocount'])/(self.d.role_totals[role]+cfg['role_global_pseudocount']*max(1,n))
            alpha=cfg['role_smoothing']
            self.score_cache[key]=(self.d.role_player_uses[(player,role,h)]+alpha*prior)/(self.d.role_player_games[(player,role)]+alpha)
        return self.score_cache[key]

    def advance(self,dp,h):
        result=defaultdict(float)
        for mask,mass in dp.items():
            for role in sorted(self.d.roles[h]):
                bit=1<<ROLES.index(role)
                if not mask&bit:result[mask|bit]+=mass*self.role_score(h,role)
        return dict(result)

    def role_distribution(self,groups):
        dp={0:1.}
        for h in sorted(self.p.picks(self.side)):dp=self.advance(dp,h)
        values=[]
        for hs in groups:
            after=dp
            for h in hs:after=self.advance(after,h)
            values.append(sum(after.values()))
        return normalized(values)

    def best_assignment(self,heroes):
        dp={0:(0.,{})}
        for h in sorted(heroes):
            nxt={}
            for mask,(score,mapping) in dp.items():
                for role in sorted(self.d.roles[h]):
                    bit=1<<ROLES.index(role)
                    if mask&bit:continue
                    value=score+math.log(max(self.role_score(h,role),1e-300))
                    if mask|bit not in nxt or value>nxt[mask|bit][0]:nxt[mask|bit]=(value,dict(mapping,**{h:role}))
            dp=nxt
        return max(dp.values(),key=lambda x:x[0])[1] if dp else None


def feature_columns(adviser,p):
    if not hasattr(adviser,'v5_feature_cache'):adviser.v5_feature_cache={}
    if p in adviser.v5_feature_cache:return adviser.v5_feature_cache[p]
    groups,columns=adviser.components(p)
    if not groups:return [],[]
    if STAGES[p.stage][1]=='ban':result=(groups,columns+[columns[0],columns[0]])
    else:
        roles=Features(adviser,p).role_distribution(groups)
        conditional=roles
        if STAGES[p.stage][2]==2:
            first=Counter();role_marginal=Counter()
            for hs,b,r in zip(groups,columns[0],roles):
                for h in hs:first[h]+=b/2;role_marginal[h]+=r/2
            totals=Counter();directed=[];alpha=adviser.data.v5_protocol['pair_smoothing']
            for (a,b),mass in zip(groups,roles):
                compatibility=math.sqrt(max(1e-20,mass/(role_marginal[a]*role_marginal[b])))
                values=[]
                for x,y in [(a,b),(b,a)]:
                    prior=(adviser.data.pick_uses[y]+1)/(2*len(adviser.data.latest)+len(adviser.data.names))
                    relation=(adviser.data.ally_uses[(x,y)]+alpha*prior)/(adviser.data.pick_uses[x]+alpha)/prior
                    score=first[y]*min(5.,max(.2,relation))*compatibility
                    totals[x]+=score;values.append(score)
                directed.append(values)
            conditional=normalized([first[a]*values[0]/totals[a]+first[b]*values[1]/totals[b]
                for (a,b),values in zip(groups,directed)])
        result=(groups,columns+[roles,conditional])
    adviser.v5_feature_cache[p]=result
    return result
