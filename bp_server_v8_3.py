"""Optional rolling-history endpoint atop the unchanged CNY10 AI ledger."""
from http.server import ThreadingHTTPServer
from urllib.parse import urlsplit
from datetime import datetime, timezone, timedelta
import argparse
import json
import threading
from bp_server_v8_2 import ROOT, make_handler as budget_handler, page_html as budget_page
from kpl_bp.strategy_v8_3 import Evidence, Adviser


def page_html():
    page=budget_page().decode('utf-8')
    page=page.replace('src="bp_workspace.js"','src="bp_workspace_v83.js"')
    page=page.replace('<option value="v8">','<option value="v83">V8.3 滚动历史候选</option><option value="v8">')
    return page.replace('</body>','<script src="bp_v83.js"></script></body>').encode('utf-8')


def workspace_script():
    source=(ROOT/'site/bp_workspace.js').read_text(encoding='utf-8')
    changes={"v8:'V8.1 新版开发候选'":"v83:'V8.3 滚动历史候选',v8:'V8.1 新版开发候选'",
             "['v7','v8'].includes(predictor)":"['v7','v8','v83'].includes(predictor)",
             "['v7','v8'].includes(state.predictor)":"['v7','v8','v83'].includes(state.predictor)",
             "latest.predictor==='v8'":"['v8','v83'].includes(latest.predictor)",
             "r.modelVersion==='v8.1'":"['v8.1','v8.3'].includes(r.modelVersion)",
             "predictionReportData.runs?":"predictionReportData.version==='kpl-rolling-history-v8.3'?'kpl-bp-v8_3-development.json':predictionReportData.runs?"}
    for original,replacement in changes.items():
        if original not in source:raise ValueError('冻结UI适配点已变化，停止而非静默破坏页面。')
        source=source.replace(original,replacement)
    return source.encode('utf-8')


def make_handler(data, ai=None, adviser_cls=Adviser):
    Base=budget_handler(data,ai,adviser_cls=adviser_cls)
    slots=threading.BoundedSemaphore(2)
    class Handler(Base):
        def send_asset(self,body,content_type):
            self.send_response(200);self.send_header('Content-Type',content_type)
            self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)

        def do_GET(self):
            path=urlsplit(self.path).path
            if path in ('/','/kpl_bp_strategy.html'):
                return self.send_asset(page_html(),'text/html; charset=utf-8')
            if path=='/bp_workspace_v83.js':
                return self.send_asset(workspace_script(),'application/javascript; charset=utf-8')
            if path=='/api/v83-report':
                report=json.loads((ROOT/'outputs/bp-prediction-v8_3/comparison.json').read_text(encoding='utf-8'))
                return self.reply(dict(report,available=True))
            return super().do_GET()

        def do_POST(self):
            route=urlsplit(self.path).path
            if route not in ('/api/recommend','/api/validate','/api/forecast'):
                return super().do_POST()
            origin=self.headers.get('Origin')
            if origin and origin!=f"http://{self.headers.get('Host')}":
                return self.reply(dict(error='仅接受本机同源请求'),403)
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=150000:raise ValueError('请求大小不合法')
                request=json.loads(self.rfile.read(length))
                if not isinstance(request,dict):raise ValueError('请求必须为对象')
                request['limit']=8
                with slots:
                    adviser=adviser_cls(data,request)
                    if route=='/api/validate':
                        if adviser.over:raise ValueError('系列赛已结束')
                        p=adviser.apply(adviser.position,tuple(request.get('pending',[])))
                        result=dict(actions=[list(hs) for _,_,hs in p.actions],stage=p.stage,
                                    assignments={s:adviser.assignment(p.picks(s),s) for s in ('blue','red')})
                    elif route=='/api/forecast':result=adviser.forecast()
                    else:result=adviser.recommend()
                return self.reply(result)
            except (ValueError,TypeError,KeyError,IndexError) as exc:
                return self.reply(dict(error=str(exc)),400)
            except OSError:
                return self.reply(dict(error='本机模型/报告文件不可用；不会冒充新模型。'),503)
    return Handler


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8765);args=parser.parse_args()
    server=ThreadingHTTPServer(('127.0.0.1',args.port),make_handler(Evidence.audited(ROOT)))
    print(f'Local: http://127.0.0.1:{args.port}/kpl_bp_strategy.html',flush=True)
    print('V8.3 optional prior-day statistics; same CNY10 ledger; no automatic paid calls.',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:server.server_close()
