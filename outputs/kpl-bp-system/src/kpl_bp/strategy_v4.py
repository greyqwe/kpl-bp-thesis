"""V4: next grouped-action prediction is a first-class UI workflow."""
from datetime import datetime,timezone
import math

from .prediction_v4 import Evidence,Predictor,VERSION,COMPONENTS,LABELS,kind
from .strategy_v3 import Adviser as V3Adviser
from .live_recommender import STAGES,ROLES


class Adviser(Predictor):
    def __init__(self,data,request):
        self.requested_ranking=request.get('ranking','prediction')
        self.prediction_mode=request.get('predictor','learned')
        if self.requested_ranking not in ('prediction','evidence','search') or self.prediction_mode not in ('learned','baseline'):
            raise ValueError('预测或推荐模式无效')
        super().__init__(data,dict(request,ranking='evidence' if self.requested_ranking=='prediction' else self.requested_ranking))
        self.learned_cache={}

    def behaviour(self,p):
        if p not in self.learned_cache:self.learned_cache[p]=self.learned_distribution(p,self.prediction_mode)
        return self.learned_cache[p]

    def predict(self,p,limit=4):
        rows=V3Adviser.predict(self,p,limit)
        if p.stage>=len(STAGES):return rows
        groups,columns=self.components(p);index={hs:i for i,hs in enumerate(groups)}
        weights=self.data.predictor_model['weights'][kind(p.stage)] if self.data.predictor_model and self.prediction_mode=='learned' else [1.,0.,0.,0.,0.]
        for row in rows:
            i=index[tuple(sorted(row['heroes']))]
            contributions=[dict(component=name,label=label,weight=w,contribution=w*column[i]) for name,label,w,column in zip(COMPONENTS,LABELS,weights,columns)]
            row.update(model=VERSION,predictor=self.prediction_mode,
                reason='根据当前公开BP、队伍历史偏好和同阶段组合记录预测；不使用当前局未来动作或胜负。',
                predictionFactors=sorted(contributions,key=lambda x:-x['contribution']))
        return rows

    def recommend(self,simulations=64,*,explain=True):
        if self.requested_ranking!='prediction' or self.over or self.position.stage>=len(STAGES):
            result=super().recommend(simulations,explain=explain)
            result['predictor']=self.prediction_mode
            return result
        p=self.position;side,typ,_=STAGES[p.stage]
        limit=max(8,min(12,int(self.request.get('limit',8))))
        options=self.predict(p,limit);distribution=self.behaviour(p)
        recs=[]
        for row in options:
            hs=tuple(row['heroes']);prob=row['share']
            reasons=[row['reason'],f"本队同阶段采用该组有{row['rawTeamSamples']}条原始记录；训练权重按Ban、单选、双选分别学习。"]
            reasons.append('本方案的主要预测依据：'+'、'.join(x['label'] for x in row['predictionFactors'][:3]))
            cases=self.historical_cases(p,hs) if explain else []
            recs.append(dict(heroes=list(hs),predictionShare=prob,evidenceScore=prob,decisionScore=prob,
                scoreParts={x['label']:x['contribution'] for x in row['predictionFactors']},
                assignment=(self.assignment(p.picks(side)+hs,side) or {}) if typ=='pick' else {},
                reasons=reasons,risks=[row['evidenceStatus'],'公开赛记录不能反映训练赛熟练度与临场计划。'],
                responses=self.predict(self.apply(p,hs)) if explain else [],historicalCases=cases,
                historicalCaseNotice='仅列训练快照内同阶段采用记录。' if cases else '训练快照中没有该组同阶段实例；模型通过其他预测证据估计。'))
        mass=sum(v for _,v in distribution[:8])
        return dict(recommendations=recs,legal=self.legal(p),completed=False,stage=p.stage,
            stageSpec=STAGES[p.stage],ranking='prediction',predictor=self.prediction_mode,
            metadata=self.data.metadata(),candidateCount=len(distribution),
            currentPrediction=self.predict(p,8) if explain else [],
            predictionSummary=dict(shownMass=mass,otherMass=max(0.,1-mass),shownCount=min(8,len(distribution)),
                candidateCount=len(distribution),calibrated=False),
            generatedAt=datetime.now(timezone.utc).isoformat(),
            assignments={s:self.assignment(p.picks(s),s) for s in ('blue','red')})
