import re
import sqlite3
import unicodedata
from contextlib import contextmanager
from pathlib import Path

from common.configuration import ConfigurationError, resource_path

POS = {
    'Noun': 'Существительное', 'Verb': 'Глагол', 'Adjective': 'Прилагательное',
    'Adverb': 'Наречие', 'Pronoun': 'Местоимение', 'Preposition': 'Предлог',
    'Conjunction': 'Союз', 'Interjection': 'Междометие', 'ProperNoun': 'Имя собственное',
    'сущ': 'Существительное', 'гл': 'Глагол', 'прил': 'Прилагательное', 'нареч': 'Наречие',
}

@contextmanager
def connect(path: Path):
    conn = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def clean_markup(text):
    return re.sub(r'\[\[([^\[\]]+)\]\]', lambda m: m.group(1).split('|')[-1], text or '').strip()


def normalize(text):
    # Match the existing reverse-index builder exactly.
    return unicodedata.normalize('NFC', text).replace('\u0301', '')


def translations(raw):
    unique = {}
    for value in (raw or '').split(' | '):
        value = clean_markup(value)
        if not value:
            continue
        key = normalize(value)
        if key not in unique or '\u0301' in value:
            unique[key] = value
    return list(unique.values())


def pos(lexentry):
    parts = (lexentry or '').rsplit('__', 2)
    code = parts[1] if len(parts) == 3 else None
    return code, POS.get(code, code) if code else None


def entry(row, mode, sense_language, values):
    code, label = pos(row['lexentry'])
    return {
        'origin': mode, 'headword': row['written_rep'], 'lexentry': row['lexentry'],
        'part_of_speech': code, 'part_of_speech_label': label,
        'sense': clean_markup(row['sense']) or None, 'sense_language': sense_language,
        'translations': values, 'score': row['score'], 'importance': row['importance'],
    }


def wikdict(root, word, source, target, reverse, directory="."):
    direction = f'{source}-{target}'
    opposite = f'{target}-{source}'
    with connect(resource_path(root, str(Path(directory) / f'{direction}.sqlite3'))) as conn:
        rows = []
        for query in dict.fromkeys((word, word.lower(), normalize(word), normalize(word.lower()))):
            rows = conn.execute('''SELECT written_rep, lexentry, sense, trans_list, score, is_good, importance
                FROM translation WHERE written_rep = ? ORDER BY is_good DESC, importance DESC, score DESC''', (query,)).fetchall()
            if rows:
                break
    direct = [entry(r, 'direct', source, vals) for r in rows
              if r['is_good'] == 1 and (vals := translations(r['trans_list']))]
    result = {'source': 'wikdict', 'status': 'ok' if direct else 'not_found',
              'direct': direct, 'reverse': [], 'weak_count': sum(r['is_good'] != 1 for r in rows),
              'reverse_status': 'not_requested'}
    if reverse == 'always' or (reverse == 'fallback' and not direct):
        try:
            with connect(resource_path(root, str(Path(directory) / f'{opposite}.reverse.sqlite3'))) as conn:
                key = normalize(' '.join(word.split())).casefold()
                rows = conn.execute('''SELECT DISTINCT written_rep, lexentry, sense, score, importance
                    FROM reverse_entry WHERE target = ? ORDER BY importance DESC, score DESC''', (key,)).fetchall()
            seen = set()
            for row in rows:
                key = (row['written_rep'], row['lexentry'], row['sense'])
                if key not in seen:
                    seen.add(key)
                    result['reverse'].append(entry(row, 'reverse', target, [row['written_rep']]))
            result['reverse_status'] = 'ok' if result['reverse'] else 'not_found'
            if result['reverse']:
                result['status'] = 'ok'
        except (sqlite3.Error, OSError, ConfigurationError, RuntimeError):
            result['reverse_status'] = 'unavailable'
            if not direct:
                result['status'] = 'unavailable'
    return result


def mueller(root, word, filename='mueller.sqlite3'):
    with connect(resource_path(root, filename)) as conn:
        rows = conn.execute('SELECT word, content FROM article WHERE normalized = ? ORDER BY id', (word.casefold(),)).fetchall()
    return {'source': 'mueller', 'status': 'ok' if rows else 'not_found',
            'articles': [dict(row) for row in rows]}
