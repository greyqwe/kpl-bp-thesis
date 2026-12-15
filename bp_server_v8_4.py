"""Explicit match setup/result workflow on the existing predictor and CNY10 ledger."""
from datetime import datetime, timezone, timedelta
from http.server import ThreadingHTTPServer
from urllib.parse import urlsplit
import argparse
import json
from functools import lru_cache

from bp_server_v8_3 import ROOT, make_handler as previous_handler, page_html as previous_page, workspace_script as previous_script
from kpl_bp.match_context_v8_4 import Evidence, Adviser, roster_options, finish_game
from kpl_bp.live_recommender import ROLES, STAGES


def replace_once(source, old, new):
    if source.count(old) != 1:raise ValueError('V8.4界面适配点变化，请检查：'+old[:90])
    return source.replace(old,new,1)


def page_html():
    page=previous_page().decode('utf-8')
    page=replace_once(page,'src="bp_workspace_v83.js"','src="bp_workspace_v84.js"')
    page=replace_once(page,'src="bp_ai_v82.js"','src="bp_ai_v84.js"')
    page=replace_once(page,'<option value="v83">','<option value="v84">V8.4 本场名单与赛果</option><option value="v83">')
    page=page.replace('目录 V6 · 排序 V5','名单与赛果 · V8.4').replace('>对局设置</button>','>战队与首发</button>')
    strip='''<section class="match-strip" aria-label="本场比赛信息"><span id="matchProgress" class="match-state"></span><div><strong id="matchSummary"></strong><small id="matchLineupNote"></small></div><div id="matchHistory" class="match-results"></div></section>'''
    page=replace_once(page,'  <section class="main">',strip+'\n  <section class="main">')
    page=replace_once(page,'<h2>系列赛与上场名单</h2><p>默认名单来自最后出场记录，不保证是当前首发，请按实际比赛修改。</p>',
        '<h2>先选战队，再确认五个位置</h2><div class="setup-heading"><span>1 战队与首发</span><span>2 完成本局BP</span><span>3 登记实际胜方</span></div><p id="setupMessage"></p><p id="setupError" role="alert"></p>')
    page=replace_once(page,'<button class="primary">保存设置</button>','<button class="primary" id="saveMatch">确认名单，开始BP</button>')
    page=replace_once(page,'  <p class="notice">常规局：',
        '<p class="data-note">确认后，预测用途使用V8.4读取本场名单和赛果；排序参数沿用V8.3。换人只能在下一局BP开始前进行。</p>\n  <p class="notice">常规局：')
    start=page.index('  <div class="setup-options">')
    end=page.index('  <div class="setup-teams">',start)
    options=page[start:end]
    bo_start=options.index('<label>赛制 ')
    bo_end=options.index('</label>',bo_start)+len('</label>')
    bo_control=options[bo_start:bo_end]
    advanced='<details class="match-advanced"><summary>BP规则与特殊职业设置</summary>'+options.replace(bo_control,'')+'</details>'
    page=page[:start]+'<div class="setup-options">'+bo_control+'</div>\n'+page[end:]
    page=replace_once(page,'<p class="data-note">确认后，',advanced+'<p class="data-note">确认后，')
    page=page.replace('</head>','<link rel="stylesheet" href="bp_match_v84.css"></head>')
    return page.replace('</body>','<script>wireMatchUI();</script></body>').encode('utf-8')


def workspace_script():
    s=previous_script().decode('utf-8')
    s=replace_once(s,"predictor:'learned',predictionUiVersion:6","predictor:'v84',lineupConfirmed:false,matchUiVersion:84,predictionUiVersion:6")
    s=replace_once(s,"v83:'V8.3 滚动历史候选'","v84:'V8.4 本场名单与赛果',v83:'V8.3 滚动历史候选'")
    s=s.replace("['v7','v8','v83']","['v7','v8','v83','v84']").replace("['v8','v83']","['v8','v83','v84']").replace("['v8.1','v8.3']","['v8.1','v8.3','v8.4']")
    s=replace_once(s,'return {bo,teams,rosters,actions,history,ranking,predictor:',
                   'return {bo,teams,rosters,actions,history,ranking,lineupConfirmed:!!state.lineupConfirmed,matchUiVersion:84,predictor:')
    s=replace_once(s," if(!current() || over()) return '本局或系列赛已完成';", " if(!matchReady()) return '请先确认本场名单';\n if(!current() || over()) return '本局或系列赛已完成';")
    s=replace_once(s," $('winner').innerHTML=Object.values(state.teams).map(t=>`<option>${esc(t)}</option>`).join('');",'')
    s=replace_once(s,' renderPool(); renderPlayers();',' renderPool(); renderPlayers(); renderMatchWorkflow();')
    s=replace_once(s," if(busy)return;\n window.BPAI?.invalidate();", " if(busy)return;\n if(!matchReady()){invalidateMatchPrediction();$('adviceSummary').textContent='等待确认上场名单';$('recommendations').innerHTML='<p>先确认双方战队和五个位置，再生成本场Top8。</p>';return;}\n if(!current()||over()){invalidateMatchPrediction();$('adviceSummary').textContent=over()?'系列赛结束':'本局BP完成';$('recommendations').innerHTML='<p>请按实际比赛结果登记胜方，再开始下一局。</p>';return;}\n window.BPAI?.invalidate();")
    start=s.index('function fillRosters(');end=s.index("$('tabs').addEventListener",start)
    s=s[:start]+'function fillRosters(side,team,saved){fillMatchRosters(side,team,saved);}\nfunction openSetup(){openMatchSetup();}\n'+s[end:]
    lines=s.splitlines()
    for i,line in enumerate(lines):
        if line.startswith("$('next').addEventListener"):lines[i]="$('next').addEventListener('click',recordMatchResult);"
        if line.startswith("$('setupForm').onsubmit="):lines[i]="$('setupForm').onsubmit=submitMatchSetup;"
    s='\n'.join(lines)
    s=replace_once(s,'render();await analyse();if(!saved)openSetup();','render();await analyse();if(!matchReady()&&!over())openSetup();')
    # Keep saved predictions/models. Only the explicit lineup confirmation selects V8.4.
    s=replace_once(s,"$('predictor').value='learned';save();$('setup').close();", "$('predictor').value=state.predictor;save();$('setup').close();")
    return ((ROOT/'site/bp_match_v84.js').read_text(encoding='utf-8')+'\n'+s).encode('utf-8')


def ai_script():
    source=(ROOT/'site/bp_ai_v82.js').read_text(encoding='utf-8')
    return source.replace("['v8','v83']","['v8','v83','v84']").replace('V8.1或V8.3','V8.1、V8.3或V8.4').encode('utf-8')


def make_handler(data,ai=None,adviser_cls=Adviser):
    Base=previous_handler(data,ai,adviser_cls=adviser_cls)
    @lru_cache(maxsize=3)
    def options(day):return roster_options(ROOT,day)
    class Handler(Base):
        def do_GET(self):
            path=urlsplit(self.path).path
            if path in ('/','/kpl_bp_strategy.html'):return self.send_asset(page_html(),'text/html; charset=utf-8')
            if path=='/bp_workspace_v84.js':return self.send_asset(workspace_script(),'application/javascript; charset=utf-8')
            if path=='/bp_ai_v84.js':return self.send_asset(ai_script(),'application/javascript; charset=utf-8')
            if path=='/api/bootstrap':
                day=datetime.now(timezone(timedelta(hours=8))).date().isoformat()
                o=options(day)
                return self.reply(dict(heroes=[data.catalog.describe(h) for h in data.names],
                    teams=o['teams'],rosters=o['rosters'],rosterOptions=o['rosterOptions'],
                    rosterSource={k:o[k] for k in ('asOf','cutoff','notice')},roles=ROLES,stages=STAGES,
                    metadata=data.metadata(),workflowVersion=84))
            return super().do_GET()

        def do_POST(self):
            route=urlsplit(self.path).path
            if route not in ('/api/match/setup','/api/match/result'):return super().do_POST()
            if (self.headers.get('Origin')!=f"http://{self.headers.get('Host')}" or
                self.headers.get('Host','').split(':')[0] not in ('127.0.0.1','localhost') or
                self.headers.get_content_type()!='application/json'):
                return self.reply(dict(error='请通过本机网页提交比赛设置与赛果'),403)
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=150000:raise ValueError('请求大小不合法')
                request=json.loads(self.rfile.read(length))
                if not isinstance(request,dict):raise ValueError('比赛设置必须为对象')
                request['matchUiVersion']=84
                if route=='/api/match/result':result=finish_game(data,request,adviser_cls=adviser_cls)
                else:result=dict(matchContext=adviser_cls(data,request).match_context())
                return self.reply(result)
            except (ValueError,TypeError,KeyError,IndexError) as error:
                return self.reply(dict(error=str(error)),400)
    return Handler


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8765);args=parser.parse_args()
    server=ThreadingHTTPServer(('127.0.0.1',args.port),make_handler(Evidence.audited(ROOT)))
    print(f'Local: http://127.0.0.1:{args.port}/kpl_bp_strategy.html',flush=True)
    print('V8.4 confirmed lineups/results; Top8 complete actions; existing CNY10 manual AI budget.',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:server.server_close()
