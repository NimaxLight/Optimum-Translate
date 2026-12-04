"""Immutable declarations; no resource probing or engine execution."""
from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True, slots=True)
class Language:
    id: str
    name: str
    native_name: str
    codes: Mapping[str, str]

    def mozhi_code(self, provider: str, role: str) -> str | None:
        return self.codes.get(f'mozhi_{provider}_{role}', self.codes.get('mozhi'))


@dataclass(frozen=True, slots=True)
class Engine:
    id: str
    name: str
    adapter: str
    enabled: bool
    directions: tuple[str, ...]
    context_examples: bool
    comparison_default: bool
    settings: Mapping[str, str]
    models: Mapping[str, str]

    @property
    def mode(self) -> str:
        return 'online' if self.adapter in ('mozhi', 'deepl') else 'offline'

    @property
    def requires_confirmation(self) -> bool:
        return self.adapter == 'deepl'

    @property
    def managed(self) -> bool:
        return self.adapter == 'heavy'

    def supports(self, source: str, target: str) -> bool:
        return f'{source}-{target}' in self.directions


@dataclass(frozen=True, slots=True)
class Dictionary:
    id: str
    name: str
    adapter: str
    enabled: bool
    directions: tuple[str, ...]
    reverse_lookup: bool
    settings: Mapping[str, str]

    def supports(self, source: str, target: str) -> bool:
        return f'{source}-{target}' in self.directions


@dataclass(frozen=True, slots=True)
class Registry:
    schema_version: int
    languages: Mapping[str, Language]
    engines: Mapping[str, Engine]
    dictionaries: Mapping[str, Dictionary]

    def translators_for(self, source: str, target: str) -> tuple[Engine, ...]:
        return tuple(e for e in self.engines.values() if e.enabled and e.supports(source, target))

    def dictionaries_for(self, source: str, target: str) -> tuple[Dictionary, ...]:
        return tuple(d for d in self.dictionaries.values() if d.enabled and d.supports(source, target))
