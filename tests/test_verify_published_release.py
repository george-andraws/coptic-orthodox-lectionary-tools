"""Tests for scripts/verify_published_release.py."""
from __future__ import annotations

import copy
import io
import json
import tarfile
from pathlib import Path

import pytest

from scripts.generate_release_receipt import generate_receipt
from scripts.verify_package_integrity import REQUIRED_PACKAGE_FILES
from scripts.verify_published_release import (
    verify_published_data,
    verify_published_release,
)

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


def _build_full_synthetic_tarball(tmp_path: Path, version: str = "1.3.99") -> Path:
    tarball_path = tmp_path / f"andraws-lectionary-data-{version}.tgz"
    files: dict[str, bytes] = {}
    for rel in sorted(REQUIRED_PACKAGE_FILES):
        if rel == "package.json":
            files[f"package/{rel}"] = json.dumps(
                {
                    "name": "@andraws/lectionary-data",
                    "version": version,
                    "repository": {
                        "type": "git",
                        "url": "git+https://github.com/george-andraws/coptic-orthodox-lectionary-tools.git",
                    },
                }
            ).encode("utf-8")
        elif rel == "meta.json":
            files[f"package/{rel}"] = json.dumps(
                {"source_repo_commit": "a" * 40, "source_tree_dirty": False}
            ).encode("utf-8")
        else:
            files[f"package/{rel}"] = f"synthetic-{rel}\n".encode("utf-8")

    with tarfile.open(tarball_path, "w:gz") as archive:
        for name, payload in files.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(payload)
            info.mode = 0o644
            info.mtime = 0
            archive.addfile(info, io.BytesIO(payload))
    return tarball_path


def test_offline_verify_published_schema_v1_pass_and_mismatches(tmp_path: Path) -> None:
    version = "1.3.99"
    tarball = _build_full_synthetic_tarball(tmp_path, version=version)
    receipt = generate_receipt(version, tarball, skip_integrity=True)
    view = {
        "version": version,
        "dist.integrity": receipt["archive"]["integrity"],
        "dist.shasum": receipt["archive"]["sha1"],
        "dist.tarball": receipt["archive"]["registry_url"],
    }
    tags = {"latest": version}

    ok = verify_published_data(version, receipt, tarball, view, tags)
    assert ok["status"] == "pass"
    assert all(c["passed"] for c in ok["checks"])

    bad_integrity = verify_published_data(
        version,
        receipt,
        tarball,
        {**view, "dist.integrity": "sha512-wrong=="},
        tags,
    )
    assert bad_integrity["status"] == "fail"
    assert any(c["name"] == "registry_dist_matches" and not c["passed"] for c in bad_integrity["checks"])

    bad_shasum = verify_published_data(
        version,
        receipt,
        tarball,
        {**view, "dist.shasum": "0" * 40},
        tags,
    )
    assert bad_shasum["status"] == "fail"
    assert any(c["name"] == "registry_dist_matches" and not c["passed"] for c in bad_shasum["checks"])

    bad_latest = verify_published_data(version, receipt, tarball, view, {"latest": "1.3.98"})
    assert bad_latest["status"] == "fail"
    assert any(c["name"] == "registry_latest_tag" and not c["passed"] for c in bad_latest["checks"])

    bad_member_receipt = copy.deepcopy(receipt)
    bad_member_receipt["archive"]["members"]["package/README.md"]["sha256"] = "0" * 64
    bad_member = verify_published_data(version, bad_member_receipt, tarball, view, tags)
    assert bad_member["status"] == "fail"
    assert any(c["name"] == "receipt_members" and not c["passed"] for c in bad_member["checks"])


def test_offline_verify_published_compact_receipt_and_extra_file(tmp_path: Path) -> None:
    version = "1.3.99"
    tarball = _build_full_synthetic_tarball(tmp_path, version=version)
    full = generate_receipt(version, tarball, skip_integrity=True)
    compact = {
        "package": "@andraws/lectionary-data",
        "version": version,
        "latest": version,
        "url": full["archive"]["registry_url"],
        "sha256": full["archive"]["sha256"],
        "integrity": full["archive"]["integrity"],
        "identical_bytes": full["archive"]["bytes"],
    }
    view = {
        "version": version,
        "dist.integrity": full["archive"]["integrity"],
        "dist.shasum": full["archive"]["sha1"],
        "dist.tarball": full["archive"]["registry_url"],
    }
    ok = verify_published_data(version, compact, tarball, view, {"latest": version})
    assert ok["status"] == "pass"

    extra_tarball = tmp_path / "extra.tgz"
    with tarfile.open(tarball, "r:gz") as src, tarfile.open(extra_tarball, "w:gz") as dst:
        for member in src.getmembers():
            dst.addfile(member, src.extractfile(member))
        extra_info = tarfile.TarInfo(name="package/unexpected.txt")
        extra_info.size = 4
        extra_info.mode = 0o644
        dst.addfile(extra_info, io.BytesIO(b"junk"))

    bad = verify_published_data(version, compact, extra_tarball, view, {"latest": version})
    assert bad["status"] == "fail"
    assert any(c["name"] == "tarball_file_set" and not c["passed"] for c in bad["checks"])


def test_online_verify_published_1_3_13() -> None:
    try:
        report = verify_published_release("1.3.13")
    except RuntimeError as exc:
        msg = str(exc).casefold()
        if any(marker in msg for marker in NETWORK_ERROR_MARKERS):
            pytest.skip(f"Network unavailable verifying 1.3.13: {exc}")
        raise
    assert report["status"] == "pass"
    assert report["member_count"] == 11
