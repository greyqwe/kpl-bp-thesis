"""Optional V8.3: same learned parameters, prior-day public statistics."""
from pathlib import Path
from threading import RLock
from datetime import datetime, timezone, timedelta
from .strategy_v8_1 import Evidence, Adviser as FrozenAdviser
from .bundle_v8_1 import Bundle
from .features_v8_1 import Features
from .rolling_history_v8_3 import RollingHistory
from .experiment_v7 import read, fingerprint, file_info


class RollingBundle(Bundle):
    def __init__(self, root):
        super().__init__(root)
        self.history = RollingHistory(self.games, self.cat)
        self.history_lock = RLock()
        self.comparison = read(Path(root)/'outputs/bp-prediction-v8_3/comparison.json')
        lock = read(Path(root)/'outputs/bp-prediction-v8_3/experiment.lock.json')
        for item in lock['implementation']:
            path=(Path(root)/item['path']).resolve()
            if not path.is_relative_to(Path(root).resolve()) or file_info(Path(root),path)!=item:
                raise ValueError('V8.3实验代码与已登记结果不一致。')
        if self.comparison['fingerprint']!=lock['fingerprint']:
            raise ValueError('V8.3实验报告版本不符。')
        self.runtime_fingerprint=fingerprint(dict(parent=self.manifest['fingerprint'],experiment=lock['fingerprint'],
            implementation=file_info(Path(root),Path(__file__)),
            result=file_info(Path(root),Path(root)/'outputs/bp-prediction-v8_3/comparison.json')))

    def builder(self, request):
        from .live_recommender import STAGES
        _,typ,count=STAGES[len(request.get('actions',[]))]
        kind='ban' if typ=='ban' else 'double' if count==2 else 'single'
        cfg=self.manifest['kindConfigurations'][kind]
        with self.history_lock:
            snap=self.history.snapshot(cfg,request['draftDate'])
        return Features(self.cat,snap,request)


class Adviser(FrozenAdviser):
    def __init__(self,data,request):
        self.rolling_requested=request.get('predictor')=='v83'
        mapped=dict(request,predictor='v8') if self.rolling_requested else request
        super().__init__(data,mapped)
        if self.rolling_requested:
            if not self.v8_active:
                raise ValueError('V8.3需要可用的冻结V8.1模型；不静默回退并冒充新模型。')
            if not getattr(data,'v83_bundle',None):data.v83_bundle=RollingBundle(data.root)
            self.v8_bundle=data.v83_bundle

    def ban_policy(self,p):
        result=super().ban_policy(p)
        if self.rolling_requested and self.v8_active:
            result['notice']=result['notice'].replace('冻结历史分路','预测日前的公开历史分路')
        return result

    def recommend(self,simulations=64,*,explain=True):
        result=super().recommend(simulations,explain=explain)
        if not self.rolling_requested:return result
        bundle=self.v8_bundle
        result['predictor']='v83'
        if result.get('completed'):
            result['metadata']=dict(result['metadata'],model='kpl-rolling-history-v8.3',modelFingerprint=bundle.runtime_fingerprint)
            return result
        meta=result['metadata'];comparison=bundle.comparison
        runtime_fingerprint=fingerprint(dict(recipe=bundle.runtime_fingerprint,policy=meta['modelFingerprint']))
        meta.update(model='kpl-rolling-history-v8.3',modelFingerprint=runtime_fingerprint,
                    sourceFingerprint=bundle.runtime_fingerprint,
                    parentModelFingerprint=bundle.manifest['fingerprint'],
                    parameterTrainBefore=bundle.manifest['trainBefore'],
                    statisticsAsOf=self.v8_builder(self.position).snap.as_of,
                    historyUpdatePolicy='strict_prior_calendar_day',
                    predictionStatus='V8.3滚动历史候选；开发小幅改善，尚无独立新赛事证明',
                    parentDevelopment=meta.get('development'),development=comparison['updated'] if self.ban_role_filter else None,
                    developmentIncludesBanFilter=bool(self.ban_role_filter),developmentEvaluation='45BO_prequential_development',
                    rollingComparison={k:comparison[k] for k in ('baseline','updated','deltaTop8','deltaInterval95','independentTest')} if self.ban_role_filter else None)
        result['stagePolicy']='v83_rolling_joint_action'
        for rec in result['recommendations']:
            rec['modelVersion']='v8.3'
            rec['reasons'].insert(0,f"V8.3保持原模型参数不变，公开历史更新至{meta['cutoff'] or '无历史'}；只读取预测日前的比赛。")
            rec['risks'].append('45场旧开发BO整体仅改善约0.70个百分点，差值区间跨0；并非已证明泛化提升，单选点估计略降。')
        for rec in result['currentPrediction']:rec['predictor']='v83'
        return result
