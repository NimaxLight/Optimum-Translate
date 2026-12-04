"""Backend-only credential resolution. Never expose values in the catalog."""
import os
import re


def api_key(name):
    if not isinstance(name, str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,63}', name):
        return None
    value = os.environ.get('OPTIMUM_API_KEY_' + name.upper(), '')
    if not value or len(value) > 2048 or any(not 33 <= ord(c) <= 126 for c in value):
        return None
    return value
