"""Local protocol identity and OPUS worker path tests without model libraries."""
import importlib.util
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from common.configuration import parse_registry, load_registry
from common.runtime import revision, valid_translation

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / 'config' / 'registry.toml'


class RuntimeTests(unittest.TestCase):
    def test_revision(self):
        baseline = load_registry(CONFIG)
        e = baseline.engines['opus-mt']
        old = revision(baseline, e)
        with CONFIG.open('rb') as f:
            raw = tomllib.load(f)
        raw['engines']['google']['name'] = 'Another name'
        raw['engines']['opus-mt']['name'] = 'Display name'
        r = parse_registry(raw)
        self.assertEqual(old, revision(r, r.engines['opus-mt']))
        raw['engines']['opus-mt']['models']['en-ru'] = 'other-model'
        r = parse_registry(raw)
        self.assertNotEqual(old, revision(r, r.engines['opus-mt']))

    def test_private_request(self):
        r = load_registry(CONFIG)
        e = r.engines['opus-mt']
        req = {'source': 'en', 'target': 'ru', 'text': 'hello', 'revision': revision(r, e)}
        self.assertTrue(valid_translation(req, e))
        for update in ({'target': 'de'}, {'source': ['en']}, {'text': ' '}, {'model': 'forged'}, {'text': 'x' * 1501}):
            self.assertFalse(valid_translation({**req, **update}, e))

    def test_opus_worker_resources(self):
        spec = importlib.util.spec_from_file_location('worker', ROOT / 'opus-service' / 'worker.py')
        worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(worker)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / 'models'
            model = root / 'custom'
            model.mkdir(parents=True)
            for name in ('model.bin', 'source.spm', 'target.spm'):
                (model / name).touch()
            (model / 'generation_config.json').write_text('{}')
            calls = []
            def translator(path, **kwargs):
                calls.append(path)
                return SimpleNamespace(compute_type='int8', translate_batch=lambda *a, **k: [SimpleNamespace(hypotheses=[['Hallo']])])
            sp = lambda **kwargs: SimpleNamespace(encode=lambda *a, **k: ['Hello'], decode=lambda t: 'Hallo')
            with patch.object(worker, 'MODELS', root), patch.dict(sys.modules, {
                'ctranslate2': SimpleNamespace(Translator=translator),
                'sentencepiece': SimpleNamespace(SentencePieceProcessor=sp),
            }):
                req = {'source': 'en', 'target': 'de', 'text': 'Hello', 'model': 'custom'}
                self.assertEqual(worker.translate(req)['translation'], 'Hallo')
                self.assertEqual(calls, [str(model)])
                (model / 'source.spm').unlink()
                self.assertEqual(worker.translate(req)['error'], 'model_unavailable')
                outside = Path(td) / 'outside.spm'
                outside.touch()
                (model / 'source.spm').symlink_to(outside)
                self.assertEqual(worker.translate(req)['error'], 'model_unavailable')
                self.assertEqual(worker.translate({**req, 'model': '../outside'})['error'], 'model_unavailable')
                self.assertEqual(len(calls), 1)
