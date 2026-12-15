"""Optional V8.1 runtime with full action scoring and explicit historical evidence."""
from datetime import datetime, timezone, timedelta
import math
from .ban_role_policy import Adviser as PreviousAdviser, Evidence as PreviousEvidence, opponent_role_policy
from .bundle_v8_1 import availability
from .live_recommender import STAGES, ROLES, other


class Evidence(PreviousEvidence):
    def _aggregate(self):
        super()._aggregate()
        self.v8_status=availability(self.root)
        self.v8_bundle=None

    def metadata(self):
        return dict(super().metadata(),v8=self.v8_status)


class Adviser(PreviousAdviser):
    def __init__(self,data,request):
        self.v8_requested=request.get('predictor')=='v8'
        if self.v8_requested and request.get('ranking','prediction')!='prediction':
            raise ValueError('V8.1用于真实选择预测，请选择预测用途')
        self.v8_request=dict(request);self.v8_cache={};self.v8_builders={};self.v8_active=False;self.v8_fallback=None
        super().__init__(data,dict(request,predictor='learned') if self.v8_requested else request)
        if self.v8_requested:
            try:
                from .bundle_v8_1 import Bundle
                if not getattr(data,'v8_bundle',None):data.v8_bundle=Bundle(data.root)
                self.v8_bundle=data.v8_bundle;self.v8_active=True
            except (ImportError,OSError,ValueError,KeyError) as exc:self.v8_fallback=str(exc)

    def v8_builder(self,p):
        if p not in self.v8_builders:
            day=self.draft_date or datetime.now(timezone(timedelta(hours=8))).date().isoformat()
            request=dict(self.v8_request,draftDate=day,actions=[list(hs) for _,_,hs in p.actions])
            self.v8_builders[p]=self.v8_bundle.builder(request)
        return self.v8_builders[p]

    def ban_policy(self,p):
        if not self.v8_active:return super().ban_policy(p)
        result=dict(super().ban_policy(p))
        if p.stage<len(STAGES) and STAGES[p.stage][1]=='ban':
            b=self.v8_builder(p);target=other(STAGES[p.stage][0])
            result.update(opponent_role_policy(p.picks(target),self.legal(p),b.snap.roles))
            if not self.ban_role_filter:result['excluded']=[]
            result['excludedCount']=len(result['excluded'])
            result['recommendedCandidateCount']=len(self.legal(p))-result['excludedCount']
            result['notice']=(f'按冻结历史分路保留摇摆可能；排除{result["excludedCount"]}个只能补入已锁定位置的Ban目标。'
                              '这是建议筛选，不限制手动禁用；不代表真实禁用绝不会发生。')
            result['roleSource']='frozen_historical_observations'
        return result

    def v8_ranked(self,p):
        if p.stage>=len(STAGES):return []
        if p not in self.v8_cache:
            b=self.v8_builder(p);groups=b.state.groups();values=self.v8_bundle.scores(b,groups)
            peak=max(values,default=0);raw=[math.exp(max(-700,float(v)-peak)) for v in values];total=sum(raw) or 1
            excluded=set(self.ban_policy(p)['excluded'])
            self.v8_cache[p]=sorted([(hs,float(v),w/total) for hs,v,w in zip(groups,values,raw)
                                     if not excluded.intersection(hs)],key=lambda r:(-r[1],r[0]))
        return self.v8_cache[p]

    def behaviour(self,p):
        if self.v8_active:return [(hs,w) for hs,_,w in self.v8_ranked(p)]
        return super().behaviour(p)

    def runtime_metadata(self,metadata):
        result=super().runtime_metadata(metadata)
        if self.v8_active and self.v8_bundle.manifest.get('productFilterDevelopment'):
            result['recommendationPolicy'].update(evaluated=True,evaluationProfile='observed_10ban_old_development',
                                                  roleSource='frozen_historical_observations')
            result['predictionStatus']='V8.1旧开发候选；Ban筛选已有旧数据对照，非新赛事验证'
        return result

    def predict(self,p,limit=4):
        if not self.v8_active:return super().predict(p,limit)
        if p.stage>=len(STAGES):return []
        side,typ,_=STAGES[p.stage]
        return [dict(heroes=list(hs),score=value,share=weight,side=side,type=typ,predictor='v8',
                     reason='依据冻结截止前的公开历史、可行分路与完整动作排序。',predictionFactors=[])
                for hs,value,weight in self.v8_ranked(p)[:limit]]

    def reasons(self,b,hs):
        stage=b.state.stage
        exact=b.snap.examples[(stage,tuple(hs))]
        same=sum(g['teams'][b.side]==b.team for g in exact)
        result=[f'完整方案排序综合阶段偏好、对应选手、公开阵容与可选机会；历史统计截至{b.snap.cutoff or "无历史"}。',
                f'{b.team}在这一提交阶段采用完整方案有{same}条原始记录；所有队伍共有{len(exact)}条。']
        if b.typ=='pick':
            mapping=b.assignment(b.own+hs)
            result.append('预测分路：'+'、'.join(f'{h}→{mapping.get(h,"分路待确认")}' for h in hs)+'；保留摇摆可能。')
            facts=[]
            for h in hs:
                role=mapping.get(h);player=b.roster.get(role)
                if not player:continue
                observed=[r for g in b.snap.games for rows in g['observedPlayers'].values() for r in rows
                          if r['player']==player and r['role']==role]
                facts.append(f'{player}在{role}的此前{len(observed)}条公开记录中，使用{h}有{sum(r["hero"]==h for r in observed)}次')
            if facts:result.append('；'.join(facts)+'。这是公开使用次数，不是训练赛熟练度；本场首发需核对。')
        else:
            policy=self.ban_policy(self.position)
            result.append(policy['notice'] if policy['applicable'] else '根据对手公开选择及其历史英雄池评估禁用目标。')
        result.append(f'当前第{b.state.game}局；本队系列赛已用{len(b.state.used[b.team])}名英雄。')
        return result

    def recommend(self,simulations=64,*,explain=True):
        if not self.v8_active or self.over or self.position.stage>=len(STAGES):
            result=super().recommend(simulations,explain=explain)
            if self.v8_fallback:result.update(requestedPredictor='v8',fallback=dict(fromModel='v8',toModel='learned',reason=self.v8_fallback))
            return result
        p=self.position;b=self.v8_builder(p);ranked=self.v8_ranked(p);manifest=self.v8_bundle.manifest
        historical=b.state.date<manifest['trainBefore']
        recs=[];policy=self.ban_policy(p)
        for hs,score,share in ranked[:8]:
            cases=b.snap.examples[(p.stage,tuple(hs))]
            examples=[]
            for g in sorted(cases,key=lambda g:(g['teams'][b.side]!=b.team,-int(g['date'].replace('-',''))))[:3]:
                prior={side:[] for side in ('blue','red')}
                for i,action in enumerate(g['actions'][:p.stage]):
                    side,typ,_=STAGES[i]
                    if typ=='pick':prior[side].extend(action)
                own=prior[b.side];enemy=prior[other(b.side)]
                examples.append(dict(date=g['date'],team=g['teams'][b.side],opponent=g['teams']['red' if b.side=='blue' else 'blue'],
                                     stage=p.stage+1,type=b.typ,heroes=list(hs),own=own,enemy=enemy,sameTeam=g['teams'][b.side]==b.team,
                                     sharedRevealedHeroes=len(set(own)&set(b.own))+len(set(enemy)&set(b.enemy)),
                                     match=g['match'],battle=g['battle'],sourceURL=g.get('source',{}).get('url')))
            rec=dict(heroes=list(hs),rankingScore=score,predictionShare=share,modelVersion='v8.1',
                     scoreParts={},assignment=b.assignment(b.own+hs) if b.typ=='pick' else {},
                     reasons=self.reasons(b,hs),risks=['这是旧数据开发候选，尚未完成新赛事独立验证。','比赛服版本与当前首发仍需核验。']+
                         (['回放日期早于本模型训练截止，不能作为当时可获得模型的事前预测。'] if historical else []),
                     historicalCases=examples,historicalCaseNotice='案例仅来自冻结截止前的历史资料；不是因果克制证明。',
                     responses=[])
            if policy['applicable']:rec['banRoleReason']='对方已锁定分路的纯位置英雄已从Ban建议中排除。'
            recs.append(rec)
        filter_report=manifest.get('productFilterDevelopment')
        development=filter_report['metrics'] if self.ban_role_filter and filter_report else manifest['development']
        meta=dict(self.data.metadata(),model='kpl-top8-v8.1',modelFingerprint=manifest['fingerprint'],
                  sourceFingerprint=manifest['fingerprint'],cutoff=b.snap.cutoff,valid_bp_games=len(b.snap.games),
                  predictionStatus='V8.1旧数据开发候选',development=development,baseDevelopment=manifest['development'],
                  developmentIncludesBanFilter=bool(self.ban_role_filter and filter_report),
                  developmentRuleProfile='observed_10ban',
                  trainBefore=manifest['trainBefore'],configuration=manifest['configuration'],calibrated=False,historicalReplay=historical,
                  forecastOnDemand=True,
                  missing=['当前比赛服补丁尚未完整核验','当前首发需确认','独立新赛事评估未完成'])
        return dict(recommendations=recs,legal=self.legal(p),completed=False,stage=p.stage,stageSpec=STAGES[p.stage],
                    ranking='prediction',predictor='v8',stagePolicy='v8_joint_action',metadata=self.runtime_metadata(meta),
                    candidateCount=len(ranked),currentPrediction=self.predict(p,8),banRolePolicy=policy,
                    assignments={s:self.assignment(p.picks(s),s) for s in ('blue','red')},
                    predictionSummary=dict(shownCount=len(recs),candidateCount=len(ranked),calibrated=False,
                                           note='排序分用于比较方案，当前不显示逐次精确覆盖概率。'),
                    generatedAt=datetime.now(timezone.utc).isoformat(),ruleProfile=self.rule_profile)
