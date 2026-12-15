"""Durable shared CNY10 cap. Unknown outcomes retain the full reservation.

Reserve the documented *entire model context*, not a guessed text token count.
All amounts are integer micro-CNY. Peak non-cache prices +10% intentionally
overestimate bills. This governs this app, not other clients using the same key.
"""
from contextlib import contextmanager, closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import uuid
from .ai_runtime import AIError

CAP = 10_000_000
BUDGET_ID = 'deepseek-20261024-cny10'


class Budget:
    def __init__(self, root):
        self.root = Path(root)
        self.folder = self.root / '.local' / 'ai_v82'
        self.path = self.folder / 'budget.sqlite3'
        self.marker = self.folder / 'budget.initialized'

    def policy(self):
        try:
            p = json.loads((self.root / 'config/ai_execution_policy_v8_2.json').read_text(encoding='utf-8'))
            s = p['price_snapshot']
            if not (p['budget_id'] == BUDGET_ID and p['spend_limit_cny'] == 10 and
                    p['providers_allowed'] == ['deepseek'] and p['gpt_enabled'] is False and
                    p['paid_calls_enabled'] is True and p['automatic_calls'] is False and
                    p['models_allowed'] == ['deepseek-flash'] and s['currency'] == 'CNY' and
                    s['input_cny_per_million'] == 2 and s['output_cny_per_million'] == 8 and
                    s['context_token_upper_bound'] == 1048576 and s['safety_percent'] == 10 and
                    s['source'] == 'https://api-docs.deepseek.com/zh-cn/quick_start/pricing/'):
                raise ValueError()
            day = datetime.now(timezone.utc).date().isoformat()
            if not s['verified_on'] <= day < s['valid_before'] <= '2026-10-31':
                raise AIError('价格快照已过期或日期不符，已停止付费调用；请先重新核验官方价格。')
            return p
        except AIError:
            raise
        except (OSError, ValueError, TypeError, KeyError):
            raise AIError('预算或价格配置缺失/无效，已停止付费调用。') from None

    @staticmethod
    def estimate(prompt_tokens, output_tokens):
        # 1 token at rate CNY2 / 1M costs 2 micro-CNY, rounded UP.
        return ((prompt_tokens * 2 + output_tokens * 8) * 110 + 99) // 100

    @contextmanager
    def transaction(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        # Separate exclusive marker prevents accidental recreation of a lost DB.
        # A crash during first initialization fails closed; it never resets spend.
        if not self.marker.exists():
            if self.path.exists():
                raise AIError('预算初始化标记缺失，不能自动重建或清零。')
            try:
                fd = os.open(self.marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                raise AIError('预算正在初始化，请稍后重试。') from None
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write(BUDGET_ID)
                f.flush()
                os.fsync(f.fileno())
            with closing(sqlite3.connect(self.path, timeout=10)) as db:
                db.executescript('''
                    CREATE TABLE meta (id TEXT PRIMARY KEY, cap INTEGER NOT NULL);
                    CREATE TABLE calls (id TEXT PRIMARY KEY, reservation INTEGER NOT NULL,
                      charged INTEGER NOT NULL, state TEXT NOT NULL, created TEXT NOT NULL,
                      price_hash TEXT NOT NULL, usage TEXT);
                    CREATE TABLE cache (digest TEXT PRIMARY KEY, response TEXT NOT NULL);
                ''')
                db.execute('INSERT INTO meta VALUES (?, ?)', (BUDGET_ID, CAP))
                db.commit()
        if not self.path.exists():
            raise AIError('预算账本缺失，不能自动重建或清零。请核对备份及厂商账单。')
        db = None
        try:
            db = sqlite3.connect(self.path, timeout=10)
            db.execute('PRAGMA synchronous=FULL')
            db.execute('BEGIN IMMEDIATE')
            if self.marker.read_text(encoding='utf-8') != BUDGET_ID or db.execute('SELECT id,cap FROM meta').fetchall() != [(BUDGET_ID, CAP)]:
                raise AIError('预算账本身份或额度不符，已停止调用。')
            if db.execute('PRAGMA quick_check').fetchone() != ('ok',):
                raise AIError('预算账本损坏，已停止调用。')
            yield db
            db.commit()
        except sqlite3.Error:
            raise AIError('预算账本不可用，已停止调用；不会自动清零。') from None
        finally:
            if db is not None:
                db.close()

    def status(self):
        with self.transaction() as db:
            charged, held, count = db.execute('SELECT COALESCE(SUM(charged),0), COALESCE(SUM(reservation),0), COUNT(*) FROM calls').fetchone()
            unknown = db.execute("SELECT COUNT(*) FROM calls WHERE state='held_unknown'").fetchone()[0]
        return dict(limitCny=10, chargedUpperCny=charged / 1e6, reservedCny=held / 1e6,
                    remainingCny=max(0, CAP - charged - held) / 1e6, attempts=count,
                    unknownAttempts=unknown, accounting='conservative_upper_estimate',
                    notice='按高峰未缓存价加10%保守记账；不是厂商账单。超时额度保留，重启不清零。仅限制本系统的调用。')

    def reserve(self, model, max_tokens):
        p = self.policy()
        if model != 'deepseek-flash' or type(max_tokens) is not int or not 1 <= max_tokens <= 1800:
            raise AIError('本轮只允许Flash，单次输出上限1800 tokens。')
        amount = self.estimate(1048576, max_tokens)
        with self.transaction() as db:
            spent = db.execute('SELECT COALESCE(SUM(charged+reservation),0) FROM calls').fetchone()[0]
            if spent + amount > CAP:
                raise AIError('剩余预算不足以安全预留本次调用，已停止；不会突破10元累计上限。')
            cid = uuid.uuid4().hex
            db.execute('INSERT INTO calls VALUES (?,?,?,?,?,?,?)',
                       (cid, amount, 0, 'inflight', datetime.now(timezone.utc).isoformat(),
                        hashlib.sha256(json.dumps(p, sort_keys=True).encode()).hexdigest(), None))
        return cid

    def settle(self, cid, usage, max_tokens):
        if not isinstance(usage, dict):
            raise AIError('AI未返回可靠用量；预留额度继续保留。')
        names = ('prompt_tokens', 'completion_tokens', 'total_tokens')
        if any(type(usage.get(k)) is not int or usage[k] < 0 for k in names):
            raise AIError('AI用量异常；预留额度继续保留。')
        prompt, output, total = (usage[k] for k in names)
        if prompt > 1048576 or output > max_tokens or total != prompt + output or prompt == 0:
            raise AIError('AI用量超出约定范围；预留额度继续保留。')
        amount = self.estimate(prompt, output)
        clean = {k: usage[k] for k in names}
        with self.transaction() as db:
            row = db.execute('SELECT reservation,state FROM calls WHERE id=?', (cid,)).fetchone()
            if not row or row[1] != 'inflight' or amount > row[0]:
                raise AIError('用量结算与预算预留不一致，已停止。')
            db.execute("UPDATE calls SET charged=?,reservation=0,state='settled',usage=? WHERE id=?",
                       (amount, json.dumps(clean), cid))
        return clean

    def hold_unknown(self, cid):
        with self.transaction() as db:
            db.execute("UPDATE calls SET state='held_unknown' WHERE id=? AND state='inflight'", (cid,))

    def cached(self, digest):
        with self.transaction() as db:
            row = db.execute('SELECT response FROM cache WHERE digest=?', (digest,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_cache(self, digest, response):
        with self.transaction() as db:
            db.execute('INSERT OR IGNORE INTO cache VALUES (?,?)', (digest, json.dumps(response, ensure_ascii=False)))
