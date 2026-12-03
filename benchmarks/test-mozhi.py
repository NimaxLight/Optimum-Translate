
import json
import time
import urllib.parse
import urllib.request
import urllib.error

API = "http://127.0.0.1:8099/api/translate"

ENGINES = [
    "google",
    "yandex",
    "duckduckgo",
    "reverso",
    "mymemory"
]

TESTS = [
    (
        "Technical", "en", "ru",
        "The connection was established successfully, "
        "but the remote host closed the session before "
        "the authentication process could be completed."
    ),
    (
        "Literary", "en", "ru",
        "The last rays of sunlight slipped through "
        "the trees, painting the quiet library in "
        "shades of gold and violet."
    ),
    (
        "Conversational", "en", "ru",
        "Don't get me wrong, I appreciate the effort, "
        "but you've got a long way to go before you "
        "can call it a finished product."
    ),
    (
        "Game dialogue", "en", "ru",
        "You picked the wrong pony to mess with. "
        "Now step aside before I lose my patience."
    ),
    (
        "Reverse translation", "ru", "en",
        "Мне бы хотелось разобраться в том, "
        "как устроена эта система, прежде чем "
        "пытаться что-либо в ней менять."
    )
]

for engine in ENGINES:
    print(f"\n=== {engine.upper()} ===", flush=True)

    durations = []

    for category, source, target, text in TESTS:
        params = urllib.parse.urlencode({
            "engine": engine,
            "from": source,
            "to": target,
            "text": text
        })

        print(f"\n--- {category} ---", flush=True)

        start = time.perf_counter()

        try:
            with urllib.request.urlopen(
                f"{API}?{params}",
                timeout=30
            ) as response:
                result = json.load(response)

            elapsed = time.perf_counter() - start

            translation = (
                result.get("translated-text") or ""
            ).strip()

            if not translation:
                print("EMPTY RESPONSE")
            else:
                durations.append(elapsed)

                print(f"Translation: {translation}")
                print(f"Time: {elapsed:.3f} s")

        except urllib.error.HTTPError as error:
            body = error.read().decode(
                "utf-8", errors="replace"
            )

            print(f"HTTP {error.code}: {body[:500]}")

            if (
                error.code == 429
                or "429" in body
                or "rate limited" in body.lower()
            ):
                print("Rate limit detected. Skipping engine.")
                break

        except Exception as error:
            print(f"ERROR: {error}")

        time.sleep(2)

    print("\n--- SUMMARY ---")
    print(f"Non-empty responses: {len(durations)}/{len(TESTS)}")

    if durations:
        print(
            f"Average: "
            f"{sum(durations)/len(durations):.3f} s"
        )
        print(f"Total: {sum(durations):.3f} s")
