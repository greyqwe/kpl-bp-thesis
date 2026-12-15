"""Pure grouped-action state/rules; no hidden current-game role or outcome."""
from collections import Counter
from itertools import combinations
from .live_recommender import STAGES, ROLES, other


def masks(heroes, roles):
    result = {0}
    for h in heroes:
        result = {m | (1 << ROLES.index(r)) for m in result for r in roles[h] if not m & (1 << ROLES.index(r))}
    return result


class State:
    def __init__(self, cat, request):
        self.cat, self.request = cat, request
        self.teams = request['teams']
        if set(self.teams) != {'blue','red'} or len(set(self.teams.values())) != 2: raise ValueError('两支战队必须不同')
        self.used = {t:set() for t in self.teams.values()}
        self.wins = Counter()
        self.profile = request.get('ruleProfile','local')
        if self.profile not in ('local','observed_10ban'): raise ValueError('BP规则档案无效')
        self.limit = 1 if request.get('yuanliuPolicy') == 'same_team_one' else None
        self.date = request['draftDate']
        self.bo = int(request.get('bo',5))
        if self.bo not in (3,5,7): raise ValueError('BO无效')
        history = request.get('history',[])
        self.game = len(history)+1
        for previous in history:
            if set(previous['teams'].values()) != set(self.teams.values()): raise ValueError('历史队伍不一致')
            if len(previous['actions']) != 17: raise ValueError('前局BP不完整')
            if max(self.wins.values(),default=0)>=self.bo//2+1: raise ValueError('系列赛已结束')
            old_teams = self.teams
            self.teams = previous['teams']
            self.actions = []
            for action in previous['actions']: self.append(action)
            for side, team in self.teams.items(): self.used[team].update(self.picks(side))
            winner = previous['winner']
            if winner not in self.used: raise ValueError('历史胜方无效')
            self.wins[winner] += 1
            self.teams = old_teams
        self.actions = []
        for action in request.get('actions',[]): self.append(action)

    @property
    def stage(self): return len(self.actions)

    def picks(self, side):
        return tuple(h for i, hs in enumerate(self.actions) if STAGES[i][:2] == (side,'pick') for h in hs)

    def banned(self):
        return tuple(h for i, hs in enumerate(self.actions) if STAGES[i][1]=='ban' for h in hs)

    def legal(self):
        if self.stage >= 17: return []
        side,typ,_ = STAGES[self.stage]
        blocked = set(self.banned()+self.picks('blue')+self.picks('red'))
        if typ=='pick': blocked |= self.used[self.teams[side]]
        elif self.profile=='local': blocked |= self.used[self.teams[other(side)]]
        return [h for h in sorted(self.cat.roles) if h not in blocked and
            not (self.cat.additions.get(h,{}).get('releaseDate','0000') > self.date) and
            not (typ=='pick' and self.limit and self.cat.family[h]=='yuanliu' and
                 any(self.cat.family[x]=='yuanliu' for x in self.picks(side)))]

    def append(self, heroes):
        if self.stage>=17: raise ValueError('本局BP已结束')
        side,typ,count = STAGES[self.stage]
        if not isinstance(heroes,(tuple,list)) or len(heroes)!=count or len(set(heroes))!=count:
            raise ValueError('需要一次提交完整且不重复的动作组')
        if any(h not in self.legal() for h in heroes): raise ValueError('英雄不符合当前规则或已使用')
        if typ=='pick' and self.limit and sum(self.cat.family[h]=='yuanliu' for h in self.picks(side)+tuple(heroes))>1:
            raise ValueError('元流同队限一位')
        self.actions.append(tuple(sorted(heroes)))

    def groups(self):
        if self.stage>=17: return []
        side,typ,count = STAGES[self.stage]
        names = self.legal()
        if typ=='ban': return [(h,) for h in names]
        occupied = masks(self.picks(side),self.cat.roles)
        bits = {h:tuple(1<<ROLES.index(r) for r in self.cat.roles[h]) for h in names}
        if count==1:
            return [(h,) for h in names if any(not m&b for m in occupied for b in bits[h])]
        return [(a,b) for a,b in combinations(names,2)
                if not (self.limit and self.cat.family[a]==self.cat.family[b]=='yuanliu') and
                any(not m&x and not (m|x)&y for m in occupied for x in bits[a] for y in bits[b])]
