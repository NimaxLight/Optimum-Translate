"""Load a versioned registry with strict, adapter-specific validation."""
import re
import tomllib
from pathlib import Path, PurePosixPath
from types import MappingProxyType

from .registry import Dictionary, Engine, Language, Registry


class ConfigurationError(ValueError):
    """Invalid registry structure, not an unavailable resource."""


ID = re.compile(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*')
LANGUAGE_ID = re.compile(r'[a-z]{2,3}(?:_[a-z0-9]+)*')
CODE = re.compile(r'[a-z][a-z0-9_]*')
SOCKET = re.compile(r'[a-z0-9][a-z0-9_-]*\.sock')
REPOSITORY = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*')


def require(condition, where, reason):
    if not condition:
        raise ConfigurationError(f'{where}: {reason}')


def table(value, where, required=(), optional=()):
    require(isinstance(value, dict), where, 'expected a table')
    require(set(required) <= value.keys(), where, 'missing required fields')
    require(value.keys() <= set(required) | set(optional), where, 'unknown fields')
    return value


def string(value, where):
    require(isinstance(value, str) and bool(value.strip()) and value == value.strip()
            and all(c.isprintable() for c in value), where, 'expected a nonempty printable string')
    return value


def flag(value, where):
    require(type(value) is bool, where, 'expected a boolean')
    return value


def identifier(value, where, pattern=ID):
    require(isinstance(value, str) and len(value) <= 64 and pattern.fullmatch(value),
            where, 'invalid identifier')
    return value


def relative_path(value, where, allow_dot=False):
    value = string(value, where)
    path = PurePosixPath(value)
    require(not path.is_absolute() and '\\' not in value and ':' not in value
            and '..' not in path.parts and str(path) == value
            and (value != '.' or allow_dot), where, 'expected a safe relative POSIX path')
    return value


def resource_path(root, relative):
    """Resolve at use time, rejecting symlinks that escape the resource root."""
    relative_path(relative, 'resource path', allow_dot=True)
    root = Path(root).resolve()
    result = (root / relative).resolve()
    require(result.is_relative_to(root), 'resource path', 'path escapes resource root')
    return result


def mapping(value):
    return MappingProxyType(dict(value))


def named_tables(value, where, pattern=ID):
    require(isinstance(value, dict), where, 'expected a table')
    for key, entry in value.items():
        identifier(key, where, pattern)
        yield key, entry


def directions(value, languages, where):
    require(isinstance(value, list) and bool(value), where, 'expected nonempty direction list')
    result = []
    for pair in value:
        require(isinstance(pair, str), where, 'expected source-target string')
        parts = pair.split('-')
        require(len(parts) == 2 and parts[0] != parts[1] and all(p in languages for p in parts),
                where, 'invalid or unknown language direction')
        require(pair not in result, where, 'duplicate direction')
        result.append(pair)
    return tuple(result)


def read_languages(raw):
    result = {}
    for key, entry in named_tables(raw, 'languages', LANGUAGE_ID):
        where = f'languages.{key}'
        table(entry, where, ('name', 'native_name'), ('codes',))
        codes = {k: string(v, where + '.codes') for k, v in named_tables(entry.get('codes', {}), where + '.codes', CODE)}
        result[key] = Language(key, string(entry['name'], where), string(entry['native_name'], where), mapping(codes))
    require(len(result) >= 2, 'languages', 'at least two languages required')
    return result


def read_engines(raw, languages):
    result, sockets = {}, set()
    for key, entry in named_tables(raw, 'engines'):
        where = f'engines.{key}'
        table(entry, where, ('name', 'adapter', 'directions', 'settings'),
              ('enabled', 'context_examples', 'comparison_default', 'models'))
        adapter = entry['adapter']
        pairs = directions(entry['directions'], languages, where)
        settings = entry['settings']
        models = entry.get('models', {})
        examples = flag(entry.get('context_examples', False), where)
        require(adapter in ('mozhi', 'deepl', 'opus', 'heavy'), where, 'unknown adapter')
        require(isinstance(models, dict), where, 'expected models table')
        if adapter == 'mozhi':
            table(settings, where + '.settings', ('provider',))
            provider = identifier(settings['provider'], where)
            require(not examples or provider == 'reverso', where, 'adapter does not implement context examples for this provider')
            for pair in pairs:
                source, target = pair.split('-')
                require(languages[source].mozhi_code(provider, 'source') and languages[target].mozhi_code(provider, 'target'),
                        where, 'missing Mozhi language code')
        elif adapter == 'deepl':
            table(settings, where + '.settings', ('plan', 'credential'), ('transport',))
            require(settings['plan'] in ('free', 'pro'), where, 'invalid DeepL plan')
            identifier(settings['credential'], where, CODE)
            if 'transport' in settings:
                identifier(settings['transport'], where, CODE)
            require(not examples, where, 'DeepL does not implement context examples')
            require(not flag(entry.get('comparison_default', False), where), where, 'quota engine cannot be selected by default')
            for pair in pairs:
                source, target = pair.split('-')
                require(languages[source].codes.get('deepl_source') and languages[target].codes.get('deepl_target'),
                        where, 'missing DeepL language code')
        elif adapter == 'opus':
            table(settings, where + '.settings', ('socket',))
            require(set(models) == set(pairs), where, 'OPUS requires one model per direction')
            for value in models.values():
                relative_path(value, where + '.models')
        else:
            require(isinstance(settings, dict), where, 'expected settings table')
            profile = settings.get('profile')
            if profile == 'nllb-api':
                table(settings, where + '.settings', ('profile', 'socket', 'repository'))
                repo = string(settings['repository'], where)
                require(REPOSITORY.fullmatch(repo) and '..' not in repo, where, 'invalid model repository')
                for pair in pairs:
                    require(all('nllb' in languages[p].codes for p in pair.split('-')), where, 'missing NLLB language code')
            elif profile == 'hunyuan-llama':
                table(settings, where + '.settings', ('profile', 'socket', 'model'))
                model = relative_path(settings['model'], where)
                require(model.endswith('.gguf'), where, 'expected GGUF model')
                for pair in pairs:
                    require('hunyuan' in languages[pair.split('-')[1]].codes, where, 'missing Hunyuan target language name')
            else:
                raise ConfigurationError(f'{where}: unknown heavy profile')
        if adapter != 'opus':
            require(not models, where, 'models table is only supported by OPUS')
        if adapter in ('opus', 'heavy'):
            require(not examples, where, 'adapter does not implement context examples')
            socket = identifier(settings['socket'], where, SOCKET)
            identity = (adapter, socket)
            require(identity not in sockets, where, 'duplicate socket')
            sockets.add(identity)
        result[key] = Engine(key, string(entry['name'], where), adapter, flag(entry.get('enabled', True), where), pairs,
                             examples, flag(entry.get('comparison_default', False), where), mapping(settings), mapping(models))
    return result


def read_dictionaries(raw, languages):
    result = {}
    for key, entry in named_tables(raw, 'dictionaries'):
        where = f'dictionaries.{key}'
        table(entry, where, ('name', 'adapter', 'directions', 'settings'), ('enabled', 'reverse_lookup'))
        adapter = entry['adapter']
        settings = entry['settings']
        reverse = flag(entry.get('reverse_lookup', False), where)
        if adapter == 'wikdict':
            table(settings, where + '.settings', ('directory',))
            relative_path(settings['directory'], where, allow_dot=True)
        elif adapter == 'mueller':
            table(settings, where + '.settings', ('file',))
            relative_path(settings['file'], where)
            require(not reverse, where, 'adapter does not implement reverse lookup')
        else:
            raise ConfigurationError(f'{where}: unknown dictionary adapter')
        result[key] = Dictionary(key, string(entry['name'], where), adapter, flag(entry.get('enabled', True), where),
                                 directions(entry['directions'], languages, where), reverse, mapping(settings))
    return result


def parse_registry(raw):
    table(raw, 'registry', ('schema_version', 'languages', 'engines', 'dictionaries'))
    require(type(raw['schema_version']) is int and raw['schema_version'] == 1, 'registry', 'unsupported schema version')
    languages = read_languages(raw['languages'])
    return Registry(1, mapping(languages), mapping(read_engines(raw['engines'], languages)),
                    mapping(read_dictionaries(raw['dictionaries'], languages)))


def load_registry(path):
    try:
        with Path(path).open('rb') as stream:
            raw = tomllib.load(stream)
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
        raise ConfigurationError('registry: unable to read valid TOML') from error
    return parse_registry(raw)
