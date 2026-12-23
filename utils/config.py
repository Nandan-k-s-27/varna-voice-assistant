"""
VARNA - Configuration loading.

The bundled config.json supplies the defaults. A config.json in the user data
folder may override any subset of them.
"""

import copy
import json
from functools import lru_cache

from utils.paths import resource_path, user_data_path


def _read(path) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as exc:
        # The logger depends on this module, so report on stderr.
        import sys
        if sys.stderr:
            print(f"Ignoring unreadable config {path}: {exc}", file=sys.stderr)
        return {}


def _merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = value
    return result


@lru_cache(maxsize=1)
def load_config() -> dict:
    """Return the merged configuration (cached, treat as read-only)."""
    bundled, user = resource_path("config.json"), user_data_path("config.json")
    config = _read(bundled)
    if user != bundled:
        config = _merge(config, _read(user))
    return config


def section(name: str) -> dict:
    """Return one config section, or an empty dict."""
    value = load_config().get(name, {})
    return value if isinstance(value, dict) else {}
