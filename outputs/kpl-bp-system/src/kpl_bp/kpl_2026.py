"""Regular draft profile based on the January 2026 KPL rulebook, §§6.1–6.2."""

PROFILE = 'kpl_2026_jan'
SOURCE = 'https://www.wangyoushe.com/info/Ejzlq'


def blocked_heroes(family, kind, bans, picks, previous):
    """Previous is own picks for Pick, opponent picks for Ban.

    A ban applies to the named form. Pick consumption uses the shared identity.
    """
    blocked = set(bans) | set(picks) | set(previous)
    if kind == 'pick' and any(family.get(hero) == 'yuanliu' for hero in (*picks, *previous)):
        blocked.update(hero for hero in family if family[hero] == 'yuanliu')
    return blocked


def compatible_group(family, kind, heroes):
    return kind != 'pick' or sum(family.get(hero) == 'yuanliu' for hero in heroes) <= 1


def legal_groups(state, groups):
    from .live_recommender import STAGES, other

    side, kind, _ = STAGES[state.stage]
    previous = state.used[state.teams[side if kind == 'pick' else other(side)]]
    family = state.cat.family
    blocked = blocked_heroes(family, kind, state.banned(),
                             state.picks('blue') + state.picks('red'), previous)
    return [group for group in groups if blocked.isdisjoint(group)
            and compatible_group(family, kind, group)]
