"""Serve the BP workspace with a local prospective evaluation ledger."""
import argparse
from functools import partial
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from threading import Lock
from urllib.parse import urlsplit

import bp_server_v8_9 as previous
from kpl_bp import kpl_2026, matched_ranking, prospective_recent, recent_annual_history
from kpl_bp.experiment_v7 import fingerprint
from kpl_bp.live_recommender import STAGES
from kpl_bp.matched_adviser import Adviser
from kpl_bp.prediction_context_v8_9 import Context, today
from kpl_bp.prospective_bp import archive_path
from kpl_bp.prospective_validation import close_series, record_actual, report


ROOT = previous.ROOT
WORKSPACE_PREDICTORS = (*matched_ranking.ARMS, recent_annual_history.PREDICTOR)
WORKSPACE_LABELS = dict(matched_ranking.LABELS, **{
    recent_annual_history.PREDICTOR: recent_annual_history.LABEL,
})


class RankingContext(Context):
    def rerank(self, ranked, **draft):
        ordered, self.evidence = super().rerank(ranked, **draft)
        return ordered, self.evidence


class RegularAdviser(Adviser):
    def __init__(self, data, request):
        self.recent_history = request.get('predictor') == recent_annual_history.PREDICTOR
        if self.recent_history:
            if request.get('ruleProfile') != kpl_2026.PROFILE:
                raise ValueError('更新历史方案使用 KPL 2026 年 1 月规则')
            request = dict(request, predictor='ban_residual')
        if 'banRoleFilter' not in request:
            request = dict(request, banRoleFilter=request.get('ranking', 'prediction') != 'prediction')
        super().__init__(data, request)
        self.ranking_evidence = {}
        self.regular_scope_complete = self.bo == 7 and len(self.history) == 6 and not self.over
        if self.regular_scope_complete:
            if request.get('actions'):
                raise ValueError('本场常规BP已完成')
            self.over = True

    def v8_builder(self, position):
        if not self.recent_history:
            return super().v8_builder(position)
        if position not in self.v8_builders:
            rolling, _ = recent_annual_history.history(self.data.root, self.v8_bundle)
            request = dict(self.v8_request, draftDate=self.draft_date or today(),
                           actions=[list(heroes) for _, _, heroes in position.actions])
            self.v8_builders[position] = recent_annual_history.builder(self.v8_bundle, rolling, request)
        return self.v8_builders[position]

    def v8_ranked(self, position):
        if not self.matched_arm or position.stage >= len(STAGES):
            return super().v8_ranked(position)
        if position not in self.matched_cache:
            builder = self.v8_builder(position)
            groups = builder.state.groups()
            if self.strict_rules:
                groups = kpl_2026.legal_groups(builder.state, groups)
            base = matched_ranking.base_rank(self.v8_bundle, builder, groups)
            context = RankingContext.load(self.data.root)
            context.evidence = {}
            self.matched_cache[position] = matched_ranking.rank(
                self.data.root, self.v8_bundle, context, builder, base, self.matched_arm)
            self.ranking_evidence[position] = context.evidence
        return self.matched_cache[position]

    def recommend(self, simulations=64, *, explain=True):
        result = super().recommend(simulations, explain=explain)
        if not self.matched_arm:
            return result
        if self.recent_history:
            _, source = recent_annual_history.history(self.data.root, self.v8_bundle)
            result.update(predictor=recent_annual_history.PREDICTOR, stagePolicy=recent_annual_history.PREDICTOR)
            meta = result['metadata']
            meta.update(model=recent_annual_history.LABEL, predictionStatus=recent_annual_history.LABEL,
                        modelFingerprint=fingerprint(dict(parent=meta['modelFingerprint'], history=source)))
            for row in result.get('currentPrediction', []):
                row['predictor'] = recent_annual_history.PREDICTOR
        details = self.ranking_evidence.get(self.position, {})
        for rank, row in enumerate(result.get('recommendations', []), 1):
            if self.recent_history:
                row['modelVersion'] = recent_annual_history.LABEL
                row['reasons'][0] = '夏季赛及预测日前的已核验年总记录参与统计，使用冻结的排序参数。'
            row['reasons'] = [line for line in row['reasons'] if not line.startswith('V8.3保持')]
            row['risks'] = [line for line in row['risks'] if not line.startswith('45场旧开发BO')]
            evidence = details.get(tuple(row['heroes']))
            if evidence:
                components = dict(evidence['components'], counter=.5)
                row['contextEvidence'] = dict(
                    baseRank=evidence['baseRank'], finalRank=rank, heroes=evidence['heroes'],
                    externalWeight=evidence['externalWeight'], combinedScore=row['rankingScore'],
                    components=components, knownAt='2026-11-02')
                row['scoreParts'] = components
                row['reasons'].append(f"S45重排前第 {evidence['baseRank']}，重排后第 {rank}。"
                                      "使用11月2日收录的英雄三率与时段指标，克制项取中性值。")
                for fact in evidence['heroes']:
                    rates, phases = fact['rates'], fact['phases']
                    if rates:
                        row['reasons'].append(f"{fact['hero']}展示胜率 {rates['winRate']:.1%}，"
                                              f"出场率 {rates['pickRate']:.1%}，禁用率 {rates['banRate']:.1%}。")
                    if phases:
                        row['reasons'].append(f"{fact['hero']}前、中、后期指标为 "
                                              + ' / '.join(f'{value:.4f}' for value in phases) + '。')
        return result

    def match_context(self):
        return dict(super().match_context(), regularScopeComplete=self.regular_scope_complete)

    def ban_policy(self, position):
        result = super().ban_policy(position)
        if result.get('opponentSide') and not self.ban_role_filter:
            result['notice'] = '预测保留当前规则档案下全部合法Ban候选。'
        return result


def page_html():
    page = previous.page_html().decode('utf-8')
    page = page.replace('名单与赛果 · V8.4', '名单与赛果')
    page = previous.previous.replace_once(page, '<button id="openReview">回放与导出</button>',
        '<button id="openReview">回放与导出</button><button id="openProspective">事前预测对照</button>')
    page = page.replace('历史20动作实验：允许Ban对方系列已用英雄', '赛事回放规则档案：允许Ban对方系列已用英雄')
    page = page.replace('<select id="bpRuleProfile">', '<select id="bpRuleProfile">'
        f'<option value="{kpl_2026.PROFILE}">KPL 2026年1月规则 · 常规BP</option>')
    page = page.replace('<option value="v89">', ''.join(
        f'<option value="{arm}">{label}</option>' for arm, label in WORKSPACE_LABELS.items()
    ) + '<option value="v89">')
    return page.replace('</body>', '<script src="bp_prospective.js"></script></body>').encode('utf-8')


def workspace_script():
    script = previous.workspace_script().decode('utf-8')
    script = previous.previous.replace_once(script, 'function over() { return ',
        "function regularScopeComplete() { return state.bo===7 && state.history.length===6 && Object.values(state.teams).every(team=>wins(team)===3); }\n"
        "function endLabel() { return regularScopeComplete()?'常规BP已完成':'系列赛结束'; }\n"
        'function over() { return regularScopeComplete() || ')
    script = script.replace("over()?'系列赛结束'", 'over()?endLabel()')
    script = script.replace("over()?'系列赛已结束，可在设置中开始新系列赛'", "over()?endLabel()+'，可在设置中开始新系列赛'")
    script = script.replace("if(result.seriesOver){$('recommendations').innerHTML='<p>系列赛已结束，可以在“回放与导出”保存记录。</p>';$('adviceSummary').textContent='系列赛结束';}",
        "if(result.seriesOver){$('recommendations').textContent=endLabel()+'，可以在“回放与导出”保存记录。';$('adviceSummary').textContent=endLabel();}")
    script = script.replace("$('recommendations').innerHTML='<p>请按实际比赛结果登记胜方，再开始下一局。</p>';return;}",
        "$('adviceTitle').textContent=over()?endLabel():'本局BP已完成';"
        "$('recommendations').textContent=over()?'可在“回放与导出”保存记录。':'请按实际比赛结果登记胜方，再开始下一局。';return;}")
    script = previous.previous.replace_once(script, 'function invalidateMatchPrediction() {',
        "function invalidateMatchPrediction() {\n $('showMore').hidden=true; expandedRecs=false;")
    script = script.replace("${!current()||i<phase?'done'", "${over()||!current()||i<phase?'done'")
    arms = ','.join(f"'{arm}'" for arm in WORKSPACE_PREDICTORS)
    labels = ','.join(f"{arm}:'{label}'" for arm, label in WORKSPACE_LABELS.items())
    versions = ','.join(f"'{label}'" for label in WORKSPACE_LABELS.values())
    script = script.replace("predictor:'v89',lineupConfirmed", "predictor:'ban_residual',lineupConfirmed")
    script = script.replace("yuanliuPolicy:'same_team_one'});",
                            f"yuanliuPolicy:'legacy',ruleProfile:'{kpl_2026.PROFILE}'}});")
    script = script.replace('const predictorLabel = mode => ({', f'const predictorLabel = mode => ({{{labels},')
    script = script.replace("'v89'].includes", f"'v89',{arms}].includes")
    script = previous.previous.replace_once(script, 'function apiState() {',
        "function matchedPanel(result) {\n"
        " const m=result.metadata;\n"
        " return `<section class=\"behaviour-panel\"><h3>${esc(m.model)}</h3>"
        "<p>历史统计截止 ${esc(m.cutoff)}。当前有 ${result.candidateCount} 个合法候选。</p>"
        "<p>显示前8个完整方案。双选两位同时确认。</p></section>`;\n}\n"
        "function apiState() {")
    script = script.replace(
        "return window.BPV81?.panel(latest)||'';",
        f"return [{arms}].includes(latest.predictor)?matchedPanel(latest):window.BPV81?.panel(latest)||'';")
    script = script.replace(" if(['v8.1','v8.3','v8.4','v8.6','v8.9'].includes(r.modelVersion))",
        f" if([{versions}].includes(r.modelVersion)) "
        "return window.BPV81?.card(r,i,expanded).replace('V8.1 ·',esc(r.modelVersion)+' ·')||'';\n"
        " if(['v8.1','v8.3','v8.4','v8.6','v8.9'].includes(r.modelVersion))")
    script = script.replace("  predictor:state.ranking==='prediction'?", f"""  predictor:$('bpRuleProfile').value==='{kpl_2026.PROFILE}'
   ?(['v84','v89',{arms}].includes(state.predictor)?state.predictor:'ban_residual')
   :state.predictor==='{recent_annual_history.PREDICTOR}'?'ban_residual'
   :state.ranking==='prediction'?""")
    script = script.replace("  yuanliuPolicy:$('yuanliuPolicy').value,ruleProfile:",
        f"  ranking:$('bpRuleProfile').value==='{kpl_2026.PROFILE}'?'prediction':state.ranking,\n"
        "  yuanliuPolicy:$('yuanliuPolicy').value,ruleProfile:")
    script = script.replace("yuanliuPolicy:$('yuanliuPolicy').value,ruleProfile:",
        f"yuanliuPolicy:$('bpRuleProfile').value==='{kpl_2026.PROFILE}'?'legacy':$('yuanliuPolicy').value,ruleProfile:")
    script = script.replace('  invalidateMatchPrediction();Object.assign(state,',
        f"""  if(candidate.ruleProfile==='{kpl_2026.PROFILE}'){{state.ranking='prediction';$('ranking').value='prediction';}}
  invalidateMatchPrediction();Object.assign(state,""")
    script = script.replace("state.yuanliuPolicy==='same_team_one'&&heroes.filter", 
        f"(state.yuanliuPolicy==='same_team_one'||state.ruleProfile==='{kpl_2026.PROFILE}')&&heroes.filter")
    script = script.replace(" if(type==='pick'&&familyOverflow", f""" if(type==='pick' && state.ruleProfile==='{kpl_2026.PROFILE}' && isYuanliu(h)
  && [...picks('blue'),...picks('red'),...used(state.teams[side])].some(isYuanliu))
  return '元流之子已被本局选择或已被本队用过';
 if(type==='pick'&&familyOverflow""")
    script = script.replace(" $('ruleStamp').textContent=state.yuanliuPolicy",
        f" $('ruleStamp').textContent=state.ruleProfile==='{kpl_2026.PROFILE}'?"
        "'KPL 2026年1月规则：Ban按职业，Pick共享身份。':state.yuanliuPolicy")
    script = script.replace(" renderPool(); renderPlayers(); renderMatchWorkflow();", f""" if (state.ruleProfile==='{kpl_2026.PROFILE}') {{
  $('ranking').disabled=true;
  for (const option of $('predictor').options)
   if (!['v84','v89',{arms}].includes(option.value)) option.disabled=true;
 }} else {{
  for (const option of $('predictor').options)
   if (!['v7','v8'].includes(option.value)) option.disabled=option.value==='{recent_annual_history.PREDICTOR}';
 }}
 renderPool(); renderPlayers(); renderMatchWorkflow();""")
    return script.encode('utf-8')


def make_handler(data, *, db_path=None):
    database = db_path if db_path is not None else archive_path(data.root)
    base = previous.make_handler(data, adviser_cls=RegularAdviser)
    lock = Lock()
    register_series = partial(prospective_recent.register_series, adviser_class=RegularAdviser)
    lock_prediction = partial(prospective_recent.lock_prediction, adviser_class=RegularAdviser)
    operations = {'/api/prospective/plan': register_series, '/api/prospective/lock': lock_prediction,
                  '/api/prospective/actual': record_actual, '/api/prospective/close': close_series}

    class Handler(base):
        def do_GET(self):
            route = urlsplit(self.path).path
            if route in ('/', '/kpl_bp_strategy.html'):
                return self.send_asset(page_html(), 'text/html; charset=utf-8')
            if route == '/bp_workspace_v89.js':
                return self.send_asset(workspace_script(), 'application/javascript; charset=utf-8')
            if route in ('/api/prospective/report', '/api/prospective/export'):
                try:
                    with lock:
                        result = report(database, include_records=route.endswith('/export'))
                    return self.reply(result)
                except (OSError, sqlite3.Error):
                    return self.reply({'error': '无法读取本机预测档案'}, 500)
            return super().do_GET()

        def do_POST(self):
            operation = operations.get(urlsplit(self.path).path)
            if operation is None:
                return super().do_POST()
            host = self.headers.get('Host', '')
            if (host.split(':')[0] not in ('127.0.0.1', 'localhost') or
                self.headers.get('Origin') != f'http://{host}' or
                self.headers.get_content_type() != 'application/json'):
                return self.reply({'error': '请通过本机BP页面提交记录'}, 403)
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 150000:
                    raise ValueError('请求大小不合法')
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError('请求必须为对象')
                if operation is lock_prediction and len(payload['state']['history']) >= 6:
                    raise ValueError('本场常规BP已完成')
                with lock:
                    result = operation(data, database, payload)
                return self.reply(result)
            except (ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
                return self.reply({'error': str(error)}, 400)
            except (OSError, sqlite3.Error):
                return self.reply({'error': '无法保存本机预测档案'}, 500)

    return Handler


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--prospective-db', type=Path, help='Optional separate SQLite archive for a new study')
    args = parser.parse_args()
    database = ROOT / args.prospective_db if args.prospective_db is not None else None
    handler = make_handler(previous.Evidence.audited(ROOT), db_path=database)
    with ThreadingHTTPServer(('127.0.0.1', args.port), handler) as server:
        print(f'Local: http://127.0.0.1:{args.port}/kpl_bp_strategy.html', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
