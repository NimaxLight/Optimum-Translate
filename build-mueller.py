
import gzip
import sqlite3
import time
from pathlib import Path
from contextlib import closing

BASE = Path(__file__).resolve().parent
DICT_DIR = BASE / "dictionaries"
SOURCE = DICT_DIR / "mueller/usr/share/dictd"

DESTINATION = DICT_DIR / "mueller.sqlite3"
TEMPORARY = DICT_DIR / "mueller.sqlite3.tmp"

ALPHABET = (
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "abcdefghijklmnopqrstuvwxyz0123456789+/"
)


def decode_number(value):
    result = 0

    for char in value:
        result = result * 64 + ALPHABET.index(char)

    return result


start = time.perf_counter()

with gzip.open(SOURCE / "mueller7.dict.dz", "rb") as file:
    data = file.read()

TEMPORARY.unlink(missing_ok=True)

with closing(sqlite3.connect(TEMPORARY)) as conn:

    conn.execute("""
        CREATE TABLE article (
            id INTEGER PRIMARY KEY,
            word TEXT NOT NULL,
            normalized TEXT NOT NULL,
            content TEXT NOT NULL,
            UNIQUE(word, content)
        )
    """)

    def records():
        with (SOURCE / "mueller7.index").open(
            encoding="utf-8"
        ) as file:

            for line in file:
                fields = line.rstrip("\n").split("\t")

                if len(fields) < 3:
                    continue

                word, offset, length = fields[:3]

                offset = decode_number(offset)
                length = decode_number(length)

                if offset + length > len(data):
                    raise ValueError(
                        f"Invalid article boundaries: {word}"
                    )

                article = data[
                    offset:offset + length
                ].decode("utf-8").strip()

                if article:
                    yield (
                        word,
                        word.strip().casefold(),
                        article
                    )

    conn.executemany("""
        INSERT OR IGNORE INTO article
            (word, normalized, content)
        VALUES (?, ?, ?)
    """, records())

    conn.execute("""
        CREATE INDEX idx_article_normalized
        ON article(normalized)
    """)

    conn.commit()

    count = conn.execute("""
        SELECT COUNT(*) FROM article
    """).fetchone()[0]

    words = conn.execute("""
        SELECT COUNT(DISTINCT normalized)
        FROM article
    """).fetchone()[0]

    integrity = conn.execute(
        "PRAGMA integrity_check"
    ).fetchone()[0]

    if integrity != "ok":
        raise RuntimeError(integrity)

TEMPORARY.replace(DESTINATION)

elapsed = time.perf_counter() - start

print(f"Articles: {count}")
print(f"Indexed words: {words}")
print(f"Integrity: {integrity}")
print(f"Size: {DESTINATION.stat().st_size / 1024**2:.2f} MiB")
print(f"Build time: {elapsed:.3f} s")
