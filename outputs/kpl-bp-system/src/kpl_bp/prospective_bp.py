"""Local, append-only paired evaluation of complete BP submissions."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit

from .experiment_v7 import file_info, fingerprint
from .live_recommender import STAGES
from .prediction_v8_1 import interval, metrics
from .prediction_context_v8_9 import Context
from .strategy_v8_9 import Adviser


SHANGHAI = timezone(timedelta(hours=8))
ARMS = ('v84', 'v89', 'rates', 'tempo', 'counter', 'without_rates', 'without_tempo', 'without_counter')
STATE_FIELDS = ('bo', 'teams', 'rosters', 'history', 'actions', 'yuanliuPolicy', 'ruleProfile', 'lineupConfirmed')


def archive_path(root):
    return Path(root) / '.local' / 'bp-prospective.sqlite3'


def _clock():
    return datetime.now(timezone.utc)


def _time(value):
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError('公开时间须包含时区')
    return parsed.astimezone(timezone.utc)


def _key(series, game, stage):
    if not isinstance(series, str) or not re.fullmatch(r'[\w.-]+:[\w.-]+', series, re.ASCII) or len(series) > 100:
        raise ValueError('请填写赛事ID:场次ID，例如 20260004:2026111401')
    if type(game) is not int or not 1 <= game <= 7 or type(stage) is not int or not 0 <= stage < len(STAGES):
        raise ValueError('小局或阶段无效')
    return f'{series}:{game}:{stage}'


def _connect(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.execute('CREATE TABLE IF NOT EXISTS predictions (case_id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS labels (case_id TEXT PRIMARY KEY REFERENCES predictions(case_id), payload TEXT NOT NULL)')
    db.execute('PRAGMA foreign_keys=ON')
    return db


def _read(db, table, case):
    row = db.execute(f'SELECT payload FROM {table} WHERE case_id=?', (case,)).fetchone()
    return json.loads(row[0]) if row else None


def _public_url(value):
    url = urlsplit(value)
    if url.scheme not in ('https', 'http') or not url.hostname or url.username or url.password or len(value) > 1000:
        raise ValueError('请填写可复核的赛事页面或录像链接')
    return value


def _ablation(head, details, cfg, kind, components):
    weights = cfg['kindWeights'][kind]
    weight = cfg['externalWeight']
    scores = []
    for heroes, _, _ in head:
        evidence = details[heroes]
        contextual = sum(w * (evidence['components'][name] if name in components else .5)
                         for name, w in weights.items())
        score = (1 - weight) * evidence['baseRankScore'] + weight * contextual
        scores.append((score, heroes))
    return [list(heroes) for _, heroes in sorted(scores, key=lambda r: (-r[0], r[1]))[:8]]


def paired_choices(ranked, context, builder):
    kind = builder.typ
    updated, details = context.rerank(ranked, own=builder.own, enemy=builder.enemy, kind=kind)
    cfg = context.cfg
    head = ranked[:cfg['candidateHead']]
    choices = {name: [list(hs) for hs, _, _ in rows[:8]]
               for name, rows in [('v84', ranked), ('v89', updated)]}
    components = {'rates': 'market', 'tempo': 'tempo', 'counter': 'counter'}
    for name, component in components.items():
        choices[name] = _ablation(head, details, cfg, kind, {component})
        choices['without_' + name] = _ablation(head, details, cfg, kind, set(components.values()) - {component})
    return choices


def lock_prediction(data, db_path, payload):
    if payload.get('beforeReveal') is not True:
        raise ValueError('请确认本阶段动作尚未公开，前缀为已公开的实际动作')
    request = {key: payload['state'][key] for key in STATE_FIELDS if key in payload['state']}
    started = _clock()
    day = started.astimezone(SHANGHAI).date().isoformat()
    request.update(draftDate=day, ranking='prediction', matchUiVersion=84, predictionContext={'mode': 'live'})
    game, stage = len(request['history']) + 1, len(request['actions'])
    case = _key(payload['series'], game, stage)
    # BO7 at 3:3 uses a different target and an independently entered lineup.
    if game == 7:
        raise ValueError('巅峰对决使用盲选流程，事前对照仅收录常规BP')
    with closing(_connect(db_path)) as db:
        existing = _read(db, 'predictions', case)
        if existing:
            if existing['state'] != request:
                raise ValueError('本阶段已用另一份局面锁定，请核对系列赛编号和操作前缀')
            return dict(existing, existing=True)

    base = Adviser(data, dict(request, predictor='v84'))
    context = Context.load(data.root)
    if base.over or not context.available(day, 'live'):
        raise ValueError('当前局面无法进行S45对照，请检查名单、资料日期及校验状态')
    base_rank = base.v8_ranked(base.position)
    if not base_rank:
        raise ValueError('当前局面没有可用候选')
    cfg = context.cfg
    head = base_rank[:cfg['candidateHead']]
    builder = base.v8_builder(base.position)
    choices = paired_choices(base_rank, context, builder)
    if any(len(rows) != min(8, len(head)) for rows in choices.values()) or not head:
        raise ValueError('候选生成失败')
    finished = _clock()
    if finished.astimezone(SHANGHAI).date().isoformat() != day:
        raise ValueError('预测跨过了自然日，请重新锁定')
    provenance = dict(base=base.v8_bundle.runtime_fingerprint, context=context.fingerprint,
                      configuration=cfg, implementation=file_info(data.root, __file__),
                      rules={key: request.get(key) for key in ('ruleProfile', 'yuanliuPolicy')})
    side, typ, count = STAGES[stage]
    record = dict(case=case, series=payload['series'], game=game, stage=stage,
                  side=side, kind='double' if count == 2 else 'single' if typ == 'pick' else 'ban',
                  state=request, lockedAt=finished.isoformat(), dataCutoff=builder.snap.cutoff,
                  recipe=provenance, recipeId=fingerprint(provenance), choices=choices,
                  baseHead=[list(hs) for hs, _, _ in head], source=_public_url(payload['source']))
    with closing(_connect(db_path)) as db, db:
        db.execute('INSERT OR IGNORE INTO predictions VALUES (?,?)', (case, json.dumps(record, ensure_ascii=False)))
        saved = _read(db, 'predictions', case)
        if saved['state'] != request:
            raise ValueError('本阶段已被另一份局面锁定')
    return saved


def record_actual(data, db_path, payload):
    case = _key(payload['series'], payload['game'], payload['stage'])
    now = _clock()
    revealed = _time(payload['revealedAt'])
    source = _public_url(payload['source'])
    heroes = payload['heroes']
    count = STAGES[payload['stage']][2]
    if not isinstance(heroes, list) or len(heroes) != count or any(not isinstance(h, str) for h in heroes):
        raise ValueError('请填入本阶段全部实际英雄')
    with closing(_connect(db_path)) as db, db:
        prediction = _read(db, 'predictions', case)
        if not prediction:
            raise ValueError('没有已锁定的预测，无法登记事前对照')
        state = payload['state']
        if any(state.get(key) != prediction['state'].get(key) for key in STATE_FIELDS):
            raise ValueError('当前局面和锁定预测时不同，请核对名单、系列赛编号和操作前缀')
        if revealed <= _time(prediction['lockedAt']) or revealed > now:
            raise ValueError('真实动作公开时间须晚于预测锁定，且不晚于现在')
        adviser = Adviser(data, dict(prediction['state'], predictor='v84'))
        final = adviser.apply(adviser.position, tuple(heroes))
        expected = sorted(final.actions[-1][2])
        record = dict(case=case, expected=expected, source=source, revealedAt=revealed.isoformat(),
                      recordedAt=now.isoformat(), evidence='operator_entered_review_pending')
        db.execute('INSERT OR IGNORE INTO labels VALUES (?,?)', (case, json.dumps(record, ensure_ascii=False)))
        saved = _read(db, 'labels', case)
        if saved['expected'] != expected or saved['source'] != source or saved['revealedAt'] != record['revealedAt']:
            raise ValueError('本阶段的真实动作已登记，原始记录保持可审计')
    return saved


def report(db_path, include_records=False):
    predictions, labels = [], {}
    if db_path.exists():
        with closing(_connect(db_path)) as db:
            db.execute('BEGIN')
            predictions = [json.loads(row[0]) for row in db.execute('SELECT payload FROM predictions ORDER BY case_id')]
            labels = {row[0]: json.loads(row[1]) for row in db.execute('SELECT case_id,payload FROM labels')}
    cohorts = {}
    for prediction in predictions:
        cohorts.setdefault(prediction['recipeId'], []).append(prediction)
    comparisons = []
    for recipe, cohort in cohorts.items():
        labeled = [p for p in cohort if p['case'] in labels]
        games = {(p['series'], p['game']) for p in cohort}
        complete = sum(sum(p['series'] == s and p['game'] == g for p in labeled) == len(STAGES) for s, g in games)
        arms = {}
        for arm in ARMS:
            rows = []
            for p in labeled:
                observed = labels[p['case']]['expected']
                choices = p['choices'][arm]
                rank = next((i for i, heroes in enumerate(choices, 1) if sorted(heroes) == observed), 0)
                rows.append(dict(case=p['case'], series=p['series'], kind=p['kind'], rank=rank))
            arms[arm] = rows
        scores = {arm: metrics(rows) for arm, rows in arms.items()} if labeled else None
        if scores:
            # Rank zero here denotes a Top8 miss, not a model execution error.
            for score in scores.values():
                for row in score.values():
                    row['outsideTop8'] = row.pop('failures')
        comparisons.append(dict(recipeId=recipe, locked=len(cohort), labeled=len(labeled), scores=scores,
                                gamesStarted=len(games), gamesComplete=complete, unrecordedStages=len(STAGES) * len(games) - len(cohort),
                                fullVsBaseInterval95=interval(arms['v89'], arms['v84']) if len({p['series'] for p in labeled}) > 1 else None))
    result = dict(locked=len(predictions), labeled=len(labels), comparisons=comparisons,
                  evidence='operator_entered_review_pending')
    if include_records:
        result.update(predictions=predictions, labels=list(labels.values()))
    return result
