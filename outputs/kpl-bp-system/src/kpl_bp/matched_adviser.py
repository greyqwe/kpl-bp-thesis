"""Use the archived ranking models in the interactive and collection workflows."""
from . import kpl_2026, matched_ranking
from .experiment_v7 import file_info, fingerprint
from .live_recommender import STAGES, other
from .prediction_context_v8_9 import Context
from .strategy_v8_9 import Adviser as Previous


class Adviser(Previous):
    def __init__(self, data, request):
        self.strict_rules = request.get('ruleProfile') == kpl_2026.PROFILE
        self.matched_arm = request.get('predictor') if request.get('predictor') in matched_ranking.ARMS else None
        if self.strict_rules and not self.matched_arm and request.get('predictor') not in ('v84', 'v89'):
            raise ValueError('KPL 2026规则档案支持本场名单模型和年总实验模型')
        if self.matched_arm:
            request = dict(request, predictor='v84', banRoleFilter=False)
        if self.strict_rules:
            request = dict(request, ruleProfile='observed_10ban', yuanliuPolicy='legacy')
        self.matched_cache = {}
        super().__init__(data, request)
        if self.strict_rules:
            self.rule_profile = kpl_2026.PROFILE

    def legal(self, position):
        names = super().legal(position)
        if not self.strict_rules or position.stage >= len(STAGES):
            return names
        side, kind, _ = STAGES[position.stage]
        previous = self.used[self.teams[side if kind == 'pick' else other(side)]]
        blocked = kpl_2026.blocked_heroes(
            self.data.catalog.family, kind, position.bans(),
            position.picks('blue') + position.picks('red'), previous)
        return [hero for hero in names if hero not in blocked]

    def family_compatible(self, position, heroes):
        if self.strict_rules and position.stage < len(STAGES):
            return kpl_2026.compatible_group(self.data.catalog.family, STAGES[position.stage][1], heroes)
        return super().family_compatible(position, heroes)

    def apply(self, position, heroes):
        if self.strict_rules and not self.family_compatible(position, heroes):
            raise ValueError('同一双选不能提交两个元流之子职业')
        return super().apply(position, heroes)

    def v8_ranked(self, position):
        if not self.strict_rules and not self.matched_arm:
            return super().v8_ranked(position)
        if position.stage >= len(STAGES):
            return []
        if position not in self.matched_cache:
            # The inherited builder uses archived features. Filter legal groups before scoring.
            builder = self.v8_builder(position)
            groups = builder.state.groups()
            if self.strict_rules:
                groups = kpl_2026.legal_groups(builder.state, groups)
            ranked = matched_ranking.base_rank(self.v8_bundle, builder, groups)
            if self.matched_arm:
                ranked = matched_ranking.rank(self.data.root, self.v8_bundle, Context.load(self.data.root),
                                              builder, ranked, self.matched_arm)
            elif self.context_requested and self.context_enabled(builder):
                ranked, details = self.context_store.rerank(ranked, own=builder.own,
                                                            enemy=builder.enemy, kind=builder.typ)
                self.context_details[position] = details
            self.matched_cache[position] = ranked
        return self.matched_cache[position]

    def recommend(self, simulations=64, *, explain=True):
        result = super().recommend(simulations, explain=explain)
        if self.matched_arm:
            _, _, _, recipe = matched_ranking.load(str(self.data.root))
            label = matched_ranking.LABELS[self.matched_arm]
            result.update(predictor=self.matched_arm, stagePolicy=self.matched_arm)
            result['metadata'].update(model=label, predictionStatus=label, development=None,
                                      independentTest=False, modelFingerprint=fingerprint(dict(
                                          ranking=recipe, arm=self.matched_arm, rules=self.rule_profile,
                                          implementation=file_info(self.data.root, __file__),
                                          parent=result['metadata']['modelFingerprint'])))
            for row in result.get('recommendations', []):
                row['modelVersion'] = label
                row['reasons'].insert(0, label + '按当前规则下的合法完整动作排序。')
            for row in result.get('currentPrediction', []):
                row['predictor'] = self.matched_arm
        return result
