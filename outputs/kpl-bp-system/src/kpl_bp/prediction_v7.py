"""Joint-action CatBoost ranking, explicit experimental status and provenance."""
from collections import defaultdict
from pathlib import Path
import json
import math
from .experiment_v7 import read,file_info,fingerprint
from .features_v7 import FEATURES,columns,Features,Snapshot
from .dataset_v7 import catalog

VERSION='joint-temporal-ranking-v7'
MANIFEST='models/prediction_v7/manifest.json'
SOURCE_PATHS=['config/prediction_protocol_v7.json']+[
    'outputs/kpl-bp-system/src/kpl_bp/'+name+'.py' for name in
    ('experiment_v7','dataset_v7','candidates_v7','features_v7','prediction_v7')]


def pool_matrix(x,variant):
    """IDs remain categorical, never interpreted as numeric hero ordering."""
    import numpy as np
    indices=columns(variant)
    result=np.asarray(x[:,indices],dtype=object)
    cats=[]
    for local,index in enumerate(indices):
        if FEATURES[index]['categorical']:
            result[:,local]=[str(int(v)) for v in result[:,local]];cats.append(local)
    return result,cats,[FEATURES[i]['name'] for i in indices]


def softmax(scores):
    if not len(scores):return []
    peak=max(scores);values=[math.exp(max(-700,float(s)-peak)) for s in scores]
    total=sum(values)
    return [v/total for v in values]


def metrics(rows):
    result={}
    for kind in ('all','ban','single','double'):
        chosen=[r for r in rows if kind=='all' or r['kind']==kind]
        by=defaultdict(list)
        for row in chosen:by[row['series']].append(row)
        m=dict(states=len(chosen),series=len(by))
        for k in (1,3,8):
            m['hit'+str(k)]=sum(0<r['rank']<=k for r in chosen)
            m['top'+str(k)]=sum(sum(0<r['rank']<=k for r in group)/len(group) for group in by.values())/max(1,len(by))
        result[kind]=m
    return result


def paired_interval(a,b,resamples=2000,seed=20261020):
    import random
    lookup={r['case']:r for r in b};by=defaultdict(list)
    for r in a:
        if r['case'] in lookup:by[r['series']].append(int(r['rank']==1)-int(lookup[r['case']]['rank']==1))
    deltas=[sum(v)/len(v) for v in by.values()]
    if not deltas:return [None,None]
    rng=random.Random(seed);values=sorted(sum(rng.choice(deltas) for _ in deltas)/len(deltas) for _ in range(resamples))
    return [values[int(.025*resamples)],values[min(resamples-1,int(.975*resamples))]]


class ModelBundle:
    def __init__(self,root):
        from catboost import CatBoostRanker
        self.root=root;self.manifest=read(root/MANIFEST)
        for item in self.manifest['files']+self.manifest['implementation']:
            path=(root/item['path']).resolve()
            if not path.is_relative_to(root) or file_info(root,path)!=item:raise ValueError('V7模型或输入代码指纹不匹配')
        self.cat=catalog(root)
        if self.cat.fingerprint!=self.manifest['catalogFingerprint']:raise ValueError('V7目录指纹不匹配')
        self.models={}
        for kind,paths in self.manifest['models'].items():
            self.models[kind]=[]
            for path in paths:
                model=CatBoostRanker();model.load_model(str(root/path));self.models[kind].append(model)
        self.games=read(root/self.manifest['games'])
        self.snapshot_cache={}

    def snapshot(self,as_of):
        if as_of not in self.snapshot_cache:
            self.snapshot_cache[as_of]=Snapshot(self.games,as_of)
            if len(self.snapshot_cache)>8:self.snapshot_cache.pop(next(iter(self.snapshot_cache)))
        return self.snapshot_cache[as_of]

    def scores(self,builder,groups):
        import numpy as np
        from catboost import Pool
        x=builder.matrix(groups);values,cats,names=pool_matrix(x,self.manifest['variant'])
        pool=Pool(values,cat_features=cats,feature_names=names)
        kind='ban' if builder.typ=='ban' else 'double' if builder.count==2 else 'single'
        scores=sum(model.predict(pool,thread_count=4) for model in self.models[kind])/len(self.models[kind])
        return np.asarray(scores)


def availability(root):
    path=root/MANIFEST
    if not path.exists():return dict(ready=False,reason='V7模型尚未训练')
    try:
        import importlib.util
        if importlib.util.find_spec('catboost') is None:return dict(ready=False,reason='请使用独立V7环境启动服务')
        manifest=read(path)
        for entry in manifest['files']+manifest['implementation']:
            p=(root/entry['path']).resolve()
            if not p.is_relative_to(root) or file_info(root,p)!=entry:raise ValueError('V7指纹不匹配')
        return dict(ready=True,version=VERSION,modelFingerprint=manifest['fingerprint'],
            trainThrough=manifest['trainThrough'],trainGames=manifest['trainGames'],
            experimental=True,freshValidation=False,variant=manifest['variant'],
            notice='V7实验排序；尚未完成新比赛事前验证，排序权重不是选择概率。')
    except (ImportError,ValueError,KeyError,OSError) as exc:return dict(ready=False,reason=str(exc))
