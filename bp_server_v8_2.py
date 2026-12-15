"""Budgeted AI service adapter. Frozen V8.1 source/assets stay byte-identical."""
from http.server import ThreadingHTTPServer
from urllib.parse import urlsplit
import argparse
import json
import sqlite3
import threading
from bp_server import ROOT, make_handler as base_handler, Evidence, Adviser, STAGES
from kpl_bp.ai_runtime import AIError
from kpl_bp.ai_runtime_v8_2 import BudgetedAI
from kpl_bp.ai_rerank_v8_2 import rerank


def page_html():
    source = (ROOT / 'site/kpl_bp_strategy.html').read_text(encoding='utf-8')
    source = source.replace('src="bp_ai.js"', 'src="bp_ai_v82.js"')
    return source.replace('</head>', '<link rel="stylesheet" href="bp_ai_v82.css"></head>').encode('utf-8')


def make_handler(data, ai=None, adviser_cls=Adviser):
    runtime = ai or BudgetedAI(ROOT)
    slots = threading.BoundedSemaphore(1)
    Base = base_handler(data)

    class Handler(Base):
        def reply(self, obj, status=200):
            if urlsplit(self.path).path == '/api/v8-report' and status == 200:
                # Preserve historical results but distinguish their old AI policy
                # from the newly authorized live execution policy.
                obj = dict(obj, aiPolicyVersion='deepseek-budget-v8.2',
                           notice='成绩来自旧数据开发或检查，非新赛事验证；旧报告中的0调用是当时记录。本轮DeepSeek已获10元累计预算，真实连接与收益另行验收；GPT未接入。')
            return super().reply(obj, status)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == '/api/ai/status':
                try:
                    return self.reply(runtime.status())
                except (AIError, OSError, sqlite3.Error):
                    return self.reply(dict(error='预算账本或配置不可用，付费调用已停止。'), 503)
            if path in ('/', '/kpl_bp_strategy.html'):
                body = page_html()
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            return super().do_GET()

        def do_POST(self):
            route = urlsplit(self.path).path
            if not route.startswith('/api/ai/'):
                return super().do_POST()
            if (self.headers.get('Origin') != f"http://{self.headers.get('Host')}" or
                    self.headers.get('Host', '').split(':')[0] not in ('127.0.0.1', 'localhost') or
                    self.headers.get_content_type() != 'application/json'):
                return self.reply(dict(error='AI接口仅接受本机同源JSON请求。'), 403)
            if route not in ('/api/ai/settings', '/api/ai/probe', '/api/ai/explain', '/api/ai/rerank'):
                return self.reply(dict(error='接口不存在'), 404)
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 150000:
                    raise AIError('请求大小不合法。')
                request = json.loads(self.rfile.read(length))
                if not isinstance(request, dict):
                    raise AIError('请求必须为对象。')
                if route == '/api/ai/settings':
                    return self.reply(runtime.configure(request))
                if route == '/api/ai/probe':
                    return self.reply(runtime.probe())
                fingerprint = request.pop('recommendationFingerprint', None)
                expected = request.pop('candidateHeroes', None)
                request['limit'] = 8
                with slots:
                    adviser = adviser_cls(data, request)
                    rec = adviser.recommend(explain=False)
                    if (fingerprint != rec['metadata']['modelFingerprint'] or
                            expected != [x['heroes'] for x in rec['recommendations'][:8]]):
                        raise AIError('阶段或候选版本已变化，请刷新预测后再调用AI。')
                    if route == '/api/ai/explain':
                        return self.reply(dict(runtime.explain(rec), stage=rec['stage']))
                    if not adviser.v8_active:
                        raise AIError('联合重排需要V8.1完整动作候选；请在“分析与评测”中把模型切换为V8.1。')
                    if rec.get('completed') or not rec.get('recommendations'):
                        raise AIError('当前阶段已完成或无合法候选，不调用AI。')
                    p = adviser.position
                    b = adviser.v8_builder(p)
                    records = []
                    for hs, _, _ in adviser.v8_ranked(p)[:32]:
                        records.append(dict(heroes=list(hs), reasons=adviser.reasons(b, hs),
                                            assignment=b.assignment(b.own+hs) if b.typ == 'pick' else {}))
                    kind = 'ban' if STAGES[p.stage][1] == 'ban' else 'double' if STAGES[p.stage][2] == 2 else 'single'
                    context = adviser.ai_context() if hasattr(adviser, 'ai_context') else request
                    result = rerank(runtime, context, p.stage, kind, records, fingerprint)
                return self.reply(dict(result, stage=rec['stage']))
            except AIError as exc:
                return self.reply(dict(error=str(exc)), 400)
            except (ValueError, TypeError, KeyError, IndexError):
                return self.reply(dict(error='请求或AI数据格式无效，保留原预测。'), 400)
            except (OSError, sqlite3.Error):
                return self.reply(dict(error='本机账本或加密配置无法读取，已停止调用。'), 503)

    return Handler


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    evidence = Evidence.audited(ROOT)
    server = ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(evidence))
    print(f'Local: http://127.0.0.1:{args.port}/kpl_bp_strategy.html', flush=True)
    print('DeepSeek only; cumulative CNY10 upper budget; manual calls; GPT disabled.', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
