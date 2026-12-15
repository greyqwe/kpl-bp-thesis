"""V5 stage-gated predictions, with V4 and earlier baselines selectable."""
from .prediction_v5 import Evidence,VERSION,COMPONENTS,LABELS,VARIANTS,Features,feature_columns
from .strategy_v4 import Adviser as V4Adviser
from .strategy_v3 import Adviser as V3Adviser
from .prediction_v4 import Predictor as V4Predictor,kind
from .live_recommender import STAGES,ROLES


class Adviser(V4Adviser):
    def __init__(self,data,request):
        mode=request.get('predictor','learned')
        if mode not in ('learned','v4','baseline')+VARIANTS[1:]:raise ValueError('预测模式无效')
        super().__init__(data,dict(request,predictor='baseline' if mode=='baseline' else 'learned'))
        self.v5_mode=mode;self.v5_cache={}

    def policy(self,p):
        if self.v5_mode in ('baseline','v4'):return self.v5_mode
        if not self.data.v5_model:return 'v4'
        return self.data.v5_model['selected'][str(p.stage)] if self.v5_mode=='learned' else self.v5_mode

    def coefficients(self,p):
        policy=self.policy(p)
        if policy=='baseline' and self.v5_mode=='baseline':return [1.,0.,0.,0.,0.,0.,0.]
        if policy in ('v4','baseline'):return self.data.predictor_model['weights'][kind(p.stage)]+[0.,0.]
        return self.data.v5_model['variants'][policy][str(p.stage)]

    def behaviour(self,p):
        if p.stage>=len(STAGES):return []
        if p not in self.v5_cache:
            policy=self.policy(p)
            if policy in ('v4','baseline'):
                mode='baseline' if self.v5_mode=='baseline' else 'learned'
                result=V4Predictor.learned_distribution(self,p,mode)
            else:
                groups,columns=feature_columns(self,p);weights=self.coefficients(p)
                result=sorted(((hs,sum(w*column[i] for w,column in zip(weights,columns))) for i,hs in enumerate(groups)),key=lambda x:(-x[1],x[0]))
            self.v5_cache[p]=result
        return self.v5_cache[p]

    def predict(self,p,limit=4):
        rows=V3Adviser.predict(self,p,limit)
        if not rows:return rows
        groups,columns=feature_columns(self,p);index={hs:i for i,hs in enumerate(groups)};weights=self.coefficients(p)
        for row in rows:
            i=index[tuple(row['heroes'])]
            row.update(model=VERSION,predictor=self.v5_mode,stagePolicy=self.policy(p),
                reason='依据已公开BP和对应位置选手记录预测；双选内部两种顺序合并为同一组。',
                predictionFactors=sorted([dict(component=name,label=label,weight=w,contribution=w*column[i])
                    for name,label,w,column in zip(COMPONENTS,LABELS,weights,columns)],key=lambda x:-x['contribution']))
        return rows

    def recommend(self,simulations=64,*,explain=True):
        result=super().recommend(simulations,explain=explain);result['predictor']=self.v5_mode
        if result['completed']:return result
        p=self.position;result['stagePolicy']=self.policy(p)
        if self.requested_ranking=='prediction':
            side,typ,_=STAGES[p.stage];features=Features(self,p)
            for rec in result['recommendations']:
                rec['reasons'][1]=f"本队同阶段采用该组有{self.data.raw_team_groups[(self.teams[side],p.stage,tuple(rec['heroes']))]}条记录；本阶段策略由训练期内部对照选择。"
                if typ=='pick':
                    rec['assignment']=features.best_assignment(p.picks(side)+tuple(rec['heroes'])) or {}
                    rec['reasons'].append('对应分路：'+'、'.join(h+'→'+rec['assignment'].get(h,'待确认') for h in rec['heroes']))
        return result
