"""Environment-configured Obsidian vault publishing paths for research builders.

When LECTIONARY_VAULT_DIR is unset (or blank), vault publishing is skipped
just as if LECTIONARY_DISABLE_VAULT_PUBLISH=1 were set, without creating any
directories outside the repository.
"""
from __future__ import annotations

import os
from pathlib import Path

VAULT_DIR_ENV = 'LECTIONARY_VAULT_DIR'
LECTIONARY_REF_SUBPATH = 'Hermes/04-Reference/Coptic Orthodox Lessons/References/Lectionary'
LECTIONARY_PACKAGE_SUBPATH = f'{LECTIONARY_REF_SUBPATH}/Coptic Orthodox Lectionary Reference'
LECTIONARY_DATA_SUBPATH = f'{LECTIONARY_PACKAGE_SUBPATH}/data'


def env_flag(name: str) -> bool:
    return os.environ.get(name, '').strip().lower() in {'1', 'true', 'yes', 'on'}


def env_path(name: str, default: Path | None = None) -> Path | None:
    value = os.environ.get(name, '').strip()
    return Path(value).expanduser() if value else default


def vault_root() -> Path | None:
    return env_path(VAULT_DIR_ENV)


def resolve_vault_target(subpath: str, *, override_env: str | None = None) -> Path | None:
    if override_env:
        override = env_path(override_env)
        if override is not None:
            return override
    root = vault_root()
    return root / subpath if root is not None else None


def vault_publish_disabled(target: Path | None) -> bool:
    return env_flag('LECTIONARY_DISABLE_VAULT_PUBLISH') or target is None
