"""Local BP app. V5 uses stdlib; optional V7 runs in .venv-v7 with CatBoost."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
import argparse
import hashlib
import json
import sys
import threading

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "outputs/kpl-bp-system/src"))
from kpl_bp.strategy_v8_1 import Evidence, Adviser, STAGES, ROLES
from kpl_bp.ai_runtime import AIRuntime, AIError


def make_handler(data):
    slots = threading.BoundedSemaphore(2)
    ai = AIRuntime(ROOT)

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(ROOT / "site"), **kwargs)

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            super().end_headers()

        def reply(self, obj, status=200):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == '/api/v8-report':
                folder=ROOT/'outputs/bp-prediction-v8_1'
                runs=[]
                for f in sorted((folder/'runs').glob('*/summary.json')):
                    report=json.loads(f.read_text(encoding='utf-8'))
                    runs.append(dict(name=f.parent.name,metrics=report['metrics'],configuration=report['configuration']))
                def optional(name):
                    f=folder/name
                    return json.loads(f.read_text(encoding='utf-8')) if f.exists() else None
                return self.reply(dict(available=bool(runs),runs=runs,selected=optional('selection.json'),
                                       calibration=optional('calibration/report.json'),
                                       ai=optional('deepseek/status.json'),independentTest=False,
                                       notice='所有成绩来自旧数据开发或置信度检查；没有导入封存新赛事。DeepSeek本轮付费调用暂停，GPT未接入。'))
            if path == '/api/ai/status':
                try:return self.reply(ai.status())
                except AIError as exc:return self.reply(dict(error=str(exc)), 400)
            if path == "/api/v7-report":
                report_path=ROOT/'outputs/bp-prediction-v7-development/results.json'
                if not report_path.exists():return self.reply(dict(available=False,reason='V7开发实验尚未完成'))
                report=json.loads(report_path.read_text(encoding='utf-8'))
                status=data.v7_status
                if not status.get('ready') or report.get('modelFingerprint')!=status.get('modelFingerprint'):
                    return self.reply(dict(available=False,reason='V7开发结果与运行模型不一致'))
                return self.reply(dict(report,available=True,referenceOnly=True))
            if path == "/api/prediction-report":
                report_path=ROOT/'outputs/bp-prediction-v5/results.json'
                if not report_path.exists():
                    return self.reply(dict(available=False,reason='请先运行 scripts/evaluate_prediction_v5.py 生成历史对照'))
                report=json.loads(report_path.read_text(encoding='utf-8'))
                model=data.v5_model or {}
                matches=report.get('fit',{}).get('fingerprint')==model.get('fit',{}).get('fingerprint') and model.get('fit',{}).get('identity',{}).get('implementation')==data.v5_code_fingerprint
                if not matches:
                    return self.reply(dict(available=False,reason='历史评测与当前模型版本不匹配，请重新核验'))
                workspace=None
                workspace_path=ROOT/'outputs/bp-workspace-v6-verified/results.json'
                if workspace_path.exists():
                    candidate=json.loads(workspace_path.read_text(encoding='utf-8'))
                    valid=candidate.get('fitFingerprint')==model.get('fit',{}).get('fingerprint') and all(
                        (ROOT/item['path']).resolve().is_relative_to(ROOT) and hashlib.sha256((ROOT/item['path']).read_bytes()).hexdigest()==item['sha256']
                        for item in candidate.get('files',[])) and bool(candidate.get('files'))
                    if valid:workspace=candidate
                return self.reply(dict(available=True,version=report['version'],fingerprint=report['fingerprint'],
                    trainGames=report['trainGames'],trainThrough=report['trainThrough'],onlineGames=len(data.latest),
                    states=report['states'],series=report['series'],metrics=report['metrics'],
                    activeMethod=report['activeMethod'],activeLabel=report['activeLabel'],
                    stageMetrics=report['stageMetrics'],selected=report['selected'],
                    paired_top1_delta_cluster_95=report['paired_top1_delta_cluster_95'],
                    referenceOnly=True,runtimeVersion=data.metadata()['model'],runtimeCatalog=len(data.names),
                    referenceNotice='此表为冻结V5的132项历史目录评测，仅作参照。V6目录/本地规则的同一历史集回归另列；新增Ban分路筛选尚未单独评测，旧成绩不代表当前筛选后的准确率。',
                    workspaceRegression=workspace,
                    evaluationScope=report['evaluationScope'],definition=report['definition'],goal=report['goal']))
            if path == "/api/bootstrap":
                return self.reply(dict(heroes=[data.catalog.describe(h) for h in data.names],
                                       teams=sorted(data.rosters), rosters=data.rosters, roles=ROLES,
                                       stages=STAGES, metadata=data.metadata()))
            if path == "/":
                self.path = "/kpl_bp_strategy.html"
            # Do not expose source, data directories, directory listings or symlinks.
            target = Path(self.translate_path(self.path)).resolve()
            if not target.is_relative_to((ROOT / "site").resolve()) or target.is_dir():
                return self.send_error(404)
            return super().do_GET()

        def do_POST(self):
            route = urlsplit(self.path).path
            ai_route = route in ('/api/ai/settings', '/api/ai/probe', '/api/ai/explain')
            if route not in ("/api/recommend", "/api/validate", "/api/forecast") and not ai_route:
                return self.reply({"error": "接口不存在"}, 404)
            origin = self.headers.get("Origin")
            if origin and origin != f"http://{self.headers.get('Host')}":
                return self.reply({"error": "仅接受本地同源页面请求"}, 403)
            if ai_route and (origin != f"http://{self.headers.get('Host')}" or
                             self.headers.get('Host', '').split(':')[0] not in ('127.0.0.1', 'localhost') or
                             self.headers.get_content_type() != 'application/json'):
                return self.reply(dict(error='AI设置与调用只接受本机页面的JSON请求。'), 403)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 150000:
                    raise ValueError("请求大小不合法")
                request = json.loads(self.rfile.read(length))
                if not isinstance(request, dict):
                    raise ValueError("请求必须为对象")
                if route in ('/api/recommend','/api/ai/explain'):
                    request['limit']=8
                if ai_route:
                    if route == '/api/ai/settings':return self.reply(ai.configure(request))
                    if route == '/api/ai/probe':return self.reply(ai.probe())
                    fingerprint = request.pop('recommendationFingerprint', None)
                    expected = request.pop('candidateHeroes', None)
                    with slots:
                        rec = Adviser(data, request).recommend(explain=False)
                    if fingerprint != rec['metadata']['modelFingerprint']:
                        raise AIError('推荐版本已变化，请先刷新BP建议再生成AI依据。')
                    if expected != [x['heroes'] for x in rec['recommendations'][:8]]:
                        raise AIError('当前候选已变化，请刷新建议后重新生成AI依据。')
                    return self.reply(dict(ai.explain(rec), stage=rec['stage']))
                with slots:
                    adviser = Adviser(data, request)
                    if urlsplit(self.path).path == "/api/validate":
                        if adviser.over:
                            raise ValueError("系列赛已结束，请开始新系列赛")
                        p = adviser.apply(adviser.position, tuple(request.get("pending", [])))
                        result = dict(actions=[list(hs) for _, _, hs in p.actions], stage=p.stage,
                                      assignments={s: adviser.assignment(p.picks(s), s) for s in ("blue", "red")})
                    elif urlsplit(self.path).path == "/api/forecast":
                        result = adviser.forecast()
                    else:
                        result = adviser.recommend()
                return self.reply(result)
            except (ValueError, TypeError, KeyError, IndexError) as e:
                return self.reply({"error": str(e)}, 400)
            except OSError:
                return self.reply(dict(error='本机配置或日志无法保存，请检查项目目录权限。'), 500)

    return Handler


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    evidence = Evidence.audited(ROOT)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(evidence))
    print(f"Local: http://127.0.0.1:{args.port}/kpl_bp_strategy.html", flush=True)
    print(f"Evidence: {evidence.cutoff}; {len(evidence.latest)} season games", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
