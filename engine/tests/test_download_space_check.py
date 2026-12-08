"""The up-front free-space check on a ROM download (download_space_shortfall)."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import sync_core  # noqa: E402
from romm_sync_engine.sync_core import SpaceShortfall, download_space_shortfall  # noqa: E402

GB = 1024 ** 3


def _check(free, size, filename='game.iso', slug='ps2', **kw):
    details = {'fs_size_bytes': size, 'platform_slug': slug}
    with mock.patch.object(sync_core, 'free_bytes', return_value=free):
        return download_space_shortfall(details, kw.pop('files', []), '/roms/x',
                                        filename, **kw)


class SpaceCheck(unittest.TestCase):
    def test_plain_file_needs_size_plus_headroom(self):
        short = _check(free=int(0.4 * GB), size=int(4.5 * GB))
        self.assertIsInstance(short, SpaceShortfall)
        self.assertEqual(short.needed, int(4.5 * GB * 1.1))
        self.assertFalse(short.approx)
        self.assertEqual(str(short), "Not enough space: needs 4.9 GB, 0.4 GB free")

    def test_fits_with_headroom(self):
        self.assertIsNone(_check(free=5 * GB, size=int(4.5 * GB)))

    def test_headroom_counts(self):
        # Fits the file alone, not the file plus 10%.
        self.assertIsNotNone(_check(free=int(4.6 * GB), size=int(4.5 * GB)))

    def test_archive_that_unpacks_needs_double(self):
        short = _check(free=10 * GB, size=6 * GB, filename='game.zip', slug='wiiu')
        self.assertTrue(short.approx)
        self.assertEqual(short.needed, int(6 * GB * 2 * 1.1))
        self.assertIn('about', str(short))

    def test_folder_game_needs_double(self):
        self.assertTrue(_check(free=10 * GB, size=6 * GB, unpacks_folder=True).approx)

    def test_arcade_zip_stays_zipped(self):
        self.assertIsNone(_check(free=7 * GB, size=6 * GB, filename='mslug.zip', slug='arcade'))

    def test_file_ids_size_only_those_files(self):
        files = [{'id': 1, 'file_size_bytes': 1 * GB}, {'id': 2, 'file_size_bytes': 50 * GB}]
        self.assertIsNone(_check(free=2 * GB, size=51 * GB, files=files, file_ids=[1]))

    def test_unknown_size_or_free_never_blocks(self):
        self.assertIsNone(_check(free=0, size=0))
        self.assertIsNone(_check(free=None, size=100 * GB))


if __name__ == '__main__':
    unittest.main()
