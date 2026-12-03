
import sqlite3
import runpy
import time
from pathlib import Path
from contextlib import closing

BASE_DIR = Path(__file__).resolve().parent
DICT_DIR = BASE_DIR / "dictionaries"

helpers = runpy.run_path(
    str(BASE_DIR / "dictionary-detail.py")
)

normalize = helpers["normalize"]
clean_translations = helpers["clean_translations"]
clean_markup = helpers["clean_markup"]


def build_index(direction):
    source = DICT_DIR / f"{direction}.sqlite3"
    destination = DICT_DIR / f"{direction}.reverse.sqlite3"
    temporary = DICT_DIR / f"{direction}.reverse.tmp"

    temporary.unlink(missing_ok=True)

    start = time.perf_counter()

    with closing(sqlite3.connect(
        source.as_uri() + "?mode=ro", uri=True
    )) as src, closing(sqlite3.connect(temporary)) as dst:

        src.row_factory = sqlite3.Row

        dst.execute("""
            CREATE TABLE reverse_entry (
                target TEXT NOT NULL,
                written_rep TEXT NOT NULL,
                lexentry TEXT,
                sense TEXT,
                score REAL,
                importance REAL
            )
        """)

        def records():
            rows = src.execute("""
                SELECT written_rep, lexentry, sense,
                       trans_list, score, importance
                FROM translation
                WHERE is_good = 1
            """)

            for row in rows:
                if not row["written_rep"]:
                    continue

                for item in clean_translations(
                    row["trans_list"]
                ):
                    target = normalize(
                        " ".join(item.split())
                    ).casefold()

                    if not target:
                        continue

                    yield (
                        target,
                        row["written_rep"],
                        row["lexentry"],
                        clean_markup(row["sense"] or ""),
                        row["score"],
                        row["importance"]
                    )

        dst.executemany("""
            INSERT INTO reverse_entry
            VALUES (?, ?, ?, ?, ?, ?)
        """, records())

        dst.execute("""
            CREATE INDEX idx_reverse_target
            ON reverse_entry(target)
        """)

        dst.commit()

        count = dst.execute("""
            SELECT COUNT(*) FROM reverse_entry
        """).fetchone()[0]

    temporary.replace(destination)

    elapsed = time.perf_counter() - start
    size = destination.stat().st_size / 1024**2

    print(f"\n=== {direction.upper()} ===")
    print(f"Entries: {count}")
    print(f"Size: {size:.2f} MiB")
    print(f"Build time: {elapsed:.2f} s")


for direction in ("en-ru", "ru-en"):
    build_index(direction)
