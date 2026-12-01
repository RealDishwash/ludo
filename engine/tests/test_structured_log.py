#!/usr/bin/env python3
"""structured_log: the JSON twin of debug.log that scripts read.

What has to hold: the "[TAG]" prefix becomes `area`, lines logged inside an
RPC (including from a worker thread it hands off to with copy_context) name
that RPC, extra= fields come through, and tail() filters the way ludo-ctl
asks it to, across the rotated backup.
"""
import asyncio
import contextvars
import json
import logging
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import structured_log as slog

FAILURES = []


def check(label, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {label}: got={got!r} want={want!r}")
    if not ok:
        FAILURES.append(label)


tmp = Path(tempfile.mkdtemp())
path = tmp / 'debug.jsonl'
log = logging.getLogger('slog-test')
log.propagate = False
log.setLevel(logging.DEBUG)
h = logging.FileHandler(path, encoding='utf-8')
h.setFormatter(slog.JsonLineFormatter())
log.addHandler(h)

log.info('[BIOS] scan complete: %d/%d', 2, 2)
log.debug('no tag here', extra={'rom_id': 42})


async def an_rpc():
    log.warning('[SYNC] inside the call')
    def worker():
        log.info('from the worker')
    t = threading.Thread(target=contextvars.copy_context().run, args=(worker,))
    t.start()
    t.join()


asyncio.run(slog.wrap_rpc('sync_now', an_rpc()))
try:
    raise ValueError('boom')
except ValueError:
    log.exception('[SYNC] failed')
h.flush()

rows = [json.loads(line) for line in path.read_text().splitlines()]
check('one object per line', len(rows), 5)
check('area taken from the prefix', rows[0].get('area'), 'BIOS')
check('prefix stripped from msg', rows[0]['msg'], 'scan complete: 2/2')
check('no area without a tag', 'area' in rows[1], False)
check('extra field kept', rows[1].get('rom_id'), 42)
check('rpc tag inside the call', rows[2].get('rpc'), 'sync_now')
check('rpc tag follows copy_context into a thread', rows[3].get('rpc'), 'sync_now')
check('same call id on both', rows[2].get('call') == rows[3].get('call'), True)
check('no rpc tag after the call', 'rpc' in rows[4], False)
check('traceback kept', 'ValueError: boom' in rows[4].get('exc', ''), True)

# Rotated backup is read first, so its lines come out oldest-first.
backup = tmp / 'debug.jsonl.1'
backup.write_text(json.dumps({'ts': 1, 'level': 'ERROR', 'area': 'OLD', 'msg': 'before roll'}) + '\n')
check('backup included', slog.tail(path, backup=backup)[0]['msg'], 'before roll')
check('area filter', [r['msg'] for r in slog.tail(path, area='bios')], ['scan complete: 2/2'])
check('rpc filter', len(slog.tail(path, rpc='sync_now')), 2)
check('level filter', [r['level'] for r in slog.tail(path, backup=backup, level='warning')],
      ['ERROR', 'WARNING', 'ERROR'])
check('grep filter', len(slog.tail(path, grep='WORKER')), 1)
check('limit keeps the newest', slog.tail(path, limit=1)[0]['msg'], 'failed')
check('since filter', len(slog.tail(path, backup=backup, since=2)), 5)
check('missing file is empty', slog.tail(tmp / 'nope.jsonl'), [])

if FAILURES:
    print(f"\n{len(FAILURES)} failure(s)")
    sys.exit(1)
print("\nall ok")
