"""Preregister series and audit prospective coverage without rewriting the original ledger."""
from collections import defaultdict
from contextlib import closing
import json

from . import ban_role_policy, kpl_2026, matched_adviser, matched_ranking, prediction_context_v8_9, prospective_bp as ledger
from .ban_role_policy import opponent_role_policy
from .experiment_v7 import file_info, fingerprint
from .prediction_context_v8_9 import Context
from .strategy_v8_3 import RollingBundle
from .matched_adviser import Adviser


FILTERED_ARMS = ('v84_filtered', 'v89_filtered')
ARMS = ledger.ARMS + FILTERED_ARMS
RULE_FIELDS = ('ruleProfile', 'yuanliuPolicy')


def _connect(path):
    db = ledger._connect(path)
    db.execute('CREATE TABLE IF NOT EXISTS series_plans (case_id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS series_reviews (case_id TEXT PRIMARY KEY REFERENCES series_plans(case_id), payload TEXT NOT NULL)')
    return db


def _series(payload):
    series = payload['series']
    ledger._key(series, 1, 0)
    return series


def _insert(db, table, key, record):
    db.execute(f'INSERT INTO {table} VALUES (?, ?)', (key, json.dumps(record, ensure_ascii=False)))


def _recipe(data, bundle, context, state):
    recipe = dict(base=bundle.runtime_fingerprint, context=context.fingerprint,
                configuration=context.cfg, banModes=['all_legal', 'role_filtered'],
                implementation=[file_info(data.root, path) for path in (
                    __file__, ledger.__file__, ban_role_policy.__file__, prediction_context_v8_9.__file__,
                )],
                rules={key: state.get(key) for key in RULE_FIELDS})
    if state.get('ruleProfile') == kpl_2026.PROFILE:
        _, _, _, ranking = matched_ranking.load(str(data.root))
        recipe.update(matchedRanking=ranking, ruleSource=kpl_2026.SOURCE,
                      matchedImplementation=[file_info(data.root, path) for path in (
                          kpl_2026.__file__, matched_adviser.__file__,
                      )])
    return recipe


def _scope(state):
    teams = state['teams']
    if not isinstance(teams, dict) or set(teams) != {'blue', 'red'} or any(
            not isinstance(t, str) or not t.strip() for t in teams.values()):
        raise ValueError('请先设置两支参赛队伍')
    bo = state['bo']
    if type(bo) is not int or bo not in (3, 5, 7) or len(set(teams.values())) != 2:
        raise ValueError('请核对赛制和两支参赛队伍')
    return dict(bo=bo, teams=sorted(teams.values()), rules={key: state.get(key) for key in RULE_FIELDS})


def register_series(data, db_path, payload):
    series, state = _series(payload), payload['state']
    if state.get('actions') or state.get('history'):
        raise ValueError('请在第一局BP开始前登记采集计划')
    scope = _scope(state)
    if scope['rules']['ruleProfile'] not in ('observed_10ban', kpl_2026.PROFILE):
        raise ValueError('请在战队与首发中选择KPL 2026规则或历史回放规则，并核对该场赛制')
    if scope['rules']['ruleProfile'] == kpl_2026.PROFILE and scope['rules']['yuanliuPolicy'] != 'legacy':
        raise ValueError('KPL 2026档案使用规则内置的元流身份，请重新确认设置')
    source = ledger._public_url(payload['source'])
    with closing(_connect(db_path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        existing = ledger._read(db, 'series_plans', series)
        if existing:
            if existing['scope'] != scope or existing['source'] != source:
                raise ValueError('本场已登记，请核对赛事ID、队伍、赛制、规则和来源')
            return existing
        if db.execute('SELECT 1 FROM predictions WHERE substr(case_id, 1, ?) = ? LIMIT 1',
                      (len(series) + 1, series + ':')).fetchone():
            raise ValueError('本场已有锁定记录，保留为试采档案')
        context = Context.load(data.root)
        now = ledger._clock()
        if not context.available(now.astimezone(ledger.SHANGHAI).date().isoformat(), 'live'):
            raise ValueError('S45资料尚未通过当前日期和文件校验')
        if not getattr(data, 'v83_bundle', None):
            data.v83_bundle = RollingBundle(data.root)
        recipe = _recipe(data, data.v83_bundle, context, state)
        plan = dict(series=series, scope=scope, source=source, recipe=recipe,
                    recipeId=fingerprint(recipe), registeredAt=ledger._clock().isoformat())
        _insert(db, 'series_plans', series, plan)
    return plan


def filtered_ranking(ranked, builder):
    """Apply the same historical role preference that the advice view uses."""
    if builder.typ != 'ban':
        return ranked
    policy = opponent_role_policy(builder.enemy, (hs[0] for hs, _, _ in ranked), builder.snap.roles)
    excluded = set(policy['excluded'])
    return [row for row in ranked if row[0][0] not in excluded]


def lock_prediction(data, db_path, payload):
    series = _series(payload)
    with closing(_connect(db_path)) as db:
        plan = ledger._read(db, 'series_plans', series)
    if plan is None:
        if payload.get('requirePlan'):
            raise ValueError('请先登记本场采集计划')
        return ledger.lock_prediction(data, db_path, payload)
    if payload.get('beforeReveal') is not True:
        raise ValueError('请确认本阶段动作尚未公开')
    state = {key: payload['state'][key] for key in ledger.STATE_FIELDS if key in payload['state']}
    if _scope(state) != plan['scope']:
        raise ValueError('本局队伍、赛制或规则与已登记计划不一致')
    day = ledger._clock().astimezone(ledger.SHANGHAI).date().isoformat()
    request = dict(state, draftDate=day, ranking='prediction', matchUiVersion=84,
                   predictionContext={'mode': 'live'}, banRoleFilter=False)
    game, stage = len(state['history']) + 1, len(state['actions'])
    case = ledger._key(series, game, stage)
    if game > min(plan['scope']['bo'], 6):
        raise ValueError('本场常规BP已完成')
    source = ledger._public_url(payload['source'])
    with closing(_connect(db_path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        existing = ledger._read(db, 'predictions', case)
        if existing:
            if any(existing['state'].get(key) != state.get(key) for key in ledger.STATE_FIELDS):
                raise ValueError('本阶段已用另一份局面锁定，请核对录入内容')
            return dict(existing, existing=True)
        if ledger._read(db, 'series_reviews', series):
            raise ValueError('本场已结算')
        base = Adviser(data, dict(request, predictor='v84'))
        context = Context.load(data.root)
        if base.over or not context.available(day, 'live'):
            raise ValueError('当前局面无法锁定S45对照，请核对赛果和资料状态')
        if _recipe(data, base.v8_bundle, context, state) != plan['recipe']:
            raise ValueError('模型或资料与登记时的配方不同，请恢复已冻结版本')
        ranked = base.v8_ranked(base.position)
        if not ranked:
            raise ValueError('当前局面没有可用候选')
        builder = base.v8_builder(base.position)
        choices = ledger.paired_choices(ranked, context, builder)
        filtered = filtered_ranking(ranked, builder)
        updated, _ = context.rerank(filtered, own=builder.own, enemy=builder.enemy, kind=builder.typ)
        choices.update(v84_filtered=[list(hs) for hs, _, _ in filtered[:8]],
                       v89_filtered=[list(hs) for hs, _, _ in updated[:8]])
        if 'matchedRanking' in plan['recipe']:
            for arm in matched_ranking.ARMS:
                ordered = matched_ranking.rank(data.root, base.v8_bundle, context, builder, ranked, arm)
                choices[arm] = [list(row[0]) for row in ordered[:8]]
        finished = ledger._clock()
        if finished.astimezone(ledger.SHANGHAI).date().isoformat() != day:
            raise ValueError('预测跨过了自然日，请重新锁定')
        side, typ, count = ledger.STAGES[stage]
        record = dict(case=case, series=series, game=game, stage=stage, side=side,
                      kind='double' if count == 2 else 'single' if typ == 'pick' else 'ban',
                      state=request, lockedAt=finished.isoformat(), dataCutoff=builder.snap.cutoff,
                      recipe=plan['recipe'], recipeId=plan['recipeId'], choices=choices,
                      baseHead=[list(hs) for hs, _, _ in ranked[:context.cfg['candidateHead']]], source=source)
        _insert(db, 'predictions', case, record)
    return record


def record_actual(data, db_path, payload):
    series = _series(payload)
    with closing(_connect(db_path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        if ledger._read(db, 'series_reviews', series):
            raise ValueError('本场已结算，原始档案保留')
        case = ledger._key(series, payload['game'], payload['stage'])
        prediction = ledger._read(db, 'predictions', case)
        if prediction and prediction['state'].get('ruleProfile') == kpl_2026.PROFILE:
            state = payload['state']
            if any(state.get(key) != prediction['state'].get(key) for key in ledger.STATE_FIELDS):
                raise ValueError('当前局面和锁定预测时不同')
            revealed = ledger._time(payload['revealedAt'])
            now = ledger._clock()
            if not ledger._time(prediction['lockedAt']) < revealed <= now:
                raise ValueError('真实动作公开时间须晚于预测锁定，且不晚于现在')
            heroes = payload['heroes']
            if not isinstance(heroes, list) or any(not isinstance(h, str) for h in heroes):
                raise ValueError('请填入本阶段全部实际英雄')
            adviser = Adviser(data, dict(prediction['state'], predictor='v84'))
            final = adviser.apply(adviser.position, tuple(heroes))
            record = dict(case=case, expected=list(final.actions[-1][2]),
                          source=ledger._public_url(payload['source']), revealedAt=revealed.isoformat(),
                          recordedAt=now.isoformat(), evidence='operator_entered_review_pending')
            saved = ledger._read(db, 'labels', case)
            if saved:
                if any(saved[key] != record[key] for key in ('expected', 'source', 'revealedAt')):
                    raise ValueError('本阶段的真实动作已登记，原始记录保持可审计')
                return saved
            _insert(db, 'labels', case, record)
            return record
    return ledger.record_actual(data, db_path, payload)


def close_series(data, db_path, payload):
    series = _series(payload)
    if payload.get('reviewed') is not True:
        raise ValueError('请确认已按录像逐条核对动作和公开时间')
    source = ledger._public_url(payload['source'])
    with closing(_connect(db_path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        plan = ledger._read(db, 'series_plans', series)
        if not plan:
            raise ValueError('请先登记本场采集计划')
        existing = ledger._read(db, 'series_reviews', series)
        score = payload['score']
        needed = plan['scope']['bo'] // 2 + 1
        if (not isinstance(score, dict) or set(score) != set(plan['scope']['teams'])
                or any(type(n) is not int or not 0 <= n <= needed for n in score.values())
                or list(score.values()).count(needed) != 1):
            raise ValueError('请填写与该赛制相符的最终比分')
        expected_games = min(sum(score.values()), 6)
        case_prefix = series + ':'
        match_rows = (len(case_prefix), case_prefix)
        predictions = [json.loads(row[0]) for row in db.execute(
            'SELECT payload FROM predictions WHERE substr(case_id, 1, ?) = ?', match_rows)]
        if any(p['game'] > expected_games for p in predictions):
            raise ValueError('最终比分与已锁定的小局数冲突')
        labels = {row[0] for row in db.execute(
            'SELECT case_id FROM labels WHERE substr(case_id, 1, ?) = ?', match_rows)}
        excluded = {}
        for item in payload.get('invalidStages', []):
            case = ledger._key(series, item['game'], item['stage'])
            reason = item['reason'].strip()
            if case not in labels or not reason or case in excluded:
                raise ValueError('无效记录须指向已登记的阶段，并逐条填写原因')
            excluded[case] = reason
        if existing:
            if (existing['score'], existing['source'], existing['excluded']) != (score, source, excluded):
                raise ValueError('本场已经结算，原始档案保留')
            return existing
        review = dict(series=series, score=score, source=source, expectedGames=expected_games,
                      closedAt=ledger._clock().isoformat(), lockedCases=sorted(p['case'] for p in predictions),
                      auditedCases=sorted(labels - excluded.keys()), excluded=excluded)
        _insert(db, 'series_reviews', series, review)
    return review


def report(db_path, include_records=False):
    result = ledger.report(db_path, include_records=True)
    predictions = {p['case']: p for p in result.pop('predictions')}
    labels = {r['case']: r for r in result.pop('labels')}
    plans, reviews = [], {}
    if db_path.exists():
        with closing(_connect(db_path)) as db:
            plans = [json.loads(p) for p, in db.execute('SELECT payload FROM series_plans ORDER BY case_id')]
            reviews = {s: json.loads(p) for s, p in db.execute('SELECT case_id, payload FROM series_reviews')}
    coverage = []
    official_rows = defaultdict(list)
    for plan in plans:
        series = plan['series']
        review = reviews.get(series)
        locked = review['lockedCases'] if review else [c for c, p in predictions.items() if p['series'] == series]
        audited = review['auditedCases'] if review else []
        invalid = review['excluded'] if review else {}
        expected_games = review['expectedGames'] if review else None
        expected = {ledger._key(series, game, stage) for game in range(1, (expected_games or 0) + 1)
                    for stage in range(len(ledger.STAGES))}
        coverage.append(dict(plan, closed=bool(review), expectedGames=expected_games,
                             expectedStages=len(expected) if review else None, locked=len(locked),
                             labeled=len(audited) + len(invalid) if review else sum(c in labels for c in locked),
                             audited=len(audited), invalid=len(invalid),
                             missedLocks=len(expected - set(locked)) if review else None,
                             missingGames=[game for game in range(1, (expected_games or 0) + 1)
                                           if not any(c.startswith(f'{series}:{game}:') for c in locked)]))
        if review:
            new_arms = tuple(plan['recipe'].get('matchedRanking', {}).get('arms', ()))
            official_rows[plan['recipeId'], ARMS + new_arms].append((expected, audited))
    comparisons = []
    for (recipe_id, cohort_arms), cohorts in official_rows.items():
        expected = sum(len(cases) for cases, _ in cohorts)
        audited = [case for _, cases in cohorts for case in cases]
        arms = {}
        for arm in cohort_arms:
            rows = []
            for case in audited:
                p = predictions[case]
                actual = labels[case]['expected']
                rank = next((i for i, heroes in enumerate(p['choices'][arm], 1) if sorted(heroes) == actual), 0)
                rows.append(dict(case=case, series=p['series'], kind=p['kind'], rank=rank))
            arms[arm] = rows
        ban_rows = {arm: [row for row in rows if row['kind'] == 'ban'] for arm, rows in arms.items()}
        comparisons.append(dict(
            recipeId=recipe_id, series=len(cohorts), expected=expected, audited=len(audited),
            scores={arm: ledger.metrics(rows) for arm, rows in arms.items()} if audited else None,
            fullVsBaseInterval95=ledger.interval(arms['v89'], arms['v84'])
            if len({predictions[c]['series'] for c in audited}) > 1 else None,
            banFilterDifferenceIntervals95={
                arm: ledger.interval(ban_rows[arm], ban_rows[arm + '_filtered'])
                for arm in ('v84', 'v89') if len({row['series'] for row in ban_rows[arm]}) > 1
            },
        ))
    result.update(seriesCoverage=coverage, verifiedComparisons=comparisons)
    if include_records:
        result.update(predictions=list(predictions.values()), labels=list(labels.values()), plans=plans, reviews=list(reviews.values()))
    return result
