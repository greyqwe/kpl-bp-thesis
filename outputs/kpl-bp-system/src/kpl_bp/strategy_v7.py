"""Optional V7 behaviour predictor; V6/V5 stays the default and explicit fallback."""
from datetime import datetime,timezone,timedelta,date
from .workspace_v6 import Evidence as V6Evidence,Adviser as V6Adviser
from .live_recommender import STAGES,ROLES,other
from .features_v7 import Features
from .prediction_v7 import ModelBundle,availability,softmax,VERSION
from .experiment_v7 import read


class Evidence(V6Evidence):
    def _aggregate(self):
        super()._aggregate()
        self.v7_status=availability(self.root)
        self.v7_bundle=None
        path=self.root/'outputs/bp-prediction-v7-development/results.json'
        if path.exists() and self.v7_status.get('ready'):
            report=read(path)
            if report.get('modelFingerprint')==self.v7_status.get('modelFingerprint'):
                self.v7_status['developmentComparison']={name:report['metrics'][name]['all'] for name in ('B1','M4')}

    def metadata(self):
        return dict(super().metadata(),v7=self.v7_status)


class Adviser(V6Adviser):
    def __init__(self,data,request):
        self.rule_profile=request.get('ruleProfile','local')
        if self.rule_profile not in ('local','observed_10ban'):raise ValueError('BP规则档案无效')
        self.v7_requested=request.get('predictor')=='v7'
        self.v7_active=False;self.v7_fallback=None;self.v7_cache={};self.feature_cache={}
        self.original_request=dict(request)
        if self.v7_requested and request.get('ranking','prediction')!='prediction':
            raise ValueError('V7用于预测真实选择，请选择预测用途')
        if self.v7_requested:
            try:
                if not data.v7_status.get('ready'):raise ValueError(data.v7_status.get('reason','V7不可用'))
                if data.v7_bundle is None:data.v7_bundle=ModelBundle(data.root)
                self.bundle=data.v7_bundle;self.v7_active=True
            except (ImportError,ValueError,OSError,RuntimeError) as exc:self.v7_fallback=str(exc)
        super().__init__(data,dict(request,predictor='learned') if self.v7_requested else request)

    def legal(self,p):
        if self.rule_profile=='local':return super().legal(p)
        if p.stage>=17:return []
        side,typ,_=STAGES[p.stage]
        blocked=set(p.bans()+p.picks('blue')+p.picks('red'))
        if typ=='pick':blocked|=self.used[self.teams[side]]
        return [h for h in self.data.names if h not in blocked and self.family_compatible(p,(h,)) and self.released(h)]

    def features(self,p):
        if p not in self.feature_cache:
            day=self.draft_date or datetime.now(timezone(timedelta(hours=8))).date().isoformat()
            date.fromisoformat(day)
            request=dict(self.original_request,draftDate=day,actions=[list(hs) for _,_,hs in p.actions])
            self.feature_cache[p]=Features(self.bundle.cat,self.bundle.snapshot(day),request)
        return self.feature_cache[p]

    def groups(self,p):
        if self.v7_active:return self.features(p).state.groups() if p.stage<17 else []
        return super().groups(p)

    def ranked(self,p):
        if p not in self.v7_cache:
            builder=self.features(p);groups=builder.state.groups()
            if not groups:self.v7_cache[p]=[]
            else:
                values=self.bundle.scores(builder,groups)
                weights=softmax(values)
                self.v7_cache[p]=sorted(zip(groups,values.tolist(),weights),key=lambda v:(-v[1],v[0]))
        return self.v7_cache[p]

    def behaviour(self,p):
        if self.v7_active:return [(hs,w) for hs,_,w in self.ranked(p)] if p.stage<17 else []
        return super().behaviour(p)

    def predict(self,p,limit=4):
        if not self.v7_active:return super().predict(p,limit)
        if p.stage>=17:return []
        builder=self.features(p);side,typ,_=STAGES[p.stage]
        return [dict(heroes=list(hs),score=score,share=weight,side=side,type=typ,model=VERSION,predictor='v7',
            scoreType='ranking_softmax',reason='按时序公开统计、对应选手分路与完整组合特征学习排序。',
            rawTeamSamples=sum(g['teams'][side]==self.teams[side] for g in builder.snap.examples[(p.stage,hs)]),
            predictionFactors=[],evidenceStatus='历史偏好样本；补丁、当前首发和当前赛事准入尚未完整核验')
            for hs,score,weight in self.ranked(p)[:limit]]

    def metadata(self,p):
        builder=self.features(p);m=self.data.metadata()
        historical=builder.state.date<=self.bundle.manifest['trainThrough']
        return dict(m,model=VERSION,modelFingerprint=self.bundle.manifest['fingerprint'],
            valid_bp_games=len(builder.snap.games),cutoff=builder.snap.cutoff or '无历史',
            predictionStatus='V7组合排序实验（尚未完成新比赛事前验证）',
            predictorFit=dict(trainGames=self.bundle.manifest['trainGames'],trainThrough=self.bundle.manifest['trainThrough']),
            scoreType='ranking_softmax',calibrated=False,ruleProfile=self.rule_profile,historicalReplay=historical,
            sourceFingerprint=self.bundle.manifest['fingerprint'],
            missing=['补丁未核验','当前名单需人工确认；历史回放不用当前局赛后名单','无训练赛熟练度和临场计划','未完成新比赛事前验证']+
                (['回放日期不晚于模型训练截止，不能称为当时可获得模型的事前预测'] if historical else []))

    def cases(self,builder,hs):
        result=[];stage=builder.state.stage;side,typ,_=STAGES[stage]
        for g in reversed(builder.snap.examples[(stage,hs)]):
            own=[h for i,x in enumerate(g['actions'][:stage]) if STAGES[i][:2]==(side,'pick') for h in x]
            enemy=[h for i,x in enumerate(g['actions'][:stage]) if STAGES[i][:2]==(other(side),'pick') for h in x]
            result.append(dict(date=g['date'],team=g['teams'][side],opponent=g['teams'][other(side)],
                stage=stage+1,type=typ,heroes=list(hs),own=own,enemy=enemy,sameTeam=g['teams'][side]==builder.team,
                sharedRevealedHeroes=len(set(own)&set(builder.own))+len(set(enemy)&set(builder.enemy)),
                match=g['match'],battle=g['battle']))
        return sorted(result,key=lambda r:(not r['sameTeam'],-r['sharedRevealedHeroes'],r['date']))[:3]

    def recommend(self,simulations=64,*,explain=True):
        if not self.v7_active or self.over or self.position.stage>=17:
            result=super().recommend(simulations,explain=explain)
        else:
            try:
                p=self.position;builder=self.features(p);limit=max(8,min(12,int(self.request.get('limit',8))))
                options=self.predict(p,limit);recs=[]
                for row in options:
                    hs=tuple(row['heroes'])
                    recs.append(dict(heroes=list(hs),rankingScore=row['score'],predictionShare=row['share'],
                        evidenceScore=row['score'],decisionScore=row['score'],scoreParts={},
                        assignment=builder.assignment(builder.own+hs) if builder.typ=='pick' else {},
                        reasons=builder.explain(hs),risks=['实验排序分数不是选择概率或胜率。','当前补丁、当前首发与赛事准入需核验。'],
                        responses=[],historicalCases=self.cases(builder,hs) if explain else [],
                        historicalCaseNotice='只列统计截止日期前的完整比赛；共现不是因果克制。'))
                ranked=self.ranked(p);mass=sum(w for _,_,w in ranked[:8])
                result=dict(recommendations=recs,legal=self.legal(p),completed=False,stage=p.stage,stageSpec=STAGES[p.stage],
                    ranking='prediction',predictor='v7',requestedPredictor='v7',stagePolicy='joint_ranker',
                    metadata=self.metadata(p),candidateCount=len(ranked),currentPrediction=self.predict(p,8),
                    predictionSummary=dict(shownMass=mass,otherMass=max(0,1-mass),shownCount=min(8,len(ranked)),
                        candidateCount=len(ranked),calibrated=False,scoreType='ranking_softmax'),
                    assignments={s:self.assignment(p.picks(s),s) for s in ('blue','red')},
                    generatedAt=datetime.now(timezone.utc).isoformat(),ruleProfile=self.rule_profile)
            except (ImportError,ValueError,OSError,RuntimeError) as exc:
                self.v7_active=False;self.v7_fallback=str(exc)
                result=super().recommend(simulations,explain=explain)
        result['ruleProfile']=self.rule_profile
        if self.v7_fallback:
            result.update(requestedPredictor='v7',predictor='learned',fallback=dict(fromModel='v7',toModel='learned',reason=self.v7_fallback))
        return result
