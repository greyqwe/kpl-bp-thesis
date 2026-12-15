"""Prospective evaluation with explicit reveal timing and a registered comparison."""
from contextlib import closing

from . import kpl_2026, prospective_recent as recent, prospective_validation as previous
from .experiment_v7 import fingerprint


ledger = previous.ledger
PROTOCOL = dict(
    version='first_reveal_v1',
    primaryArm='ban_residual_recent',
    controlArm='ban_residual',
    metric='series_macro_complete_action_top8',
    scoringPopulation='matched_verified_regular_stages',
    collectionEnd='official_series_completion_all_regular_stages_eligible',
    doubleRevealPolicy='earliest_public_hero_identity',
)


def register_series(data, db_path, payload, *, adviser_class):
    series, state = previous._series(payload), payload['state']
    if state.get('ruleProfile') != kpl_2026.PROFILE:
        return recent.register_series(data, db_path, payload, adviser_class=adviser_class)
    if state.get('actions') or state.get('history'):
        raise ValueError('请在第一局BP开始前登记采集计划')
    scope = previous._scope(state)
    if scope['rules']['yuanliuPolicy'] != 'legacy':
        raise ValueError('请使用 KPL 2026 规则内置的元流身份')
    source = ledger._public_url(payload['source'])
    with closing(previous._connect(db_path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        existing = ledger._read(db, 'series_plans', series)
        if existing:
            if existing['scope'] != scope or existing['source'] != source:
                raise ValueError('本场已登记，请核对队伍、赛制、规则和来源')
            return existing
        if db.execute('SELECT 1 FROM predictions WHERE substr(case_id, 1, ?) = ? LIMIT 1',
                      (len(series) + 1, series + ':')).fetchone():
            raise ValueError('本场已有锁定记录，保留为试采档案')
        now = ledger._clock()
        context = recent.Context.load(data.root)
        if not context.available(now.astimezone(ledger.SHANGHAI).date().isoformat(), 'live'):
            raise ValueError('S45资料尚未通过当前日期和文件校验')
        if not getattr(data, 'v83_bundle', None):
            data.v83_bundle = recent.RollingBundle(data.root)
        recipe = recent._recipe(data, data.v83_bundle, context, state, adviser_class)
        plan = dict(series=series, scope=scope, source=source, recipe=recipe,
                    recipeId=fingerprint(recipe), registeredAt=ledger._clock().isoformat(),
                    studyProtocol=PROTOCOL)
        previous._insert(db, 'series_plans', series, plan)
    return plan


def record_actual(data, db_path, payload):
    series = previous._series(payload)
    case = ledger._key(series, payload['game'], payload['stage'])
    with closing(previous._connect(db_path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        plan = ledger._read(db, 'series_plans', series)
        if plan and plan.get('studyProtocol') == PROTOCOL:
            if ledger._read(db, 'series_reviews', series):
                raise ValueError('本场已结算，原始档案保留')
            prediction = ledger._read(db, 'predictions', case)
            if prediction is None:
                raise ValueError('没有已锁定的预测，无法登记事前对照')
            state = payload['state']
            if any(state.get(key) != prediction['state'].get(key) for key in ledger.STATE_FIELDS):
                raise ValueError('当前局面和锁定预测时不同')
            source = ledger._public_url(payload['source'])
            count = ledger.STAGES[payload['stage']][2]
            heroes = payload['heroes']
            reveals = payload.get('heroReveals')
            if (not isinstance(heroes, list) or len(heroes) != count
                    or any(not isinstance(hero, str) for hero in heroes)):
                raise ValueError('请填入本阶段全部实际英雄')
            if not isinstance(reveals, list) or len(reveals) != count:
                raise ValueError('请逐一填写本阶段英雄的首次公开时间')
            by_hero = {item['hero']: ledger._time(item['at']) for item in reveals}
            if set(by_hero) != set(heroes) or len(by_hero) != count:
                raise ValueError('公开时间须对应本阶段的每位实际英雄')
            first, last = min(by_hero.values()), max(by_hero.values())
            now = ledger._clock()
            if first <= ledger._time(prediction['lockedAt']) or last > now:
                raise ValueError('预测必须早于第一位英雄公开，且公开时间不得晚于现在')
            adviser = previous.Adviser(data, dict(prediction['state'], predictor='v84'))
            expected = sorted(adviser.apply(adviser.position, tuple(heroes)).actions[-1][2])
            record = dict(case=case, expected=expected, source=source, revealedAt=first.isoformat(),
                          heroReveals=[dict(hero=hero, at=by_hero[hero].isoformat()) for hero in expected],
                          recordedAt=now.isoformat(), evidence='operator_entered_review_pending')
            saved = ledger._read(db, 'labels', case)
            if saved is not None:
                if any(saved[key] != record[key] for key in ('expected', 'source', 'heroReveals')):
                    raise ValueError('本阶段的实际动作或公开时间已登记')
                return saved
            previous._insert(db, 'labels', case, record)
            return record
    return previous.record_actual(data, db_path, payload)


def report(db_path, include_records=False):
    result = previous.report(db_path, include_records=True)
    # The recipe identifies ranking inputs. The protocol identifies eligibility
    # and scoring policy. Keep those two parts of the comparison auditable.
    plans = {plan['series']: plan for plan in result['plans']}
    predictions = {row['case']: row for row in result['predictions']}
    labels = {row['case']: row for row in result['labels']}
    by_recipe = {}
    for review in result['reviews']:
        plan = plans[review['series']]
        if plan.get('studyProtocol') != PROTOCOL:
            continue
        by_recipe.setdefault(plan['recipeId'], []).append(review)

    result['registeredComparisons'] = []
    for recipe_id, reviews in by_recipe.items():
        cases = [case for review in reviews for case in review['auditedCases']]
        rows = {}
        for arm in (PROTOCOL['primaryArm'], PROTOCOL['controlArm']):
            rows[arm] = [
                dict(case=case, series=predictions[case]['series'], kind=predictions[case]['kind'],
                     rank=next((rank for rank, heroes in enumerate(predictions[case]['choices'][arm], 1)
                                if sorted(heroes) == labels[case]['expected']), 0))
                for case in cases
            ]
        primary, control = rows.values()
        scores = {arm: ledger.metrics(values) for arm, values in rows.items()} if cases else None
        scored_series = len({row['series'] for row in primary})
        effect = (scores[PROTOCOL['primaryArm']]['all']['top8']
                  - scores[PROTOCOL['controlArm']]['all']['top8']) if scores else None
        result['registeredComparisons'].append(dict(
            recipeId=recipe_id, protocol=PROTOCOL, series=len(reviews), scoredSeries=scored_series,
            expected=sum(review['expectedGames'] * len(ledger.STAGES) for review in reviews),
            audited=len(cases), scores=scores, pairedDifference=effect,
            pairedInterval95=ledger.interval(primary, control) if scored_series > 1 else None,
        ))
    if not include_records:
        for key in ('predictions', 'labels', 'plans', 'reviews'):
            del result[key]
    return result
