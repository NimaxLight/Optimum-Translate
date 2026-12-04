"""Build WikDict reverse indexes from the validated dictionary registry."""
import argparse
import os
import sqlite3
import tempfile
import time
from pathlib import Path
from contextlib import closing

from common.configuration import ConfigurationError, load_registry, resource_path
from backend.dictionaries import normalize, translations as clean_translations, clean_markup

BASE_DIR = Path(__file__).resolve().parent
DICT_DIR = BASE_DIR / "dictionaries"


def plan_indexes(registry, root, source_id=None):
    """Plan all required indexes before writing; paths are confined to root."""
    root = Path(root).resolve()
    selected = [d for d in registry.dictionaries.values()
                if d.enabled and d.adapter == 'wikdict' and d.reverse_lookup]
    if source_id is not None:
        selected = [d for d in selected if d.id == source_id]
        if not selected:
            raise ConfigurationError('Selected dictionary is not an enabled reverse-enabled WikDict source')
    jobs = {}
    for d in selected:
        directory = Path(d.settings['directory'])
        for pair in d.directions:
            source, target = pair.split('-')
            # The backend searches the reverse index of the opposite direct database.
            opposite = f'{target}-{source}'
            direct = resource_path(root, str(directory / f'{opposite}.sqlite3'))
            destination_name = directory / f'{opposite}.reverse.sqlite3'
            destination = resource_path(root, str(destination_name))
            if (root / destination_name).is_symlink():
                raise ConfigurationError(f'{d.id}: reverse index destination must not be a symlink')
            if not direct.is_file():
                raise ConfigurationError(f'{d.id}: missing direct database: {direct}')
            if destination.exists() and not destination.is_file():
                raise ConfigurationError(f'{d.id}: reverse index destination is not a regular file')
            if direct == destination or (destination.exists() and direct.samefile(destination)):
                raise ConfigurationError(f'{d.id}: direct database and reverse index alias each other')
            if destination in jobs and jobs[destination][0] != direct:
                raise ConfigurationError(f'{d.id}: conflicting reverse index destinations')
            jobs[destination] = (direct, opposite)
    input_paths = {direct for direct, _ in jobs.values()}
    if input_paths.intersection(jobs):
        raise ConfigurationError('Reverse index destination overlaps a direct database')
    # Also reject aliasing any other existing input through a hard link.
    for destination in jobs:
        if destination.exists() and any(destination.samefile(path) for path in input_paths):
            raise ConfigurationError('Reverse index destination aliases a direct database')
    return [(direct, destination, direction) for destination, (direct, direction) in jobs.items()]


def build_index(source, destination, direction):
    """Build beside the destination, validate, then atomically replace it."""
    start = time.perf_counter()
    if destination.is_symlink() or source == destination or (destination.exists() and source.samefile(destination)):
        raise ConfigurationError('Unsafe reverse index destination')
    fd, filename = tempfile.mkstemp(prefix=f'.{destination.name}.', suffix='.tmp', dir=destination.parent)
    os.close(fd)
    temporary = Path(filename)
    try:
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

            if dst.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
                raise sqlite3.DatabaseError('Reverse index failed integrity check')

            count = dst.execute("""
                SELECT COUNT(*) FROM reverse_entry
            """).fetchone()[0]


        # mkstemp uses 0600; backend runs as a separate user and needs read access.
        temporary.chmod(0o644)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
        for suffix in ('-journal', '-wal', '-shm'):
            Path(str(temporary) + suffix).unlink(missing_ok=True)

    elapsed = time.perf_counter() - start
    size = destination.stat().st_size / 1024**2
    print(f"\n=== {direction.upper()} ===")
    print(f"Index: {destination}")
    print(f"Entries: {count}")
    print(f"Size: {size:.2f} MiB")
    print(f"Build time: {elapsed:.2f} s")
    return count


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--registry', type=Path, default=BASE_DIR / 'config' / 'registry.toml')
    parser.add_argument('--dictionary-dir', type=Path, default=DICT_DIR)
    parser.add_argument('--source', help='Build only the named reverse-enabled WikDict source')
    parser.add_argument('--dry-run', action='store_true', help='Validate paths and display the plan without writing')
    args = parser.parse_args(argv)
    try:
        jobs = plan_indexes(load_registry(args.registry), args.dictionary_dir, args.source)
        if not jobs:
            print('No enabled reverse-enabled WikDict sources.')
            return 0
        for source, destination, direction in jobs:
            print(f'{direction}: {source} -> {destination}')
        if not args.dry_run:
            for source, destination, direction in jobs:
                build_index(source, destination, direction)
        return 0
    except (ConfigurationError, sqlite3.Error, OSError, RuntimeError) as error:
        parser.exit(1, f'Index build failed: {error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
