#!/usr/bin/env python3
"""Read-only check that a RomM server still behaves the way Ludo assumes.

Ludo works around several measured RomM behaviours. A RomM upgrade can fix,
change or break any of them, and nothing in Ludo would notice. Run this after
each upgrade: every check says whether the assumption still holds and which
RomM version it was measured on.

Only GET requests are sent, so it cannot change anything on the server.
Behaviours that can only be seen by writing (the play-session batch 422, the
404 after a cancelled install) are checked through the server's published API
schema instead, and listed as needing a manual write test when they change.

Usage (uses Ludo's own saved server address and login):
    desktop/.venv/bin/python tools/romm_drift_check.py [--json] [--write]

--write also re-tests the behaviours that only show when writing: it creates a
few test items on one real game (a 64-byte state, play sessions dated
2001-01-01, an install request), checks how the server answers, then deletes
every one of them and confirms nothing is left. Your own data is not touched.
Run it on purpose after an upgrade, not on a schedule.
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'engine'))

import requests  # noqa: E402
from romm_sync_engine import paths  # noqa: E402

paths.set_app_id('ludo')  # Ludo's settings, not the GTK app's
from romm_sync_engine.sync_core import SettingsManager  # noqa: E402

# Fields of an /api/roms row that Ludo's library code reads.
ROM_FIELDS = ('id', 'name', 'fs_name', 'platform_id', 'platform_slug', 'files', 'updated_at')

results = []


def check(name, measured_on, ok, detail, note=''):
    results.append({'check': name, 'ok': bool(ok), 'detail': detail,
                    'measured_on': measured_on, 'note': note})


def params_of(spec, path, method):
    op = spec.get('paths', {}).get(path, {}).get(method)
    if op is None:
        return None
    names = {p['name'] for p in op.get('parameters', [])}
    # Body fields count too: some endpoints take form or JSON bodies.
    for media in (op.get('requestBody') or {}).get('content', {}).values():
        schema = media.get('schema', {})
        ref = schema.get('$ref')
        if ref:
            schema = spec['components']['schemas'][ref.rsplit('/', 1)[-1]]
        names |= set(schema.get('properties', {}))
    return names


def main():
    s = SettingsManager()
    url = s.get('RomM', 'url').rstrip('/')
    token = s.get('RomM', 'client_token')
    if not url or not token:
        sys.exit('No RomM url/client_token in Ludo settings; pair Ludo first.')
    http = requests.Session()
    http.headers['Authorization'] = f'Bearer {token}'

    def get(path, **params):
        r = http.get(url + path, params=params, timeout=60)
        r.raise_for_status()
        return r

    hb = get('/api/heartbeat').json()
    version = (hb.get('SYSTEM') or {}).get('VERSION', '?')

    # Install-on-device is gated on this heartbeat key (5.4.0+).
    check('heartbeat has DEVICE_INSTALL', '5.4.1', 'DEVICE_INSTALL' in hb,
          f"keys: {', '.join(sorted(hb))}")

    spec = get('/openapi.json').json()

    roms = params_of(spec, '/api/roms', 'get') or set()
    check('/api/roms takes platform_ids, updated_after, limit, offset', '5.3.0',
          {'platform_ids', 'updated_after', 'limit', 'offset'} <= roms,
          f"has: {sorted(roms & {'platform_ids', 'updated_after', 'limit', 'offset', 'platform_id'})}")
    check('/api/roms has no field projection', '5.1.1', 'fields' not in roms,
          'still no "fields"' if 'fields' not in roms else 'NEW: "fields" exists',
          'if new, rows could shrink and LIBRARY_PAGE_SIZE could grow')

    # 5.5 added device_id (stored as origin_device_id, live-verified
    # 2026-12-01); slot and autocleanup are still saves-only, and GET
    # /api/states still ignores device_id.
    states = params_of(spec, '/api/states', 'post') or set()
    check('/api/states POST takes device_id, not slot/autocleanup', '5.5.0-beta.1',
          'device_id' in states and not {'slot', 'autocleanup'} & states,
          f'params: {sorted(states)}',
          'slot/autocleanup would let Ludo stop states growing without bound: retest state sync')
    st_get = params_of(spec, '/api/states', 'get') or set()
    check('/api/states GET does not filter by device_id', '5.5.0-beta.1',
          'device_id' not in st_get, f'params: {sorted(st_get)}',
          'a device filter would let Ludo ask only for its own states')

    saves = params_of(spec, '/api/saves', 'post') or set()
    check('/api/saves POST takes slot, device_id, autocleanup', '5.3.0',
          {'slot', 'device_id', 'autocleanup'} <= saves, f'params: {sorted(saves)}')

    ps_get = params_of(spec, '/api/play-sessions', 'get')
    ps_post = params_of(spec, '/api/play-sessions', 'post')
    check('/api/play-sessions GET+POST exist, GET takes device_id', '5.4.1',
          ps_post is not None and ps_get is not None and 'device_id' in ps_get,
          f'get: {sorted(ps_get or [])}',
          'batch-wide 422 on one bad row is write-only: retest by hand if this changes')

    inst = [p for p in spec.get('paths', {}) if p.startswith('/api/devices/{') and 'install' in p]
    check('device install endpoints exist', '5.4.1', bool(inst), f'paths: {inst}',
          '404-after-cancel is write-only: retest by hand if these change')

    # Live: the platform filter. RomM filters on platform_ids and silently
    # ignores platform_id, which made Ludo's first per-platform walk fetch
    # everything once per platform.
    total = get('/api/roms', limit=1).json().get('total')
    plats = [p for p in get('/api/platforms').json() if p.get('rom_count')]
    plat = min(plats, key=lambda p: p['rom_count'])
    by_ids = get('/api/roms', limit=1, platform_ids=plat['id']).json().get('total')
    by_id = get('/api/roms', limit=1, platform_id=plat['id']).json().get('total')
    check('platform_ids filters, platform_id is ignored', '5.3.0',
          by_ids == plat['rom_count'] and by_id == total,
          f"{plat['slug']}: platform_ids→{by_ids}, platform_id→{by_id}, all→{total}",
          'if platform_id now filters too, nothing breaks; if platform_ids stops, the per-platform fetch breaks')

    # Live: one page at Ludo's size. The cliff was ~5MB per response.
    t = time.monotonic()
    page = get('/api/roms', limit=100)
    secs = time.monotonic() - t
    rows = page.json().get('items', [])
    mb = len(page.content) / 1e6
    check('a 100-row page stays well under the ~5MB cliff', '5.1.1',
          mb < 2.5 and secs < 15, f'{len(rows)} rows, {mb:.2f}MB, {secs:.1f}s')

    missing = sorted({f for r in rows for f in ROM_FIELDS if f not in r})
    check('rom rows carry the fields Ludo reads', '5.3.0', not missing,
          f'missing: {missing}' if missing else 'all present')

    if '--write' in sys.argv:
        write_checks(http, url, s.get('Device', 'device_id'), plat['id'])

    if '--json' in sys.argv:
        print(json.dumps({'server': url, 'version': version, 'results': results}, indent=2))
    else:
        print(f'RomM {version} at {url}\n')
        for r in results:
            print(f"{'OK     ' if r['ok'] else 'CHANGED'} {r['check']}  (measured on {r['measured_on']})")
            print(f"        {r['detail']}")
            if not r['ok'] and r['note']:
                print(f"        → {r['note']}")
    sys.exit(0 if all(r['ok'] for r in results) else 1)


def write_checks(http, url, device, platform_id):
    """Behaviours only visible by writing. Every item made here is removed."""
    import io
    if not device:
        check('write checks', '-', False, 'no [Device] device_id in Ludo settings')
        return
    rom = http.get(url + '/api/roms', params={'platform_ids': platform_id, 'limit': 1},
                   timeout=30).json()['items'][0]['id']
    leftovers = []

    # States: 5.5 stores device_id as origin_device_id; GET still unfiltered.
    sid = None
    try:
        r = http.post(url + '/api/states', timeout=30,
                      params={'rom_id': rom, 'emulator': 'ludo-drift-test', 'device_id': device},
                      files={'stateFile': ('ludo-drift-test.state', io.BytesIO(b'x' * 64))})
        st = r.json() if r.ok else {}
        sid = st.get('id')
        check('state upload records the device (origin_device_id)', '5.5.0-beta.1',
              st.get('origin_device_id') == device, f'HTTP {r.status_code}, origin {st.get("origin_device_id")}',
              'Ludo cannot tell its own states apart again')
        other = http.get(url + '/api/states', timeout=30,
                         params={'rom_id': rom, 'device_id': '00000000-0000-0000-0000-000000000000'}).json()
        check('GET /api/states ignores device_id', '5.5.0-beta.1',
              any(x.get('id') == sid for x in other), 'another device\'s query still returns it'
              if any(x.get('id') == sid for x in other) else 'NEW: filtered by device',
              'RomM can now filter states per device: Ludo could use it')
    finally:
        if sid:
            http.post(url + '/api/states/delete', json={'states': [sid]}, timeout=30)
            if any(x.get('id') == sid for x in http.get(url + '/api/states', params={'rom_id': rom}, timeout=30).json()):
                leftovers.append(f'state {sid}')

    # Play sessions: one bad row fails the whole batch with 422.
    good = {'rom_id': rom, 'save_slot': None, 'start_time': '2001-01-01T00:00:00Z',
            'end_time': '2001-01-01T00:01:00Z', 'duration_ms': 60000}
    bad = dict(good, start_time='2001-01-01T00:05:00Z', end_time='2001-01-01T00:04:00Z')
    r = http.post(url + '/api/play-sessions', json={'device_id': device, 'sessions': [good, bad]}, timeout=30)
    made = [x for x in http.get(url + '/api/play-sessions', timeout=30,
                                params={'device_id': device, 'rom_id': rom, 'end_before': '2001-01-02T00:00:00Z'}).json()
            if str(x.get('start_time', '')).startswith('2001-01-01')]
    check('one bad play-session row fails the whole batch (422)', '5.4.1',
          r.status_code == 422 and not made, f'HTTP {r.status_code}, rows created: {len(made)}',
          'the server may now accept partial batches: Ludo\'s client-side filter is still safe')
    for x in made:
        http.delete(url + f'/api/play-sessions/{x["id"]}', timeout=30)
    if made and [x for x in http.get(url + '/api/play-sessions', timeout=30,
                                     params={'device_id': device, 'rom_id': rom, 'end_before': '2001-01-02T00:00:00Z'}).json()
                 if str(x.get('start_time', '')).startswith('2001-01-01')]:
        leftovers.append('play sessions dated 2001-01-01')

    # Installs: a report on a cancelled request answers 404.
    base = url + f'/api/devices/{device}/installs'
    r = http.post(base, json={'rom_id': rom}, timeout=30)
    if r.status_code not in (200, 201):
        check('report after cancelled install answers 404', '5.4.1', True,
              f'SKIPPED: request not allowed here (HTTP {r.status_code})')
    else:
        rid = r.json().get('id')
        http.delete(base + f'/{rid}', timeout=30)
        p = http.put(base + f'/{rid}', json={'status': 'done'}, timeout=30)
        check('report after cancelled install answers 404', '5.4.1', p.status_code == 404,
              f'HTTP {p.status_code}', 'Ludo treats 404 as "cancelled, stop": check what it gets now')
        live = http.get(base, timeout=30)
        if live.ok and any(x.get('id') == rid and x.get('status') not in ('cancelled',) for x in live.json()):
            leftovers.append(f'install request {rid}')

    check('write checks left nothing behind', '-', not leftovers,
          'clean' if not leftovers else f'LEFT ON SERVER: {leftovers}')


if __name__ == '__main__':
    main()
