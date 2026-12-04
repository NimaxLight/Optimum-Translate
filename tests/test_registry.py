"""Registry Core tests; no Docker, weights, network or third-party packages."""
import tempfile
import tomllib
import unittest
from pathlib import Path

from common.configuration import ConfigurationError, load_registry, parse_registry, resource_path

CONFIG = Path(__file__).resolve().parents[1] / 'config' / 'registry.toml'


class RegistryTests(unittest.TestCase):
    def raw(self):
        with CONFIG.open('rb') as stream:
            return tomllib.load(stream)

    def test_baseline(self):
        r = load_registry(CONFIG)
        self.assertEqual(list(r.languages), ['en', 'ru'])
        self.assertEqual(list(r.engines), ['google', 'yandex', 'duckduckgo', 'reverso', 'mymemory', 'opus-mt', 'nllb-200', 'hunyuan-mt', 'deepl'])
        self.assertEqual(len(r.translators_for('en', 'ru')), 9)
        self.assertEqual(len(r.translators_for('ru', 'en')), 9)
        self.assertEqual([d.id for d in r.dictionaries_for('en', 'ru')], ['wikdict', 'mueller'])
        self.assertEqual([d.id for d in r.dictionaries_for('ru', 'en')], ['wikdict'])
        self.assertEqual(r.languages['ru'].codes['nllb'], 'rus_Cyrl')
        self.assertTrue(r.engines['reverso'].context_examples)
        self.assertEqual(r.engines['opus-mt'].mode, 'offline')
        self.assertTrue(r.engines['nllb-200'].managed)
        self.assertEqual(r.engines['google'].mode, 'online')
        self.assertEqual([e.id for e in r.engines.values() if e.comparison_default], ['opus-mt'])

    def test_release_profiles(self):
        standard = load_registry(CONFIG)
        extended = load_registry(CONFIG.parent / 'examples' / 'registry.extended.toml')
        self.assertEqual(list(extended.languages), ['en', 'ru', 'de'])
        self.assertEqual(list(extended.engines), list(standard.engines))
        self.assertEqual(len(standard.dictionaries), 2)
        self.assertEqual(len(extended.dictionaries), 3)
        self.assertEqual(sum(len(e.directions) for e in standard.engines.values()), 18)
        self.assertEqual(sum(len(e.directions) for e in extended.engines.values()), 29)
        self.assertEqual(len(standard.engines['opus-mt'].models), 2)
        self.assertEqual(len(extended.engines['opus-mt'].models), 3)
        self.assertEqual([e.id for e in extended.translators_for('en', 'de')],
                         ['google', 'yandex', 'opus-mt', 'nllb-200', 'hunyuan-mt', 'deepl'])
        self.assertEqual([e.id for e in extended.translators_for('de', 'en')],
                         ['google', 'yandex', 'nllb-200', 'hunyuan-mt', 'deepl'])
        self.assertFalse(extended.translators_for('ru', 'de'))
        self.assertFalse(extended.translators_for('de', 'ru'))
        self.assertTrue(extended.dictionaries['wikdict-de'].reverse_lookup)
        self.assertEqual(extended.dictionaries['wikdict-de'].settings['directory'], 'wikdict-de')
        for r in (standard, extended):
            e = r.engines['deepl']
            self.assertTrue(e.enabled and e.requires_confirmation)
            self.assertFalse(e.comparison_default)
            self.assertEqual(dict(e.settings), {'plan': 'free', 'credential': 'deepl', 'transport': 'deepl'})
        for id, engine in standard.engines.items():
            self.assertEqual(dict(engine.settings), dict(extended.engines[id].settings))
            self.assertTrue(set(engine.directions) <= set(extended.engines[id].directions))
        for id, dictionary in standard.dictionaries.items():
            self.assertEqual(dictionary, extended.dictionaries[id])

    def test_extension_and_directionality(self):
        raw = self.raw()
        raw['languages']['de'] = {'name': 'German', 'native_name': 'Deutsch'}
        raw['engines']['opus-mt']['directions'].append('en-de')
        raw['engines']['opus-mt']['models']['en-de'] = 'en-de-int8'
        raw['dictionaries']['wikdict']['directions'].append('en-de')
        r = parse_registry(raw)
        self.assertEqual([e.id for e in r.translators_for('en', 'de')], ['opus-mt'])
        self.assertEqual(r.translators_for('de', 'en'), ())
        self.assertEqual([d.id for d in r.dictionaries_for('en', 'de')], ['wikdict'])
        self.assertEqual(r.dictionaries_for('de', 'en'), ())

    def test_provider_code_overrides(self):
        raw = self.raw()
        raw['languages']['en']['codes']['mozhi_google_source'] = 'en-US'
        r = parse_registry(raw)
        self.assertEqual(r.languages['en'].mozhi_code('google', 'source'), 'en-US')
        self.assertEqual(r.languages['en'].mozhi_code('google', 'target'), 'en')

    def test_disabled_and_unused_languages(self):
        raw = self.raw()
        raw['engines']['google']['enabled'] = False
        raw['dictionaries']['mueller']['enabled'] = False
        raw['languages']['de'] = {'name': 'German', 'native_name': 'Deutsch'}
        r = parse_registry(raw)
        self.assertIn('google', r.engines)
        self.assertNotIn('google', [e.id for e in r.translators_for('en', 'ru')])
        self.assertEqual([d.id for d in r.dictionaries_for('en', 'ru')], ['wikdict'])
        self.assertEqual(r.translators_for('en', 'de'), ())

    def test_immutable_snapshot(self):
        raw = self.raw()
        r = parse_registry(raw)
        raw['engines']['opus-mt']['models']['en-ru'] = 'changed'
        self.assertEqual(r.engines['opus-mt'].models['en-ru'], 'en-ru-int8')
        for target in (r.engines, r.languages['en'].codes, r.engines['opus-mt'].models, r.dictionaries['wikdict'].settings):
            with self.assertRaises(TypeError):
                target['extra'] = 'value'
        with self.assertRaises(AttributeError):
            r.engines['google'].enabled = False

    def test_invalid_declarations(self):
        cases = [
            ('schema', lambda r: r.update(schema_version=True)),
            ('unknown root field', lambda r: r.update(extra=True)),
            ('unknown language', lambda r: r['engines']['google'].update(directions=['en-xx'])),
            ('same language', lambda r: r['engines']['google'].update(directions=['en-en'])),
            ('duplicate direction', lambda r: r['engines']['google'].update(directions=['en-ru', 'en-ru'])),
            ('unknown adapter', lambda r: r['engines']['google'].update(adapter='plugin')),
            ('bad flag', lambda r: r['engines']['google'].update(enabled='false')),
            ('spoofed mode', lambda r: r['engines']['google'].update(mode='offline')),
            ('secret setting', lambda r: r['engines']['google']['settings'].update(api_key='not-a-real-key')),
            ('missing provider', lambda r: r['engines']['google']['settings'].clear()),
            ('missing code', lambda r: r['languages']['ru']['codes'].pop('nllb')),
            ('missing Mozhi code', lambda r: r['languages']['ru']['codes'].pop('mozhi')),
            ('unsupported examples', lambda r: r['engines']['google'].update(context_examples=True)),
            ('missing OPUS model', lambda r: r['engines']['opus-mt']['models'].pop('en-ru')),
            ('traversal', lambda r: r['engines']['opus-mt']['models'].update({'en-ru': '../outside'})),
            ('absolute path', lambda r: r['dictionaries']['mueller']['settings'].update(file='/etc/passwd')),
            ('unknown profile', lambda r: r['engines']['nllb-200']['settings'].update(profile='shell')),
            ('arbitrary command', lambda r: r['engines']['nllb-200']['settings'].update(command='anything')),
            ('socket traversal', lambda r: r['engines']['nllb-200']['settings'].update(socket='../x.sock')),
            ('socket collision', lambda r: r['engines']['nllb-200']['settings'].update(socket='hunyuan-mt.sock')),
            ('unsupported reverse', lambda r: r['dictionaries']['mueller'].update(reverse_lookup=True)),
            ('unknown dictionary adapter', lambda r: r['dictionaries']['wikdict'].update(adapter='plugin')),
        ]
        for name, change in cases:
            with self.subTest(name=name):
                raw = self.raw()
                change(raw)
                with self.assertRaises(ConfigurationError):
                    parse_registry(raw)

    def test_load_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / 'registry.toml'
            with self.assertRaises(ConfigurationError):
                load_registry(p)
            for data in (b'[broken', b'\xff', b'schema_version = 1\nschema_version = 1\n'):
                p.write_bytes(data)
                with self.assertRaises(ConfigurationError):
                    load_registry(p)

    def test_resource_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'resources'
            root.mkdir()
            self.assertEqual(resource_path(root, 'missing/model.bin'), root / 'missing/model.bin')
            self.assertEqual(resource_path(root, '.'), root)
            (root / 'escape').symlink_to(Path(folder), target_is_directory=True)
            for path in ('../outside', '/etc/passwd', 'C:/bad', 'escape/file'):
                with self.subTest(path=path), self.assertRaises(ConfigurationError):
                    resource_path(root, path)


if __name__ == '__main__':
    unittest.main()
