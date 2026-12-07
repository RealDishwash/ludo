"""regroup_library chooses every grouped game's tile again on the device, after
a region order or preferred language change, instead of fetching the whole
library. It must land on exactly the entry a fetch under the new setting
would have built — otherwise the next real refresh quietly flips tiles back.

Run with:  pytest app/tests
"""
import copy
from types import SimpleNamespace

import pytest

from ludo_app.backend import LudoBackend
from romm_sync_engine.sync_core import RomMClient


def ref(r):
    return {'id': r['id'], 'name': r['name'], 'fs_name_no_ext': r['fs_name'].rsplit('.', 1)[0],
            'is_main_sibling': False, 'sort_comparator': r['name'].lower()}


def group(rows):
    for r in rows:
        r['sibling_roms'] = [ref(o) for o in rows if o is not r]
    return rows


def row(i, fs_name, regions=(), languages=(), **kw):
    base = {'id': i, 'name': 'Game %d' % (i // 10), 'fs_name': fs_name,
            'fs_name_no_ext': fs_name.rsplit('.', 1)[0], 'fs_extension': fs_name.rsplit('.', 1)[-1],
            'fs_size_bytes': 1000 + i, 'platform_id': 7, 'platform_slug': 'snes',
            'platform_display_name': 'SNES', 'regions': list(regions),
            'languages': list(languages), 'path_cover_small': f'/c/{i}.png',
            'path_cover_large': f'/c/{i}L.png', 'created_at': f'2026-01-{i % 28 + 1:02d}',
            'files': [{'id': i * 100, 'file_name': fs_name, 'file_size_bytes': 5,
                       'md5_hash': 'x', 'archive_members': ['huge']}],
            'rom_user': {'is_main_sibling': False, 'note': 'dropped'}, 'summary': 'long'}
    base.update(kw)
    return base


def server_rows():
    rows = []
    # Three regions, separate files: the tile follows the order and language.
    rows += group([row(10, 'Game 1 (USA).sfc', ['USA'], ['en']),
                   row(11, 'Game 1 (Europe) (En,Fr,De).sfc', ['Europe'], ['en', 'fr', 'de']),
                   row(12, 'Game 1 (Japan).sfc', ['Japan'], ['ja'])])
    # Two regions, one with no file on the server.
    rows += group([row(20, 'Game 2 (France).sfc', ['France'], ['fr'], has_file_on_disk=False),
                   row(21, 'Game 2 (USA).sfc', ['USA'], ['en'])])
    # A pre-release beside a full release.
    rows += group([row(30, 'Game 3 (Japan).sfc', ['Japan'], ['ja']),
                   row(31, 'Game 3 (USA) (Beta).sfc', ['USA'], ['en'])])
    # A folder ROM with its member files: the folder is always the tile.
    folder = row(40, 'Game 4.zip', ['USA', 'Europe'], fs_extension='',
                 files=[{'id': 4001, 'file_name': 'Game 4 (USA).nds'},
                        {'id': 4002, 'file_name': 'Game 4 (Europe).nds'}])
    rows += group([folder, row(41, 'Game 4 (USA).nds', ['USA'], ['en']),
                   row(42, 'Game 4 (Europe).nds', ['Europe'], ['fr'])])
    # A version marked main by the user wins whatever the order says.
    rows += group([row(50, 'Game 5 (Japan).sfc', ['Japan'], ['ja'],
                       rom_user={'is_main_sibling': True}),
                   row(51, 'Game 5 (USA).sfc', ['USA'], ['en'])])
    # A game with one version, and one whose sibling is not in the library.
    rows.append(row(60, 'Game 6 (USA).sfc', ['USA'], ['en']))
    rows.append(row(70, 'Game 7 (USA).sfc', ['USA'], ['en'],
                    sibling_roms=[{'id': 999, 'name': 'Game 7', 'fs_name_no_ext': 'Game 7 (Japan)'}]))
    return rows


@pytest.fixture
def settings(monkeypatch):
    state = {'order': [], 'lang': ''}
    monkeypatch.setattr(RomMClient, 'region_order_source', lambda: state['order'])
    monkeypatch.setattr(RomMClient, 'language_source', lambda: state['lang'])
    return state


def client():
    c = RomMClient.__new__(RomMClient)
    c._region_ranks = {}
    return c


def fetch(tmp_path):
    """The library a full fetch builds under the current settings."""
    grouped = client()._group_sibling_roms(copy.deepcopy(server_rows()))
    return [LudoBackend._game_entry(r, tmp_path) for r in grouped]


def regroup(games, tmp_path):
    fake = SimpleNamespace(_available_games=games, _game_entry=LudoBackend._game_entry,
                           _load_group_rows=lambda url: {},
                           _settings=SimpleNamespace(get=lambda *a: str(tmp_path)))
    return LudoBackend._regroup_games(fake, client())


def normal(games):
    """Entries keyed by rom_id, as the snapshot saves them: a regrouped entry
    carries only what the snapshot keeps, which is all a cold start ever has.
    Version lists compare as sets: a fetch lists them in server order, a
    regroup in the order it kept them."""
    out = {}
    slim = SimpleNamespace(_project=LudoBackend._project,
                           _SNAPSHOT_FILE_KEYS=LudoBackend._SNAPSHOT_FILE_KEYS,
                           _SNAPSHOT_SIBLING_KEYS=LudoBackend._SNAPSHOT_SIBLING_KEYS)
    for g in LudoBackend._slim_for_snapshot(slim, copy.deepcopy(games)):
        for k in ('_sibling_files', 'sibling_roms', '_group_entries'):
            g[k] = sorted(str(sorted(e.items())) for e in g.get(k) or [])
        g['_group_rows'] = sorted(str(sorted(e.items())) for e in g.get('_group_rows') or [])
        out[g['rom_id']] = g
    return out


SETTINGS = [([], ''), (['USA', 'Europe', 'Japan'], ''), (['Japan', 'Europe', 'USA'], ''),
            (['Europe', 'USA'], ''), ([], 'fr'), (['USA', 'Japan'], 'fr'),
            (['Japan'], 'ja'), (['USA'], 'de')]


@pytest.mark.parametrize('before', SETTINGS)
@pytest.mark.parametrize('after', SETTINGS)
def test_regroup_matches_a_fresh_fetch(settings, tmp_path, before, after):
    settings['order'], settings['lang'] = before
    games = fetch(tmp_path)
    settings['order'], settings['lang'] = after
    regrouped, changed = regroup(games, tmp_path)
    expected = fetch(tmp_path)
    assert normal(regrouped) == normal(expected)
    tiles = lambda gs: {g['rom_id'] for g in gs}
    assert changed == len(tiles(expected) - tiles(games))


def test_settings_really_move_tiles(settings, tmp_path):
    """Guards the test above against passing because nothing ever changes."""
    settings['order'] = ['USA', 'Europe', 'Japan']
    usa = {g['rom_id'] for g in fetch(tmp_path)}
    settings['order'], settings['lang'] = ['Japan', 'Europe', 'USA'], 'fr'
    other = {g['rom_id'] for g in fetch(tmp_path)}
    assert usa != other
    assert 10 in usa and 11 in other, 'French puts the multi-language European version first'
    assert 40 in usa and 40 in other, 'a folder ROM keeps its tile'
    assert 50 in usa and 50 in other, 'the user-marked main keeps its tile'
    assert 21 in usa and 21 in other, 'a version with no file never becomes the tile'


def test_entries_from_before_group_rows_ask_for_a_rebuild(settings, tmp_path):
    games = fetch(tmp_path)
    for g in games:
        g.pop('_group_rows', None)
    assert regroup(games, tmp_path) is None


def test_untouched_tiles_keep_their_entry_object(settings, tmp_path):
    games = fetch(tmp_path)
    regrouped, changed = regroup(games, tmp_path)
    assert changed == 0
    assert all(a is b for a, b in zip(games, regrouped))


def test_group_rows_are_slim(settings, tmp_path):
    g = next(g for g in fetch(tmp_path) if g['rom_id'] == 10)
    for r in g['_group_rows']:
        assert 'summary' not in r and 'sibling_roms' not in r
        assert all('md5_hash' not in f and 'archive_members' not in f for f in r['files'])
        assert r.get('rom_user') in (None, {'is_main_sibling': True})


# --- groups_file: the versions live outside the snapshot and the live library ---

class Box(SimpleNamespace):
    _persist_group_rows = LudoBackend._persist_group_rows
    _load_group_rows = LudoBackend._load_group_rows
    _regroup_games = LudoBackend._regroup_games
    _game_entry = staticmethod(LudoBackend._game_entry)
    _group_row_patches = {}


@pytest.fixture
def box(settings, tmp_path, monkeypatch):
    import ludo_app.backend as B
    monkeypatch.setattr(B, 'groups_file', tmp_path / 'library_groups.json')
    vals = {'url': 'https://romm.test', 'rom_directory': str(tmp_path)}
    return Box(_available_games=[], _settings=SimpleNamespace(
        get=lambda sec, key, default=None: vals.get(key, default)))


def test_persist_moves_versions_out_of_memory_and_regroup_reads_them_back(box, settings, tmp_path):
    settings['order'] = ['USA', 'Europe', 'Japan']
    box._available_games = fetch(tmp_path)
    box._persist_group_rows('https://romm.test')
    assert not any('_group_rows' in g or '_group_entries' in g for g in box._available_games)
    settings['order'], settings['lang'] = ['Japan', 'Europe', 'USA'], 'fr'
    regrouped, changed = box._regroup_games(client())
    assert changed and normal(regrouped) == normal(fetch(tmp_path))


def test_a_file_from_another_server_or_behind_the_library_asks_for_a_rebuild(box, settings, tmp_path):
    box._available_games = fetch(tmp_path)
    box._persist_group_rows('https://other.test')
    assert box._regroup_games(client()) is None, 'written for another server'
    box._available_games = fetch(tmp_path)
    box._persist_group_rows('https://romm.test')
    games = box._available_games
    g = next(g for g in games if g['rom_id'] == 10)
    g['rom_id'] = 11   # the library moved on; the file's record for 11 is gone
    assert box._regroup_games(client()) is None


def test_a_quick_update_patches_a_changed_version_into_the_file(box, settings, tmp_path):
    box._available_games = fetch(tmp_path)
    box._persist_group_rows('https://romm.test')
    changed = row(12, 'Game 1 (Japan) (Rev 1).sfc', ['Japan'], ['ja'])
    box._group_row_patches = {12: __import__('ludo_app.backend', fromlist=['x'])._group_row(changed)}
    box._persist_group_rows('https://romm.test')
    stored = box._load_group_rows('https://romm.test')
    assert any(r['fs_name'] == 'Game 1 (Japan) (Rev 1).sfc' for r in stored['10']['rows'])
    assert box._group_row_patches == {}


def test_tiles_that_move_are_rekeyed_and_old_keys_dropped(box, settings, tmp_path):
    settings['order'] = ['USA', 'Europe', 'Japan']
    box._available_games = fetch(tmp_path)
    box._persist_group_rows('https://romm.test')
    settings['order'] = ['Japan', 'Europe', 'USA']
    box._available_games, _ = box._regroup_games(client())
    box._persist_group_rows('https://romm.test')
    keys = set(box._load_group_rows('https://romm.test'))
    assert keys <= {str(g['rom_id']) for g in box._available_games}
    assert '12' in keys and '10' not in keys
