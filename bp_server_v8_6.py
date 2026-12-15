"""Public player evidence UI, optional tested ranking, unchanged manual CNY10 cap."""
import argparse
import json
import sqlite3
import threading
from http.server import ThreadingHTTPServer
from urllib.parse import urlsplit

from bp_server_v8_4 import ROOT, make_handler as match_handler, page_html as match_page
from bp_server_v8_4 import workspace_script as match_script, ai_script as match_ai, replace_once
from kpl_bp.strategy_v8_8 import Evidence, Adviser
from kpl_bp.season_evidence_v8_8 import SeasonEvidence
from kpl_bp.ai_runtime_v8_2 import BudgetedAI
from kpl_bp.ai_runtime import AIError
from kpl_bp.ai_top8_v8_5 import select
from kpl_bp.live_recommender import STAGES


def page_html():
    page=match_page().decode('utf-8')
    page=replace_once(page,'src="bp_workspace_v84.js"','src="bp_workspace_v86.js"')
    page=replace_once(page,'src="bp_ai_v84.js"','src="bp_ai_v86.js"')
    page=replace_once(page,'<option value="v83">','<option value="v86">V8.6 选手历史实验（非默认）</option><option value="v83">')
    page=replace_once(page,'<button id="openCatalog">','<button id="openSeasonEvidence">赛季依据</button><button id="openCatalog">')
    page=page.replace('</head>','<link rel="stylesheet" href="bp_season_v88.css"></head>')
    return page.replace('</body>','<script src="bp_player_v86.js"></script><script src="bp_season_v88.js"></script></body>').encode('utf-8')


def workspace_script():
    source=match_script().decode('utf-8')
    source=replace_once(source,"v84:'V8.4 本场名单与赛果'","v86:'V8.6 选手历史实验',v84:'V8.4 本场名单与赛果'")
    for old,new in [("['v7','v8','v83','v84']","['v7','v8','v83','v84','v86']"),
                    ("['v8','v83','v84']","['v8','v83','v84','v86']"),
                    ("['v8.1','v8.3','v8.4']","['v8.1','v8.3','v8.4','v8.6']")]:source=source.replace(old,new)
    source=replace_once(source,"predictor:state.ranking==='prediction'?'v84':state.predictor",
        "predictor:state.ranking==='prediction'?(state.predictor==='v86'?'v86':'v84'):state.predictor")
    source=replace_once(source,"predictionReportData.version==='kpl-rolling-history-v8.3'?",
        "predictionReportData.version==='kpl-player-history-v8.6'?'kpl-player-history-v8_6.json':predictionReportData.version==='kpl-rolling-history-v8.3'?")
    return source.encode('utf-8')


def ai_script():
    source=match_ai().decode('utf-8')
    source=source.replace("['v8','v83','v84']","['v8','v83','v84','v86']").replace('V8.1、V8.3或V8.4','V8.1、V8.3、V8.4或V8.6')
    source=replace_once(source,'`/api/ai/${kind}`',"(kind==='rerank'?'/api/ai/player-rerank':`/api/ai/${kind}`)")
    source=source.replace('DeepSeek是否提升命中率尚未验证。','旧开发对照未显示整体收益，保留为手动实验。')
    return source.encode('utf-8')


def ai_result(runtime, adviser, recommendation, fingerprint):
    if not adviser.v8_active or recommendation.get('completed'):raise AIError('当前没有可重排的完整动作')
    p=adviser.position;b=adviser.v8_builder(p)
    records=[dict(heroes=list(hs),reasons=adviser.reasons(b,hs),
                  assignment=b.assignment(b.own+hs) if b.typ=='pick' else {})
             for hs,_,_ in adviser.v8_ranked(p)[:32]]
    kind='ban' if STAGES[p.stage][1]=='ban' else 'double' if STAGES[p.stage][2]==2 else 'single'
    output=select(runtime,adviser.ai_context(),p.stage,kind,records,fingerprint)
    candidates=[tuple(sorted(r['heroes'])) for r in records]
    selected=[tuple(sorted(hs)) for hs in output['aiOnly']]
    completed=selected+[hs for hs in candidates if hs not in selected]
    recs=[dict(records[candidates.index(tuple(sorted(hs)))],baseRank=candidates.index(tuple(sorted(hs)))+1,
               aiRank=completed.index(tuple(sorted(hs)))+1) for hs in output['hybrid']]
    return dict(output,recommendations=recs,weight=.25,parentModelFingerprint=fingerprint,
        notice='从32组合法完整方案中由DeepSeek选8组，再按预设25%名次融合。只供手动试验，尚无整体提升证据；选手依据来自公开记录。')


def make_handler(data, ai=None, adviser_cls=Adviser):
    runtime=ai or BudgetedAI(ROOT)
    Base=match_handler(data,runtime,adviser_cls=adviser_cls)
    slots=threading.BoundedSemaphore(1)
    class Handler(Base):
        def do_GET(self):
            route=urlsplit(self.path).path
            if route in ('/','/kpl_bp_strategy.html'):return self.send_asset(page_html(),'text/html; charset=utf-8')
            if route=='/bp_workspace_v86.js':return self.send_asset(workspace_script(),'application/javascript; charset=utf-8')
            if route=='/bp_ai_v86.js':return self.send_asset(ai_script(),'application/javascript; charset=utf-8')
            if route=='/api/season-evidence':
                try:return self.reply(SeasonEvidence.load(ROOT,data.names).report())
                except (OSError,ValueError,KeyError,TypeError) as error:return self.reply(dict(error='赛季资料未通过检查：'+str(error)),503)
            if route=='/api/player-history/report':
                result=json.loads((ROOT/'outputs/bp-prediction-v8_6/comparison.json').read_text(encoding='utf-8'))
                folders=sorted((ROOT/'outputs/bp-prediction-v8_6/deepseek').glob('paired-*/summary.json'))
                result['deepseek']=json.loads(folders[-1].read_text(encoding='utf-8')) if folders else None
                retraining=ROOT/'outputs/bp-prediction-v8_7/comparison.json'
                result['retraining']=json.loads(retraining.read_text(encoding='utf-8')) if retraining.exists() else None
                return self.reply(result)
            return super().do_GET()

        def do_POST(self):
            if urlsplit(self.path).path!='/api/ai/player-rerank':return super().do_POST()
            if (self.headers.get('Origin')!=f"http://{self.headers.get('Host')}" or
                    self.headers.get('Host','').split(':')[0] not in ('127.0.0.1','localhost') or
                    self.headers.get_content_type()!='application/json'):
                return self.reply(dict(error='AI接口仅接受本机同源JSON请求'),403)
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=150000:raise AIError('请求大小不合法')
                request=json.loads(self.rfile.read(length))
                if not isinstance(request,dict):raise AIError('请求必须为对象')
                fingerprint=request.pop('recommendationFingerprint',None)
                expected=request.pop('candidateHeroes',None)
                request['limit']=8
                with slots:
                    adviser=adviser_cls(data,request);rec=adviser.recommend(explain=False)
                    if (fingerprint!=rec['metadata']['modelFingerprint'] or
                            expected!=[r['heroes'] for r in rec.get('recommendations',[])[:8]]):
                        raise AIError('阶段或候选版本已变化，请刷新预测')
                    result=ai_result(runtime,adviser,rec,fingerprint)
                return self.reply(dict(result,stage=rec['stage']))
            except (AIError,ValueError,TypeError,KeyError,IndexError) as error:
                return self.reply(dict(error=str(error)),400)
            except (OSError,sqlite3.Error):
                return self.reply(dict(error='预算或本地资料不可用，停止调用'),503)
    return Handler


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8765);args=parser.parse_args()
    server=ThreadingHTTPServer(('127.0.0.1',args.port),make_handler(Evidence.audited(ROOT)))
    print(f'Local: http://127.0.0.1:{args.port}/kpl_bp_strategy.html',flush=True)
    print('2022+ player evidence; original V8.4 default ranking; V8.6 opt-in; manual AI within existing CNY10 ledger.',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:server.server_close()
