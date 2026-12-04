"""One translation per process; no network or persistent model state."""
import json
import sys
import time
from pathlib import Path

from common.configuration import ConfigurationError, resource_path

MODELS = Path('/models')


def translate(req):
    import ctranslate2
    import sentencepiece as spm

    try:
        path = resource_path(MODELS, req['model'])
        for name in ('model.bin', 'source.spm', 'target.spm', 'generation_config.json'):
            if not resource_path(MODELS, str(Path(req['model']) / name)).is_file():
                return {'error': 'model_unavailable'}
    except (ConfigurationError, OSError, RuntimeError):
        return {'error': 'model_unavailable'}
    start = time.perf_counter()
    source_sp = spm.SentencePieceProcessor(model_file=str(path / 'source.spm'))
    target_sp = spm.SentencePieceProcessor(model_file=str(path / 'target.spm'))
    tokens = source_sp.encode(req['text'], out_type=str) + ['</s>']
    if len(tokens) > 512:
        return {'error': 'input_token_limit'}
    config = json.loads((path / 'generation_config.json').read_text())
    translator = ctranslate2.Translator(str(path), device='cpu', compute_type='int8', inter_threads=1, intra_threads=2)
    loaded = time.perf_counter()
    output = translator.translate_batch([tokens], beam_size=int(config.get('num_beams', 4)), max_input_length=512, max_decoding_length=256)[0].hypotheses[0]
    if len(output) >= 256:
        return {'error': 'output_token_limit'}
    text = target_sp.decode([t for t in output if t not in ('</s>', '<pad>')]).strip()
    if not text:
        return {'error': 'empty_translation'}
    return {'translation': text, 'details': {'model_load_ms': round((loaded-start)*1000,3), 'inference_ms': round((time.perf_counter()-loaded)*1000,3), 'compute_type': translator.compute_type, 'strategy': 'whole_text'}}


def main():
    try:
        result = translate(json.load(sys.stdin))
    except Exception:
        # Do not log user text or exception messages that may contain it.
        result = {'error': 'model_failure'}
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
