"""Live recommendation preference, NOT an extra BP legality rule.

Keep frozen predictors and their complete scoring universes unchanged. Filter
their ranked outputs before Top-K truncation, without renormalizing scores.
"""
import hashlib
from pathlib import Path

from .live_recommender import ROLES, STAGES, other
from .strategy_v7 import Adviser as BaseAdviser, Evidence

VERSION = 'opponent-role-ban-filter-v1'
POLICY_HASH = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def opponent_role_policy(picks, candidates, roles):
    """Intersect all injective assignments, rather than choosing one best lane.

    Unknown hero roles expand to all lanes. Inconsistent role data disables the
    filter; neither situation justifies silently ruling out possible heroes.
    """
    role_set = set(ROLES)
    masks = {0}
    unknown = []
    for hero in picks:
        allowed = set(roles.get(hero, ())) & role_set
        if not allowed:
            unknown.append(hero)
            allowed = role_set
        masks = {mask | (1 << ROLES.index(role))
                 for mask in masks for role in allowed
                 if not mask & (1 << ROLES.index(role))}
    if not masks:
        return dict(status='inconsistent_roles', lockedRoles=[], openRoles=list(ROLES),
                    excluded=[], unknownPickedHeroes=unknown, assignmentMaskCount=0)
    locked = (1 << len(ROLES)) - 1
    for mask in masks:
        locked &= mask
    locked_roles = [r for i, r in enumerate(ROLES) if locked & (1 << i)]
    excluded = []
    for hero in candidates:
        known = set(roles.get(hero, ())) & role_set
        if known and known <= set(locked_roles):
            excluded.append(hero)
    return dict(status='ok' if not unknown else 'unknown_roles', lockedRoles=locked_roles,
                openRoles=[r for r in ROLES if r not in locked_roles],
                excluded=sorted(excluded), unknownPickedHeroes=unknown,
                assignmentMaskCount=len(masks))


class Adviser(BaseAdviser):
    """Runtime-only adapter shared by V5/V7, decision and response modes."""
    def __init__(self, data, request):
        self.ban_role_filter = request.get('banRoleFilter', True)
        if not isinstance(self.ban_role_filter, bool):
            raise ValueError('Ban分路筛选必须为布尔值')
        self.ban_role_cache = {}
        super().__init__(data, request)

    def ban_policy(self, p):
        if p in self.ban_role_cache:
            return self.ban_role_cache[p]
        result = dict(version=VERSION, enabled=self.ban_role_filter, applicable=False,
                      lockedRoles=[], openRoles=list(ROLES), excluded=[], excludedCount=0,
                      notice='', status='not_ban')
        if p.stage < len(STAGES) and STAGES[p.stage][1] == 'ban':
            target = other(STAGES[p.stage][0])
            candidates = self.legal(p)
            result.update(opponent_role_policy(p.picks(target), candidates, self.data.roles))
            result.update(applicable=self.ban_role_filter, opponentSide=target,
                          opponentPicks=list(p.picks(target)), legalCandidateCount=len(candidates))
            if not self.ban_role_filter:
                result.update(excluded=[], notice='Ban分路筛选已关闭，展示原模型排序。')
            elif result['status'] == 'inconsistent_roles':
                result['notice'] = '对方分路资料冲突，暂不按位置排除Ban建议，请核对英雄分路。'
            else:
                locked = '、'.join(result['lockedRoles']) or '暂无'
                result['notice'] = (f"对方已锁定分路：{locked}；已排除{len(result['excluded'])}个"
                                    '只能占用已锁定分路的Ban目标，仍能摇摆到空缺分路的英雄保留。')
                if result['unknownPickedHeroes']:
                    result['notice'] += '部分已选英雄分路未知，按所有位置保守保留。'
            result['excludedCount'] = len(result['excluded'])
            result['recommendedCandidateCount'] = len(candidates) - result['excludedCount']
            result['notice'] += '这是推荐筛选，不限制手动禁用；分路依据当前本地目录，非胜率保证。'
        self.ban_role_cache[p] = result
        return result

    def filter_ranked(self, p, rows):
        excluded = set(self.ban_policy(p)['excluded'])
        return [row for row in rows if not excluded.intersection(row[0])] if excluded else rows

    def behaviour(self, p):
        return self.filter_ranked(p, super().behaviour(p))

    def ranked(self, p):
        # V7 predict() consumes ranked(), not behaviour(). Preserve raw scores
        # and original softmax mass so hiding options cannot inflate confidence.
        return self.filter_ranked(p, super().ranked(p))

    def ranked_all(self, p):
        return self.filter_ranked(p, super().ranked_all(p))

    def runtime_metadata(self, metadata):
        result = dict(metadata)
        base = result.get('modelFingerprint', '')
        catalog = self.data.catalog.fingerprint
        result.update(baseModel=result.get('model'), baseModelFingerprint=base,
                      model=str(result.get('model', '')) + '+' + VERSION,
                      modelFingerprint=hashlib.sha256(
                          f'{base}:{catalog}:{POLICY_HASH}:{self.ban_role_filter}'.encode()).hexdigest(),
                      recommendationPolicy=dict(version=VERSION, enabled=self.ban_role_filter,
                                                fingerprint=POLICY_HASH,
                                                roleCatalogFingerprint=catalog, evaluated=False))
        result['predictionStatus'] = result.get('predictionStatus', '') + '；新增Ban分路筛选尚未单独评测'
        return result

    def recommend(self, simulations=64, *, explain=True):
        result = super().recommend(simulations, explain=explain)
        result['metadata'] = self.runtime_metadata(result['metadata'])
        policy = self.ban_policy(self.position)
        result['banRolePolicy'] = policy
        if policy['applicable']:
            for rec in result['recommendations']:
                roles = set(self.data.roles.get(rec['heroes'][0], ()))
                remaining = [r for r in policy['openRoles'] if r in roles]
                reason = ('Ban目标仍可补入对方：' + '、'.join(remaining)
                          if remaining else '目标分路资料不足，未按位置武断排除。')
                rec['banRoleReason'] = reason
                rec['reasons'].append(reason)
            if 'predictionSummary' in result:
                result['predictionSummary'].update(
                    filteredCandidateCount=policy['excludedCount'],
                    note='保留原模型分数，不因筛除候选抬高相对倾向；其他质量包含未展示及被筛除候选。')
        return result
