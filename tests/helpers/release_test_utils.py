"""Shared network-skip and npm-pack helpers for release tests."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

NETWORK_ERROR_MARKERS = (
    "enotfound",
    "eai_again",
    "etimedout",
    "econnreset",
    "econnrefused",
    "enetunreach",
    "fetcherror",
    "network",
    "socket hang up",
)


def is_network_error(text: str) -> bool:
    lowered = text.casefold()
    return any(marker in lowered for marker in NETWORK_ERROR_MARKERS)


def pack_from_registry(spec: str, dest_dir: Path, root: Path) -> Path:
    proc = subprocess.run(
        ["npm", "pack", spec, "--pack-destination", str(dest_dir), "--ignore-scripts"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        if is_network_error(f"{proc.stdout}\n{proc.stderr}"):
            pytest.skip(f"Network unavailable fetching {spec}: {proc.stderr.strip()}")
        raise AssertionError(f"npm pack {spec} failed unexpectedly: {proc.stderr}")
    tarballs = list(dest_dir.glob("*.tgz"))
    assert len(tarballs) == 1, f"Expected 1 tarball in {dest_dir}, found {tarballs}"
    return tarballs[0]
