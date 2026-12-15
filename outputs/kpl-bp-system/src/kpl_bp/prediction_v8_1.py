"""Equal-BO Top8 learning/evaluation, with immutable per-configuration results."""
from collections import Counter, defaultdict, OrderedDict
from pathlib import Path
import json
import math
import random
import time
import numpy as np

from .dataset_v8_1 import catalog, make_states
from .features_v8_1 import Snapshot, Features, FEATURES
from .experiment_v7 import read, write, file_info, fingerprint
from .ban_role_policy import opponent_role_policy
from .live_recommender import STAGES, other

VERSION = 'kpl-top8-v8.1'
COMPONENTS = ['全局频率','阶段频率','战队阶段','对应选手','完整动作共现','公开阵容响应','可行分路','可选机会修正']


def records(path):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines() if line]


def metrics(rows):
    result = {}
    for kind in ('all','ban','single','double','pick'):
        chosen = [r for r in rows if kind=='all' or r['kind']==kind or kind=='pick' and r['kind']!='ban']
        by = defaultdict(list)
        for r in chosen:by[r['series']].append(r)
        m = dict(states=len(chosen), series=len(by), failures=sum(r['rank']==0 for r in chosen))
        for k in (1,3,8):
            m['hit'+str(k)] = sum(0<r['rank']<=k for r in chosen)
            m['top'+str(k)] = sum(sum(0<r['rank']<=k for r in rs)/len(rs) for rs in by.values())/max(1,len(by))
        m['microTop8'] = m['hit8']/max(1,len(chosen))
        result[kind] = m
    return result


def interval(rows, other_rows=None, count=2000, seed=20261023):
    rng = random.Random(seed);by = defaultdict(list)
    lookup = {r['case']:r for r in other_rows} if other_rows is not None else None
    for r in rows:
        value = int(0<r['rank']<=8)
        if lookup is not None:value -= int(0<lookup[r['case']]['rank']<=8)
        by[r['series']].append(value)
    values = [sum(v)/len(v) for v in by.values()]
    if not values:return [None,None]
    samples = sorted(sum(rng.choice(values) for _ in values)/len(values) for _ in range(count))
    return [samples[int(.025*count)],samples[min(count-1,int(.975*count))]]


def fit_mixture(probabilities, sample_weights, prior=None):
    if not len(probabilities):return np.asarray(prior if prior is not None else [1,0,0,0,0,0,0,0],dtype=float)
    x = np.asarray(probabilities,dtype=np.float64);sw = np.asarray(sample_weights)
    p = np.asarray(prior if prior is not None else [.1,.2,.2,.1,.1,.1,.1,.1])
    p = p/max(p.sum(),1e-300)
    weights = p.copy()
    for _ in range(150):
        response = x*weights
        response /= np.maximum(response.sum(axis=1,keepdims=True),1e-300)
        new = (response*sw[:,None]).sum(axis=0)+3*p
        new /= new.sum()
        if np.max(np.abs(new-weights))<1e-8:break
        weights = new
    return weights


def scope_games(games, scope, target):
    if scope in ('A','B'):return [g for g in games if g['league']==target]
    year = {'C':'2026','D':'2025','E':'2024'}[scope]
    return [g for g in games if g['league'][:4]>=year]


class Workspace:
    def __init__(self, root):
        self.root = root
        self.protocol = read(root/'config/prediction_protocol_v8_1.json')
        folder = root/'outputs/bp-data-v8_1'
        self.identity = read(folder/'experiment.lock.json')
        self.games = records(folder/'games.jsonl')
        self.states = records(folder/'states.jsonl')
        self.manifest = read(folder/'split_manifest.json')
        self.cat = catalog(root)
        self.snapshot_cache = OrderedDict()
        self.scope_cache = {}

    def history(self, scope):
        if scope not in self.scope_cache:self.scope_cache[scope] = scope_games(self.games,scope,self.protocol['target_league'])
        return self.scope_cache[scope]

    def cases(self, scope, sampled=False):
        key = scope+('_sampled' if sampled else '_all')
        if key not in self.scope_cache:self.scope_cache[key] = make_states(self.history(scope),self.protocol['seed'],sampled)
        return self.scope_cache[key]

    def snapshot(self, cfg, cutoff):
        key = (cfg['scope'],cutoff,cfg.get('halflife',0),cfg.get('smoothing',15))
        if key in self.snapshot_cache:
            self.snapshot_cache.move_to_end(key)
            return self.snapshot_cache[key]
        snap = Snapshot(self.history(cfg['scope']),cutoff,self.cat,cfg.get('halflife',0),cfg.get('smoothing',15))
        self.snapshot_cache[key] = snap
        if len(self.snapshot_cache)>6:self.snapshot_cache.popitem(last=False)
        return snap

    def builder(self, case, cfg, cutoff=None):
        return Features(self.cat,self.snapshot(cfg,cutoff or case['date']),case['request'])

    def validation(self, fold):
        ids = set(fold['validationSeries'])
        return [s for s in self.states if s['series'] in ids]

    def training(self, cfg, cutoff):
        return [s for s in self.cases(cfg['scope'],cfg.get('sampled',False)) if s['date']<cutoff]


def config_lock(workspace, name, cfg):
    root = workspace.root
    folder = root/'outputs/bp-prediction-v8_1/runs'/name
    folder.mkdir(parents=True,exist_ok=True)
    paths = [root/'outputs/kpl-bp-system/src/kpl_bp'/n for n in
             ('prediction_v8_1.py','features_v8_1.py','dataset_v8_1.py')]
    paths.append(root/'scripts/train_prediction_v8_1.py')
    identity = dict(version=VERSION,configuration=cfg,dataset=workspace.identity['fingerprint'],
                    implementation=[file_info(root,p) for p in paths],
                    protocol=workspace.protocol,independentTest=False)
    identity['fingerprint'] = fingerprint(identity)
    path = folder/'experiment.lock.json'
    if path.exists() and read(path)!=identity:
        raise ValueError('Configuration implementation changed; preserve run and use a new run name: '+name)
    write(path,identity)
    return folder, identity


def fit_statistical(workspace, cases, cfg):
    by = defaultdict(list);begin=time.perf_counter()
    by_bo = Counter((c['kind'],c['series']) for c in cases)
    for i,case in enumerate(sorted(cases,key=lambda c:(c['date'],c['case'])),1):
        b = workspace.builder(case,cfg); groups = b.state.groups()
        target = tuple(case['expected'])
        if target not in groups:
            raise ValueError('A preregistered training target is outside pure legality: '+case['case'])
        p = b.components(groups)[groups.index(target)]
        by[case['kind']].append((case,p,1/by_bo[(case['kind'],case['series'])]))
        if i%1500==0:print(f'  mixture training {i}/{len(cases)} {time.perf_counter()-begin:.1f}s',flush=True)
    weights = {}
    for kind,rows in by.items():
        shared = fit_mixture([r[1] for r in rows],[r[2] for r in rows])
        for stage in range(17):
            chosen = [r for r in rows if r[0]['stage']==stage]
            if chosen:weights[str(stage)] = fit_mixture([r[1] for r in chosen],[r[2] for r in chosen],shared).tolist()
    return weights


def score_row(case, groups, values, b, cfg):
    order = np.argsort(-values,kind='stable')
    excluded = set()
    if cfg.get('ban_filter') and case['kind']=='ban':
        target = other(STAGES[case['stage']][0])
        excluded = set(opponent_role_policy(b.state.picks(target),[h[0] for h in groups],b.snap.roles)['excluded'])
        order = np.asarray([i for i in order if groups[int(i)][0] not in excluded],dtype=int)
    expected = tuple(case['expected'])
    rank = next((i+1 for i,idx in enumerate(order) if groups[int(idx)]==expected),0)
    best = [list(groups[int(i)]) for i in order[:8]]
    top_values = [float(values[int(i)]) for i in order[:9]]
    gap = top_values[7]-top_values[8] if len(top_values)>8 else 0
    return dict(case=case['case'],series=case['series'],date=case['date'],game=case['game'],
                stage=case['stage'],kind=case['kind'],rank=rank,top8=best,
                top32=[list(groups[int(i)]) for i in order[:32]],expected=case['expected'],
                candidates=len(groups),filtered=len(excluded),filteredTruth=bool(excluded.intersection(expected)),
                gap8=gap,scoreSpread=(top_values[0]-top_values[-1] if top_values else 0),
                historicalGames=len(b.snap.games),cutoff=b.snap.cutoff,
                rosterMissing=b.roster_missing,patchUnknown=not b.snap.patch_known)


def run_statistical(workspace, name, cfg):
    out,identity = config_lock(workspace,name,cfg)
    if (out/'summary.json').exists():return read(out/'summary.json')
    all_rows=[];begin=time.perf_counter()
    for fold in workspace.manifest['folds']:
        row_path = out/f"fold{fold['fold']}_rows.json"
        if row_path.exists():
            all_rows += read(row_path);continue
        print(f"{name} fold {fold['fold']} starting",flush=True)
        cases = workspace.training(cfg,fold['validationFrom'])
        weights = fit_statistical(workspace,cases,cfg)
        rows=[]
        for case in workspace.validation(fold):
            b = workspace.builder(case,cfg,fold['validationFrom']);groups=b.state.groups()
            scores = b.components(groups)@np.asarray(weights[str(case['stage'])])
            rows.append(score_row(case,groups,scores,b,cfg))
        write(row_path,rows);write(out/f"fold{fold['fold']}_weights.json",weights)
        all_rows += rows
        print(f"{name} fold {fold['fold']} Top8={metrics(rows)['all']['top8']:.4f}",flush=True)
    report = dict(configuration=cfg,fingerprint=identity['fingerprint'],metrics=metrics(all_rows),
                  seconds=time.perf_counter()-begin,top8Interval=interval(all_rows),independentTest=False)
    write(out/'rows.json',all_rows);write(out/'summary.json',report)
    return report


def feature_pool(matrix, **kwargs):
    from catboost import Pool, FeaturesData
    # Keep numeric columns float32; do not materialize millions of Python float
    # objects just to carry seven categorical columns in the same object array.
    cats = matrix[:,:7].astype(np.int64).astype(str).astype(object)
    data = FeaturesData(num_feature_data=np.ascontiguousarray(matrix[:,7:],dtype=np.float32),
                        cat_feature_data=cats, num_feature_names=[f['name'] for f in FEATURES[7:]],
                        cat_feature_names=[f['name'] for f in FEATURES[:7]])
    return Pool(data,**kwargs)


def training_pool(workspace, cases, cfg, seed, loss='PairLogit', snapshot_cutoff=None):
    matrices=[];labels=[];group_ids=[];pairs=[];pair_weights=[];group_weights=[];offset=0
    by_bo=Counter(c['series'] for c in cases)
    # Resource pilot registration: at most 32 negatives per training state;
    # complete legal pools remain mandatory for validation and test.
    for gid,case in enumerate(sorted(cases,key=lambda c:(c['date'],c['case']))):
        b=workspace.builder(case,cfg,snapshot_cutoff);groups=b.state.groups();target=tuple(case['expected'])
        if target not in groups:raise ValueError('Training target outside legal universe')
        scores=b.components(groups)[:,1];truth=groups.index(target)
        hard=[int(i) for i in np.argsort(-scores,kind='stable') if i!=truth][:8]
        rest=sorted(set(range(len(groups)))-set(hard)-{truth})
        rng=random.Random(str(seed)+case['case'])
        selected=sorted([truth]+hard+rng.sample(rest,min(24,len(rest))))
        chosen=[groups[i] for i in selected];x=b.matrix(chosen);local=selected.index(truth)
        matrices.append(x);labels.extend(int(i==truth) for i in selected);group_ids.extend([gid]*len(selected))
        group_weights.extend([1/by_bo[case['series']]]*len(selected))
        if loss=='PairLogit':
            for j in range(len(selected)):
                if j!=local:
                    pairs.append((offset+local,offset+j));pair_weights.append(1/(max(1,len(selected)-1)*by_bo[case['series']]))
        offset+=len(selected)
    if not matrices:raise ValueError('No training groups')
    kwargs=dict(label=labels,group_id=group_ids)
    if loss=='PairLogit':kwargs.update(pairs=pairs,pairs_weight=pair_weights)
    else:kwargs['group_weight']=group_weights
    return feature_pool(np.vstack(matrices),**kwargs)


def run_ranker(workspace,name,cfg,params):
    from catboost import CatBoostRanker
    out,identity=config_lock(workspace,name,dict(cfg,ranker=params))
    if (out/'summary.json').exists():return read(out/'summary.json')
    rows=[];trees=defaultdict(list);begin=time.perf_counter()
    seed=params.get('seed',workspace.protocol['seed'])
    for fold in workspace.manifest['folds']:
        for kind in ('ban','single','double'):
            prefix=out/f"fold{fold['fold']}_{kind}"
            row_path=prefix.with_suffix('.rows.json')
            if row_path.exists():rows+=read(row_path);continue
            print(f"{name} fold{fold['fold']} {kind} training",flush=True)
            all_train=workspace.training(cfg,fold['validationFrom'])
            train=[c for c in all_train if c['date']<fold['trainBefore'] and c['kind']==kind]
            stop=[c for c in all_train if c['date']>=fold['trainBefore'] and c['kind']==kind]
            train_pool=training_pool(workspace,train,cfg,seed,params['loss'])
            stop_pool=training_pool(workspace,stop,cfg,seed,params['loss'],fold['trainBefore'])
            model=CatBoostRanker(iterations=workspace.protocol['ranker_iterations'],learning_rate=.05,
                                depth=params['depth'],l2_leaf_reg=params['l2'],loss_function=params['loss'],
                                eval_metric='NDCG:top=8',random_seed=seed,thread_count=4,
                                allow_writing_files=False,verbose=False)
            model.fit(train_pool,eval_set=stop_pool,early_stopping_rounds=60,use_best_model=True)
            del train_pool,stop_pool
            model.save_model(str(prefix.with_suffix('.cbm')))
            trees[kind].append(model.tree_count_)
            part=[]
            for case in workspace.validation(fold):
                if case['kind']!=kind:continue
                b=workspace.builder(case,cfg,fold['validationFrom']);groups=b.state.groups()
                values=model.predict(feature_pool(b.matrix(groups)),thread_count=4)
                part.append(score_row(case,groups,values,b,cfg))
            write(row_path,part);rows+=part
            write(prefix.with_suffix('.fit.json'),dict(trees=model.tree_count_,trainingStates=len(train),stopStates=len(stop),
                                                       negativeHard=8,negativeRandom=24,stopUsesSampledCandidates=True))
            print(f"{name} fold{fold['fold']} {kind} Top8={metrics(part)['all']['top8']:.4f}",flush=True)
    report=dict(configuration=cfg,params=params,fingerprint=identity['fingerprint'],metrics=metrics(rows),
                trees=dict(trees),seconds=time.perf_counter()-begin,top8Interval=interval(rows),independentTest=False)
    write(out/'rows.json',rows);write(out/'summary.json',report)
    return report
