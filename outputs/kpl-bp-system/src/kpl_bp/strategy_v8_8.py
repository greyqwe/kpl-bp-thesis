"""Attach traceable season evidence without relabelling old predictive scores."""
from .strategy_v8_6 import Adviser as Previous, Evidence
from .season_evidence_v8_8 import SeasonEvidence
from . import season_evidence_v8_8 as season_module
from .experiment_v7 import fingerprint, file_info


class Adviser(Previous):
    def __init__(self, data, request):
        super().__init__(data, request)
        context = request.get('seasonContext') or {}
        if not isinstance(context,dict):raise ValueError('seasonContext 必须为对象')
        self.season_patch = context.get('patchId')
        if self.season_patch is not None and not isinstance(self.season_patch,str):raise ValueError('版本ID必须为字符串')
        # Conditions require reviewed structured evidence; arbitrary client flags aren't trusted.
        self.season_store = SeasonEvidence.load(data.root, data.names)

    def season_snapshot(self, b):
        return self.season_store.snapshot(b.snap.as_of, self.season_patch)

    def season_action(self, b, heroes):
        result=self.season_snapshot(b).action(heroes,b.own,b.enemy,b.typ)
        result['phaseEvidence']=self.season_store.phase_evidence(heroes,b.snap.as_of)
        return result

    def reasons(self, b, heroes):
        reasons = super().reasons(b, heroes)
        evidence=self.season_action(b, heroes)
        for f in evidence['facts']:
            label = '巅峰赛观察' if f['kind']=='ladder' else '版本调整' if f['kind']=='change' else '直接克制依据'
            suffix = '；条件待确认' if not f['conditionsMet'] else ''
            reasons.append(f"{label}（{f['scope']}，{f['source']['publishedAt']}）：{f['summary']}{suffix}。仅补充依据，未调整预测排序。来源：{f['source']['url']}")
        for f in evidence['phaseEvidence']:
            reasons.append(f"营地强势时段榜公开预览（{f['snapshotDate']}）：{f['hero']}前期{f['early']:.4f}、中期{f['mid']:.4f}、后期{f['late']:.4f}。这是页面原始指标，定义、分段与样本量未公开，算法测试中；不按胜率解释。来源：{f['source']['url']}")
        return reasons

    def recommend(self, simulations=64, *, explain=True):
        result = super().recommend(simulations, explain=explain)
        if not self.v8_active or result.get('completed'):return result
        b = self.v8_builder(self.position)
        meta = result['metadata']
        meta['seasonEvidence'] = self.season_snapshot(b).metadata()
        meta['modelFingerprint'] = fingerprint(dict(parent=meta['modelFingerprint'],
            seasonEvidence=self.season_store.fingerprint, patchId=self.season_patch,
            implementation=[file_info(self.data.root,__file__),file_info(self.data.root,season_module.__file__)]))
        for r in result.get('recommendations',[]):r['seasonEvidence'] = self.season_action(b,r['heroes'])
        return result
