"""Opt-in DeepSeek adapter; never modifies the frozen V8.1 release."""
import hashlib
import json
import socket
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request
from .ai_budget_v8_2 import Budget
from .ai_runtime import AIRuntime, AIError, ENDPOINT

VERSION = 'deepseek-budget-v8.2'


class BudgetedAI(AIRuntime):
    def __init__(self, root):
        super().__init__(root)
        # Deliberately ignores old credentials, including the old environment key.
        self.folder = self.root / '.local' / 'ai_v82'
        self.budget = Budget(root)

    def key(self):
        from .ai_runtime import dpapi
        path = self.folder / 'deepseek.dpapi'
        if not path.exists():
            raise AIError('请先撤销聊天中暴露的密钥，在本地密码框保存一枚新密钥。')
        try:
            return dpapi(path.read_bytes(), decrypt=True).decode('utf-8')
        except (OSError, UnicodeError):
            raise AIError('本机加密密钥无法读取，请重新保存。') from None

    def model(self):
        return 'deepseek-flash'

    def configure(self, request):
        from .ai_runtime import dpapi
        if set(request) - {'model', 'apiKey'} or request.get('model', 'deepseek-flash') != 'deepseek-flash':
            raise AIError('10元试验仅接入DeepSeek Flash，不接GPT或Pro。')
        key = request.get('apiKey', '')
        if not isinstance(key, str):
            raise AIError('密钥格式错误。')
        key = key.strip()
        if key and (not key.startswith('sk-') or not 12 <= len(key) <= 256 or any(c.isspace() for c in key)):
            raise AIError('请填写完整的新密钥。')
        if key:
            encrypted = dpapi(key.encode())
            with self.lock:
                self.folder.mkdir(parents=True, exist_ok=True)
                temporary = self.folder / 'deepseek.dpapi.tmp'
                temporary.write_bytes(encrypted)
                temporary.replace(self.folder / 'deepseek.dpapi')
        return self.status()

    def paid_calls_allowed(self):
        try:
            self.budget.policy()
            return self.budget.status()['remainingCny'] >= self.budget.estimate(1048576, 1800) / 1e6
        except (AIError, OSError):
            return False

    def status(self):
        budget = self.budget.status()
        issue = None
        try:
            policy = self.budget.policy()
            price = policy['price_snapshot']
        except AIError as exc:
            issue, price = str(exc), None
        return dict(provider='deepseek', model=self.model(), models=[self.model()],
                    configured=(self.folder / 'deepseek.dpapi').exists(), credentialSource='local_encrypted',
                    version=VERSION, capabilities=['evidence_curation', 'joint_action_rerank'],
                    maxOutputTokens=1800, automaticCalls=False, gptEnabled=False,
                    paidCallsAllowed=not issue and budget['remainingCny'] >= self.budget.estimate(1048576, 1800) / 1e6,
                    budget=budget, price=price, blockedReason=issue)

    def call(self, model, messages, max_tokens):
        # Validate/build locally, read credential, then durably reserve BEFORE I/O.
        key = self.key()
        payload = dict(model=model, messages=messages, stream=False, temperature=0,
                       thinking={'type': 'disabled'}, max_tokens=max_tokens,
                       response_format={'type': 'json_object'})
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        if len(body) > 60000:
            raise AIError('本次证据超过60000字节，未调用API。')
        request = Request(ENDPOINT, data=body, headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key})
        cid = self.budget.reserve(model, max_tokens)
        try:
            with self.opener.open(request, timeout=25) as response:
                raw = response.read(200001)
            if len(raw) > 200000:
                raise AIError('AI响应超限，结果未采用；未知扣费额度保留。')
            result = json.loads(raw)
            returned_model = result.get('model')
            if returned_model not in ('deepseek-flash', 'DeepSeek-V4.1-Flash-1017'):
                raise AIError('AI返回模型与核验价格不符，结果未采用；预留额度保留。')
            # Account for valid usage even if the result is truncated or invalid JSON.
            usage = self.budget.settle(cid, result.get('usage'), max_tokens)
            choice = result['choices'][0]
            if choice.get('finish_reason') != 'stop':
                raise AIError('AI响应未完整结束，结果未采用；已计入用量，不自动重试。')
            content = json.loads(choice['message']['content'])
            return content, usage, returned_model
        except AIError:
            raise
        except HTTPError as exc:
            labels = {401: '密钥无效或已撤销', 402: 'DeepSeek账户余额不足', 429: '接口频率受限'}
            raise AIError(labels.get(exc.code, f'DeepSeek接口HTTP {exc.code}') + '；不自动重试，未知扣费额度保留。') from None
        except (URLError, TimeoutError, socket.timeout, OSError):
            raise AIError('DeepSeek连接失败或超时；不自动重试，未知扣费额度保留。') from None
        except (ValueError, TypeError, KeyError, IndexError):
            raise AIError('AI返回不完整，本次不采用；已知用量照常记账，未知扣费额度保留。') from None
        finally:
            self.budget.hold_unknown(cid)

    def run(self, kind, model, messages, digest, validator, max_tokens=1800):
        # Disk cache survives refresh/restart. Price expiry does not forbid reading cache.
        cache_key = hashlib.sha256(json.dumps([VERSION, kind, model, messages, digest, max_tokens],
                                              ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        cached = self.budget.cached(cache_key)
        if cached:
            return dict(cached, cached=True, budget=self.budget.status(), newCall=False)
        result = super().run(kind, model, messages, digest, validator, max_tokens)
        result.update(version=VERSION, cached=False, newCall=True)
        self.budget.save_cache(cache_key, result)
        return dict(result, budget=self.budget.status())

    def audit(self, kind, model, digest, usage, ok):
        self.folder.mkdir(parents=True, exist_ok=True)
        row = dict(time=datetime.now(timezone.utc).isoformat(), kind=kind, provider='deepseek',
                   model=model, contextFingerprint=digest, usage=usage, success=ok, version=VERSION)
        with (self.folder / 'calls.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + '\n')
