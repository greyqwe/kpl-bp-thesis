"""Fixed 45-BO development comparison. No holdout/test answer access, no AI."""
from pathlib import Path
import json
import sys
import time
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'outputs/kpl-bp-system/src'))
from threadpoolctl import threadpool_limits
from catboost import CatBoostRanker
from kpl_bp.experiment_v7 import read,write,fingerprint,file_info,verify_frozen
from kpl_bp.prediction_v8_1 import Workspace,score_row,metrics,interval,feature_pool
from kpl_bp.features_v8_1 import Features
from kpl_bp.rolling_history_v8_3 import RollingHistory
from kpl_bp.bundle_v8_1 import availability


def percentiles(values):
    order=np.argsort(-values,kind='stable');result=np.empty(len(values))
    result[order]=1-np.arange(len(values))/max(1,len(values)-1)
    return result


def evaluate():
    protocol=read(ROOT/'config/prediction_protocol_v8_3.json')
    status=availability(ROOT)
    if not status['ready'] or status['modelFingerprint']!=protocol['parent_model_fingerprint']:
        raise ValueError('冻结上游模型校验失败，未开始实验。')
    verify_frozen(ROOT)
    out=ROOT/'outputs/bp-prediction-v8_3'
    identity=dict(protocol=protocol,implementation=[file_info(ROOT,ROOT/p) for p in
                  ('scripts/evaluate_rolling_v8_3.py','outputs/kpl-bp-system/src/kpl_bp/rolling_history_v8_3.py')])
    identity['fingerprint']=fingerprint(identity)
    lock=out/'experiment.lock.json'
    if lock.exists() and read(lock)!=identity:
        raise ValueError('此实验版本已冻结，不能覆写；另建版本。')
    write(lock,identity)
    if (out/'comparison.json').exists():
        print(json.dumps(read(out/'comparison.json'),ensure_ascii=False,indent=2));return
    w=Workspace(ROOT); history=RollingHistory(w.games,w.cat)
    old=ROOT/'outputs/bp-prediction-v8_1/runs'
    fusion=read(old/'E6_F50/summary.json');cfg=fusion['configuration']
    reference=read(old/'filter_E7_stage_hybrid/rows.json')
    allowed={r['case'] for r in reference}
    # Access only explicitly registered development cases; never inspect calibration labels.
    arms={name:[] for name in protocol['arms']};total_begin=time.perf_counter()
    limiter=threadpool_limits(limits=1,user_api='blas')
    for fold in w.manifest['folds']:
        models={}
        for kind in ('ban','single'):
            m=CatBoostRanker();m.load_model(str(old/fusion['rankerRun']/f"fold{fold['fold']}_{kind}.cbm"));models[kind]=m
        weights=read(old/fusion['statisticalRun']/f"fold{fold['fold']}_weights.json")
        folder=out/f"fold{fold['fold']}"
        if all((folder/(arm+'.json')).exists() for arm in arms):
            for arm in arms:arms[arm]+=read(folder/(arm+'.json'))
            continue
        fold_rows={arm:[] for arm in arms}
        cases=[c for c in w.validation(fold) if c['case'] in allowed]
        for index,case in enumerate(cases,1):
            for arm in arms:
                if arm=='frozen_window_baseline':b=w.builder(case,cfg,fold['validationFrom'])
                else:b=Features(w.cat,history.snapshot(cfg,case['date']),case['request'])
                groups=b.state.groups()
                values=b.components(groups)@np.asarray(weights[str(case['stage'])])
                if case['kind']!='double':
                    ranked=models[case['kind']].predict(feature_pool(b.matrix(groups)),thread_count=4)
                    values=.5*percentiles(ranked)+.5*percentiles(values)
                row=score_row(case,groups,values,b,dict(ban_filter=True));row['fold']=fold['fold']
                row['asOf']=fold['validationFrom'] if arm=='frozen_window_baseline' else case['date']
                if row['cutoff'] and row['cutoff']>=row['asOf']:raise ValueError('未来信息进入统计快照。')
                fold_rows[arm].append(row)
            if index%200==0:print(f"fold{fold['fold']} {index}/{len(cases)} elapsed {time.perf_counter()-total_begin:.1f}s",flush=True)
        for arm in arms:
            write(folder/(arm+'.json'),fold_rows[arm]);arms[arm]+=fold_rows[arm]
        print('completed fold',fold['fold'],{arm:metrics(rows)['all']['top8'] for arm,rows in fold_rows.items()},flush=True)
    for arm,rows in arms.items():
        if {r['case'] for r in rows}!=allowed or len(rows)!=len(reference):raise ValueError('对照样本集合不一致。')
    reproduced={r['case']:r for r in arms['frozen_window_baseline']}
    mismatches=[r['case'] for r in reference if r['top8']!=reproduced[r['case']]['top8'] or r['rank']!=reproduced[r['case']]['rank']]
    if mismatches:raise ValueError('旧基线未精确复现，不能宣称提升：'+str(mismatches[:5]))
    control=arms['frozen_window_baseline'];updated=arms['prior_day_rolling']
    report=dict(version=protocol['version'],fingerprint=identity['fingerprint'],baselineReproducedExactly=True,
                baseline=metrics(control),updated=metrics(updated),deltaInterval95=interval(updated,control),
                interval95=interval(updated),folds=[],independentTest=False,aiCalls=0,
                seconds=time.perf_counter()-total_begin,
                notice=protocol['notice'])
    for fold in w.manifest['folds']:
        row=dict(fold=fold['fold'])
        for arm,rows in arms.items():row[arm]=metrics([r for r in rows if r['fold']==fold['fold']])
        report['folds'].append(row)
    report['deltaTop8']=report['updated']['all']['top8']-report['baseline']['all']['top8']
    report['developmentPointEstimateImproved']=report['deltaTop8']>0
    for arm,rows in arms.items():write(out/(arm+'_rows.json'),rows)
    write(out/'comparison.json',report)
    print(json.dumps({k:v for k,v in report.items() if k!='folds'},ensure_ascii=False,indent=2))


if __name__=='__main__':evaluate()
