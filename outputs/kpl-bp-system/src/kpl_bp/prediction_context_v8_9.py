"""Unfitted S45 contextual prior; separate from empirical KPL probabilities."""
from collections import defaultdict
from datetime import date, datetime, timezone, timedelta
from hashlib import sha256
import json
import math
from pathlib import Path

DATA='outputs/prediction-context-v8_9/data.json'
CONFIG='config/prediction_context_v8_9.json'


def digest(value):
    return sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def today():return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


def mean(xs, default=.5):
    xs=list(xs)
    return sum(xs)/len(xs) if xs else default


class Context:
    def __init__(self, payload, cfg):
        self.data=payload;self.cfg=cfg
        self.fingerprint=digest(dict(data=payload['fingerprint'],configuration=cfg,
            implementation=sha256(Path(__file__).read_bytes()).hexdigest()))
        self.edges=defaultdict(list);self.quick=defaultdict(list)
        for row in payload['relations']:self.edges[row['source'],row['target']].append(row)
        for row in payload.get('quickNotes',[]):self.quick[row['source'],row['target']].append(row['reason'])
        self.weights={pair:max(cfg['relationWeights'][r['kind']] for r in rows) for pair,rows in self.edges.items()}
        # Midrank percentiles stop tied/rounded rates acquiring an arbitrary order.
        self.market={}
        for key in ('pickRate','banRate'):
            vals=[r[key] for r in payload['rates'].values()];n=len(vals)
            self.market[key]={h:(sum(x<r[key] for x in vals)+.5*sum(x==r[key] for x in vals))/n
                              for h,r in payload['rates'].items()}

    @classmethod
    def load(cls, root):
        root=Path(root).resolve();payload=json.loads((root/DATA).read_text(encoding='utf-8'))
        original=dict(payload);recorded=original.pop('fingerprint')
        if digest(original)!=recorded:raise ValueError('新增数据包摘要不一致')
        for item in payload['sourceFiles']:
            p=(root/item['path']).resolve()
            if not p.is_relative_to(root) or sha256(p.read_bytes()).hexdigest()!=item['sha256']:
                raise ValueError('新增资料已变化，请重新构建并核对：'+item['path'])
        cfg=json.loads((root/CONFIG).read_text(encoding='utf-8'))
        if not 0<=cfg['externalWeight']<=.25 or not 8<=cfg['candidateHead']<=128:raise ValueError('重排参数越界')
        if cfg['knownAt']!=payload['knownAt']:raise ValueError('资料收录日期不一致')
        if cfg['relationWeights'].get('推演')!=0:raise ValueError('推演关系不能参与排序')
        return cls(payload,cfg)

    def available(self, day, mode='replay'):
        if date.fromisoformat(day).isoformat()!=day:raise ValueError('日期格式错误')
        # Same-day is explicit LIVE only. Never pretend it was available earlier today.
        return day>self.data['knownAt'] or (mode=='live' and day==today() and day==self.data['knownAt'])

    def action(self, heroes, own=(), enemy=(), kind='pick'):
        hs=tuple(heroes);facts=[];market=[];phases=[]
        for h in hs:
            r=self.data['rates'].get(h)
            if r:
                win=max(0,min(1,.5+2*(r['winRate']-.5)))
                if kind=='ban':m=.7*self.market['banRate'][h]+.25*self.market['pickRate'][h]+.05*win
                else:m=.9*self.market['pickRate'][h]+.1*win
                market.append(m)
            if h in self.data['phases']:phases.append(self.data['phases'][h])
            facts.append(dict(hero=h,rates=r,phases=self.data['phases'].get(h)))
        targets=own if kind=='ban' else enemy
        diffs=[];relations=[]
        for h in hs:
            for t in targets:
                diffs.append(self.weights.get((h,t),0)-self.weights.get((t,h),0))
                for a,b in ((h,t),(t,h)):
                    rows=self.edges.get((a,b),[])
                    # Keep conditions; maximum per pair prevents duplicates stacking.
                    if rows:
                        best=max(rows,key=lambda r:self.cfg['relationWeights'][r['kind']])
                        relations.append(dict(best,weight=self.cfg['relationWeights'][best['kind']],
                            potential=True,conditionsConfirmed=False,
                            quickGuideNotes=list(dict.fromkeys(self.quick.get((a,b),[])))))
        counter=.5+.5*mean(diffs,0)
        side=enemy if kind=='ban' else own
        before=[self.data['phases'][h] for h in side if h in self.data['phases']]
        curve=[mean(row[i] for row in before+phases) for i in range(3)]
        prior=[mean(row[i] for row in before) for i in range(3)]
        candidate=[mean(row[i] for row in phases) for i in range(3)]
        # A dimensionless relative prior, not win probability. No minute bins invented.
        absolute=max(0,min(1,.5+4*(sum(w*v for w,v in zip(self.cfg['phaseWeights'],candidate))-.5)))
        gain=max(0,min(1,.5+4*(min(curve)-min(prior)))) if before else .5
        tempo=.7*absolute+.3*gain if phases else .5
        components=dict(market=mean(market),counter=counter,tempo=tempo)
        weights=self.cfg['kindWeights'][kind]
        return dict(score=sum(weights[k]*components[k] for k in weights),components=components,
            heroes=facts,relations=relations,curve=curve,priorCurve=prior,
            targetSide='enemy' if kind=='ban' else 'own',missing=[h for h in hs if h not in self.data['rates'] or h not in self.data['phases']])

    def rerank(self, ranked, *, own=(), enemy=(), kind='pick'):
        weight=self.cfg['externalWeight'];head=ranked[:self.cfg['candidateHead']];n=len(head)
        details={};rows=[]
        for i,(hs,base,share) in enumerate(head):
            evidence=self.action(hs,own,enemy,kind);prior=1-i/max(1,n-1)
            score=(1-weight)*prior+weight*evidence['score']
            details[tuple(hs)]=dict(evidence,baseRank=i+1,baseScore=base,baseRankScore=prior,
                externalWeight=weight,combinedScore=score)
            rows.append((hs,1+score,share))
        if weight==0:return ranked,details
        rows.sort(key=lambda r:(-r[1],r[0]))
        # Only re-rank head actions; unchanged tail cannot leapfrog this bounded prior.
        rows.extend((hs,1-(i+1)/max(1,len(ranked)-n+1),s) for i,(hs,_,s) in enumerate(ranked[n:]))
        # Keep the base model's concentration over ranks for downstream rollouts.
        # Composite scores have a different scale; exponentiating them would flatten
        # thousands of double-pick tails. Transfer rank mass, never call it accuracy.
        peak=max(v for _,v,_ in ranked)
        raw=[math.exp(max(-700,v-peak)) for _,v,_ in ranked];total=sum(raw) or 1
        return [(hs,v,w/total) for (hs,v,_),w in zip(rows,raw)],details

    def report(self):
        return dict(version='v8.9',fingerprint=self.fingerprint,knownAt=self.data['knownAt'],
            audit=self.data['audit'],configuration=self.cfg,limitations=self.data['sourceLimitations'],
            trained=False,independentTest=False,accuracy=None,sourceFiles=self.data['sourceFiles'])
