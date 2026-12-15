"""V3 correctness and evidence inspection. V1/V2 remain frozen baselines.

No learned weights or retrospective validation gains are claimed by this
version. Choice behaviour is intentionally unchanged; provenance and a
self-pair scoring bug are improved independently of outcome labels.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from .strategy_v2 import Evidence as V2Evidence, Adviser as V2Adviser
from .live_recommender import Adviser as BaseAdviser, Position, STAGES, ROLES, other
from .benchmark import grouped_actions

VERSION = "auditable-bp-v3"


class Evidence(V2Evidence):
    def _aggregate(self):
        super()._aggregate()
        self.stage_cases = defaultdict(list)
        self.raw_team_groups = Counter()
        for sample in self.latest:
            try:
                actions = grouped_actions(sample['bp'])
            except ValueError:
                continue
            teams = {s: sample['camps'][c][0]['team_name'] for s,c in (('blue','1'),('red','2'))}
            p = Position()
            for stage,(side,typ,_) in enumerate(STAGES):
                hs = tuple(sorted(actions[stage]))
                self.raw_team_groups[(teams[side],stage,hs)] += 1
                self.stage_cases[(stage,hs)].append(dict(
                    date=sample['date'], league=sample['league'], match=sample['match'], battle=sample['battle'],
                    team=teams[side], opponent=teams[other(side)], side=side, type=typ,
                    own=list(p.picks(side)), enemy=list(p.picks(other(side))), heroes=list(hs)))
                p = Position(p.actions+((side,typ,hs),))
        # Stable source/implementation IDs allow exports to identify the model
        # and input snapshot. They are fingerprints, NOT tamper-proof receipts.
        source=json.dumps(dict(samples=self.latest,roles={h:sorted(self.roles[h]) for h in self.names}),
                          ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
        self.source_fingerprint=hashlib.sha256(source).hexdigest()
        implementation=b''.join((Path(__file__).parent/name).read_bytes() for name in
                                ('live_recommender.py','strategy_v2.py','strategy_v3.py','benchmark.py'))
        self.implementation_fingerprint=hashlib.sha256(implementation).hexdigest()
        self.model_fingerprint=hashlib.sha256((self.source_fingerprint+self.implementation_fingerprint).encode()).hexdigest()

    def metadata(self):
        meta=super().metadata()
        meta.update(model=VERSION,modelFingerprint=self.model_fingerprint,
                    sourceFingerprint=self.source_fingerprint,implementationFingerprint=self.implementation_fingerprint,
                    patchStatus='比赛补丁尚未核验；日期衰减不能替代版本识别')
        return meta


class Adviser(V2Adviser):
    def hero_score(self,h,side,p):
        # Rating a locked hero must not dilute its ally association by treating
        # that hero as its own teammate. Keep the double-pick's OTHER member.
        key=(h,side,p)
        if key not in self.hero_cache:
            context=Position(tuple((s,t,tuple(x for x in hs if not (s==side and t=='pick' and x==h)))
                                   for s,t,hs in p.actions))
            self.hero_cache[key]=BaseAdviser.hero_score(self,h,side,context)
        return self.hero_cache[key]

    def historical_cases(self,p,heroes,limit=3):
        side,typ,_=STAGES[p.stage]
        own,enemy=set(p.picks(side)),set(p.picks(other(side)))
        result=[]
        for raw in self.data.stage_cases[(p.stage,tuple(sorted(heroes)))]:
            overlap=len(own & set(raw['own']))+len(enemy & set(raw['enemy']))
            result.append(dict(raw,sameTeam=raw['team']==self.teams[side],
                               sharedRevealedHeroes=overlap,stage=p.stage+1,
                               note='仅为训练快照内同阶段选用记录，不证明战术优劣或因果克制'))
        result.sort(key=lambda x:(-int(x['sameTeam']),-x['sharedRevealedHeroes'],x['date'],x['battle']))
        return result[:limit]

    def predict(self,p,limit=4):
        options=super().predict(p,limit)
        if p.stage>=len(STAGES):return options
        side=STAGES[p.stage][0]
        for row in options:
            hs=tuple(sorted(row['heroes']))
            raw=self.data.raw_team_groups[(self.teams[side],p.stage,hs)]
            row.update(rawTeamSamples=raw,
                       evidenceStatus='本队同阶段样本不足' if raw<3 else '有本队同阶段记录（不等于高置信）')
        return options

    def recommend(self,simulations=64,*,explain=True):
        result=super().recommend(simulations,explain=explain)
        result['generatedAt']=datetime.now(timezone.utc).isoformat()
        if result['completed']:return result
        p=self.position
        if explain:
            distribution=self.behaviour(p)
            shown=distribution[:8]
            mass=sum(prob for _,prob in shown)
            result['predictionSummary']=dict(shownMass=mass,otherMass=max(0.,1-mass),
                 candidateCount=len(distribution),shownCount=len(shown),calibrated=False,
                 note='比例仅是未校准的模型相对倾向；样本提示不是置信区间，未展示组合也可能被选')
            for rec in result['recommendations']:
                rec['historicalCases']=self.historical_cases(p,tuple(rec['heroes']))
                rec['historicalCaseNotice']='训练快照内找不到该组同阶段记录；这是评分生成方案，不冒充职业队实际采用过。' if not rec['historicalCases'] else '只展示训练快照中的历史记录，不读取当前比赛未来选人。'
        return result

    def forecast(self,max_steps=17):
        # Three distinct FIRST-stage assumptions, not a claim that these are
        # the globally most probable complete paths. Subsequent steps greedy.
        initial=self.position
        warning='三种首步假设下的条件路径，不是确定预测；后续假设会累积误差。不会提交BP。'
        if self.over or initial.stage>=len(STAGES):
            return dict(steps=[],branches=[],warning='本局或系列赛已结束',observedStages=initial.stage)
        options=self.predict(initial,3)
        branches=[]
        for first in options:
            p=initial
            steps=[]
            for i in range(min(max_steps,len(STAGES)-initial.stage)):
                current=options if i==0 else self.predict(p,3)
                if not current:break
                selected=first if i==0 else current[0]
                steps.append(dict(stage=p.stage+1,assumed=selected,
                    alternatives=[x for x in current if x['heroes']!=selected['heroes']][:2]))
                p=self.apply(p,tuple(selected['heroes']))
            branches.append(dict(firstHeroes=first['heroes'],firstShare=first['share'],steps=steps))
        return dict(steps=branches[0]['steps'] if branches else [],branches=branches,
                    unshownFirstMass=max(0.,1-sum(x['share'] for x in options)),
                    observedStages=initial.stage,warning=warning)
