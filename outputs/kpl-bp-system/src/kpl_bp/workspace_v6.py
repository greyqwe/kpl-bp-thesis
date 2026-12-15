"""Catalog/rule successor; V1-V5 prediction code and frozen artifacts untouched."""
import hashlib
from datetime import date
from pathlib import Path
from .catalog_v6 import Catalog
from .prediction_v5 import Evidence as V5Evidence
from .strategy_v5 import Adviser as V5Adviser
from .live_recommender import STAGES,ROLES,posterior

VERSION='catalog-workspace-v6'


class Evidence(V5Evidence):
    def _aggregate(self):
        super()._aggregate()
        self.catalog=Catalog(self.root,self.roles)
        for h,rs in self.catalog.roles.items():self.roles[h].update(rs)
        self.names=sorted(self.roles)
        code=b''.join((Path(__file__).parent/name).read_bytes() for name in ('catalog_v6.py','workspace_v6.py'))
        self.workspace_fingerprint=hashlib.sha256(self.v5_model_fingerprint.encode()+self.catalog.fingerprint.encode()+code).hexdigest()

    def metadata(self):
        meta=super().metadata()
        meta.update(model=VERSION,modelFingerprint=self.workspace_fingerprint,
            predictionStatus='V5排序 + V6目录/本地规则（新版尚未独立评测）',
            catalog=self.catalog.metadata())
        return meta


class Adviser(V5Adviser):
    def __init__(self,data,request):
        self.draft_date=request.get('draftDate')
        if self.draft_date is not None:
            try:date.fromisoformat(self.draft_date)
            except (TypeError,ValueError):raise ValueError('历史BP日期需为YYYY-MM-DD')
        self.yuanliu_policy=request.get('yuanliuPolicy','legacy')
        if self.yuanliu_policy not in data.catalog.config['policies']:raise ValueError('元流职业规则无效')
        self.yuanliu_limit=data.catalog.config['policies'][self.yuanliu_policy]['sameTeamYuanliuLimit']
        super().__init__(data,request)

    def family_compatible(self,p,heroes):
        if self.yuanliu_limit is None or p.stage>=len(STAGES) or STAGES[p.stage][1]!='pick':return True
        side=STAGES[p.stage][0]
        return sum(self.data.catalog.family[h]=='yuanliu' for h in p.picks(side)+tuple(heroes))<=self.yuanliu_limit

    def legal(self,p):
        return [h for h in super().legal(p) if self.family_compatible(p,(h,)) and self.released(h)]

    def released(self,h):
        release=self.data.catalog.additions.get(h,{}).get('releaseDate')
        return not (self.draft_date and release and self.draft_date<release)

    def groups(self,p):
        return [hs for hs in super().groups(p) if self.family_compatible(p,hs)]

    def apply(self,p,heroes):
        if not self.family_compatible(p,heroes):
            raise ValueError('当前本地规则：同队每局最多选择一个元流之子职业；可撤回或在新系列赛设置中选择规则')
        return super().apply(p,heroes)

    def assignment(self,heroes,side):
        if self.yuanliu_limit is not None and sum(self.data.catalog.family[h]=='yuanliu' for h in heroes)>self.yuanliu_limit:return None
        return super().assignment(heroes,side)

    def completion(self,p,side):
        if self.yuanliu_limit is None and self.draft_date is None:return super().completion(p,side)
        limit=self.yuanliu_limit if self.yuanliu_limit is not None else 5
        key=(p,side)
        if key in self.completion_cache:return self.completion_cache[key]
        fixed=p.picks(side);roster=self.rosters.get(side) or self.data.rosters.get(self.teams[side],{})
        def value(h,role):
            return self.hero_score(h,side,p)+.12*(posterior(self.data.player.get((roster.get(role),h)))-.5)+self.lane_support(h,role)-self.reserve_cost(h,side)
        dp={(0,0):(0.,())}
        blocked=set(p.bans()+p.picks('blue')+p.picks('red'))|self.used[self.teams[side]]
        # Track the family capacity in hypothetical completions as well.
        for h in list(fixed)+[h for h in self.data.names if h not in blocked and self.released(h)]:
            is_fixed=h in fixed;family=int(self.data.catalog.family[h]=='yuanliu')
            nxt={} if is_fixed else dict(dp)
            for (mask,used),(score,chosen) in dp.items():
                if used+family>limit:continue
                for bit in self.role_bits[h]:
                    if mask&bit:continue
                    role=ROLES[bit.bit_length()-1];proposal=(score+value(h,role),chosen+((h,role),))
                    state=(mask|bit,used+family)
                    if state not in nxt or proposal[0]>nxt[state][0]:nxt[state]=proposal
            dp=nxt
        options=[v for (mask,_),v in dp.items() if mask==31]
        result=max(options,key=lambda x:x[0]) if options else None
        self.completion_cache[key]=result
        return result

    def recommend(self,simulations=64,*,explain=True):
        result=super().recommend(simulations,explain=explain)
        result['yuanliuPolicy']=self.yuanliu_policy
        for rec in result['recommendations']:
            if any(h in self.data.catalog.additions for h in rec['heroes']):
                rec['risks'].append('新增目录英雄暂无本地职业赛样本，当前赛事资格未核验；不能把平滑先验视为版本强度。')
        return result
