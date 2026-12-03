
import json
import resource
import sys
import time
from pathlib import Path

import ctranslate2
import sentencepiece as spm


BASE = Path(__file__).resolve().parents[1]
MODELS = BASE / "models/opus-mt"

TESTS = {
    "en-ru": [
        (
            "Technical",
            "The connection was established successfully, "
            "but the remote host closed the session before "
            "the authentication process could be completed."
        ),
        (
            "Literary",
            "The last rays of sunlight slipped through "
            "the trees, painting the quiet library in "
            "shades of gold and violet."
        ),
        (
            "Conversational",
            "Don't get me wrong, I appreciate the effort, "
            "but you've got a long way to go before you "
            "can call it a finished product."
        ),
        (
            "Game dialogue",
            "You picked the wrong pony to mess with. "
            "Now step aside before I lose my patience."
        )
    ],
    "ru-en": [
        (
            "Conversational",
            "Мне бы хотелось разобраться в том, "
            "как устроена эта система, прежде чем "
            "пытаться что-либо в ней менять."
        )
    ]
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in TESTS:
        sys.exit("Usage: test-opus.py en-ru|ru-en [text]")

    direction = sys.argv[1]
    model_path = MODELS / f"{direction}-int8"

    with (model_path / "generation_config.json").open() as f:
        generation_config = json.load(f)

    beam_size = int(generation_config.get("num_beams", 4))

    start = time.perf_counter()

    source_sp = spm.SentencePieceProcessor(
        model_file=str(model_path / "source.spm")
    )

    target_sp = spm.SentencePieceProcessor(
        model_file=str(model_path / "target.spm")
    )

    translator = ctranslate2.Translator(
        str(model_path),
        device="cpu",
        compute_type="int8",
        inter_threads=1,
        intra_threads=2
    )

    load_time = time.perf_counter() - start

    print(f"\n=== OPUS-MT: {direction.upper()} ===")
    print(f"Model loading: {load_time:.3f} s")
    print(f"Beam size: {beam_size}")
    print(f"Compute type: {translator.compute_type}")

    def translate(text):
        tokens = source_sp.encode(
            text, out_type=str
        ) + ["</s>"]

        if len(tokens) > 512:
            raise ValueError("Input exceeds 512 tokens")

        result = translator.translate_batch(
            [tokens],
            beam_size=beam_size,
            max_input_length=512,
            max_decoding_length=256
        )[0]

        output = result.hypotheses[0]

        translation = target_sp.decode([
            token for token in output
            if token not in ("</s>", "<pad>")
        ])

        return translation, len(output)

    tests = (
        [("Custom", " ".join(sys.argv[2:]))]
        if len(sys.argv) > 2
        else TESTS[direction]
    )

    durations = []
    completed = 0

    for category, text in tests:
        start = time.perf_counter()

        translation, output_tokens = translate(text)

        elapsed = time.perf_counter() - start
        durations.append(elapsed)

        print(f"\n--- {category} ---")
        print(f"Source: {text}")
        print(f"Translation: {translation}")
        print(f"Time: {elapsed:.3f} s")
        print(f"Output tokens: {output_tokens}")

        if output_tokens >= 256:
            print("WARNING: Possible output truncation")
        elif translation.strip():
            completed += 1

    peak_ram = (
        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        / 1024
    )

    print("\n=== SUMMARY ===")
    print(f"Completed: {completed}/{len(tests)}")
    print(f"Average: {sum(durations)/len(durations):.3f} s")
    print(f"Total translation time: {sum(durations):.3f} s")
    print(f"Peak process RAM: {peak_ram:.2f} MiB")


if __name__ == "__main__":
    main()
