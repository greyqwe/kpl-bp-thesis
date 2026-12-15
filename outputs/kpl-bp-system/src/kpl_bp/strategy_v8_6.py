"""Dated player evidence by default; explicitly opt-in experimental player ranking."""
from pathlib import Path
from threading import RLock
from types import SimpleNamespace
import json

from .match_context_v8_4 import Adviser as MatchAdviser, Evidence
from .strategy_v8_3 import RollingBundle
from . import player_history_v8_6 as profile_module
from .player_history_v8_6 import PlayerHistory, builder, action_evidence, file_record, FOLDER, CONFIG
from .experiment_v7 import read, fingerprint, file_info
from .live_recommender import STAGES


class PublicHistory:
    def __init__(self, root):
        root=Path(root).resolve()
        self.lock=RLock()
        # Resolve import paths containing '..' without altering the registered experiment code.
        manifest=read(root/FOLDER/'manifest.json');cfg=read(root/CONFIG)
        if (cfg!=manifest['configuration'] or
                file_record(root,(root/FOLDER/'observations.jsonl').resolve())!=manifest['observations'] or
                file_record(root,Path(profile_module.__file__).resolve())!=manifest['implementation']):
            raise ValueError('选手历史数据或实现与登记版本不一致')
        rows=[json.loads(line) for line in (root/FOLDER/'observations.jsonl').read_text(encoding='utf-8').splitlines() if line]
        self.history=PlayerHistory(rows=rows,cfg=cfg)
        self.history.manifest=manifest
        self.comparison=read(Path(root)/'outputs/bp-prediction-v8_6/comparison.json')
        registered=read(Path(root)/'outputs/bp-prediction-v8_6/experiment.lock.json')
        for item in registered['implementation']:
            path=(Path(root)/item['path']).resolve()
            if not path.is_relative_to(Path(root).resolve()) or file_record(Path(root),path)!=item:
                raise ValueError('选手历史实验实现已变化，不能继续引用旧成绩')
        if (registered['data']!=self.history.manifest or
                registered['fingerprint']!=self.comparison['fingerprint']):
            raise ValueError('选手历史实验数据或报告版本不一致')
        self.fingerprint=fingerprint(dict(data=self.history.manifest['fingerprint'],
            implementation=file_info(Path(root),Path(__file__)),
            evaluation=file_info(Path(root),Path(root)/'outputs/bp-prediction-v8_6/comparison.json')))

    def snapshot(self, day):
        with self.lock:return self.history.snapshot(day)


class ExpandedBundle(RollingBundle):
    def __init__(self, root, public):
        super().__init__(root)
        self.public=public
        self.runtime_fingerprint=fingerprint(dict(parent=self.runtime_fingerprint,playerHistory=public.fingerprint))

    def builder(self, request):
        _,typ,count=STAGES[len(request.get('actions',[]))]
        kind='ban' if typ=='ban' else 'double' if count==2 else 'single'
        with self.history_lock, self.public.lock:
            base=self.history.snapshot(self.manifest['kindConfigurations'][kind],request['draftDate'])
            return builder(self.cat,base,request,self.public.history)


class Adviser(MatchAdviser):
    def __init__(self, data, request):
        self.extended_requested=request.get('predictor')=='v86'
        super().__init__(data,dict(request,predictor='v84') if self.extended_requested else request)
        self.public=None
        if self.match_requested:
            if not getattr(data,'player_history_v86',None):data.player_history_v86=PublicHistory(data.root)
            self.public=data.player_history_v86
        if self.extended_requested:
            if not getattr(data,'v86_bundle',None):data.v86_bundle=ExpandedBundle(data.root,self.public)
            self.v8_bundle=data.v86_bundle

    def player_facts(self, b, heroes):
        # Evidence for the default model uses its ORIGINAL role assignment/ranking.
        snapshot=self.public.snapshot(b.snap.as_of)
        proxy=SimpleNamespace(snap=SimpleNamespace(profiles=snapshot,profile_team=b.snap.profile_team
            if self.extended_requested else b.team if b.typ=='pick' else b.opponent,roles=b.snap.roles),
            typ=b.typ,assignment=b.assignment,own=b.own,roster=b.roster)
        return action_evidence(proxy,heroes)

    def reasons(self, b, heroes):
        original=super().reasons(b,heroes)
        if self.public is None:return original
        # Narrow event-scope counts could look like missing career history; replace those lines.
        original=[r for r in original if '条公开记录中，使用' not in r]
        facts=self.player_facts(b,heroes)
        text='公开选手记录（严格早于'+b.snap.as_of+'）：'+'；'.join(
            f"{e['player'] or '名单未知'}/{e['role']}→{e['hero']}："+
            (f"累计{e['games']}次，近90日{e['recent90']}次，最近{e['lastUsed'] or '未观测'}" if e['identity'] else '身份未匹配，经验未知')
            for e in facts)
        text+='。未观测不等于不会玩；公开使用次数不等于训练赛熟练度。'
        return original[:1]+[text]+original[1:]

    def recommend(self, simulations=64, *, explain=True):
        result=super().recommend(simulations,explain=explain)
        if self.public is None:return result
        meta=result['metadata'];prior=meta['modelFingerprint']
        meta['modelFingerprint']=fingerprint(dict(parent=prior,playerEvidence=self.public.fingerprint))
        meta['playerHistory']=dict(version='v8.6',dataFingerprint=self.public.history.manifest['fingerprint'],
            rankingEnabled=self.extended_requested,
            notice='2022年以来公开使用经验；未知身份不按零熟练度处理，跨队身份尚未核实的不合并。')
        if not result.get('completed') and self.position.stage<len(STAGES):
            b=self.v8_builder(self.position);snapshot=self.public.snapshot(b.snap.as_of)
            meta['playerHistory'].update(asOf=snapshot.as_of,cutoff=snapshot.cutoff,
                observations=sum(snapshot.raw_total[k] for k in snapshot.raw_total if k[1]=='*'))
            for rec in result.get('recommendations',[]):
                rec['playerEvidence']=self.player_facts(b,tuple(rec['heroes']))
        if self.extended_requested:
            result['predictor']='v86';result['stagePolicy']='v86_experimental_player_history'
            meta.update(model='kpl-player-history-v8.6',predictionStatus='V8.6选手历史实验；整体未提升，非默认模型',
                development=self.public.comparison['updated'] if self.ban_role_filter else None,
                playerComparison=self.public.comparison,developmentEvaluation='45BO_old_development',independentTest=False)
            for rec in result.get('recommendations',[]):
                rec['modelVersion']='v8.6'
                rec['reasons']=[r for r in rec['reasons'] if not r.startswith('V8.3保持')]
                rec['risks']=[r for r in rec['risks'] if not r.startswith('45场旧开发BO整体')]
                rec['risks'].append('旧开发45BO整体Top8为69.15%，对照69.44%；尚未证明提升，因此仅供手动比较。')
            for rec in result.get('currentPrediction',[]):rec['predictor']='v86'
        else:
            meta['predictionStatus']='原V8.4排序保持；补充2022年以来选手公开使用依据'
        return result
