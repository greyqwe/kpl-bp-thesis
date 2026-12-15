"""S45 contextual ranking adapter. Existing match workflow and AI ledger retained."""
import argparse
from http.server import ThreadingHTTPServer
from urllib.parse import urlsplit
import bp_server_v8_6 as previous
from kpl_bp.strategy_v8_9 import Evidence, Adviser
from kpl_bp.prediction_context_v8_9 import Context

ROOT=previous.ROOT


def page_html():
    s=previous.page_html().decode('utf-8')
    s=s.replace('bp_workspace_v86.js','bp_workspace_v89.js').replace('bp_ai_v86.js','bp_ai_v89.js')
    s=previous.replace_once(s,'<option value="v84">','<option value="v89">V8.9 S45三率·时段·克制（实验）</option><option value="v84">')
    s=s.replace('确认后，预测用途使用V8.4读取本场名单和赛果；排序参数沿用V8.3。',
        'V8.9在原模型基础上加入S45三率、前中后期曲线及有方向的条件克制。原版V8.4可随时对照；新增排序尚未验证命中率。')
    s=s.replace('未自动接入巅峰盲选。','BO7打到3:3时，结束本场常规BP记录。')
    s=s.replace('</body>','<script src="bp_context_v89.js"></script></body>')
    return s.encode('utf-8')


def workspace_script():
    s=previous.workspace_script().decode('utf-8')
    s=s.replace("v84:'V8.4 本场名单与赛果'","v89:'V8.9 S45资料重排（实验）',v84:'V8.4 本场名单与赛果'")
    s=s.replace("predictor:'v84',lineupConfirmed:false","predictor:'v89',lineupConfirmed:false")
    s=s.replace("'v84','v86']","'v84','v86','v89']").replace("'v8.4','v8.6']","'v8.4','v8.6','v8.9']")
    s=previous.replace_once(s,"(state.predictor==='v86'?'v86':'v84')",
        "(['v84','v86','v89'].includes(state.predictor)?state.predictor:'v89')")
    return s.encode('utf-8')


def ai_script():
    return previous.ai_script().decode('utf-8').replace("'v84','v86']","'v84','v86','v89']").encode('utf-8')


def make_handler(data,ai=None,*,adviser_cls=Adviser):
    Base=previous.make_handler(data,ai,adviser_cls=adviser_cls)
    class Handler(Base):
        def do_GET(self):
            route=urlsplit(self.path).path
            if route in ('/','/kpl_bp_strategy.html'):return self.send_asset(page_html(),'text/html; charset=utf-8')
            if route=='/bp_workspace_v89.js':return self.send_asset(workspace_script(),'application/javascript; charset=utf-8')
            if route=='/bp_ai_v89.js':return self.send_asset(ai_script(),'application/javascript; charset=utf-8')
            if route=='/api/prediction-context':
                try:return self.reply(Context.load(ROOT).report())
                except (OSError,ValueError,KeyError) as error:return self.reply(dict(error=str(error)),503)
            return super().do_GET()
    return Handler


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8765);args=parser.parse_args()
    server=ThreadingHTTPServer(('127.0.0.1',args.port),make_handler(Evidence.audited(ROOT)))
    print(f'Local: http://127.0.0.1:{args.port}/kpl_bp_strategy.html',flush=True)
    print('V8.9 experimental S45 context; no independent accuracy claim; manual AI budget unchanged.',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:server.server_close()
