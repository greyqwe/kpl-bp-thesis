"""Versioned prereveal collection for the updated-history Annual Finals model."""
from contextlib import closing

from . import kpl_2026, prospective_validation as previous, recent_annual_history as recent
from .experiment_v7 import file_info, fingerprint, read
from .prediction_context_v8_9 import Context
from .strategy_v8_3 import RollingBundle


ledger = previous.ledger
SCHEMA = 'updated_history_v1'


def _recipe(data, bundle, context, state, adviser_class):
    recipe = previous._recipe(data, bundle, context, state)
    root = data.root
    manifest_file = root / recent.DIRECTORY / 'history-manifest.json'
    manifest = read(manifest_file)
    games = file_info(root, root / recent.DIRECTORY / 'games.jsonl')
    _, loaded = recent.history(root, bundle)
    if games != manifest['gamesFile'] or loaded != fingerprint(manifest):
        raise ValueError('年总历史已变更，请重启服务后核对资料版本')
    ranking = recipe['matchedRanking']
    recipe['matchedRanking'] = dict(ranking, arms=[*ranking['arms'], recent.PREDICTOR])
    recipe.update(
        schema=SCHEMA,
        recentHistory=dict(manifest=file_info(root, manifest_file), games=games,
                           through=manifest['through'],
                           policy='fixed_audited_snapshot_completed_before_local_draft_day'),
        recentImplementation=[file_info(root, path) for path in (
            __file__, recent.__file__, adviser_class.__init__.__code__.co_filename)],
    )
    return recipe


def register_series(data, db_path, payload, *, adviser_class):
    series, state = previous._series(payload), payload['state']
    if state.get('ruleProfile') != kpl_2026.PROFILE:
        return previous.register_series(data, db_path, payload)
    if state.get('actions') or state.get('history'):
        raise ValueError('请在第一局BP开始前登记采集计划')
    scope = previous._scope(state)
    if scope['rules']['yuanliuPolicy'] != 'legacy':
        raise ValueError('KPL 2026档案使用规则内置的元流身份，请重新确认设置')
    source = ledger._public_url(payload['source'])
    with closing(previous._connect(db_path)) as db, db:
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
        recipe = _recipe(data, data.v83_bundle, context, state, adviser_class)
        plan = dict(series=series, scope=scope, source=source, recipe=recipe,
                    recipeId=fingerprint(recipe), registeredAt=ledger._clock().isoformat())
        previous._insert(db, 'series_plans', series, plan)
    return plan


def lock_prediction(data, db_path, payload, *, adviser_class):
    series = previous._series(payload)
    with closing(previous._connect(db_path)) as db:
        plan = ledger._read(db, 'series_plans', series)
    if not plan or plan['recipe'].get('schema') != SCHEMA:
        return previous.lock_prediction(data, db_path, payload)
    if payload.get('beforeReveal') is not True:
        raise ValueError('请确认本阶段动作尚未公开')
    state = {key: payload['state'][key] for key in ledger.STATE_FIELDS if key in payload['state']}
    if previous._scope(state) != plan['scope']:
        raise ValueError('本局队伍、赛制或规则与已登记计划不一致')
    source = ledger._public_url(payload['source'])
    if source != plan['source']:
        raise ValueError('本阶段来源与已登记计划不一致')
    day = ledger._clock().astimezone(ledger.SHANGHAI).date().isoformat()
    request = dict(state, draftDate=day, ranking='prediction', matchUiVersion=84,
                   predictionContext={'mode': 'live'}, banRoleFilter=False)
    game, stage = len(state['history']) + 1, len(state['actions'])
    case = ledger._key(series, game, stage)
    if game > min(plan['scope']['bo'], 6):
        raise ValueError('本场常规BP已完成')
    with closing(previous._connect(db_path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        existing = ledger._read(db, 'predictions', case)
        if existing:
            if any(existing['state'].get(key) != state.get(key) for key in ledger.STATE_FIELDS):
                raise ValueError('本阶段已用另一份局面锁定，请核对录入内容')
            return dict(existing, existing=True)
        if ledger._read(db, 'series_reviews', series):
            raise ValueError('本场已结算')
        base = adviser_class(data, dict(request, predictor='v84'))
        context = Context.load(data.root)
        if base.over or not context.available(day, 'live'):
            raise ValueError('当前局面无法锁定S45对照，请核对赛果和资料状态')
        if _recipe(data, base.v8_bundle, context, state, adviser_class) != plan['recipe']:
            raise ValueError('模型或资料与登记时的配方不同，请恢复已冻结版本')
        ranked = base.v8_ranked(base.position)
        if not ranked:
            raise ValueError('当前局面没有可用候选')
        builder = base.v8_builder(base.position)
        choices = ledger.paired_choices(ranked, context, builder)
        filtered = previous.filtered_ranking(ranked, builder)
        adjusted, _ = context.rerank(filtered, own=builder.own, enemy=builder.enemy, kind=builder.typ)
        choices.update(v84_filtered=[list(row[0]) for row in filtered[:8]],
                       v89_filtered=[list(row[0]) for row in adjusted[:8]])
        cutoffs = dict.fromkeys(choices, builder.snap.cutoff)
        for arm in plan['recipe']['matchedRanking']['arms']:
            adviser = adviser_class(data, dict(request, predictor=arm))
            ordered = adviser.v8_ranked(adviser.position)
            choices[arm] = [list(row[0]) for row in ordered[:8]]
            cutoffs[arm] = adviser.v8_builder(adviser.position).snap.cutoff
        if any(cutoff and cutoff >= day for cutoff in cutoffs.values()):
            raise ValueError('历史资料截止日必须早于预测日')
        finished = ledger._clock()
        if finished.astimezone(ledger.SHANGHAI).date().isoformat() != day:
            raise ValueError('预测跨过了自然日，请重新锁定')
        side, typ, count = ledger.STAGES[stage]
        record = dict(case=case, series=series, game=game, stage=stage, side=side,
                      kind='double' if count == 2 else 'single' if typ == 'pick' else 'ban',
                      state=request, lockedAt=finished.isoformat(), dataCutoff=builder.snap.cutoff,
                      dataCutoffByArm=cutoffs, recipe=plan['recipe'], recipeId=plan['recipeId'],
                      choices=choices, baseHead=[list(row[0]) for row in ranked[:context.cfg['candidateHead']]],
                      source=source)
        previous._insert(db, 'predictions', case, record)
    return record
