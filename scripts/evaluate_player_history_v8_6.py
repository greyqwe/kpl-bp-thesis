"""One fixed paired experiment; all 45 old-development BOs; no new test tuning."""
from pathlib import Path
from collections import Counter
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
from kpl_bp.player_history_v8_6 import FOLDER,PlayerHistory,builder as expanded_builder,action_evidence
from kpl_bp.bundle_v8_1 import availability


def percentiles(values):
    order=np.argsort(-values,kind='stable');result=np.empty(len(values))
    result[order]=1-np.arange(len(values))/max(1,len(values)-1)
    return result


def score(b,case,weights,models,ban_filter):
    groups=b.state.groups();values=b.components(groups)@np.asarray(weights[str(case['stage'])])
    if case['kind']!='double':
        ranked=models[case['kind']].predict(feature_pool(b.matrix(groups)),thread_count=4)
        values=.5*percentiles(ranked)+.5*percentiles(values)
    return score_row(case,groups,values,b,dict(ban_filter=ban_filter))


def evaluate():
    protocol=read(ROOT/'config/prediction_protocol_v8_6.json')
    if not availability(ROOT)['ready']:raise ValueError('原模型校验失败')
    verify_frozen(ROOT)
    w=Workspace(ROOT);history=RollingHistory(w.games,w.cat);profiles=PlayerHistory(ROOT)
    base=ROOT/'outputs/bp-prediction-v8_1/runs'
    fusion=read(base/'E6_F50/summary.json');cfg=fusion['configuration']
    reference=read(ROOT/'outputs/bp-prediction-v8_3/prior_day_rolling_rows.json')
    allowed={r['case'] for r in reference}
    queue=[json.loads(l) for l in (ROOT/'outputs/bp-prediction-v8_1/deepseek/offline_rerank_queue.jsonl').read_text(encoding='utf-8').splitlines() if l]
    small_ids={r['case'] for r in queue}
    old_small={r['case']:r for r in read(base/'E7_stage_hybrid/rows.json') if r['case'] in small_ids}
    out=ROOT/'outputs/bp-prediction-v8_6'
    identity=dict(protocol=protocol,data=profiles.manifest,implementation=[file_info(ROOT,ROOT/p) for p in (
        'scripts/evaluate_player_history_v8_6.py','outputs/kpl-bp-system/src/kpl_bp/player_history_v8_6.py')],
        baseline=file_info(ROOT,ROOT/'outputs/bp-prediction-v8_3/prior_day_rolling_rows.json'))
    identity['fingerprint']=fingerprint(identity)
    lock=out/'experiment.lock.json'
    if lock.exists() and read(lock)!=identity:raise ValueError('实验已登记，不能更改代码或参数后覆盖结果')
    write(lock,identity)
    if (out/'comparison.json').exists():
        print(json.dumps(read(out/'comparison.json'),ensure_ascii=False,indent=2));return
    all_rows={k:[] for k in protocol['arms']};small={k:[] for k in ('baseline','expanded')}
    limiter=threadpool_limits(limits=1,user_api='blas');begin=time.perf_counter()
    for fold in w.manifest['folds']:
        models={}
        for kind in ('ban','single'):
            model=CatBoostRanker();model.load_model(str(base/fusion['rankerRun']/f"fold{fold['fold']}_{kind}.cbm"));models[kind]=model
        weights=read(base/fusion['statisticalRun']/f"fold{fold['fold']}_weights.json")
        folder=out/f"fold{fold['fold']}"
        if (folder/'complete.json').exists():
            for arm in all_rows:all_rows[arm]+=read(folder/(arm+'.json'))
            for arm in small:small[arm]+=read(folder/('small_'+arm+'.json'))
            continue
        fold_rows={k:[] for k in all_rows};fold_small={k:[] for k in small}
        cases=[c for c in w.validation(fold) if c['case'] in allowed]
        for i,case in enumerate(cases,1):
            snap=history.snapshot(cfg,case['date'])
            for arm in all_rows:
                b=Features(w.cat,snap,case['request']) if arm=='prior_day_rolling' else expanded_builder(w.cat,snap,case['request'],profiles)
                row=score(b,case,weights,models,True);row['fold']=fold['fold'];row['asOf']=case['date']
                if row['cutoff'] and row['cutoff']>=case['date']:raise ValueError('未来BP统计泄漏')
                if arm=='extended_player_history':
                    ps=b.snap.profiles
                    if ps.cutoff and ps.cutoff>=case['date']:raise ValueError('未来选手记录泄漏')
                    row['playerHistoryCutoff']=ps.cutoff
                    row['profileMatchedRoles']=sum(ps.resolve(p,b.snap.profile_team) is not None for p in b.roster.values())
                    row['top8PlayerEvidence']=[action_evidence(b,hs) for hs in row['top8']]
                fold_rows[arm].append(row)
            if case['case'] in small_ids:
                frozen=w.snapshot(cfg,fold['validationFrom'])
                for arm in small:
                    b=Features(w.cat,frozen,case['request']) if arm=='baseline' else expanded_builder(w.cat,frozen,case['request'],profiles,fold['validationFrom'])
                    row=score(b,case,weights,models,False);row['fold']=fold['fold'];row['asOf']=fold['validationFrom']
                    fold_small[arm].append(row)
            if i%200==0:print(f"fold{fold['fold']} {i}/{len(cases)} elapsed={time.perf_counter()-begin:.1f}s",flush=True)
        for arm in all_rows:
            write(folder/(arm+'.json'),fold_rows[arm]);all_rows[arm]+=fold_rows[arm]
        for arm in small:
            write(folder/('small_'+arm+'.json'),fold_small[arm]);small[arm]+=fold_small[arm]
        write(folder/'complete.json',dict(fingerprint=identity['fingerprint'],states=len(cases)))
    for arm,rows in all_rows.items():
        if len(rows)!=len(reference) or {r['case'] for r in rows}!=allowed:raise ValueError('45BO样本集合不一致')
    control={r['case']:r for r in all_rows['prior_day_rolling']}
    mismatches=[r['case'] for r in reference if r['rank']!=control[r['case']]['rank'] or r['top8']!=control[r['case']]['top8']]
    if mismatches:raise ValueError('当前基线没有精确复现：'+str(mismatches[:5]))
    mismatches=[r['case'] for r in small['baseline'] if r['rank']!=old_small[r['case']]['rank'] or r['top8']!=old_small[r['case']]['top8']]
    if mismatches or len(small['baseline'])!=30:raise ValueError('30局面旧基线没有精确复现：'+str(mismatches[:5]))
    baseline,updated=all_rows['prior_day_rolling'],all_rows['extended_player_history']
    before,after=metrics(baseline),metrics(updated)
    report=dict(version=protocol['version'],fingerprint=identity['fingerprint'],baselineReproducedExactly=True,
        baseline=before,updated=after,deltaTop8=after['all']['top8']-before['all']['top8'],
        deltaInterval95=interval(updated,baseline),folds=[],small30={k:metrics(v) for k,v in small.items()},
        sourceAudit={k:v for k,v in read(ROOT/FOLDER/'audit.json').items() if k!='sources'},
        independentTest=False,aiCalls=0,parameterRefit=False,seconds=time.perf_counter()-begin,notice=protocol['notice'])
    for fold in w.manifest['folds']:
        report['folds'].append(dict(fold=fold['fold'],**{k:metrics([r for r in v if r['fold']==fold['fold']]) for k,v in all_rows.items()}))
    report['gained']=sum(r['rank']>8 or r['rank']==0 for r in baseline if 0<next(x['rank'] for x in updated if x['case']==r['case'])<=8)
    report['lost']=sum(not 0<r['rank']<=8 for r in updated if 0<control[r['case']]['rank']<=8)
    report['autoPromoted']=False
    for arm,rows in all_rows.items():write(out/(arm+'_rows.json'),rows)
    for arm,rows in small.items():write(out/('small30_'+arm+'.json'),rows)
    write(out/'comparison.json',report)
    lines=['# 2022年以来选手公开使用经验扩展测试','',protocol['notice'],'',
        '主对照使用相同45场BO、3128个BP步骤。只改变选手使用经验与相应分路适配特征，既有模型参数未重训。',
        '近期记录采用45天半衰期，长期记录采用365天半衰期；用长期经验作为近期偏好的平滑先验，参数在试验前固定。',
        '同日和未来记录不进入预测；旧8Ban比赛仅提供选手使用记录，不转换为当前BP动作。','',
        '|类型|原模型BO等权Top8|扩展后BO等权Top8|原模型命中步骤|扩展后命中步骤|', '|---|---|---|---|---|']
    for kind,label in [('all','整体'),('ban','Ban'),('single','单选'),('double','双选整组')]:
        a,b=before[kind],after[kind]
        lines.append(f"|{label}|{a['top8']:.2%}|{b['top8']:.2%}|{a['hit8']}/{a['states']}|{b['hit8']}/{b['states']}|")
    lines += ['',f"整体差值：{100*report['deltaTop8']:+.2f}个百分点；按BO配对重采样95%区间：{[round(100*x,2) for x in report['deltaInterval95']]}个百分点。",
        f"新增命中{report['gained']}步，丢失原命中{report['lost']}步。所有步骤保留在分母。",
        f"数据纳入{report['sourceAudit']['games']}局、{report['sourceAudit']['observations']}条选手出场记录，覆盖{report['sourceAudit']['fromDate']}至{report['sourceAudit']['throughDate']}。",'',
        '长期使用记录不等于当前版本强度或训练赛熟练度。描述性历史胜率未直接用于本次排序。',
        '无稳定选手ID时只合并同战队ID的名字变体，跨队转会/改名未核验时不强行合并。',
        '这是旧开发集诊断，不能用来承诺未来80%。最新赛事、比赛服补丁、训练赛记录均未新增。',
        '未改写原始CSV、既有模型或旧评测。未自动替换线上排序。30局面辅助对照见comparison.json，不能替代45BO主结果。']
    (out/'报告.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps({k:report[k] for k in ('version','baselineReproducedExactly','deltaTop8','deltaInterval95','gained','lost','seconds')},ensure_ascii=False,indent=2))


if __name__=='__main__':evaluate()
