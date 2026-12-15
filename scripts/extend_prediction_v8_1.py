"""Registered full-pool fusion, filter and retrained module diagnostics.

This is a separate implementation so completed E0-E5 experiment locks remain
unchanged. No new-event data or remote language model is used.
"""
import argparse
from pathlib import Path
import sys
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'outputs/kpl-bp-system/src'))
from kpl_bp.prediction_v8_1 import (Workspace,run_statistical,run_ranker,score_row,
    metrics,interval,config_lock,feature_pool)
from kpl_bp.features_v8_1 import Features,FEATURES
from kpl_bp.experiment_v7 import read,write,file_info,verify_frozen
from kpl_bp.live_recommender import ROLES,STAGES


def percentiles(values):
    order=np.argsort(-values,kind='stable');result=np.empty(len(values))
    result[order]=1-np.arange(len(values))/max(1,len(values)-1)
    return result


class PopulationSnapshot:
    def __init__(self,snapshot):self.original=snapshot
    def __getattr__(self,name):return getattr(self.original,name)
    def rate(self,h,role,player,names):return self.original.rate(h,role,None,names)


class RemovedFeatures:
    def __init__(self,b,removed):self.original=b;self.removed=removed
    def __getattr__(self,name):return getattr(self.original,name)
    def components(self,groups,x=None):
        values=self.original.components(groups,x)
        removed={'composition':(4,5,6),'opportunity':(7,),'team':(2,7),'bo':(),'time':(),'player':()}
        for i in removed[self.removed]:values[:,i]=1/max(1,len(groups))
        return values
    def matrix(self,groups):
        x=self.original.matrix(groups)
        for i,f in enumerate(FEATURES):
            name=f['name'];drop=False
            if self.removed=='time':drop=name.startswith(('global14','global30','global90','team30','opponent30','daysSinceUse'))
            elif self.removed=='player':drop=name.startswith('playerGames')
            elif self.removed=='team':drop=name in ('team','opponent','pairTeam') or name.startswith(('teamAll','teamStage','team30','opponent30','opportunityTeam','remaining_'))
            elif self.removed=='composition':drop=f['block']==3 or name.startswith(('allyRelation','enemyRelation')) or name=='rolePlayerLogMass'
            elif self.removed=='bo':drop=f['block']==4
            elif self.removed=='opportunity':drop=name.startswith('opportunity')
            if drop:x[:,i]=0
        return x


class DiagnosticWorkspace(Workspace):
    def builder(self,case,cfg,cutoff=None):
        removed=cfg.get('removed');snap=self.snapshot(cfg,cutoff or case['date'])
        if removed=='player':snap=PopulationSnapshot(snap)
        b=Features(self.cat,snap,case['request'])
        return RemovedFeatures(b,removed) if removed else b


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--phase',choices=['scope_rankers','fusion','hybrid','baselines','filter','ablation','seeds'],required=True)
    args=parser.parse_args();verify_frozen(ROOT);w=Workspace(ROOT)
    base=ROOT/'outputs/bp-prediction-v8_1';registry_path=base/'experiment_registry.json'
    registry=read(registry_path)
    source=file_info(ROOT,Path(__file__).resolve())
    def register(name,cfg,params=None):
        spec=dict(configuration=cfg,params=params)
        if name in registry['runs'] and registry['runs'][name]!=spec:raise ValueError('Diagnostic registration changed')
        registry['runs'][name]=spec
        if len(registry['runs'])>registry['limit']:raise ValueError('Experiment budget exceeded')
        write(registry_path,registry)
    def best(rankers=None):
        chosen=[(p.parent.name,read(p)) for p in (base/'runs').glob('*/summary.json')]
        chosen=[(n,r) for n,r in chosen if not n.startswith(('E8_','E9_','filter_')) and
                (rankers is None or bool(r.get('params'))==rankers and r.get('method')!='fusion')]
        return max(chosen,key=lambda t:(t[1]['metrics']['all']['top8'],t[1]['metrics']['double']['top8']))
    def scored(fold,name,report,only_kind=None):
        from catboost import CatBoostRanker
        folder=base/'runs'/name;cfg=report['configuration'];models={}
        method=report.get('method','ranker' if report.get('params') else 'statistical')
        if method=='hybrid':
            for kind,child in report['kindRuns'].items():
                child_report=read(base/'runs'/child/'summary.json')
                yield from scored(fold,child,child_report,kind)
            return
        ranker_folder=base/'runs'/report.get('rankerRun',name)
        weights=read(base/'runs'/report.get('statisticalRun',name)/f"fold{fold['fold']}_weights.json") if method!='ranker' else None
        if method!='statistical':
            for kind in ('ban','single','double'):
                model=CatBoostRanker();model.load_model(str(ranker_folder/f"fold{fold['fold']}_{kind}.cbm"));models[kind]=model
        for case in w.validation(fold):
            if only_kind is not None and case['kind']!=only_kind:continue
            b=w.builder(case,cfg,fold['validationFrom']);groups=b.state.groups()
            statistical=b.components(groups)@np.asarray(weights[str(case['stage'])]) if weights else None
            ranked=models[case['kind']].predict(feature_pool(b.matrix(groups)),thread_count=4) if models else None
            values=statistical if method=='statistical' else ranked if method=='ranker' else report['fusionWeight']*percentiles(ranked)+(1-report['fusionWeight'])*percentiles(statistical)
            yield case,b,groups,values
    if args.phase=='scope_rankers':
        name,selected=best(True)
        for scope in ('C','D'):
            cfg=dict(selected['configuration'],scope=scope,extension=source,referenceRun=name)
            run='E5_scope_'+scope;register(run,cfg,selected['params'])
            result=run_ranker(w,run,cfg,selected['params']);print(run,result['metrics']['all'],flush=True)
    elif args.phase=='fusion':
        sn,sr=best(False);rn,rr=best(True);cfg=rr['configuration']
        # Refit statistical weights on exactly the ranker's history configuration
        # if the best standalone mixture used a different one.
        if cfg!=sr['configuration']:
            sn='E6_stat_reference';register(sn,cfg);sr=run_statistical(w,sn,cfg)
        jobs=[]
        for weight in (.25,.5,.75):
            name=f'E6_F{int(weight*100)}';conf=dict(cfg,extension=source,fusionWeight=weight,rankerRun=rn,statisticalRun=sn)
            register(name,conf,rr['params']);out,identity=config_lock(w,name,conf)
            if not (out/'summary.json').exists():jobs.append((name,weight,out,identity,[]))
        for fold in w.manifest['folds']:
            if not jobs:break
            # Score every legal candidate, never just the union of saved Top8.
            from catboost import CatBoostRanker
            models={}
            for kind in ('ban','single','double'):
                model=CatBoostRanker();model.load_model(str(base/'runs'/rn/f"fold{fold['fold']}_{kind}.cbm"));models[kind]=model
            weights=read(base/'runs'/sn/f"fold{fold['fold']}_weights.json")
            print('Fusion fold',fold['fold'],flush=True)
            for case in w.validation(fold):
                b=w.builder(case,cfg,fold['validationFrom']);groups=b.state.groups()
                stat=percentiles(b.components(groups)@np.asarray(weights[str(case['stage'])]))
                rank=percentiles(models[case['kind']].predict(feature_pool(b.matrix(groups)),thread_count=4))
                for _,weight,_,_,rows in jobs:rows.append(score_row(case,groups,weight*rank+(1-weight)*stat,b,{}))
        for name,weight,out,identity,rows in jobs:
            report=dict(configuration=cfg,params=rr['params'],method='fusion',rankerRun=rn,statisticalRun=sn,fusionWeight=weight,
                        metrics=metrics(rows),top8Interval=interval(rows),fingerprint=identity['fingerprint'],independentTest=False)
            write(out/'rows.json',rows);write(out/'summary.json',report);print(name,report['metrics']['all'],flush=True)
    elif args.phase=='hybrid':
        candidates=[(p.parent.name,read(p)) for p in (base/'runs').glob('*/summary.json')]
        candidates=[(n,r) for n,r in candidates if not n.startswith(('E7_','E8_','E9_','filter_'))]
        selected={k:max(candidates,key=lambda pair:pair[1]['metrics'][k]['top8']) for k in ('ban','single','double')}
        kind_runs={k:n for k,(n,_) in selected.items()}
        cfg=dict(best(False)[1]['configuration'],kindRuns=kind_runs,extension=source)
        name='E7_stage_hybrid';register(name,cfg);out,identity=config_lock(w,name,cfg)
        rows=[]
        for kind,(n,_) in selected.items():rows += [r for r in read(base/'runs'/n/'rows.json') if r['kind']==kind]
        report=dict(configuration=cfg,method='hybrid',kindRuns=kind_runs,metrics=metrics(rows),top8Interval=interval(rows),
                    fingerprint=identity['fingerprint'],independentTest=False,
                    notice='Stage choices were selected on the same old development cohort; this result is selection-optimistic, not a new test.')
        write(out/'rows.json',rows);write(out/'summary.json',report);print(name,report,flush=True)
    elif args.phase=='baselines':
        _,reference=best(False);cfg=reference['configuration']
        for column,label in ((1,'stage_frequency'),(2,'team_stage_frequency')):
            conf=dict(cfg,baselineComponent=column,extension=source);name='E8_baseline_'+label
            register(name,conf);out,identity=config_lock(w,name,conf);rows=[]
            for fold in w.manifest['folds']:
                for c in w.validation(fold):
                    b=w.builder(c,cfg,fold['validationFrom']);groups=b.state.groups()
                    rows.append(score_row(c,groups,b.components(groups)[:,column],b,{}))
            report=dict(configuration=conf,method='diagnostic_baseline',metrics=metrics(rows),top8Interval=interval(rows),
                        fingerprint=identity['fingerprint'],independentTest=False)
            write(out/'rows.json',rows);write(out/'summary.json',report);print(name,report['metrics']['all'],flush=True)
    elif args.phase=='filter':
        name,selected=best();cfg=dict(selected['configuration'],ban_filter=True,extension=source,baseRun=name)
        out_name='filter_'+name;register(out_name,cfg,selected.get('params'));out,identity=config_lock(w,out_name,cfg)
        rows=[]
        for fold in w.manifest['folds']:
            for c,b,groups,values in scored(fold,name,selected):rows.append(score_row(c,groups,values,b,cfg))
        original=read(base/'runs'/name/'rows.json')
        report=dict(configuration=cfg,method='diagnostic_filter',metrics=metrics(rows),top8Interval=interval(rows),
                    deltaInterval=interval(rows,original),filteredTrueActions=sum(r['filteredTruth'] for r in rows),
                    baseRun=name,fingerprint=identity['fingerprint'],independentTest=False)
        write(out/'rows.json',rows);write(out/'summary.json',report);print(out_name,report,flush=True)
    elif args.phase=='ablation':
        name,selected=best();method=selected.get('method','ranker' if selected.get('params') else 'statistical')
        if method in ('fusion','hybrid'):
            # Retrain diagnostics on its ranker backbone, keeping fusion results
            # intact; do not mislabel a score-time mask as a retrained ablation.
            if method=='fusion':name=selected['rankerRun'];selected=read(base/'runs'/name/'summary.json')
            else:name,selected=best(True)
        dw=DiagnosticWorkspace(ROOT)
        for module in ('time','player','team','composition','bo','opportunity'):
            cfg=dict(selected['configuration'],removed=module,extension=source,referenceRun=name)
            if module=='time':cfg['halflife']=0
            run='E8_no_'+module;register(run,cfg,selected.get('params'))
            result=run_ranker(dw,run,cfg,selected['params']) if selected.get('params') else run_statistical(dw,run,cfg)
            print(run,result['metrics']['all'],flush=True)
        registry['skips']['E8_no_version']='Version is unknown/constant; removing a nonexistent verified version signal is not a meaningful ablation.'
        write(registry_path,registry)
    else:
        name,selected=best(True)
        for seed in w.protocol['refit_seeds']:
            cfg=dict(selected['configuration'],extension=source,referenceRun=name)
            params=dict(selected['params'],seed=seed);run=f'E9_seed{seed}'
            register(run,cfg,params);result=run_ranker(w,run,cfg,params);print(run,result['metrics']['all'],flush=True)
    verify_frozen(ROOT)


if __name__=='__main__':
    from threadpoolctl import threadpool_limits
    with threadpool_limits(limits=1,user_api='blas'):main()
