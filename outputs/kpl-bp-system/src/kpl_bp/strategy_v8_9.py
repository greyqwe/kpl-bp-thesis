"""Bounded complete-action re-ranking from uploaded S45 context; opt-in experiment."""
from .strategy_v8_8 import Adviser as Previous, Evidence
from .prediction_context_v8_9 import Context
from .experiment_v7 import fingerprint, file_info


class Adviser(Previous):
    def __init__(self,data,request):
        self.context_requested=request.get('predictor')=='v89'
        self.context_cache={};self.context_details={};self.context_store=None;self.context_error=None
        flags=request.get('predictionContext') or {}
        if not isinstance(flags,dict):raise ValueError('predictionContext必须为对象')
        self.context_mode=flags.get('mode','replay')
        if self.context_mode not in ('live','replay'):raise ValueError('资料模式错误')
        super().__init__(data,dict(request,predictor='v84') if self.context_requested else request)
        if self.context_requested and self.v8_active:
            try:self.context_store=Context.load(data.root)
            except (OSError,ValueError,KeyError,TypeError) as error:self.context_error=str(error)

    def context_enabled(self,b):
        return bool(self.context_store and self.context_store.available(b.snap.as_of,self.context_mode))

    def v8_ranked(self,p):
        base=super().v8_ranked(p)
        if not self.context_requested or not base:return base
        b=self.v8_builder(p)
        if not self.context_enabled(b):return base
        if p not in self.context_cache:
            rows,details=self.context_store.rerank(base,own=b.own,enemy=b.enemy,kind=b.typ)
            self.context_cache[p]=rows;self.context_details[p]=details
        return self.context_cache[p]

    def reasons(self,b,heroes):
        result=super().reasons(b,heroes)
        if not self.context_requested:return result
        self.v8_ranked(self.position)
        d=self.context_details.get(self.position,{}).get(tuple(heroes))
        if not d:return result
        result=[r for r in result if not r.startswith('V8.3保持')]
        parts=[]
        for f in d['heroes']:
            r=f['rates'];p=f['phases']
            if r:parts.append(f"{f['hero']}：展示胜率{r['winRate']:.1%}、出场{r['pickRate']:.1%}、禁用{r['banRate']:.1%}")
            if p:parts.append(f"{f['hero']}前/中/后指标{p[0]:.4f}/{p[1]:.4f}/{p[2]:.4f}")
        result.append('S45资料参与重排（原模型名次85%＋新增资料15%，未经拟合）：'+'；'.join(parts)+'。展示胜率含低分段样本，不是KPL胜率。')
        for e in sorted(d['relations'],key=lambda r:-r['weight'])[:4]:
            if not e['weight']:continue
            result.append(f"潜在针对：{e['source']}→{e['target']}【{e['kind']}】{e['reason']}。成立条件尚未确认，按弱机制先验使用；不是实测对位胜率。")
        result.append('时段指标用于比较候选和当前阵容的强弱曲线；不把指标当作对局胜率，不额外假定具体分钟。')
        return result

    def recommend(self,simulations=64,*,explain=True):
        result=super().recommend(simulations,explain=explain)
        if not self.context_requested:return result
        meta=result['metadata'];enabled=False
        if self.v8_active and not result.get('completed'):
            b=self.v8_builder(self.position);enabled=self.context_enabled(b)
        context=dict(rankingEnabled=enabled,experimental=True,knownAt='2026-11-02',mode=self.context_mode,
            error=self.context_error,notice='S45未拟合先验重排，尚无独立新赛事准确率；条件克制不是实测胜率。')
        if self.context_store:context.update(self.context_store.report())
        meta.update(predictionContext=context,development=None,baseDevelopment=None,
            independentTest=False,calibrated=False,model='kpl-s45-context-v8.9',
            predictionStatus='V8.9 S45资料参与排序（实验）' if enabled else 'V8.9新增资料未满足日期或校验要求，保留原模型排序')
        meta['modelFingerprint']=fingerprint(dict(parent=meta['modelFingerprint'],context=context,
            implementation=file_info(self.data.root,__file__)))
        result.update(predictor='v89',stagePolicy='v89_bounded_joint_context')
        for r in result.get('recommendations',[]):
            r['modelVersion']='v8.9';r['contextEvidence']=self.context_details.get(self.position,{}).get(tuple(r['heroes']))
            r['scoreParts']=r['contextEvidence']['components'] if r['contextEvidence'] else {}
            r['risks']=[s for s in r['risks'] if not s.startswith('45场旧开发BO整体')]
            r['risks'].append(context['notice'])
        for r in result.get('currentPrediction',[]):r['predictor']='v89'
        return result
