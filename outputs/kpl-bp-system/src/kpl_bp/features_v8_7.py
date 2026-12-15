"""Appended dated public player features; original features and legal universe intact."""
from datetime import date
import json
import math
from pathlib import Path
import numpy as np

from .features_v8_1 import FEATURES as BASE_FEATURES
from .live_recommender import ROLES
from . import player_history_v8_6 as profiles_module
from .player_history_v8_6 import PlayerHistory, FOLDER, CONFIG, file_record

PLAYER_METRICS=('longRate','recentRate','heroLogGames','recent90LogGames','playerLogGames',
                'knownRoleRatio','daysSincePlayerUse','identityMissing','heroUnobserved','recentMinusLong')
EXTRA_NAMES=['publicPlayer_'+m+'_'+a for m in PLAYER_METRICS for a in ('mean','min','max')]+[
    'publicPlayer_distinctRoleLongPair','publicPlayer_distinctRoleRecentPair']
FEATURES=BASE_FEATURES+[dict(name=n,block=2,categorical=False) for n in EXTRA_NAMES]


def load_profiles(root):
    root=Path(root).resolve()
    lock=json.loads((root/FOLDER/'manifest.json').read_text(encoding='utf-8'))
    cfg=json.loads((root/CONFIG).read_text(encoding='utf-8'))
    if (lock['configuration']!=cfg or file_record(root,Path(profiles_module.__file__).resolve())!=lock['implementation']
            or file_record(root,root/FOLDER/'observations.jsonl')!=lock['observations']):
        raise ValueError('Player observations or their registered implementation changed')
    rows=[json.loads(line) for line in (root/FOLDER/'observations.jsonl').read_text(encoding='utf-8').splitlines() if line]
    history=PlayerHistory(rows=rows,cfg=cfg);history.manifest=lock
    return history


class PlayerFeatures:
    def __init__(self, base, snapshot):
        self.base=base;self.profiles=snapshot
        if snapshot.as_of!=base.snap.as_of:raise ValueError('BP/player evidence cutoff must agree')
        self.team=base.team if base.typ=='pick' else base.opponent
        self.names=sorted(base.cat.roles);self.index={h:i for i,h in enumerate(self.names)}
        self.values=np.zeros((len(self.names),len(PLAYER_METRICS)),dtype=np.float32)
        self.long=np.zeros((len(self.names),5));self.recent=np.zeros_like(self.long)
        now=date.fromisoformat(snapshot.as_of)
        keys={r:snapshot.resolve(base.roster.get(r),self.team) for r in ROLES}
        self.distinct=np.asarray([[int(a!=b and not(keys[a] and keys[a]==keys[b])) for b in ROLES] for a in ROLES])
        for h,i in self.index.items():
            role_values=[]
            for role in sorted(base.cat.roles[h]):
                ri=ROLES.index(role);key=keys[role]
                prior=(base.snap.role[(role,h)]+.5)/(base.snap.role_total[role]+.5*len(self.names))
                known=key is not None;hero_count=snapshot.raw[(key,'*',h)] if known else 0
                total=snapshot.raw_total[(key,'*')] if known else 0
                long=(snapshot.long[(key,'*',h)]+snapshot.cfg['long_prior_games']*prior)/(snapshot.long_total[(key,'*')]+snapshot.cfg['long_prior_games']) if known else prior
                recent=(snapshot.recent[(key,role,h)]+snapshot.cfg['recent_prior_games']*long)/(snapshot.recent_total[(key,role)]+snapshot.cfg['recent_prior_games']) if known else prior
                last=snapshot.last.get((key,'*',h)) if known else None
                age=min(3660,(now-date.fromisoformat(last)).days) if last else 3660
                known_roles=sum(snapshot.raw_total[(key,r)] for r in ROLES) if known else 0
                role_values.append([long,recent,math.log1p(hero_count),math.log1p(snapshot.recent90[(key,'*',h)] if known else 0),
                    math.log1p(total),known_roles/max(1,total),age,float(not known),float(not hero_count),recent-long])
                self.long[i,ri]=long;self.recent[i,ri]=recent
            # Preserve uncertainty: best supported plausible player, no use of eventual role.
            values=np.asarray(role_values)
            self.values[i]=values.max(axis=0)
            for column in (6,7,8):self.values[i,column]=values[:,column].min()

    def extra(self, groups):
        if not groups:return np.empty((0,len(EXTRA_NAMES)),dtype=np.float32)
        ia=np.asarray([self.index[g[0]] for g in groups]);ib=np.asarray([self.index[g[-1]] for g in groups])
        a,b=self.values[ia],self.values[ib]
        result=np.stack(((a+b)/2,np.minimum(a,b),np.maximum(a,b)),axis=2).reshape(len(groups),-1)
        pairs=[]
        for rates in (self.long,self.recent):
            # Complete pair support across two different positions/known players, never two singles.
            pair=np.einsum('ij,jk,ik->i',rates[ia],self.distinct,rates[ib])
            pairs.append(np.where([len(g)==2 for g in groups],pair,0))
        result=np.column_stack([result,*pairs]).astype(np.float32)
        if result.shape[1]!=len(EXTRA_NAMES) or not np.isfinite(result).all():raise ValueError('Invalid player feature matrix')
        return result

    def matrix(self, groups, base_matrix=None):
        x=self.base.matrix(groups) if base_matrix is None else base_matrix
        return np.column_stack((x,self.extra(groups))).astype(np.float32)


def feature_pool(matrix, augmented=True, **kwargs):
    from catboost import Pool,FeaturesData
    schema=FEATURES if augmented else BASE_FEATURES
    if matrix.shape[1]!=len(schema):raise ValueError('Feature schema mismatch')
    data=FeaturesData(num_feature_data=np.ascontiguousarray(matrix[:,7:],dtype=np.float32),
        cat_feature_data=matrix[:,:7].astype(np.int64).astype(str).astype(object),
        num_feature_names=[f['name'] for f in schema[7:]],cat_feature_names=[f['name'] for f in schema[:7]])
    return Pool(data,**kwargs)
