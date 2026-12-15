"""Local, evidence-backed grouped-action BP adviser.

No imported DOTA weights, fabricated patch ratings, or calibrated win claims.
PUCT uses a transparent partial-draft heuristic, not JueWuDraft's trained NN.
Statistics are rebuilt from dated, deduplicated KPL records. All counts shown
in explanations are unweighted; posterior rates use a Beta(5,5) prior.
"""
from __future__ import annotations

import csv
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path

ROLES = ("对抗路", "打野", "中路", "发育路", "游走")
# The user's 20 atomic actions, with all three double-picks submitted atomically.
STAGES = (("blue", "ban", 1), ("red", "ban", 1), ("blue", "ban", 1), ("red", "ban", 1),
          ("blue", "pick", 1), ("red", "pick", 2), ("blue", "pick", 2), ("red", "pick", 1),
          ("red", "ban", 1), ("blue", "ban", 1), ("red", "ban", 1), ("blue", "ban", 1),
          ("red", "ban", 1), ("blue", "ban", 1), ("red", "pick", 1),
          ("blue", "pick", 2), ("red", "pick", 1))

# Inspectable expert annotations, NOT statistics or current-version claims.
TAGS = {
    "前排": "白起 程咬金 达摩 夏侯惇 项羽 廉颇 牛魔 张飞 苏烈 猪八戒 盾山 刘邦 蒙恬 东皇太一 亚瑟",
    "开团": "白起 达摩 夏侯惇 项羽 廉颇 牛魔 张飞 苏烈 鲁班大师 鬼谷子 关羽 孙策 刘禅 东皇太一 哪吒",
    "保护": "张飞 牛魔 鲁班大师 太乙真人 蔡文姬 孙膑 盾山 刘邦 大乔 朵莉亚 瑶 明世隐 桑启",
    "清线": "王昭君 周瑜 沈梦溪 嬴政 女娲 米莱狄 海诺 干将莫邪 小乔 武则天 甄姬 墨子 鲁班七号 黄忠",
    "持续输出": "马可波罗 鲁班七号 公孙离 孙尚香 狄仁杰 后羿 黄忠 伽罗 戈娅 蒙犽 艾琳 敖隐 虞姬 莱西奥 苍 李元芳 孙权 卢雅那",
    "续航": "蔡文姬 桑启 杨玉环 扁鹊 芈月 程咬金 曹操 盘古 猪八戒",
    "前期": "裴擒虎 橘右京 兰陵王 刘备 云中君 周瑜 沈梦溪 李元芳 东皇太一",
    "后期": "伽罗 黄忠 后羿 鲁班七号 孙尚香 女娲 嬴政 典韦 孙悟空",
    "法术": "安琪拉 不知火舞 扁鹊 嫦娥 妲己 貂蝉 干将莫邪 高渐离 海诺 海月 姜子牙 金蝉 米莱狄 墨子 女娲 上官婉儿 沈梦溪 司马懿 王昭君 武则天 小乔 西施 杨玉环 嬴政 弈星 张良 甄姬 周瑜 诸葛亮 艾琳 露娜 芈月 司空震",
}
TAGS = {k: set(v.split()) for k, v in TAGS.items()}


def rows(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def posterior(stat):
    n, w = stat or (0, 0)
    return (w + 5) / (n + 10)


def add(table, key, won):
    table[key][0] += 1
    table[key][1] += int(won)


def other(side):
    return "red" if side == "blue" else "blue"


class Evidence:
    def __init__(self, root: Path, before: str | None = None):
        self.root = root
        self.lanes = json.loads((root / "site/bp_user_lanes.json").read_text(encoding="utf-8"))
        self.roles = defaultdict(set)
        for role, names in self.lanes.items():
            for name in names.split("|"):
                self.roles[name].add(role)
        self.samples = []
        self.excluded = Counter()
        seen = set()
        data = root / "outputs/kpl-bp-system/data/normalized_fixed16_rebuilt"
        for path in sorted(data.glob("official_*_matches.csv")):
            matches = {r["match_id"]: r for r in rows(path)}
            stem = str(path).removesuffix("matches.csv")
            players, bp = defaultdict(list), defaultdict(list)
            for r in rows(stem + "players.csv"):
                players[r["battle_id"]].append(r)
            for r in rows(stem + "bp.csv"):
                bp[r["battle_id"]].append(r)
            for battle in rows(stem + "battles.csv"):
                mid, bid = battle["match_id"], battle["battle_id"]
                match = matches.get(mid, {})
                date = match.get("start_time", "")[:10]
                if not date or (before and date >= before):
                    continue
                ps = players[bid]
                if bid in seen:
                    self.excluded["duplicate"] += 1
                    continue
                seen.add(bid)
                camps = {c: [r for r in ps if r["camp"] == c] for c in ("1", "2")}
                # Result data is joined through battle id, never through corrupted camp team labels.
                if battle["win_camp"] not in ("1", "2") or any(len(v) != 5 for v in camps.values()):
                    self.excluded["incomplete_lineup_or_result"] += 1
                    continue
                if any(len({r["hero_name"] for r in v}) != 5 for v in camps.values()):
                    self.excluded["duplicate_hero"] += 1
                    continue
                picks = [r for r in bp[bid] if r["action_type"] == "pick"]
                bans = [r for r in bp[bid] if r["action_type"] == "ban"]
                reliable = (len(bans) == 10 and len(picks) == 10 and
                            all({r["hero_id"] for r in picks if r["camp"] == c} ==
                                {r["hero_id"] for r in camps[c]} for c in camps))
                sample = dict(date=date, match=mid, battle=bid, season=match.get("league_name", ""),
                              league=match.get("league_id", ""), camps=camps, won=battle["win_camp"],
                              bp=bp[bid] if reliable else [], reliable=reliable)
                self.samples.append(sample)
        self._aggregate()

    @classmethod
    def from_samples(cls, root: Path, samples):
        """Build statistics ONLY from an explicitly approved training cohort.

        Used by offline benchmarks. The live loader and online weights are
        unchanged; no holdout outcomes, rosters or observed roles enter here.
        """
        obj = cls.__new__(cls)
        obj.root = root
        obj.lanes = json.loads((root / "site/bp_user_lanes.json").read_text(encoding="utf-8"))
        obj.roles = defaultdict(set)
        for role, names in obj.lanes.items():
            for name in names.split("|"):
                obj.roles[name].add(role)
        obj.samples = list(samples)
        obj.excluded = Counter()
        obj._aggregate()
        return obj

    def _aggregate(self):
        if not self.samples:
            raise ValueError("没有可用于统计的训练样本")
        self.samples.sort(key=lambda s: (s["date"], s["match"], s["battle"]))
        self.cutoff = max(s["date"] for s in self.samples)
        self.latest_league = self.samples[-1]["league"]
        self.season = self.samples[-1]["season"]
        self.latest = [s for s in self.samples if s["league"] == self.latest_league]
        self.hero = defaultdict(lambda: [0, 0])
        self.team = defaultdict(lambda: [0, 0])
        self.player = defaultdict(lambda: [0, 0])
        self.pair = defaultdict(lambda: [0, 0])
        self.team_pair = defaultdict(lambda: [0, 0])
        self.counter = defaultdict(lambda: [0, 0])
        self.bans = Counter()
        self.habits = Counter()
        self.rosters = defaultdict(dict)
        self.team_totals = Counter()
        self.hero_ids = {}
        # Live evidence deliberately stays within latest available season.
        for s in self.latest:
            for c, ps in s["camps"].items():
                team = ps[0]["team_name"]
                self.team_totals[team] += 1
                names = [r["hero_name"] for r in ps]
                won = s["won"] == c
                for r in ps:
                    h, role = r["hero_name"], r["position_desc"]
                    self.hero_ids[h] = r["hero_id"]
                    if role in ROLES:
                        self.roles[h].add(role)
                        self.rosters[team][role] = r["player_name"]
                    add(self.hero, h, won)
                    add(self.team, (team, h), won)
                    add(self.player, (r["player_name"], h), won)
                for a, b in combinations(sorted(names), 2):
                    add(self.pair, (a, b), won)
                    add(self.team_pair, (team, a, b), won)
                for a in names:
                    for r in s["camps"]["2" if c == "1" else "1"]:
                        add(self.counter, (a, r["hero_name"]), won)
            for r in s["bp"]:
                if r["action_type"] == "ban":
                    self.bans[r["hero_name"]] += 1
                    team = s["camps"][r["camp"]][0]["team_name"]
                    self.habits[(team, "ban", r["hero_name"])] += 1
                else:
                    # Count only round-1 vs round-2 selection; do NOT learn a
                    # fictitious internal order within simultaneous picks.
                    phase = "early" if int(r["position"]) < 3 else "late"
                    team = s["camps"][r["camp"]][0]["team_name"]
                    self.habits[(team, phase, r["hero_name"])] += 1
        self.names = sorted(self.roles)

    def metadata(self):
        return dict(cutoff=self.cutoff, season=self.season, season_games=len(self.latest),
                    valid_bp_games=sum(s["reliable"] for s in self.latest),
                    total_lineups=len(self.samples), excluded=dict(self.excluded),
                    missing=["当前补丁强度未核验", "无训练赛熟练度和临场状态", "组合与对位胜率是相关性，不是因果克制"],
                    model="分组动作 PUCT + 贝叶斯平滑统计 + 显式启发式（非训练神经网络）")


@dataclass(frozen=True)
class Position:
    actions: tuple = ()  # each item: (side, type, tuple(hero names))

    @property
    def stage(self):
        return len(self.actions)

    def picks(self, side):
        return tuple(h for s, t, hs in self.actions if s == side and t == "pick" for h in hs)

    def bans(self):
        return tuple(h for _, t, hs in self.actions if t == "ban" for h in hs)


class Adviser:
    def __init__(self, data: Evidence, request: dict):
        self.data = data
        self.request = request
        self.teams = request.get("teams", {"blue": "成都AG超玩会", "red": "佛山DRG"})
        if set(self.teams) != {"blue", "red"} or self.teams["blue"] == self.teams["red"]:
            raise ValueError("请选择两支不同战队")
        self.bo = int(request.get("bo", 5))
        if self.bo not in (3, 5, 7):
            raise ValueError("BO仅支持3、5、7")
        self.history = request.get("history", [])
        if not isinstance(self.history, list) or len(self.history) > self.bo:
            raise ValueError("系列赛局数超限")
        self.used = {name: set() for name in self.teams.values()}
        self.wins = Counter()
        self.game = len(self.history) + 1
        for game in self.history:
            if set(game.get("teams", {}).values()) != set(self.teams.values()):
                raise ValueError("历史战队与当前系列赛不一致")
            prev = self.teams
            self.teams = game["teams"]
            replay = self.replay(game["actions"])
            if replay.stage != len(STAGES):
                raise ValueError("历史局未完成BP")
            winner = game.get("winner")
            if winner not in self.used or max(self.wins.values(), default=0) >= self.bo // 2 + 1:
                raise ValueError("历史胜方无效或系列赛已结束")
            for side, name in self.teams.items():
                self.used[name].update(replay.picks(side))
            self.wins[winner] += 1
            self.teams = prev
        self.over = max(self.wins.values(), default=0) >= self.bo // 2 + 1
        if self.over and request.get("actions"):
            raise ValueError("系列赛结束后不能继续BP")
        self.position = self.replay(request.get("actions", []))
        self.rosters = request.get("rosters", {})
        self.ranking = request.get("ranking", "evidence")
        if self.ranking not in ("evidence", "search"):
            raise ValueError("排序模式无效")
        self.pool_cache = {}
        self.score_cache = {}

    def legal(self, p: Position):
        if p.stage >= len(STAGES):
            return []
        side, typ, _ = STAGES[p.stage]
        blocked = set(p.bans() + p.picks("blue") + p.picks("red"))
        blocked |= self.used[self.teams[side if typ == "pick" else other(side)]]
        return [h for h in self.data.names if h not in blocked]

    def replay(self, actions):
        p = Position()
        if not isinstance(actions, list) or len(actions) > len(STAGES):
            raise ValueError("BP步骤无效")
        for action in actions:
            p = self.apply(p, tuple(action))
        return p

    def apply(self, p, heroes):
        if p.stage >= len(STAGES):
            raise ValueError("本局BP已结束")
        side, typ, count = STAGES[p.stage]
        if len(heroes) != count or len(set(heroes)) != count or any(h not in self.legal(p) for h in heroes):
            raise ValueError(f"阶段{p.stage+1}需一次提交{count}个合法且不同的英雄")
        return Position(p.actions + ((side, typ, tuple(sorted(heroes))),))

    def assignment(self, heroes, side):
        """Maximum-proficiency injective lane assignment: preserves flex picks."""
        if len(heroes) > 5:
            return None
        best, value = None, -1e9
        roster = self.rosters.get(side) or self.data.rosters.get(self.teams[side], {})
        def walk(i, used, result, score):
            nonlocal best, value
            if i == len(heroes):
                if score > value:
                    best, value = dict(result), score
                return
            hero = heroes[i]
            for role in sorted(self.data.roles.get(hero, [])):
                if role in used:
                    continue
                stat = self.data.player.get((roster.get(role), hero), (0, 0))
                fit = posterior(stat) + min(stat[0], 20) / 100
                walk(i + 1, used | {role}, result + [(hero, role)], score + fit)
        walk(0, set(), [], 0)
        return best

    def hero_score(self, h, side, p):
        d, team = self.data, self.teams[side]
        n, _ = d.hero.get(h, (0, 0))
        priority = (n + d.bans[h]) / max(1, len(d.latest))
        roster = self.rosters.get(side) or d.rosters.get(team, {})
        proficiency = max((posterior(d.player.get((roster.get(r), h))) for r in d.roles[h]), default=.5)
        # Smoothed empirical association, not a causal combo/counter assertion.
        own, enemy = p.picks(side), p.picks(other(side))
        combo = sum(posterior(d.pair.get(tuple(sorted((h, a))))) - .5 for a in own) / max(1, len(own))
        counter = sum(posterior(d.counter.get((h, a))) - .5 for a in enemy) / max(1, len(enemy))
        return (.22 * posterior(d.hero.get(h)) + .15 * min(priority, 1) +
                .18 * posterior(d.team.get((team, h))) + .17 * proficiency +
                .16 * combo + .12 * counter)

    def composition(self, heroes):
        if not heroes:
            return 0
        tags = {k for k, names in TAGS.items() if set(heroes) & names}
        core = sum(t in tags for t in ("前排", "开团", "保护", "清线", "持续输出"))
        missing = 5 - core
        pressure = max(0, len(heroes) - 2) / 3
        return .025 * core - .04 * missing * pressure

    def reserve_cost(self, h, side):
        # Explicit heuristic opportunity cost, not a learned BO win probability.
        if self.game >= self.bo or max(self.wins.values(), default=0) >= self.bo // 2:
            return 0
        available = set(self.data.names) - self.used[self.teams[side]] - {h}
        alternatives = max((sum(r in self.data.roles[x] and self.data.team.get((self.teams[side], x), [0])[0] >= 3
                                for x in available) for r in self.data.roles[h]), default=0)
        return .04 / (1 + alternatives)

    def group_score(self, p, heroes):
        side, typ, _ = STAGES[p.stage]
        if typ == "ban":
            h = heroes[0]
            if self.assignment(p.picks(other(side)) + (h,), other(side)) is None:
                return -.5  # legal, but cannot fill the opponent's remaining lanes
            # Deny enemy threats but price the loss of our own first-pick option.
            protect = sum(posterior(self.data.counter.get((h, a))) - .5 for a in p.picks(side)) / max(1, len(p.picks(side)))
            self_loss = 0 if h in self.used[self.teams[side]] else self.hero_score(h, side, p)
            return self.hero_score(h, other(side), p) + .12 * protect - .18 * self_loss
        picks = p.picks(side) + heroes
        assignment = self.assignment(picks, side)
        if assignment is None:
            return -1
        base = sum(self.hero_score(h, side, p) - self.reserve_cost(h, side) for h in heroes) / len(heroes)
        synergy = (posterior(self.data.pair.get(tuple(sorted(heroes)))) - .5) * .15 if len(heroes) == 2 else 0
        # Joint-role feasibility alone is not enough: rate the assigned player,
        # not the best player who could hypothetically play each flex hero.
        roster = self.rosters.get(side) or self.data.rosters.get(self.teams[side], {})
        fit = sum(posterior(self.data.player.get((roster.get(assignment[h]), h))) - .5 for h in heroes) / len(heroes)
        return base + synergy + .12 * fit + self.composition(picks) - self.composition(p.picks(side))

    def candidates(self, p, width=10):
        key = (p, width)
        if key in self.pool_cache:
            return self.pool_cache[key]
        if p.stage >= len(STAGES):
            return []
        side, typ, count = STAGES[p.stage]
        legal = self.legal(p)
        target = side if typ == "pick" else other(side)
        singles = sorted(legal, key=lambda h: (-self.hero_score(h, target, p), h))
        if count == 2:
            pool = singles[:16]
            # Keep role specialists from being lost in a global popularity cut.
            for role in ROLES:
                for h in [x for x in singles if role in self.data.roles[x]][:2]:
                    if h not in pool:
                        pool.append(h)
            groups = set(combinations(sorted(pool), 2))
            # Recall proven co-picks even when one component falls outside the
            # single-hero shortlist. This expands possibilities, not a guarantee
            # that popular professional pairs are the best decision now.
            legal_set = set(legal)
            pairs = sorted(self.data.pair, key=lambda pair: -self.data.pair[pair][0])
            groups.update(pair for pair in pairs[:80] if set(pair) <= legal_set)
            groups.update((a,b) for (team,a,b), stat in self.data.team_pair.items()
                          if team == self.teams[side] and stat[0] >= 2 and {a,b} <= legal_set)
        else:
            groups = [(h,) for h in singles]
        scored = [(hs, self.group_score(p, hs)) for hs in groups]
        scored = sorted((x for x in scored if x[1] > -1), key=lambda x: (-x[1], x[0]))
        result, occurrences = [], Counter()
        for hs, score in scored:
            if count == 2 and any(occurrences[h] >= max(3, width // 3) for h in hs):
                continue
            result.append((hs, score))
            occurrences.update(hs)
            if len(result) == width:
                break
        self.pool_cache[key] = result
        return result

    def evaluate(self, p):
        if p in self.score_cache:
            return self.score_cache[p]
        value = 0
        for side, sign in (("blue", 1), ("red", -1)):
            heroes = p.picks(side)
            strength = sum(self.hero_score(h, side, Position(tuple(a for a in p.actions if h not in a[2]))) -
                           self.reserve_cost(h, side) for h in heroes)
            value += sign * (strength + self.composition(heroes))
            # Value remaining resources as well, so ban-only trees have a signal.
            pool = set(self.data.names) - set(p.bans()) - set(p.picks(other(side))) - set(heroes) - self.used[self.teams[side]]
            available = sorted((self.hero_score(h, side, p) for h in pool), reverse=True)
            value += sign * sum(available[:max(0, 5-len(heroes))]) * .75
        out = math.tanh(value * 2)
        self.score_cache[p] = out
        return out

    def evidence(self, p, heroes):
        side, typ, _ = STAGES[p.stage]
        target = other(side) if typ == "ban" else side
        team, d = self.teams[target], self.data
        assignments = self.assignment(p.picks(target) + heroes, target) or {}
        roster = self.rosters.get(target) or d.rosters.get(team, {})
        reasons, risks = [], []
        for h in heroes:
            n, w = d.hero.get(h, (0, 0))
            tn, tw = d.team.get((team, h), (0, 0))
            reasons.append(f"{h}：{d.season}出场{n}局、{w}胜；平滑胜率{posterior((n,w)):.1%}；完整10ban样本中被禁{d.bans[h]}次。")
            role = assignments.get(h)
            player = roster.get(role)
            pn, pw = d.player.get((player, h), (0, 0))
            reasons.append(f"{'对手' if typ == 'ban' else '本队'}{team}使用{tn}局、{tw}胜。" +
                           (f"拟分配{role}／{player}：公开赛{pn}局、{pw}胜（非训练赛熟练度）。" if player else "上场选手未确定，熟练度证据不足。"))
            if pn < 5 or n < 10:
                risks.append(f"{h}的选手或赛季样本偏少，不应当作必选／必禁。")
            if typ == "ban":
                peers = p.picks(target)
            else:
                peers = p.picks(target) + tuple(x for x in heroes if x != h)
            paired = [(a, d.pair.get(tuple(sorted((h, a))), (0, 0))) for a in peers]
            if paired:
                a, (cn, cw) = max(paired, key=lambda x: x[1][0])
                reasons.append(f"与{a}同队记录{cn}局、{cw}胜；{'可切断这一历史搭配' if typ == 'ban' else '作为配合证据'}，不代表技能组合的因果收益。")
            opposing = p.picks(side if typ == "ban" else other(side))
            matchups = [(a, d.counter.get((h, a), (0, 0))) for a in opposing]
            if matchups:
                a, (cn, cw) = max(matchups, key=lambda x: x[1][0])
                reasons.append(f"面对{a}的历史阵容记录{cn}局、{cw}胜；已平滑处理，不能直接解释为单线克制。")
        selected = p.picks(target) + heroes if typ == "pick" else p.picks(side)
        covered = [k for k, values in TAGS.items() if set(selected) & values]
        missing = [x for x in ("前排", "开团", "保护", "清线", "持续输出") if x not in covered]
        reasons.append("人工功能标签（待教练校准）：" + ("、".join(covered) or "暂无明确标签") + "。")
        risks.append("后续需检查／补齐：" + ("、".join(missing) or "五分路和执行难度") + "；未标注不等于没有此功能。")
        if "后期" in covered and "前期" not in covered:
            risks.append("时间曲线提示：已有后期标签，需评估前期野区与线权；并非精确分钟强度模型。")
        if typ == "pick":
            cost = sum(self.reserve_cost(h, side) for h in heroes)
            reasons.append(f"BO{self.bo}第{self.game}局：本队历史已用{len(self.used[team])}名；储备机会成本{cost:.3f}（启发式，赛点减免）。")
        else:
            reasons.append("已排除对手本系列用过的英雄；本队用过但对手未用的英雄仍可禁用。")
        return reasons, risks, assignments

    def predict(self, p):
        if p.stage >= len(STAGES):
            return []
        side, typ, count = STAGES[p.stage]
        options = self.candidates(p, 12)
        values = []
        phase = "ban" if typ == "ban" else ("early" if len(p.picks(side)) < 3 else "late")
        for hs, value in options:
            # Behavioural tendency != recommended optimal decision.
            frequency = sum(self.data.habits[(self.teams[side], phase, h)] for h in hs)
            values.append(math.exp(value * 4) * (1 + frequency / max(1, self.data.team_totals[self.teams[side]])))
        total = sum(values) or 1
        ranked = sorted(zip(options, values), key=lambda x: -x[1])
        return [dict(heroes=list(hs), side=side, type=typ, share=round(weight / total, 3),
                     reason="按合法候选、该队阶段使用频次和阵容需求估计；仅是12组候选内相对倾向，未校准概率")
                for (hs, _), weight in ranked[:4]]

    def recommend(self, simulations=256, *, explain=True):
        p = self.position
        if p.stage >= len(STAGES) or self.over:
            return dict(recommendations=[], legal=[], completed=True, metadata=self.data.metadata(),
                        assignments={s: self.assignment(p.picks(s), s) for s in ("blue", "red")})
        root = Node(p)
        self.expand(root, 24)
        root_side = STAGES[p.stage][0]
        # Every displayed root action receives evidence; never display zero-
        # visit candidates as a neutral evaluated score.
        for child in root.children:
            child.visits = 1
            child.total = self.evaluate(child.position)
            root.visits += 1
            root.total += child.total
        for _ in range(max(0, simulations - root.visits)):
            node, path = root, [root]
            for depth in range(3):
                if not node.children:
                    self.expand(node, 6)
                if not node.children:
                    break
                sign = 1 if STAGES[node.position.stage][0] == "blue" else -1
                node = max(node.children, key=lambda c: sign * c.mean + .65 * c.prior * math.sqrt(node.visits + 1) / (1 + c.visits))
                path.append(node)
                if node.visits == 0:
                    break
            value = self.evaluate(node.position)
            for visited in path:
                visited.visits += 1
                visited.total += value
        sign = 1 if root_side == "blue" else -1
        limit = max(8, min(12, int(self.request.get("limit", 8))))
        if self.ranking == "search":
            ranked = sorted(root.children, key=lambda n: (-n.visits, -sign*n.mean, n.heroes))
        else:
            # Search has NOT beaten the simpler policy in the current small-
            # sample diagnostic. Keep it visible as a secondary experiment,
            # never silently present extra computation as proven improvement.
            by_heroes = {n.heroes: n for n in root.children}
            ranked = []
            for hs, _ in self.candidates(p, limit):
                node = by_heroes.get(hs)
                if node is None:
                    after = self.apply(p, hs)
                    node = Node(after, heroes=hs, visits=1, total=self.evaluate(after))
                ranked.append(node)
        recommendations = []
        selected, counts = [], Counter()
        for node in ranked:
            if len(node.heroes) == 2 and any(counts[h] >= max(3, limit // 2) for h in node.heroes):
                continue
            selected.append(node)
            counts.update(node.heroes)
            if len(selected) == limit:
                break
        for node in selected:
            reasons, risks, assignment = self.evidence(p, node.heroes) if explain else ([], [], {})
            predictions = self.predict(node.position) if explain else []
            recommendations.append(dict(heroes=list(node.heroes), visits=node.visits,
                                        score=round(50 + 50 * sign * node.mean, 1),
                                        evidenceScore=round(self.group_score(p, node.heroes), 4), reasons=reasons,
                                        risks=risks, assignment=assignment, responses=predictions))
        return dict(recommendations=recommendations, legal=self.legal(p), stage=p.stage,
                    stageSpec=STAGES[p.stage], simulations=simulations, depth=3, branch=24,
                    metadata=self.data.metadata(), completed=False,
                    ranking=self.ranking,
                    assignments={s: self.assignment(p.picks(s), s) for s in ("blue", "red")})

    def expand(self, node, width):
        candidates = self.candidates(node.position, width)
        if not candidates:
            return
        weights = [math.exp(v * 8) for _, v in candidates]
        total = sum(weights)
        node.children = [Node(self.apply(node.position, hs), heroes=hs, prior=w/total)
                         for (hs, _), w in zip(candidates, weights)]


@dataclass
class Node:
    position: Position
    heroes: tuple = ()
    prior: float = 1
    visits: int = 0
    total: float = 0
    children: list = field(default_factory=list)

    @property
    def mean(self):
        return self.total / self.visits if self.visits else 0
