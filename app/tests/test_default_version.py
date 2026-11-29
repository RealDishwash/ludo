"""The version picker's bookmark: RomM's per-user default version
(rom_user.is_main_sibling), read from GET /api/roms/{id} and written with
PUT /api/roms/{id}/props."""
import asyncio
from pathlib import Path
from unittest import mock

import pytest

from ludo_app.backend import LudoBackend
from ludo_app.host import HostProfile

DESKTOP = HostProfile("1.0.0", "-x86_64.AppImage", Path("/tmp/desk-rt"), "desktop")


@pytest.fixture
def b(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    b = LudoBackend(host=DESKTOP)
    b._romm_client = mock.MagicMock(authenticated=True, base_url='http://romm.invalid')
    return b


def answer(session_call, status=200, body=None):
    resp = mock.MagicMock(status_code=status)
    resp.json.return_value = body or {}
    session_call.return_value = resp


def run(coro):
    return asyncio.run(coro)


def test_default_is_the_rom_itself(b):
    answer(b._romm_client.session.get, body={'rom_user': {'is_main_sibling': True},
                                             'sibling_roms': [{'id': 8, 'is_main_sibling': False}]})
    assert run(b.get_default_version(7)) == {'success': True, 'default_id': 7}
    assert b._romm_client.session.get.call_args.args[0] == 'http://romm.invalid/api/roms/7'


def test_default_is_a_sibling(b):
    answer(b._romm_client.session.get, body={'rom_user': {'is_main_sibling': False},
                                             'sibling_roms': [{'id': 8}, {'id': 9, 'is_main_sibling': True}]})
    assert run(b.get_default_version(7))['default_id'] == 9


@pytest.mark.parametrize('body', [{}, {'rom_user': None, 'sibling_roms': None},
                                  {'rom_user': {}, 'sibling_roms': [{'id': 8}]}])
def test_no_default_or_older_server(b, body):
    answer(b._romm_client.session.get, body=body)
    assert run(b.get_default_version(7)) == {'success': True, 'default_id': 0}


def test_read_failure_is_reported(b):
    answer(b._romm_client.session.get, status=404)
    assert run(b.get_default_version(7)) == {'success': False, 'message': 'HTTP 404'}


@pytest.mark.parametrize('on', [True, False])
def test_set_writes_is_main_sibling(b, on):
    answer(b._romm_client.session.put)
    assert run(b.set_default_version(9, on)) == {'success': True}
    call = b._romm_client.session.put.call_args
    assert call.args[0] == 'http://romm.invalid/api/roms/9/props'
    assert call.kwargs['json'] == {'is_main_sibling': on}


def test_set_failure_is_reported(b):
    answer(b._romm_client.session.put, status=403)
    assert run(b.set_default_version(9, True)) == {'success': False, 'message': 'HTTP 403'}
    b._romm_client.session.put.side_effect = ConnectionError('LUDO_DEV_READ_ONLY blocked PUT')
    r = run(b.set_default_version(9, True))
    assert r['success'] is False and 'blocked' in r['message']


def test_offline(b):
    b._romm_client = None
    assert run(b.get_default_version(7))['success'] is False
    assert run(b.set_default_version(7, True))['success'] is False
