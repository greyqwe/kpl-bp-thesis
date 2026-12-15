"""Versioned external evidence; strictly dated, conditional and separate from KPL labels.

No current-season facts are seeded without sources. Features are exported for a
future controlled training experiment, never silently added to frozen rank scores.
"""
from copy import deepcopy
from datetime import date
from hashlib import sha256
import json
import math
from pathlib import Path
from urllib.parse import urlsplit

PATH = 'config/season_evidence_v8_8.json'
FEATURES = ('peakWinDelta', 'peakPickRate', 'peakSampleKnown', 'buffCount',
            'nerfCount', 'counterFor', 'counterAgainst', 'banThreat', 'missing')


def day(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError('日期必须是 YYYY-MM-DD')
    return value


def safe_url(value):
    if not isinstance(value, str):return False
    p = urlsplit(value)
    return p.scheme == 'https' and bool(p.hostname) and not p.username and not p.password


def validate(data, heroes=None):
    if not isinstance(data, dict) or data.get('schemaVersion') != 1:
        raise ValueError('赛季依据格式版本不支持')
    if not all(isinstance(data.get(k), list) for k in ('patches', 'records', 'pending')):
        raise ValueError('patches、records、pending 必须是数组')
    previews=data.get('phaseSnapshots',[])
    if not isinstance(previews,list):raise ValueError('phaseSnapshots 必须为数组')
    preview_ids=set()
    for p in previews:
        if not isinstance(p.get('id'),str) or not p['id'] or p['id'] in preview_ids:
            raise ValueError('时段快照ID必须非空且唯一')
        preview_ids.add(p['id'])
        for key in ('snapshotDate','knownAt'):day(p[key])
        for key in ('title','notice'):
            if not isinstance(p.get(key),str) or not p[key]:raise ValueError('时段快照缺少'+key)
        if type(p.get('complete')) is not bool or type(p.get('algorithmTesting')) is not bool:
            raise ValueError('时段快照完整性和算法测试状态必须明确')
        src=p['source']
        if not safe_url(src.get('url')) or not src.get('title'):raise ValueError('时段快照来源无效')
        day(src['retrievedAt'])
        if src.get('publishedAt') is not None:day(src['publishedAt'])
        if not isinstance(p.get('rows'),list):raise ValueError('时段快照rows必须为数组')
        names=set()
        for row in p['rows']:
            h=row.get('hero')
            if not isinstance(h,str) or not h or h in names:raise ValueError('时段快照英雄缺失或重复')
            names.add(h)
            if heroes is not None and h not in heroes:raise ValueError('时段快照存在未知英雄')
            for key in ('early','mid','late'):
                if type(row.get(key)) not in (int,float) or not math.isfinite(row[key]):
                    raise ValueError('时段指标必须为有限数值')
            if any(key in row for key in ('winRate','pickRate')):raise ValueError('时段指标不能混作胜率/出场率')
    background = data.get('contextFacts', [])
    if not isinstance(background,list):raise ValueError('contextFacts 必须为数组')
    background_ids = set()
    for f in background:
        if not isinstance(f,dict) or not isinstance(f.get('id'),str) or not f['id'] or f['id'] in background_ids:
            raise ValueError('背景资料ID必须非空且唯一')
        background_ids.add(f['id'])
        if f.get('verified') is not True or f.get('scope') != 'live' or not f.get('reviewer'):
            raise ValueError('背景资料必须已核验并限于正式服发布说明')
        if f.get('kind') not in ('summoner_skill','hero_rework','equipment_change'):
            raise ValueError('背景资料类型无效')
        for key in ('season','subject','summary','limitations'):
            if not isinstance(f.get(key),str) or not f[key].strip():raise ValueError('背景资料缺少'+key)
        for key in ('knownAt','effectiveAt'):day(f[key])
        src=f['source']
        if not safe_url(src.get('url')) or not src.get('title'):raise ValueError('背景资料来源无效')
        for key in ('publishedAt','retrievedAt'):day(src[key])
        if not isinstance(f.get('heroes'),list) or any(not isinstance(h,str) or not h for h in f['heroes']):
            raise ValueError('背景资料heroes格式无效')
        if heroes is not None and any(h not in heroes for h in f['heroes']):raise ValueError('背景资料有未知英雄')
    patches, ids = {}, set()
    for p in data['patches']:
        if not isinstance(p.get('id'), str) or not p['id'] or p['id'] in patches:
            raise ValueError('版本ID必须非空且唯一')
        for k in ('knownAt', 'effectiveAt', 'expiresAt'):day(p[k])
        if p['effectiveAt'] >= p['expiresAt']:raise ValueError('版本生效区间错误')
        if not safe_url(p['sourceURL']):raise ValueError('版本须有HTTPS公告来源')
        if not isinstance(p.get('label'), str):raise ValueError('缺少版本名称')
        patches[p['id']] = p
    for r in data['records']:
        if not isinstance(r.get('id'), str) or not r['id'] or r['id'] in ids:
            raise ValueError('证据ID必须非空且唯一')
        ids.add(r['id'])
        if r.get('patchId') not in patches:raise ValueError('证据必须绑定已登记版本')
        if r.get('kind') not in ('ladder', 'change', 'counter'):raise ValueError('证据类型错误')
        if r.get('verified') is not True:raise ValueError('未核实内容请放入 pending')
        if not isinstance(r.get('reviewer'), str) or not r['reviewer'].strip():raise ValueError('缺少核验人')
        if r.get('scope') not in ('live', 'kpl'):raise ValueError('scope 必须为 live 或 kpl')
        for k in ('knownAt', 'effectiveAt', 'expiresAt'):day(r[k])
        if r['effectiveAt'] >= r['expiresAt']:raise ValueError('证据生效区间错误')
        source = r['source']
        if not safe_url(source.get('url')) or not source.get('title'):raise ValueError('缺少可追溯来源')
        for k in ('publishedAt', 'retrievedAt'):day(source[k])
        if not isinstance(r.get('conditions'), list) or not all(isinstance(x,str) and x for x in r['conditions']):
            raise ValueError('conditions 必须为非空条件字符串的数组，可为空数组')
        if not isinstance(r.get('summary'), str) or not r['summary'].strip():raise ValueError('缺少依据说明')
        names = [r.get('hero')]
        if r['kind'] == 'counter':names.append(r.get('target'))
        if not all(isinstance(h,str) and h for h in names):raise ValueError('英雄名称缺失')
        if heroes is not None and any(h not in heroes for h in names):raise ValueError('未知英雄名称：'+str(names))
        if r['kind'] == 'counter' and r['hero'] == r['target']:raise ValueError('不能登记自身克制')
        if r['kind'] == 'ladder':
            if r['scope'] != 'live' or r.get('tier') != '顶端巅峰赛':raise ValueError('此通道仅接收顶端巅峰赛数据')
            day(r['windowStart']);day(r['windowEnd'])
            if r['windowStart'] > r['windowEnd']:raise ValueError('统计窗口错误')
            if r['windowStart'] < patches[r['patchId']]['effectiveAt'] or r['windowEnd'] >= patches[r['patchId']]['expiresAt']:
                raise ValueError('统计窗口跨版本，须拆分后导入')
            for k in ('winRate', 'pickRate'):
                if type(r.get(k)) not in (int,float) or not math.isfinite(r[k]) or not 0 <= r[k] <= 1:
                    raise ValueError('胜率和出场率用0到1的小数表示')
            n = r.get('sampleGames')
            if n is not None and (type(n) is not int or n <= 0):raise ValueError('样本量须为正整数或null')
            if r.get('pickRateDefinition') not in ('per_match', 'per_team', 'source_unspecified'):
                raise ValueError('须说明出场率分母口径')
        if r['kind'] == 'change' and r.get('direction') not in ('buff','nerf','mixed'):
            raise ValueError('调整方向须为 buff/nerf/mixed')
    return data


class SeasonEvidence:
    def __init__(self, data):
        self.data = deepcopy(validate(data))
        self.fingerprint = sha256(json.dumps(self.data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()

    @classmethod
    def load(cls, root, heroes=None):
        data = json.loads((Path(root)/PATH).read_text(encoding='utf-8-sig'))
        validate(data, heroes)
        return cls(data)

    def snapshot(self, as_of, patch_id=None, conditions=()):
        return SeasonSnapshot(self, day(as_of), patch_id, conditions)

    def report(self):
        return dict(self.data, fingerprint=self.fingerprint, rankingEnabled=False,
                    featureNames=list(FEATURES), independentTest=False,
                    verifiedContextCount=len(self.data.get('contextFacts',[])),
                    phasePreviewRows=sum(len(p['rows']) for p in self.data.get('phaseSnapshots',[])))

    def phase_evidence(self, heroes, as_of):
        day(as_of)
        latest={}
        for p in self.data.get('phaseSnapshots',[]):
            if max(p['knownAt'],p['snapshotDate'],p['source'].get('publishedAt') or '0001-01-01',p['source']['retrievedAt'])>=as_of:continue
            for row in p['rows']:
                h=row['hero']
                if h not in heroes:continue
                entry=dict(row,snapshotDate=p['snapshotDate'],source=p['source'],tier=p.get('tier'),
                    metricDefinition=p.get('metricDefinition'),algorithmTesting=p['algorithmTesting'],
                    complete=p['complete'],rankingEnabled=False)
                if h not in latest or entry['snapshotDate']>latest[h]['snapshotDate']:latest[h]=entry
        return [latest[h] for h in heroes if h in latest]

    def background(self, as_of, season):
        day(as_of)
        return [dict(f,application='release_background_only') for f in self.data.get('contextFacts',[])
                if f['season']==season and f['effectiveAt']<=as_of and
                max(f['knownAt'],f['source']['publishedAt'],f['source']['retrievedAt'])<as_of]


class SeasonSnapshot:
    def __init__(self, store, as_of, patch_id, conditions):
        self.store, self.as_of, self.patch_id = store, as_of, patch_id
        self.conditions = set(conditions)
        self.rows, self.excluded = [], []
        patch = next((p for p in store.data['patches'] if p['id'] == patch_id), None)
        self.patch_known = bool(patch and patch['knownAt'] < as_of and patch['effectiveAt'] <= as_of < patch['expiresAt'])
        for r in store.data['records']:
            known = max(r['knownAt'], r['source']['publishedAt'], r['source']['retrievedAt'])
            reason = None
            if not self.patch_known or r['patchId'] != patch_id:reason = '比赛版本未确认或不一致'
            elif known >= as_of:reason = '预测日前尚不可获得'
            elif not r['effectiveAt'] <= as_of < r['expiresAt']:reason = '未生效或已过期'
            elif r['kind'] == 'ladder' and r['windowEnd'] >= as_of:reason = '统计窗口包含预测日或未来'
            if reason:self.excluded.append(dict(id=r['id'],reason=reason))
            else:self.rows.append(r)
        # Latest available snapshot per hero/tier/window definition, no double counting.
        latest = {}
        for r in self.rows:
            if r['kind'] == 'ladder':
                key = r['hero']
                if key not in latest or (r['windowEnd'],r['knownAt'],r['id']) > (latest[key]['windowEnd'],latest[key]['knownAt'],latest[key]['id']):latest[key] = r
        self.rows = [r for r in self.rows if r['kind'] != 'ladder'] + list(latest.values())

    def metadata(self):
        return dict(asOf=self.as_of, patchId=self.patch_id, patchConfirmed=self.patch_known,
                    targetSeason=self.store.data.get('targetSeason'),
                    releaseBackground=self.store.background(self.as_of,self.store.data.get('targetSeason')),
                    availableCount=len(self.rows), pendingCount=len(self.store.data['pending']),
                    fingerprint=self.store.fingerprint, rankingEnabled=False,
                    notice='赛季依据用于解释与特征导出，尚未训练或验证排序收益。巅峰赛数据不等于KPL胜率。',
                    excluded=self.excluded)

    def action(self, heroes, own=(), enemy=(), action_type='pick'):
        hs, own, enemy = set(heroes), set(own), set(enemy)
        facts = []
        features = dict.fromkeys(FEATURES,0.)
        features['missing'] = 1.
        for r in self.rows:
            effect = None
            if r['kind'] in ('change','ladder') and r['hero'] in hs:effect = 'hero_context'
            elif r['kind'] == 'counter':
                if action_type == 'pick':
                    if r['hero'] in hs and r['target'] in enemy:effect = 'counter_for'
                    elif r['target'] in hs and r['hero'] in enemy:effect = 'counter_against'
                elif r['hero'] in hs and r['target'] in own:effect = 'ban_threat'
            if effect is None:continue
            met = set(r['conditions']) <= self.conditions
            # Ranked evidence can be shown, but cannot enter KPL features as if transferable.
            applicable = met and r['scope'] == 'kpl'
            fact = dict(r, effect=effect, conditionsMet=met, applicableToKPL=applicable)
            if r['kind'] == 'ladder':
                n = r.get('sampleGames')
                # Export a shrunken descriptive statistic only, not a match-win probability.
                fact['smoothedWinRate'] = (n*r['winRate']+200*.5)/(n+200) if n else None
                fact['sampleNotice'] = '样本量未公开，无法评估可靠性' if n is None else '以50%、200局先验收缩；仅为固定实验特征'
                if met:
                    features['peakPickRate'] += r['pickRate']/max(1,len(hs))
                    if n:
                        features['peakWinDelta'] += (fact['smoothedWinRate']-.5)/max(1,len(hs))
                        features['peakSampleKnown'] += 1/max(1,len(hs))
            if applicable:
                features['missing'] = 0.
                if r['kind'] == 'change' and r['direction'] != 'mixed':features['buffCount' if r['direction']=='buff' else 'nerfCount'] += 1
                if effect in ('counter_for','counter_against','ban_threat'):
                    features[dict(counter_for='counterFor',counter_against='counterAgainst',ban_threat='banThreat')[effect]] += 1
            facts.append(fact)
        return dict(facts=facts, features=features, rankingEnabled=False,
                    notice='仅匹配直接关系，不推导传递克制；条件未确认的关系不计入特征。')
