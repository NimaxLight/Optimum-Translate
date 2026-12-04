"""Registry-driven reverse index preparation; synthetic databases only."""
import contextlib
import hashlib
import io
import runpy
import sqlite3
import tempfile
import tomllib
import unittest
from pathlib import Path

from backend.dictionaries import wikdict
from common.configuration import ConfigurationError, parse_registry

BASE = Path(__file__).resolve().parents[1]
builder = runpy.run_path(str(BASE / 'build-dictionary-index.py'))
plan = builder['plan_indexes']
build = builder['build_index']


class DictionaryIndexTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        with (BASE / 'config' / 'registry.toml').open('rb') as f:
            self.raw = tomllib.load(f)
        self.raw['languages']['de'] = {'name': 'German', 'native_name': 'Deutsch'}
        self.raw['dictionaries']['wikdict-de'] = {
            'name': 'German dictionary', 'adapter': 'wikdict',
            'directions': ['en-de', 'de-en'], 'reverse_lookup': True,
            'settings': {'directory': 'german'}
        }

    def registry(self):
        return parse_registry(self.raw)

    def database(self, path, head='Freundschaft', translations='[[friendship]] | amity'):
        path.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.closing(sqlite3.connect(path)) as conn:
            conn.execute('CREATE TABLE translation (written_rep TEXT, lexentry TEXT, sense TEXT, trans_list TEXT, score REAL, importance REAL, is_good INTEGER)')
            conn.executemany('INSERT INTO translation VALUES (?, ?, ?, ?, ?, ?, ?)', [
                (head, 'word__Noun__1', '[[bond|bond]]', translations, 1, 2, 1),
                ('weak', 'weak__Noun__1', '', 'friendship', 0, 0, 0),
                ('', None, '', 'friendship', 1, 1, 1)])
            conn.commit()
        return path

    def german(self):
        self.database(self.root / 'german/en-de.sqlite3', 'friendship', 'Freundschaft')
        return self.database(self.root / 'german/de-en.sqlite3')

    def baseline(self):
        for direction in ('en-ru', 'ru-en'):
            self.database(self.root / f'{direction}.sqlite3')

    def test_baseline_and_extension(self):
        self.baseline()
        self.german()
        jobs = plan(self.registry(), self.root)
        self.assertEqual(len(jobs), 4)
        self.assertEqual({p.name for _, p, _ in jobs},
                         {'en-ru.reverse.sqlite3', 'ru-en.reverse.sqlite3', 'en-de.reverse.sqlite3', 'de-en.reverse.sqlite3'})
        self.assertFalse(any(p.exists() for _, p, _ in jobs))

    def test_real_lookup_and_source_unchanged(self):
        original = self.german()
        digest = hashlib.sha256(original.read_bytes()).digest()
        for src, dst, direction in plan(self.registry(), self.root, 'wikdict-de'):
            with contextlib.redirect_stdout(io.StringIO()):
                build(src, dst, direction)
            with contextlib.closing(sqlite3.connect(dst)) as conn:
                self.assertEqual(conn.execute('PRAGMA quick_check').fetchone(), ('ok',))
        result = wikdict(self.root, 'friendship', 'en', 'de', 'always', directory='german')
        self.assertEqual(result['reverse_status'], 'ok')
        self.assertEqual([x['headword'] for x in result['reverse']], ['Freundschaft'])
        self.assertEqual(hashlib.sha256(original.read_bytes()).digest(), digest)

    def test_asymmetric_direction_uses_opposite(self):
        self.raw['dictionaries']['wikdict-de']['directions'] = ['en-de']
        self.german()
        jobs = plan(self.registry(), self.root, 'wikdict-de')
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0][0].name, 'de-en.sqlite3')

    def test_disabled_and_no_reverse(self):
        self.baseline()
        for change in ({'enabled': False}, {'reverse_lookup': False}):
            self.raw['dictionaries']['wikdict-de'].update(change)
            self.assertEqual(len(plan(self.registry(), self.root)), 2)
            with self.assertRaises(ConfigurationError):
                plan(self.registry(), self.root, 'wikdict-de')
            self.raw['dictionaries']['wikdict-de'].update(enabled=True, reverse_lookup=True)
        with self.assertRaises(ConfigurationError):
            plan(self.registry(), self.root, 'mueller')

    def test_duplicate_jobs(self):
        self.german()
        self.raw['dictionaries']['other-de'] = self.raw['dictionaries']['wikdict-de'].copy()
        self.raw['dictionaries']['wikdict']['enabled'] = False
        self.assertEqual(len(plan(self.registry(), self.root)), 2)

    def test_missing_source_preflight(self):
        self.baseline()
        with self.assertRaises(ConfigurationError):
            plan(self.registry(), self.root)
        self.assertEqual(list(self.root.rglob('*.reverse.sqlite3')), [])

    def test_path_escape(self):
        with tempfile.TemporaryDirectory() as external:
            (self.root / 'german').symlink_to(external, target_is_directory=True)
            with self.assertRaises(ConfigurationError):
                plan(self.registry(), self.root, 'wikdict-de')

    def test_output_symlink_and_hardlink_rejected(self):
        original = self.german()
        destination = original.with_name('de-en.reverse.sqlite3')
        destination.symlink_to(original)
        with self.assertRaises(ConfigurationError):
            plan(self.registry(), self.root, 'wikdict-de')
        destination.unlink()
        destination.hardlink_to(original)
        with self.assertRaises(ConfigurationError):
            plan(self.registry(), self.root, 'wikdict-de')

    def test_failure_preserves_existing_index(self):
        original = self.german()
        destination = original.with_name('de-en.reverse.sqlite3')
        destination.write_bytes(b'old index')
        with contextlib.closing(sqlite3.connect(original)) as conn:
            conn.execute('DROP TABLE translation')
            conn.commit()
        with self.assertRaises(sqlite3.Error):
            build(original, destination, 'de-en')
        self.assertEqual(destination.read_bytes(), b'old index')
        self.assertEqual(list(destination.parent.glob('.*.tmp*')), [])

    def test_dry_run_and_bad_source(self):
        self.baseline()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(builder['main'](['--dictionary-dir', str(self.root), '--source', 'wikdict', '--dry-run']), 0)
        self.assertEqual(list(self.root.rglob('*.reverse.sqlite3')), [])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            builder['main'](['--dictionary-dir', str(self.root), '--source', 'unknown'])
        self.assertEqual(error.exception.code, 1)


if __name__ == '__main__':
    unittest.main()
