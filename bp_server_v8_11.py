"""Serve the BP workspace with the first-reveal study protocol."""
import argparse
from functools import partial
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from threading import Lock
from urllib.parse import urlsplit

import bp_server_v8_10 as previous
import bp_dashboard_ui
from kpl_bp import prospective_recent, prospective_study
from kpl_bp.prospective_validation import close_series


ROOT = previous.ROOT
RegularAdviser = previous.RegularAdviser


def make_handler(data, *, db_path=None):
    database = db_path if db_path is not None else previous.archive_path(data.root)
    base = previous.make_handler(data, db_path=database)
    lock = Lock()
    prefix = '/api/prospective/'
    operations = {
        'plan': partial(prospective_study.register_series, adviser_class=RegularAdviser),
        'lock': partial(prospective_recent.lock_prediction, adviser_class=RegularAdviser),
        'actual': prospective_study.record_actual,
        'close': close_series,
    }

    class Handler(base):
        def do_GET(self):
            route = urlsplit(self.path).path
            if route in ('/', '/kpl_bp_strategy.html'):
                page = bp_dashboard_ui.apply(previous.page_html(), bp_dashboard_ui.PAGE)
                return self.send_asset(page, 'text/html; charset=utf-8')
            if route == '/bp_workspace_v89.js':
                script = bp_dashboard_ui.apply(previous.workspace_script(), bp_dashboard_ui.WORKSPACE)
                return self.send_asset(script, 'application/javascript; charset=utf-8')
            if route not in (prefix + 'report', prefix + 'export'):
                return super().do_GET()
            try:
                with lock:
                    result = prospective_study.report(database, include_records=route.endswith('/export'))
                return self.reply(result)
            except (OSError, sqlite3.Error):
                return self.reply({'error': '无法读取本机预测档案'}, 500)

        def do_POST(self):
            route = urlsplit(self.path).path
            endpoint = route.removeprefix(prefix)
            if not route.startswith(prefix) or endpoint not in operations:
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
                if endpoint == 'lock' and len(payload['state']['history']) >= 6:
                    raise ValueError('本场常规BP已完成')
                with lock:
                    result = operations[endpoint](data, database, payload)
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
    handler = make_handler(previous.previous.Evidence.audited(ROOT), db_path=database)
    with ThreadingHTTPServer(('127.0.0.1', args.port), handler) as server:
        print(f'Local: http://127.0.0.1:{args.port}/kpl_bp_strategy.html', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
