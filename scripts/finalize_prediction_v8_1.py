"""Choose by development Top8 and refit BEFORE reserved calibration BOs."""
from pathlib import Path
from collections import Counter
import json
import sys
from importlib.metadata import version as package_version
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'outputs/kpl-bp-system/src'))
from kpl_bp.prediction_v8_1 import Workspace,fit_statistical,training_pool
from kpl_bp.experiment_v7 import read,write,file_info,fingerprint,verify_frozen


if __name__=='__main__':
    from threadpoolctl import threadpool_limits
    with threadpool_limits(limits=1,user_api='blas'):
        verify_frozen(ROOT);w=Workspace(ROOT);base=ROOT/'outputs/bp-prediction-v8_1'
        candidates=[(p.parent.name,read(p)) for p in (base/'runs').glob('*/summary.json')]
        # Auxiliary seed and ablation runs are not extra opportunities to choose
        # a lucky seed; they are stability/diagnostic results only.
        candidates=[x for x in candidates if not x[0].startswith(('E8_','E9_','filter_'))]
        if not candidates:raise ValueError('No completed development candidate')
        name,selected=max(candidates,key=lambda x:(x[1]['metrics']['all']['top8'],x[1]['metrics']['double']['top8']))
        cfg=selected['configuration'];method=selected.get('method','ranker' if selected.get('params') else 'statistical')
        selection=dict(name=name,configuration=cfg,method=method,development=selected['metrics'],
                       targetReached=selected['metrics']['all']['top8']>=.8,
                       notice='Chosen on old development only; no independent new-event success claim.')
        write(base/'selection.json',selection)
        out=ROOT/'models/prediction_v8_1';out.mkdir(parents=True,exist_ok=True)
        if (out/'manifest.json').exists():
            from kpl_bp.bundle_v8_1 import availability
            previous=read(out/'manifest.json')
            if previous['selectedRun']!=name or previous['configuration']!=cfg or not availability(ROOT)['ready']:
                raise ValueError('A frozen final model exists. Use a new version; no model files were overwritten.')
            print('Identical frozen final model reused.');sys.exit(0)
        final_before=w.manifest['finalTrainBefore']
        parts={k:read(base/'runs'/selected['kindRuns'][k]/'summary.json') if method=='hybrid' else selected
               for k in ('ban','single','double')}
        case_cache={};weight_cache={};weights={};all_cases={};kind_cfg={};kind_methods={};fusion_weights={};models={}
        for kind,part in parts.items():
            part_cfg=part['configuration'];key=json.dumps(part_cfg,sort_keys=True)
            if key not in case_cache:
                case_cache[key]=w.training(part_cfg,final_before)
                weight_cache[key]=fit_statistical(w,case_cache[key],part_cfg)
            cases=case_cache[key]
            for c in cases:all_cases[c['case']]=c
            for stage,ww in weight_cache[key].items():
                from kpl_bp.live_recommender import STAGES
                spec=STAGES[int(stage)];stage_kind='ban' if spec[1]=='ban' else 'double' if spec[2]==2 else 'single'
                if stage_kind==kind:weights[stage]=ww
            child_method=part.get('method','ranker' if part.get('params') else 'statistical')
            kind_cfg[kind]=part_cfg;kind_methods[kind]=child_method
            if child_method=='fusion':fusion_weights[kind]=part['fusionWeight']
            if child_method!='statistical':
                from catboost import CatBoostRanker
                params=part['params']
                child_name=selected['kindRuns'][kind] if method=='hybrid' else name
                fit_folder=base/'runs'/part.get('rankerRun',child_name)
                counts=[read(p)['trees'] for p in fit_folder.glob(f'fold*_{kind}.fit.json')]
                trees=max(1,int(np.median(counts)))
                pool=training_pool(w,[c for c in cases if c['kind']==kind],part_cfg,w.protocol['seed'],params['loss'])
                model=CatBoostRanker(iterations=trees,depth=params['depth'],l2_leaf_reg=params['l2'],loss_function=params['loss'],
                                    learning_rate=.05,random_seed=w.protocol['seed'],thread_count=4,allow_writing_files=False,verbose=False)
                model.fit(pool);del pool
                path=out/f'{kind}.cbm';model.save_model(str(path));models[kind]=path.relative_to(ROOT).as_posix()
        write(out/'statistical_weights.json',weights)
        paths=[out/'statistical_weights.json',ROOT/'outputs/bp-data-v8_1/games.jsonl',ROOT/'outputs/bp-data-v8_1/states.jsonl',
               ROOT/'outputs/bp-data-v8_1/split_manifest.json',ROOT/'outputs/bp-data-v8_1/experiment.lock.json',
               ROOT/'config/prediction_protocol_v8_1.json',ROOT/'config/hero_catalog_v6.json',
               ROOT/'config/ai_execution_policy_v8_1.json',
               ROOT/'site/bp_user_lanes.json',ROOT/'site/hero_assets.js',ROOT/'site/hero_assets_extra.js']
        paths += [ROOT/'site'/p for p in ('kpl_bp_strategy.html','bp_workspace.js','bp_review.js','bp_v81.js','bp_ai.js','bp_workspace.css','bp_workspace_v6.css')]
        paths.append(ROOT/'bp_server.py')
        paths += [ROOT/p for p in models.values()]
        sources=[ROOT/'outputs/kpl-bp-system/src/kpl_bp'/s for s in
                 ('bundle_v8_1.py','strategy_v8_1.py','features_v8_1.py','prediction_v8_1.py','dataset_v8_1.py',
                  'features_v7.py','candidates_v7.py','catalog_v6.py','live_recommender.py','ban_role_policy.py','workspace_v6.py','strategy_v7.py',
                  'ai_runtime.py','ai_rerank_v8_1.py')]
        sources += [ROOT/'scripts'/s for s in ('finalize_prediction_v8_1.py','train_prediction_v8_1.py','extend_prediction_v8_1.py')]
        filter_path=base/'runs'/('filter_'+name)/'summary.json'
        filter_report=read(filter_path) if filter_path.exists() else None
        if filter_report:paths.append(filter_path)
        manifest=dict(version='kpl-top8-v8.1',method=method,configuration=cfg,trainBefore=final_before,
                      environment=dict(python=sys.version.split()[0],packages={p:package_version(p) for p in ('numpy','catboost','threadpoolctl','scikit-learn')}),
                      trainGames=len({(c['series'],c['game']) for c in all_cases.values()}),trainStates=len(all_cases),
                      selectedRun=name,development=selected['metrics'],weights='models/prediction_v8_1/statistical_weights.json',
                      kindConfigurations=kind_cfg,kindMethods=kind_methods,kindFusionWeights=fusion_weights,
                      productFilterDevelopment=filter_report,
                      models=models,files=[file_info(ROOT,p) for p in paths],implementation=[file_info(ROOT,p) for p in sources],
                      independentTest=False,scoreCalibrated=False)
        if method=='fusion':manifest['fusionWeight']=selected['fusionWeight']
        manifest['fingerprint']=fingerprint(manifest)
        if (out/'manifest.json').exists() and read(out/'manifest.json')!=manifest:
            raise ValueError('A final V8.1 manifest already exists; retain it and create a new version before changing selection')
        write(out/'manifest.json',manifest);verify_frozen(ROOT)
        print(json.dumps(selection,ensure_ascii=False,indent=2))
