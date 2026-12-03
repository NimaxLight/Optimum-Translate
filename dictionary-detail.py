
import re
import sqlite3
import sys
import time
import unicodedata
from pathlib import Path
from contextlib import closing

BASE_DIR = Path(__file__).resolve().parent
DICT_DIR = BASE_DIR / "dictionaries"

PARTS_OF_SPEECH = {
    "Noun": "Существительное",
    "Verb": "Глагол",
    "Adjective": "Прилагательное",
    "Adverb": "Наречие",
    "Pronoun": "Местоимение",
    "Preposition": "Предлог",
    "Conjunction": "Союз",
    "Interjection": "Междометие",
    "ProperNoun": "Имя собственное",
    "сущ": "Существительное",
    "гл": "Глагол",
    "прил": "Прилагательное",
    "нареч": "Наречие",
}

TEST_WORDS = {
    "en-ru": [
        "mare", "mane", "muzzle", "spell",
        "foal", "withers", "horn", "twilight",
        "give up"
    ],
    "ru-en": [
        "кобыла", "грива", "заклинание",
        "холка", "поток", "сумерки"
    ]
}


def clean_markup(text):
    return re.sub(
        r"\[\[([^\[\]]+)\]\]",
        lambda m: m.group(1).split("|")[-1],
        text
    ).strip()


def normalize(text):
    return unicodedata.normalize(
        "NFC", text
    ).replace("\u0301", "")


def clean_translations(raw):
    unique = {}

    for item in (raw or "").split(" | "):
        item = clean_markup(item)

        if not item:
            continue

        key = normalize(item)

        if key not in unique:
            unique[key] = item

        elif "\u0301" in item:
            unique[key] = item

    return list(unique.values())


def get_part_of_speech(lexentry):
    if not lexentry:
        return "Не определено"

    parts = lexentry.rsplit("__", 2)

    if len(parts) != 3:
        return "Не определено"

    return PARTS_OF_SPEECH.get(parts[1], parts[1])


def lookup(conn, word):
    rows = []

    for query in dict.fromkeys(
        (word.strip(), word.strip().lower())
    ):
        rows = conn.execute("""
            SELECT lexentry, sense, trans_list,
                   score, is_good, importance
            FROM translation
            WHERE written_rep = ?
            ORDER BY
                is_good DESC,
                importance DESC,
                score DESC
        """, (query,)).fetchall()

        if rows:
            break

    entries = []
    weak_count = 0

    for row in rows:
        if row["is_good"] != 1:
            weak_count += 1
            continue

        translations = clean_translations(
            row["trans_list"]
        )

        if not translations:
            continue

        entries.append({
            "part_of_speech": get_part_of_speech(
                row["lexentry"]
            ),
            "sense": clean_markup(row["sense"] or ""),
            "translations": translations,
            "score": row["score"],
            "importance": row["importance"]
        })

    return entries, weak_count

def reverse_lookup(conn, word):
    target = normalize(
        " ".join(word.split())
    ).casefold()

    rows = conn.execute("""
        SELECT DISTINCT
            written_rep, lexentry, sense,
            score, importance
        FROM reverse_entry
        WHERE target = ?
        ORDER BY importance DESC, score DESC
    """, (target,))

    entries = []
    seen = set()

    for row in rows:
        key = (
            row["written_rep"],
            row["lexentry"],
            row["sense"]
        )

        if key in seen:
            continue

        seen.add(key)

        entries.append({
            "word": row["written_rep"],
            "part_of_speech": get_part_of_speech(
                row["lexentry"]
            ),
            "sense": row["sense"],
            "score": row["score"],
            "importance": row["importance"]
        })

    return entries

def print_entry(conn, word, reverse_conn=None):
    start = time.perf_counter()

    entries, weak_count = lookup(conn, word)

    print(f"\n=== {word} ===")

    if not entries:
        print("Надёжные переводы не найдены.")

    for index, entry in enumerate(entries, 1):
        print(f"\n{index}. {entry['part_of_speech']}")

        if entry["sense"]:
            print(f"   Значение: {entry['sense']}")

        print(
            "   Перевод: "
            + ", ".join(entry["translations"])
        )

        print(f"   Score: {entry['score']}")

    if not entries and reverse_conn is not None:
        reverse_entries = reverse_lookup(
            reverse_conn, word
        )

        if reverse_entries:
            print("\n--- Обратный словарный поиск ---")

            for entry in reverse_entries:
                print(
                    f"\n   {entry['word']} "
                    f"({entry['part_of_speech']})"
                )

                if entry["sense"]:
                    print(f"   Значение: {entry['sense']}")

                print(f"   Score: {entry['score']}")
        else:
            print("\nОбратный поиск не дал результатов.")

    if weak_count:
        print(
            f"\nСкрыто ненадёжных записей: {weak_count}"
        )

    elapsed = (time.perf_counter() - start) * 1000

    print(f"\nВремя поиска: {elapsed:.2f} ms")

def main():
    if len(sys.argv) < 3 or sys.argv[1] not in TEST_WORDS:
        sys.exit(
            "Usage: python3 dictionary-detail.py "
            "en-ru|ru-en WORD|--test"
        )

    direction = sys.argv[1]
    query = " ".join(sys.argv[2:])
    path = DICT_DIR / f"{direction}.sqlite3"

    if not path.is_file():
        sys.exit(f"Dictionary not found: {path}")

    with closing(sqlite3.connect(
        path.as_uri() + "?mode=ro", uri=True
    )) as conn:
        conn.row_factory = sqlite3.Row

        words = (
            TEST_WORDS[direction]
            if query == "--test"
            else [query]
        )

        reverse_direction = (
            "ru-en" if direction == "en-ru"
            else "en-ru"
        )

        reverse_path = (
            DICT_DIR / f"{reverse_direction}.reverse.sqlite3"
        )

        with closing(sqlite3.connect(
            reverse_path.as_uri() + "?mode=ro",
            uri=True
        )) as reverse_conn:

            reverse_conn.row_factory = sqlite3.Row

            for word in words:
                print_entry(conn, word, reverse_conn)


if __name__ == "__main__":
    main()
