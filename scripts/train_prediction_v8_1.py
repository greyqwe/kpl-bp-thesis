"""Preregistered old-data experiments; DeepSeek only, no automatic paid calls."""
import argparse
from pathlib import Path
import sys
import json
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'outputs/kpl-bp-system/src'))
from kpl_bp.prediction_v8_1 import Workspace,run_statistical,run_ranker,metrics
from kpl_bp.experiment_v7 import read,write,verify_frozen


def main():
    p=argparse.ArgumentParser();p.add_argument('--phase',choices=['data','time','smoothing','ranker'],required=True)
    p.add_argument('--only',default='');a=p.parse_args();verify_frozen(ROOT)
    w=Workspace(ROOT);base=ROOT/'outputs/bp-prediction-v8_1'
    registry_path=base/'experiment_registry.json';registry=read(registry_path) if registry_path.exists() else {'limit':40,'runs':{},'skips':{}}
    def register(name,cfg,params=None):
        if a.only and a.only not in name:return None
        spec=dict(configuration=cfg,params=params)
        if name in registry['runs'] and registry['runs'][name]!=spec:raise ValueError('Run registration changed')
        registry['runs'][name]=spec
        if len(registry['runs'])>40:raise ValueError('Prediction experiment budget exceeded')
        write(registry_path,registry)
        result=run_ranker(w,name,cfg,params) if params else run_statistical(w,name,cfg)
        print(name,json.dumps(result['metrics'],ensure_ascii=False),flush=True)
        return result
    def best(names):
        candidates=[(n,read(base/'runs'/n/'summary.json')) for n in names if (base/'runs'/n/'summary.json').exists()]
        if not candidates:raise ValueError('Required previous phase is not complete')
        return max(candidates,key=lambda pair:(pair[1]['metrics']['all']['top8'],pair[1]['metrics']['double']['top8']))
    if a.phase=='data':
        for scope in 'ABCDE':register('E0_'+scope,dict(scope=scope,sampled=scope=='A',halflife=0,smoothing=15))
    elif a.phase=='time':
        _,selected=best(['E0_'+s for s in 'ABCDE'])
        for half in (14,30,60,120):register('E1_H'+str(half),dict(selected['configuration'],halflife=half))
        registry['skips']['E2']='No independently verified match-server patch source; do not fabricate version events or run identical placebo parameter settings.'
        write(registry_path,registry)
    elif a.phase=='smoothing':
        name,selected=best(['E0_'+s for s in 'ABCDE']+['E1_H'+str(h) for h in (14,30,60,120)])
        for alpha in (5,30):register('E3_S'+str(alpha),dict(selected['configuration'],smoothing=alpha))
    else:
        name,selected=best(['E0_'+s for s in 'ABCDE']+['E1_H'+str(h) for h in (14,30,60,120)]+['E3_S5','E3_S30'])
        for depth in (4,6):
            for l2 in (3,10):register(f'E5_P_d{depth}_l{l2}',selected['configuration'],dict(depth=depth,l2=l2,loss='PairLogit'))
        params=best([f'E5_P_d{d}_l{l}' for d in (4,6) for l in (3,10)])[1]['params']
        for depth in (4,6):register(f'E5_Y_d{depth}',selected['configuration'],dict(depth=depth,l2=params['l2'],loss='YetiRank:mode=NDCG;top=8'))
    verify_frozen(ROOT)
if __name__=='__main__':
    from threadpoolctl import threadpool_limits
    with threadpool_limits(limits=1,user_api='blas'):
        main()
