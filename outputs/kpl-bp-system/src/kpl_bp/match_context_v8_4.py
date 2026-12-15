"""Confirmed lineups and series results; no guessed current roster or learned weights."""
from collections import defaultdict
from copy import deepcopy
from datetime import date
import json
from pathlib import Path

from .live_recommender import ROLES, STAGES
from .strategy_v8_3 import Adviser as RollingAdviser, Evidence
from .experiment_v7 import fingerprint, file_info


def roster_options(root, as_of):
    if date.fromisoformat(as_of).isoformat() != as_of:
        raise ValueError('比赛日期必须为YYYY-MM-DD')
    rows = [json.loads(line) for line in (Path(root)/'outputs/bp-data-v8_1/games.jsonl').read_text(encoding='utf-8').splitlines() if line]
    rows = sorted((g for g in rows if g['date'] < as_of), key=lambda g:(g['date'], g['start'], g['battle']))
    observations = defaultdict(lambda: defaultdict(dict))
    defaults = {}
    for game in rows:
        for side, team in game['teams'].items():
            roster = game['observedPlayers'][side]
            # Only a complete, one-player-per-role observation can supply defaults.
            if len(roster) == 5 and {r['role'] for r in roster} == set(ROLES) and len({r['player'] for r in roster}) == 5:
                defaults[team] = {r['role']:r['player'] for r in roster}
            for row in roster:
                if row['role'] not in ROLES: continue
                players = observations[team][row['role']]
                item = players.setdefault(row['player'], dict(player=row['player'], games=0))
                item['games'] += 1
                item['lastSeen'] = game['date']
    options = {team:{role:sorted(players.values(), key=lambda x:(x['lastSeen'], x['games'], x['player']), reverse=True)
                     for role,players in roles.items()} for team,roles in observations.items()}
    return dict(teams=sorted(options), rosters=defaults, rosterOptions=options, asOf=as_of,
                cutoff=max((g['date'] for g in rows), default=None),
                notice='下拉名单来自此前公开出场记录，不代表当前官方首发；请逐位置确认，可补充新选手。')


def validate_lineups(request):
    teams = request.get('teams')
    if not isinstance(teams, dict) or set(teams) != {'blue','red'}:
        raise ValueError('请先选择双方战队')
    if any(not isinstance(t,str) or not t.strip() or len(t)>80 for t in teams.values()) or teams['blue'] == teams['red']:
        raise ValueError('请选择两支不同战队')
    if request.get('lineupConfirmed') is not True:
        raise ValueError('请先确认双方五个位置的上场名单')
    rosters = request.get('rosters')
    if not isinstance(rosters,dict) or set(rosters) != {'blue','red'}:
        raise ValueError('需要双方完整的上场名单')
    for side in ('blue','red'):
        roster = rosters[side]
        if not isinstance(roster,dict) or set(roster) != set(ROLES):
            raise ValueError('每队必须选择五个位置的选手')
        if any(not isinstance(p,str) or not p.strip() or p != p.strip() or len(p)>80 for p in roster.values()):
            raise ValueError('选手姓名不能为空，且不能超过80个字符')
        if len({p.split('.')[-1].casefold() for p in roster.values()}) != 5:
            raise ValueError('同一位选手不能同时占用两个位置')


class Adviser(RollingAdviser):
    def __init__(self, data, request):
        self.match_requested = request.get('predictor') == 'v84'
        if self.match_requested or request.get('matchUiVersion') == 84:
            validate_lineups(request)
        self.match_request = deepcopy(request)
        super().__init__(data, dict(request, predictor='v83') if self.match_requested else request)

    def match_context(self):
        needed = self.bo//2+1
        return dict(bo=self.bo, game=len(self.history) if self.over else min(self.game,self.bo), teams=self.teams,
                    score={t:self.wins[t] for t in self.teams.values()},
                    matchPoint=[] if self.over else [t for t in self.teams.values() if self.wins[t] == needed-1],
                    seriesOver=self.over, rosters=self.rosters,
                    lineupSource='user_confirmed' if self.match_request.get('lineupConfirmed') else 'unconfirmed',
                    usedHeroes={t:sorted(hs) for t,hs in self.used.items()},
                    previousResults=[dict(game=i+1,winner=g['winner'],teams=g['teams']) for i,g in enumerate(self.history)],
                    notice='采用你确认的名单和已登记赛果；公开出场次数不是训练赛熟练度。')

    def reasons(self, builder, heroes):
        original = super().reasons(builder,heroes)
        if not self.match_requested: return original
        team, enemy = builder.team, builder.opponent
        context = f'BO{self.bo}第{self.game}局，{team} {self.wins[team]}:{self.wins[enemy]} {enemy}；按已确认的本场名单与双方已用英雄预测。'
        return [context] + original

    def ai_context(self):
        # Recompute score, used heroes and match point; ignore client-supplied summaries.
        return dict(self.match_request,matchContext=self.match_context())

    def recommend(self, simulations=64, *, explain=True):
        result = super().recommend(simulations,explain=explain)
        result['matchContext'] = self.match_context()
        if not self.match_requested: return result
        meta=result['metadata']
        parent=meta['modelFingerprint']
        meta.update(model='kpl-match-context-v8.4',parentModelFingerprint=parent,
                    modelFingerprint=fingerprint(dict(parent=parent,code=file_info(self.data.root,Path(__file__)))),
                    predictionStatus='V8.4本场名单与赛果输入；排序参数沿用V8.3，未声称命中率提升',
                    contextSchema='confirmed_match_v84',development=None,rollingComparison=None,
                    missing=['最新赛事及比赛服补丁尚未补齐','训练赛熟练度未知','本场名单由用户确认，非官方自动同步'])
        result['predictor']='v84'
        result['stagePolicy']='v84_confirmed_match_context'
        for rec in result.get('recommendations',[]):
            rec['modelVersion']='v8.4'
            # Rolling parent prepends a release note; put this match's facts first.
            rec['reasons']=rec['reasons'][1:]+rec['reasons'][:1]
        for rec in result.get('currentPrediction',[]):rec['predictor']='v84'
        return result


def finish_game(data, request, adviser_cls=Adviser):
    validate_lineups(request)
    current=adviser_cls(data,request)
    if current.over or current.position.stage != len(STAGES):
        raise ValueError('请先完成本局17个BP阶段，再登记实际胜方')
    winner=request.get('winner')
    if winner not in current.teams.values():raise ValueError('必须明确选择实际获胜战队')
    if not isinstance(request.get('swapSides',False),bool):raise ValueError('换边选项无效')
    record=dict(teams=deepcopy(current.teams), rosters=deepcopy(current.rosters),
                actions=deepcopy(request['actions']), winner=winner,
                lineupSource='user_confirmed',resultSource='user_entered', draftDate=request.get('draftDate'))
    following=deepcopy(request)
    following.update(history=current.history+[record],actions=[])
    for key in ('winner','swapSides'):following.pop(key,None)
    if request.get('swapSides'):
        following['teams']={s:current.teams['red' if s=='blue' else 'blue'] for s in ('blue','red')}
        following['rosters']={s:current.rosters['red' if s=='blue' else 'blue'] for s in ('blue','red')}
    checked=adviser_cls(data,following)
    return dict(history=following['history'],teams=following['teams'],rosters=following['rosters'],
                matchContext=checked.match_context(),seriesOver=checked.over)
