"""Verified frozen-statistics runtime for the selected V8.1 development candidate."""
import json
from pathlib import Path


MANIFEST='models/prediction_v8_1/manifest.json'


def availability(root):
    path=Path(root)/MANIFEST
    if not path.exists():return dict(ready=False,reason='V8.1实验与最终模型尚未完成')
    try:
        manifest=json.loads(path.read_text(encoding='utf-8'))
        import hashlib
        from .experiment_v7 import fingerprint
        if manifest.get('fingerprint')!=fingerprint({k:v for k,v in manifest.items() if k!='fingerprint'}):
            raise ValueError('V8.1模型清单内容与指纹不一致')
        if not manifest['files'] or not manifest['implementation']:
            raise ValueError('V8.1模型缺少文件或实现清单')
        for row in manifest['files']+manifest['implementation']:
            source=(Path(root)/row['path']).resolve()
            if not source.is_relative_to(Path(root).resolve()) or hashlib.sha256(source.read_bytes()).hexdigest()!=row['sha256']:
                raise ValueError('V8.1文件校验不一致，请核对模型与代码版本')
        return dict(ready=True,version=manifest['version'],modelFingerprint=manifest['fingerprint'],
                    trainBefore=manifest['trainBefore'],method=manifest['method'],
                    development=manifest['development'],independentTest=False,
                    productFilterDevelopment=manifest.get('productFilterDevelopment'),
                    notice='V8.1开发候选，独立新赛事验证尚未完成')
    except (ValueError,KeyError,OSError) as exc:return dict(ready=False,reason=str(exc))


class Bundle:
    def __init__(self,root):
        import numpy as np
        from threadpoolctl import threadpool_limits
        from .dataset_v8_1 import catalog
        from .features_v8_1 import Snapshot
        from .prediction_v8_1 import records,scope_games
        status=availability(root)
        if not status['ready']:raise ValueError(status['reason'])
        self.root=Path(root);self.manifest=json.loads((self.root/MANIFEST).read_text(encoding='utf-8'))
        from importlib.metadata import version as package_version
        for package,expected in self.manifest.get('environment',{}).get('packages',{}).items():
            if package_version(package)!=expected:
                raise ValueError(f'模型依赖版本不一致：{package}。请使用项目.venv-v7环境或重新核验新版本。')
        # The component matrices are tiny. A process-wide BLAS cap avoids
        # oversubscribing concurrent local HTTP requests; CatBoost has its own cap.
        self.blas_limit=threadpool_limits(limits=1,user_api='blas')
        self.cat=catalog(self.root);self.cfg=self.manifest['configuration']
        self.games=records(self.root/'outputs/bp-data-v8_1/games.jsonl')
        self.snapshots={}
        for kind in ('ban','single','double'):
            cfg=self.manifest.get('kindConfigurations',{}).get(kind,self.cfg)
            key=(cfg['scope'],cfg.get('halflife',0),cfg.get('smoothing',15))
            if key not in self.snapshots:
                self.snapshots[key]=Snapshot(scope_games(self.games,cfg['scope'],'20260003'),self.manifest['trainBefore'],
                                            self.cat,cfg.get('halflife',0),cfg.get('smoothing',15))
        self.snapshot=next(iter(self.snapshots.values()))
        self.weights=json.loads((self.root/self.manifest['weights']).read_text(encoding='utf-8'))
        self.models={}
        if self.manifest.get('models'):
            from catboost import CatBoostRanker
            for kind,path in self.manifest['models'].items():
                model=CatBoostRanker();model.load_model(str(self.root/path));self.models[kind]=model

    def builder(self,request):
        from .features_v8_1 import Features
        from .live_recommender import STAGES
        side,typ,count=STAGES[len(request.get('actions',[]))]
        kind='ban' if typ=='ban' else 'double' if count==2 else 'single'
        cfg=self.manifest.get('kindConfigurations',{}).get(kind,self.cfg)
        key=(cfg['scope'],cfg.get('halflife',0),cfg.get('smoothing',15))
        return Features(self.cat,self.snapshots[key],request)

    def scores(self,builder,groups):
        import numpy as np
        from .prediction_v8_1 import feature_pool
        statistical=builder.components(groups)@np.asarray(self.weights[str(builder.state.stage)])
        kind='ban' if builder.typ=='ban' else 'double' if builder.count==2 else 'single'
        method=self.manifest.get('kindMethods',{}).get(kind,self.manifest['method'])
        if method=='statistical':return statistical
        ranked=self.models[kind].predict(feature_pool(builder.matrix(groups)),thread_count=4)
        if method=='ranker':return ranked
        def percentiles(values):
            order=np.argsort(-values,kind='stable');p=np.empty(len(values));p[order]=1-np.arange(len(values))/max(1,len(values)-1);return p
        weight=self.manifest.get('kindFusionWeights',{}).get(kind,self.manifest.get('fusionWeight',.5))
        return weight*percentiles(ranked)+(1-weight)*percentiles(statistical)
