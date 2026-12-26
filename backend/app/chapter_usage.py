"""Book-specific model choices and a separate usage ledger for each saved chapter."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from decimal import Decimal
import json
import logging
from pathlib import Path
import re
from uuid import uuid4

from . import writing_store as store

STAGES = ('planning', 'simulation', 'writing', 'review', 'chat', 'branch')


def _amount(value):
    if value is None or value == '':
        return None
    text = str(value)
    if not re.fullmatch(r'[0-9]{1,9}(?:\.[0-9]{1,8})?', text):
        raise ValueError('Invalid price or budget')
    return text


def _model(value):
    if not isinstance(value, str) or len(value) > 160 or not all(c.isprintable() for c in value):
        raise ValueError('Invalid model name')
    return value.strip()


def validate_policy(data):
    if not isinstance(data, dict) or data.keys() - {'default_model', 'currency', 'budget', 'stream_usage', 'stages'}:
        raise ValueError('Invalid pricing policy')
    currency = data.get('currency', 'CNY')
    stream_usage = data.get('stream_usage', False)
    stages = data.get('stages', {})
    if currency not in ('CNY', 'USD') or type(stream_usage) is not bool or not isinstance(stages, dict):
        raise ValueError('Invalid pricing policy')
    options = {}
    for stage, item in stages.items():
        if stage not in STAGES or not isinstance(item, dict) or item.keys() - {'model', 'input', 'output'}:
            raise ValueError('Invalid stage')
        options[stage] = {'model': _model(item.get('model', '')), 'input': _amount(item.get('input')),
                          'output': _amount(item.get('output'))}
    return {'default_model': _model(data.get('default_model', '')), 'currency': currency,
            'budget': _amount(data.get('budget')), 'stream_usage': stream_usage, 'stages': options}


def pricing_path(pid):
    from .models import NovelProjectManager
    return Path(NovelProjectManager._get_state_dir(pid)) / 'model-pricing.json'


def policy_for(pid):
    path = pricing_path(pid)
    data = json.loads(store.read_text(path)) if store.exists(path) else {}
    return validate_policy(data)


def ledger_path(cid):
    from .models import ChapterManager
    return Path(ChapterManager._get_chapter_dir(cid)) / 'usage.json'


def records(cid):
    path = ledger_path(cid)
    return json.loads(store.read_text(path)) if store.exists(path) else []


_active = ContextVar('chapter_usage', default=None)
_stage = ContextVar('model_stage', default=('writing', False))
_log = logging.getLogger('fateloom.usage')


@contextmanager
def track(pid, cid, operation):
    """Bind a price snapshot in the actual worker thread, never across a model request lock."""
    ctx = (pid, cid, operation, policy_for(pid), uuid4().hex) if cid else None
    token = _active.set(ctx)
    try:
        yield
    finally:
        _active.reset(token)


@contextmanager
def stage(name, *, retry=False):
    token = _stage.set((name, retry))
    try:
        yield
    finally:
        _stage.reset(token)


def _save(pid, cid, row):
    from .models import ChapterManager
    path = ledger_path(cid)
    try:
        with store.locked(path):
            chapter = ChapterManager.get_chapter(cid)
            if not chapter or chapter.get('project_id') != pid:
                return
            rows = records(cid)
            for i in range(len(rows) - 1, -1, -1):
                if rows[i]['id'] == row['id']:
                    rows[i] = row
                    break
            else:
                rows.append(row)
            store.atomic_write_json(path, rows)
    except Exception:
        # A metering failure must not discard valid prose or re-submit a paid call.
        _log.warning('Usage record could not be saved for chapter %s', cid)


def _token_count(usage, attr):
    count = usage.get(attr) if isinstance(usage, dict) else getattr(usage, attr, None)
    return count if type(count) is int and count >= 0 else None


def _money(value):
    return format(value.normalize(), 'f')


@contextmanager
def measure(kwargs, stream):
    """Only inspect usage metadata. A pending row also covers an abrupt process exit."""
    active = _active.get()
    if not active:
        yield lambda response: None
        return
    pid, cid, operation, policy, attempt = active
    stage_name, retry = _stage.get()
    rates = policy['stages'].get(stage_name, {})
    model = rates.get('model') or policy['default_model'] or kwargs['model']
    kwargs['model'] = model
    if operation in ('extract', 'rewrite') and 'max_tokens' in kwargs:
        from .config import Config
        # These short, structured outputs may share a token limit with reasoning.
        cap = 12000 if model.lower().startswith('deepseek-') else kwargs['max_tokens']
        kwargs['max_tokens'] = min(Config.LLM_MAX_TOKENS, cap)
    if stream and policy['stream_usage']:
        kwargs['stream_options'] = {'include_usage': True}
    row = dict(id=uuid4().hex, at=datetime.now(timezone.utc).isoformat(), attempt=attempt,
               stage=stage_name, operation=operation, retry=retry, model=model, currency=policy['currency'],
               input_price=rates.get('input'), output_price=rates.get('output'), input=None,
               output=None, cost=None, status='unconfirmed')
    _save(pid, cid, row)

    def observe(response):
        choices = getattr(response, 'choices', None)
        if choices and getattr(choices[0], 'finish_reason', None) == 'length':
            row['status'] = 'truncated'
        usage = getattr(response, 'usage', None)
        if usage is None:
            return
        for field, attr in [('input', 'prompt_tokens'), ('output', 'completion_tokens')]:
            count = _token_count(usage, attr)
            if count is not None:
                row[field] = count

    try:
        yield observe
        if row['status'] == 'unconfirmed':
            row['status'] = 'returned'
    except Exception:
        row['status'] = 'failed'
        raise
    finally:
        if all(row[k] is not None for k in ('input', 'output', 'input_price', 'output_price')):
            amount = row['input'] * Decimal(row['input_price']) + row['output'] * Decimal(row['output_price'])
            row['cost'] = _money(amount / 1_000_000)
        _save(pid, cid, row)


def summary(pid, cid):
    policy = policy_for(pid)
    rows = records(cid)
    subtotals = {}
    for row in rows:
        if row['cost'] is not None:
            currency = row['currency']
            subtotals[currency] = subtotals.get(currency, Decimal(0)) + Decimal(row['cost'])
    budget = policy['budget']
    used = subtotals.get(policy['currency'])
    result = dict(calls=len(rows), rows=rows, budget=budget, currency=policy['currency'],
                  unknown=sum(row['cost'] is None for row in rows),
                  totals={k: _money(v) for k, v in subtotals.items()},
                  over_budget=budget is not None and used is not None and used >= Decimal(budget))
    for field in ('input', 'output'):
        result[field] = sum(row[field] for row in rows) if rows and all(row[field] is not None for row in rows) else None
    return result
