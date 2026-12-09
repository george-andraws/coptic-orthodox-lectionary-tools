"""Resolve repository-relative source paths cited by evidence and policy files.

Older evidence, fingerprints and generated rows cite packaged sources as
``out/sources/<name>``. Those bytes now live once under ``sources/``; this
module maps the historical citation to the canonical file without rewriting
any hash-pinned evidence. Every other path is returned unchanged.
"""
from __future__ import annotations

from pathlib import Path, PurePosixPath

LEGACY_PACKAGED_DIR = 'out/sources'
_SPECIAL = {
    'KatamerosDatabase.sqlite': 'sources/katameros-api/Core/KatamerosDatabase.db',
    'lectionary_corrections.json': 'sources/lectionary_corrections.json',
}


def canonical_relative(relative: str) -> str:
    """Return the canonical repository-relative path for a cited source path."""
    text = str(relative)
    pure = PurePosixPath(text)
    if len(pure.parts) == 3 and '/'.join(pure.parts[:2]) == LEGACY_PACKAGED_DIR:
        name = pure.name
        if name == 'SOURCE_MANIFEST.json':
            return text
        return _SPECIAL.get(name, f'sources/pdfs/{name}')
    return text


def resolve(root: Path, relative: str) -> Path:
    """Return the file a cited repository-relative path refers to under root."""
    return Path(root) / canonical_relative(relative)
