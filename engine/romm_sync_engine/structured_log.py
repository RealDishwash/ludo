"""Machine-readable log lines (JSON, one object per line).

Sits beside the human debug.log rather than replacing it: the backend adds a
second handler with this formatter, so no call site changes and code shared
with romm-retroarch-sync keeps logging exactly as it does.

Each line carries:
  ts, level, msg, thread
  area   the leading "[TAG]" of the message (e.g. "BIOS"), when there is one
  rpc    the RPC method this line was logged under, and `call`, a per-call id,
         when the host wrapped the call in rpc_context()
  exc    the formatted traceback, for logging.exception()
  ...    any fields passed with logging.info(..., extra={...})
"""

from __future__ import annotations

import contextvars
import itertools
import json
import logging
import re
import time
from contextlib import contextmanager

_ctx: contextvars.ContextVar[dict] = contextvars.ContextVar('ludo_log_ctx', default={})
_call_ids = itertools.count(1)
_AREA = re.compile(r'^\[([^\]]{1,40})\]\s*')

# Attributes every LogRecord has; anything else on a record came from extra=.
_STD = set(vars(logging.LogRecord('', 0, '', 0, '', (), None))) | {'message', 'asctime'}


@contextmanager
def rpc_context(method: str):
    """Tag every line logged inside (including awaited coroutines) with the call."""
    token = _ctx.set({'rpc': method, 'call': next(_call_ids)})
    try:
        yield
    finally:
        _ctx.reset(token)


def wrap_rpc(method: str, coro):
    """Run `coro` under rpc_context; for hosts that schedule coroutines."""
    async def _run():
        with rpc_context(method):
            return await coro
    return _run()


class JsonLineFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        msg = record.getMessage()
        out: dict = {
            'ts': round(record.created, 3),
            'time': time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(record.created))
                    + f'.{int(record.msecs):03d}',
            'level': record.levelname,
        }
        m = _AREA.match(msg)
        if m:
            out['area'] = m.group(1)
            msg = msg[m.end():]
        out['msg'] = msg
        if record.name != 'root':
            out['logger'] = record.name
        out['thread'] = record.threadName
        out.update(_ctx.get())
        for k, v in vars(record).items():
            if k not in _STD and k not in out:
                out[k] = v
        if record.exc_info:
            out['exc'] = self.formatException(record.exc_info)
        return json.dumps(out, default=str, ensure_ascii=False)


def tail(path, *, since: float = 0, limit: int = 500, area: str | None = None,
         rpc: str | None = None, level: str | None = None, grep: str | None = None,
         backup=None) -> list[dict]:
    """Newest `limit` matching lines from a JSONL log (and its rotated backup)."""
    levels = ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']
    min_level = levels.index(level.upper()) if level and level.upper() in levels else 0
    rows: list[dict] = []
    for p in [backup, path]:
        if not p:
            continue
        try:
            with open(p, encoding='utf-8', errors='replace') as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if r.get('ts', 0) < since:
                        continue
                    if area and str(r.get('area', '')).lower() != area.lower():
                        continue
                    if rpc and r.get('rpc') != rpc:
                        continue
                    if min_level and r.get('level') in levels and levels.index(r['level']) < min_level:
                        continue
                    if grep and grep.lower() not in json.dumps(r, ensure_ascii=False).lower():
                        continue
                    rows.append(r)
        except FileNotFoundError:
            continue
    return rows[-limit:]
