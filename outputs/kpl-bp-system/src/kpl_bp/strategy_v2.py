"""Audited, role-complete drafting and a separate historical behaviour model.

The v1 implementation remains untouched for reproducible comparisons. This is
NOT a calibrated win predictor. Behaviour uses past grouped choices, never
match outcomes, future draft actions, or a held-out match's observed roster.
"""
from collections import Counter, defaultdict
from datetime import date
from itertools import combinations
from pathlib import Path
import json
import math

from .live_recommender import Evidence as BaseEvidence, Adviser as BaseAdviser
from .live_recommender import STAGES, ROLES, TAGS, Position, other, posterior
from .benchmark import audit_dataset, cohort_samples, grouped_actions

VERSION = "role-complete-behaviour-v2"


class Evidence(BaseEvidence):
    @classmethod
    def audited(cls, root):
        protocol = json.loads((root / "config/benchmark_protocol_v1.json").read_text(encoding="utf-8"))
        audit = audit_dataset(root, protocol)
        samples = [s for part in ("train", "validation", "historical_regression")
                   for s in cohort_samples(audit, protocol, part)]
        obj = cls.from_samples(root, samples)
        obj.audit_summary = audit["summary"]
        return obj

    def _aggregate(self):
        super()._aggregate()
        self.stage_hero = defaultdict(Counter)
        self.team_stage_hero = defaultdict(Counter)
        self.stage_group = defaultdict(Counter)
        self.team_stage_group = defaultdict(Counter)
        self.stage_games = Counter()
        self.team_stage_games = Counter()
        self.contexts = defaultdict(list)
        self.player_games = Counter()
        self.player_uses = Counter()
        self.role_uses = Counter()
        cutoff = date.fromisoformat(self.cutoff)
        for sample in self.latest:
            try:
                actions = grouped_actions(sample["bp"])
            except ValueError:
                continue
            # Temporal recency, not a claim about patch equivalence.
            weight = 2 ** (-(cutoff-date.fromisoformat(sample["date"])).days / 45)
            for ps in sample["camps"].values():
                for r in ps:
                    self.player_games[r["player_name"]] += weight
                    self.player_uses[(r["player_name"], r["hero_name"])] += weight
                    self.role_uses[(r["hero_name"], r["position_desc"])] += 1
            p = Position()
            for stage, (side, typ, _) in enumerate(STAGES):
                team = sample["camps"]["1" if side == "blue" else "2"][0]["team_name"]
                hs = tuple(sorted(actions[stage]))
                self.stage_games[stage] += weight
                self.team_stage_games[(team, stage)] += weight
                self.stage_hero[stage].update({h: weight for h in hs})
                self.team_stage_hero[(team, stage)].update({h: weight for h in hs})
                self.stage_group[stage][hs] += weight
                self.team_stage_group[(team, stage)][hs] += weight
                self.contexts[stage].append((team, frozenset(p.picks(side)),
                                           frozenset(p.picks(other(side))), hs, weight))
                p = Position(p.actions + ((side, typ, hs),))

    def metadata(self):
        meta = super().metadata()
        meta.update(model=VERSION, behaviour="阶段/战队/选手使用频次与公开前缀；45天半衰期，未校准概率",
                    audit="按整场BO隔离异常；特殊盲选局不用于常规BP学习",
                    deployment="历史数据辅助，不保证复现真实BP；当前补丁仍未核验")
        return meta


class Adviser(BaseAdviser):
    def __init__(self, data, request):
        # Keep v1 state validation and atomic grouped actions exactly intact.
        super().__init__(data, request)
        self.assign_cache = {}
        self.hero_cache = {}
        self.behaviour_cache = {}
        self.full_cache = {}
        self.completion_cache = {}
        self.reserve_cache = {}
        self.mask_cache = {(): (0,)}
        self.role_bits = {h: tuple(1 << ROLES.index(r) for r in sorted(data.roles[h])) for h in data.names}

    def assignment(self, heroes, side):
        key = (tuple(sorted(heroes)), side)
        if key not in self.assign_cache:
            best, best_value = None, -math.inf
            roster = self.rosters.get(side) or self.data.rosters.get(self.teams[side], {})
            def walk(i, taken, mapping, value):
                nonlocal best, best_value
                if i == len(key[0]):
                    if value > best_value: best, best_value = dict(mapping), value
                    return
                h = key[0][i]
                for role in sorted(self.data.roles[h]):
                    if role not in taken:
                        fit = .12*(posterior(self.data.player.get((roster.get(role), h)))-.5)+self.lane_support(h, role)
                        walk(i+1, taken|{role}, mapping+[(h,role)], value+fit)
            walk(0,set(),[],0.)
            self.assign_cache[key] = best
        return self.assign_cache[key]

    def lane_support(self, h, role):
        n = self.data.hero.get(h, (0,0))[0]
        # Penalize speculative off-role use softly; screenshot roles remain
        # legal. Zero observations are uncertainty, not proof of inability.
        return .025 * math.log((self.data.role_uses[(h,role)]+1)/(n+len(self.data.roles[h])))

    def masks(self, heroes):
        heroes = tuple(sorted(heroes))
        if heroes not in self.mask_cache:
            masks = {0}
            for h in heroes:
                masks = {m | b for m in masks for b in self.role_bits[h] if not m & b}
            self.mask_cache[heroes] = tuple(sorted(masks))
        return self.mask_cache[heroes]

    def hero_score(self, h, side, p):
        key = (h, side, p)
        if key not in self.hero_cache:
            self.hero_cache[key] = super().hero_score(h, side, p)
        return self.hero_cache[key]

    def groups(self, p):
        """Exhaustive *legal* root actions; no single-hero Top16 cutoff."""
        if p.stage >= len(STAGES):
            return []
        side, typ, count = STAGES[p.stage]
        names = sorted(self.legal(p))
        if typ == "ban":
            return [(h,) for h in names]
        occupied = self.masks(p.picks(side))
        allowed = [h for h in names if any(not m & b for m in occupied for b in self.role_bits[h])]
        if count == 1:
            return [(h,) for h in allowed]
        return [(a, b) for a, b in combinations(allowed, 2)
                if any(not m & x and not (m | x) & y
                       for m in occupied for x in self.role_bits[a] for y in self.role_bits[b])]

    def behaviour(self, p):
        """Normalized over ALL feasible actions, not just the displayed 12.

        A smoothed choice-frequency model independent of win/utility scores.
        Manual smoothing/recency coefficients are frozen before evaluation.
        """
        if p in self.behaviour_cache:
            return self.behaviour_cache[p]
        groups = self.groups(p)
        if not groups:
            return []
        side, typ, count = STAGES[p.stage]
        d, stage, team = self.data, p.stage, self.teams[side]
        names = {h for hs in groups for h in hs}
        global_counts = d.stage_hero[stage]
        team_counts = d.team_stage_hero[(team, stage)]
        total = sum(global_counts.values()) + .5*len(d.names)
        team_total = sum(team_counts.values())
        single = {}
        roster = self.rosters.get(side) or d.rosters.get(team, {})
        for h in names:
            base = (global_counts[h] + .5) / total
            rate = (team_counts[h] + 12*base) / (team_total+12)
            # Public pick usage, NOT wins, and no zero-game hard exclusion.
            familiarity = max((d.player_uses[(roster.get(r), h)] /
                               max(1, d.player_games[roster.get(r)]) for r in d.roles[h]), default=0)
            single[h] = rate * (1 + familiarity) if typ == "pick" else rate
        own, enemy = set(p.picks(side)), set(p.picks(other(side)))
        context = Counter()
        for past_team, past_own, past_enemy, hs, weight in d.contexts[stage]:
            overlap = len(own & past_own) + len(enemy & past_enemy)
            union = len(own | past_own) + len(enemy | past_enemy)
            if overlap:
                context[hs] += weight * overlap / max(1, union) * (2 if past_team == team else 1)
        weights = []
        group_counts = d.stage_group[stage]
        team_groups = d.team_stage_group[(team, stage)]
        for hs in groups:
            independent = math.prod(single[h] for h in hs)
            if count == 2:
                global_pair = (group_counts[hs] + 20*independent) / (d.stage_games[stage]+20)
                rate = .5*independent + .5*(team_groups[hs]+10*global_pair)/(d.team_stage_games[(team, stage)]+10)
            else:
                rate = independent
            weights.append((hs, rate))
        total_weight = sum(v for _, v in weights)
        context_total = sum(context[hs] for hs in groups)
        ranked = [(hs, .85*v/total_weight+.15*context[hs]/context_total if context_total else v/total_weight)
                  for hs, v in weights]
        ranked.sort(key=lambda x: (-x[1], x[0]))
        self.behaviour_cache[p] = ranked
        return ranked

    def reserve_cost(self, h, side):
        key = (h, side)
        if key in self.reserve_cache:
            return self.reserve_cache[key]
        remaining = self.bo - self.game
        if remaining <= 0:
            return 0
        team = self.teams[side]
        roster = self.rosters.get(side) or self.data.rosters.get(team, {})
        costs = []
        for role in self.data.roles[h]:
            player = roster.get(role)
            alternatives = sum(self.data.player.get((player, x), (0, 0))[0] >= 2
                               for x in self.data.names if x != h and x not in self.used[team]
                               and role in self.data.roles[x])
            costs.append(.035 * min(remaining, 3) / (1+alternatives))
        # A match point can end a series but does not guarantee it will end.
        urgency = .35 if max(self.wins.values(), default=0) >= self.bo//2 else 1
        cost = min(costs, default=0) * urgency
        self.reserve_cache[key] = cost
        return cost

    def composition(self, heroes):
        score = super().composition(heroes)
        if len(heroes) < 3:
            return score
        tags = {t for t, names in TAGS.items() if set(heroes) & names}
        # Partial, inspectable annotations, not invented exact damage values.
        late = len(set(heroes) & TAGS["后期"])
        if late >= 2 and "前期" not in tags:
            score -= .025 * (late-1)
        if len(heroes) == 5 and not (set(heroes) & TAGS["法术"]):
            score -= .04
        return score

    def utility_parts(self, p, heroes):
        side, typ, _ = STAGES[p.stage]
        if typ == "ban":
            return {"限制对手与己方机会成本": super().group_score(p, heroes)}
        d = self.data
        assignment = self.assignment(p.picks(side)+heroes, side)
        if assignment is None:
            return {"分路冲突": -1.0}
        roster = self.rosters.get(side) or d.rosters.get(self.teams[side], {})
        return {
            "历史强度/队伍/配合证据": sum(self.hero_score(h, side, p) for h in heroes)/len(heroes),
            "双英雄历史搭配": .15*(posterior(d.pair.get(tuple(sorted(heroes))))-.5) if len(heroes)==2 else 0,
            "实际分路选手匹配": .12*sum(posterior(d.player.get((roster.get(assignment[h]), h)))-.5 for h in heroes)/len(heroes),
            "实战分路证据": sum(self.lane_support(h,assignment[h]) for h in heroes)/len(heroes),
            "阵容功能与节奏增益": self.composition(p.picks(side)+heroes)-self.composition(p.picks(side)),
            "系列赛储备扣分": -sum(self.reserve_cost(h, side) for h in heroes)/len(heroes),
        }

    def group_score(self, p, heroes):
        return sum(self.utility_parts(p, heroes).values())

    def ranked_all(self, p):
        if p not in self.full_cache:
            self.full_cache[p] = sorted(((hs, self.group_score(p, hs)) for hs in self.groups(p)),
                                       key=lambda x: (-x[1], x[0]))
        return self.full_cache[p]

    def candidates(self, p, width=10):
        # Diversity applies to presentation only; never to candidate recall.
        return self.ranked_all(p)[:width]

    def completion(self, p, side):
        """Exact maximum additive hero/lane matching, not repeated top singles.

        DP uses each hero at most once and fixes every currently selected hero.
        It is a hypothetical completion, NOT a promise opponents leave it open.
        """
        key = (p, side)
        if key in self.completion_cache:
            return self.completion_cache[key]
        fixed = p.picks(side)
        roster = self.rosters.get(side) or self.data.rosters.get(self.teams[side], {})
        def value(h, role):
            return self.hero_score(h, side, p) + .12*(posterior(self.data.player.get((roster.get(role), h)))-.5) + self.lane_support(h,role) - self.reserve_cost(h, side)
        dp = {0: (0., ())}
        for h in fixed:
            nxt = {}
            for mask, (score, chosen) in dp.items():
                for bit in self.role_bits[h]:
                    if mask & bit: continue
                    role = ROLES[bit.bit_length()-1]
                    proposal = (score+value(h, role), chosen+((h, role),))
                    if mask|bit not in nxt or proposal[0] > nxt[mask|bit][0]:
                        nxt[mask|bit] = proposal
            dp = nxt
        blocked = set(p.bans()+p.picks("blue")+p.picks("red")) | self.used[self.teams[side]]
        for h in self.data.names:
            if h in blocked: continue
            nxt = dict(dp)
            for mask, (score, chosen) in dp.items():
                for bit in self.role_bits[h]:
                    if mask & bit: continue
                    role = ROLES[bit.bit_length()-1]
                    proposal = (score+value(h, role), chosen+((h, role),))
                    if mask|bit not in nxt or proposal[0] > nxt[mask|bit][0]:
                        nxt[mask|bit] = proposal
            dp = nxt
        result = dp.get(31)
        self.completion_cache[key] = result
        return result

    def evaluate(self, p):
        if p not in self.score_cache:
            values = []
            for side in ("blue", "red"):
                completion = self.completion(p, side)
                values.append(completion[0]+self.composition(tuple(h for h, _ in completion[1])) if completion else -2)
            self.score_cache[p] = math.tanh(values[0]-values[1])
        return self.score_cache[p]

    def predict(self, p, limit=4):
        if p.stage >= len(STAGES): return []
        side, typ, _ = STAGES[p.stage]
        options = self.behaviour(p)
        return [dict(heroes=list(hs), side=side, type=typ, share=round(prob, 6),
                     support=round(self.data.team_stage_group[(self.teams[side], p.stage)][hs], 2),
                     candidateCount=len(options),
                     reason="独立历史行为模型；全部合法组合内归一化。频次经时间衰减，倾向未校准，不是胜率。")
                for hs, prob in options[:limit]]

    def forecast(self, max_steps=17):
        p, rows = self.position, []
        if self.over: return dict(steps=[], warning="系列赛已结束")
        for _ in range(min(max_steps, len(STAGES)-p.stage)):
            options = self.predict(p, 3)
            if not options: break
            top = options[0]
            rows.append(dict(stage=p.stage+1, assumed=top, alternatives=options[1:]))
            p = self.apply(p, tuple(top["heroes"]))
        return dict(steps=rows, observedStages=self.position.stage,
                    warning="条件推演，不是真实赛果预测：后续每步均假设此前预测发生，误差会累积；不会提交或修改你的BP。")

    def evidence(self, p, heroes):
        reasons, risks, assignment = super().evidence(p, heroes)
        side, typ, _ = STAGES[p.stage]
        if typ == "pick":
            for h in heroes:
                n = self.data.role_uses[(h,assignment[h])]
                if n < 3:
                    risks.append(f"{h}→{assignment[h]}在本训练快照仅{n}场分路记录，属于证据不足/非常规分路，需确认选手能否执行。")
            before = {t for t, names in TAGS.items() if set(p.picks(side)) & names}
            after = {t for t, names in TAGS.items() if set(p.picks(side)+heroes) & names}
            reasons.insert(0, "此时选择：" + ("补入"+"、".join(sorted(after-before)) if after-before else "延续现有阵容功能") +
                           "；" + "、".join(f"{h}→{assignment[h]}" for h in heroes) + "（人工标签待校准）。")
            reasons = [x.replace("（启发式，赛点减免）", "（剩余局数/选手替代池启发式，赛点降低但不清零）") for x in reasons]
            future = self.completion(self.apply(p, heroes), side)
            if future:
                extra = [f"{h}→{role}" for h, role in future[1] if h not in p.picks(side)+heroes]
                reasons.append("可行补全示例："+("、".join(extra) if extra else "五分路已补齐")+"；只是当前资源下的方案，不保证后续不会被抢/禁。")
            if set(p.picks(side)+heroes) & TAGS["后期"] and not set(p.picks(side)+heroes) & TAGS["前期"]:
                risks.append("节奏风险：后期标签核心已有，前期承接能力需人工复核。")
        else:
            reasons.insert(0, "此时禁用：比较对方可用分路中的威胁，以及放弃己方后续选择的代价；不是只按全服热门排序。")
        return reasons, risks, assignment

    def recommend(self, simulations=64, *, explain=True):
        p = self.position
        if p.stage >= len(STAGES) or self.over:
            return dict(recommendations=[], legal=[], completed=True, metadata=self.data.metadata(),
                        assignments={s:self.assignment(p.picks(s), s) for s in ("blue","red")})
        limit = max(8, min(12, int(self.request.get("limit", 8))))
        all_ranked = self.ranked_all(p)
        behaviour = self.behaviour(p)
        probabilities = dict(behaviour)
        sign = 1 if STAGES[p.stage][0] == "blue" else -1
        # Search experiment: broaden entry across utility AND behaviour rankings.
        # One opponent-response ply + feasible completion, not inherited PUCT.
        search_values = {}
        if self.ranking == "search":
            shortlist = dict(all_ranked[:32])
            shortlist.update((hs, self.group_score(p, hs)) for hs, _ in behaviour[:32])
            for hs, utility in shortlist.items():
                after = self.apply(p, hs)
                immediate = sign*self.evaluate(after)
                responses = self.behaviour(after)[:3] if after.stage < len(STAGES) else []
                outcomes = [(sign*self.evaluate(self.apply(after, rhs)), prob) for rhs, prob in responses]
                if outcomes:
                    expected = sum(v*w for v,w in outcomes)/sum(w for _,w in outcomes)
                    robust = min(v for v,_ in outcomes) if STAGES[after.stage][0] != STAGES[p.stage][0] else max(v for v,_ in outcomes)
                    lookahead = .7*expected+.3*robust
                else: lookahead = immediate
                search_values[hs] = utility+.12*lookahead
            ranked = sorted(search_values.items(), key=lambda x:(-x[1],x[0]))
        else:
            ranked = all_ranked
        # Soft diversity with a second fill pass: never fewer options solely
        # because one necessary late-game hero occurs in many good pairs.
        selected, skipped, counts = [], [], Counter()
        for hs, score in ranked:
            if len(hs)==2 and any(counts[h]>=max(3,limit//2) for h in hs):
                skipped.append((hs,score)); continue
            selected.append((hs,score)); counts.update(hs)
            if len(selected)==limit: break
        selected += skipped[:max(0,limit-len(selected))]
        recs = []
        for hs, score in selected:
            reasons, risks, assignment = self.evidence(p, hs) if explain else ([],[],{})
            recs.append(dict(heroes=list(hs), visits=0, score=None,
                             evidenceScore=round(self.group_score(p,hs),4),
                             decisionScore=round(score,4), scoreParts=self.utility_parts(p,hs),
                             behaviourShare=probabilities.get(hs,0),
                             reasons=reasons, risks=risks, assignment=assignment,
                             responses=self.predict(self.apply(p,hs)) if explain else []))
        return dict(recommendations=recs, legal=self.legal(p), completed=False,
                    stage=p.stage, stageSpec=STAGES[p.stage], ranking=self.ranking,
                    metadata=self.data.metadata(), candidateCount=len(all_ranked),
                    search="双排序候选并集＋对方3组条件回应＋五分路补全" if self.ranking=="search" else "全量合法组合评分；仅展示时做软多样性筛选",
                    currentPrediction=self.predict(p,8) if explain else [],
                    assignments={s:self.assignment(p.picks(s),s) for s in ("blue","red")})
