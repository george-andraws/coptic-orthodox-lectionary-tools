"""Tests for scripts/generate_release_receipt.py."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import subprocess
import tarfile
from pathlib import Path

import pytest

from scripts.generate_release_receipt import (
    TODO_OWNER,
    generate_receipt,
)
from scripts.verify_package_integrity import REQUIRED_PACKAGE_FILES

ROOT = Path(__file__).resolve().parents[1]
RELEASES_DIR = ROOT / "docs" / "releases"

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


def _write_synthetic_tarball(
    tarball_path: Path,
    files: dict[str, bytes],
    *,
    raw_members: list[tuple[str, bytes]] | None = None,
) -> Path:
    with tarfile.open(tarball_path, "w:gz") as archive:
        entries = list(files.items()) if raw_members is None else raw_members
        for name, payload in entries:
            info = tarfile.TarInfo(name=name)
            info.size = len(payload)
            info.mode = 0o644
            info.mtime = 0
            archive.addfile(info, io.BytesIO(payload))
    return tarball_path


def _pack_from_registry(spec: str, dest_dir: Path) -> Path:
    proc = subprocess.run(
        ["npm", "pack", spec, "--pack-destination", str(dest_dir), "--ignore-scripts"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        combined = f"{proc.stdout}\n{proc.stderr}".casefold()
        if any(marker in combined for marker in NETWORK_ERROR_MARKERS):
            pytest.skip(f"Network unavailable fetching {spec}: {proc.stderr.strip()}")
        raise AssertionError(f"npm pack {spec} failed unexpectedly: {proc.stderr}")
    tarballs = list(dest_dir.glob("*.tgz"))
    assert len(tarballs) == 1, f"Expected 1 tarball in {dest_dir}, found {tarballs}"
    return tarballs[0]


def test_offline_synthetic_receipt_and_cli(tmp_path: Path) -> None:
    package_json = json.dumps(
        {
            "name": "@andraws/lectionary-data",
            "version": "9.9.9",
            "repository": {
                "type": "git",
                "url": "git+https://github.com/george-andraws/coptic-orthodox-lectionary-tools.git",
            },
        },
        indent=2,
    ).encode("utf-8")
    meta_json = json.dumps(
        {
            "source_repo_commit": "0" * 40,
            "source_tree_dirty": False,
        },
        indent=2,
    ).encode("utf-8")
    readme = b"# Synthetic Test Package\n"

    tarball = _write_synthetic_tarball(
        tmp_path / "synthetic-9.9.9.tgz",
        {
            "package/package.json": package_json,
            "package/meta.json": meta_json,
            "package/README.md": readme,
        },
    )
    raw = tarball.read_bytes()
    expected_sha1 = hashlib.sha1(raw).hexdigest()
    expected_sha256 = hashlib.sha256(raw).hexdigest()
    expected_integrity = "sha512-" + base64.b64encode(hashlib.sha512(raw).digest()).decode("ascii")

    receipt = generate_receipt("9.9.9", tarball, skip_integrity=True)
    assert receipt["schema_version"] == 1
    assert receipt["package"] == "@andraws/lectionary-data"
    assert receipt["version"] == "9.9.9"
    assert receipt["predecessor"] == "1.3.13"
    assert receipt["repository"] == "https://github.com/george-andraws/coptic-orthodox-lectionary-tools"
    assert receipt["archive"]["registry_url"] == "https://registry.npmjs.org/@andraws/lectionary-data/-/lectionary-data-9.9.9.tgz"
    assert receipt["archive"]["bytes"] == len(raw)
    assert receipt["archive"]["sha1"] == expected_sha1
    assert receipt["archive"]["sha256"] == expected_sha256
    assert receipt["archive"]["integrity"] == expected_integrity
    assert receipt["archive"]["members"] == {
        "package/README.md": {
            "sha256": hashlib.sha256(readme).hexdigest(),
            "bytes": len(readme),
        },
        "package/meta.json": {
            "sha256": hashlib.sha256(meta_json).hexdigest(),
            "bytes": len(meta_json),
        },
        "package/package.json": {
            "sha256": hashlib.sha256(package_json).hexdigest(),
            "bytes": len(package_json),
        },
    }
    assert receipt["provenance"] == {
        "source_commit": "0" * 40,
        "metadata_commit": TODO_OWNER,
        "source_tree_dirty": False,
        "qualification": TODO_OWNER,
    }
    assert receipt["verification"] == {
        "registry_latest": TODO_OWNER,
        "registry_shasum": TODO_OWNER,
        "installed_member_mismatches": TODO_OWNER,
        "package_integrity": TODO_OWNER,
        "full_python_suite": TODO_OWNER,
        "full_node_suite": TODO_OWNER,
    }
    assert receipt["limits"] == [TODO_OWNER]

    out_path = tmp_path / "out-receipt.json"
    cli = subprocess.run(
        [
            "npm",
            "run",
            "--silent",
            "release:receipt",
            "--",
            "--version",
            "9.9.9",
            "--tarball",
            str(tarball),
            "--output",
            str(out_path),
            "--skip-integrity",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert cli.returncode == 0, cli.stderr
    assert json.loads(cli.stdout) == receipt
    assert json.loads(out_path.read_text(encoding="utf-8")) == receipt


def test_offline_rejects_version_mismatch_and_unsafe_paths(tmp_path: Path) -> None:
    bad_ver_tar = _write_synthetic_tarball(
        tmp_path / "wrong-ver.tgz",
        {
            "package/package.json": json.dumps({"name": "@andraws/lectionary-data", "version": "1.0.0"}).encode("utf-8"),
        },
    )
    with pytest.raises(ValueError, match="does not match --version"):
        generate_receipt("9.9.9", bad_ver_tar, skip_integrity=True)

    traversal_tar = _write_synthetic_tarball(
        tmp_path / "traversal.tgz",
        {},
        raw_members=[
            ("package/package.json", json.dumps({"name": "@andraws/lectionary-data", "version": "9.9.9"}).encode("utf-8")),
            ("package/../evil.txt", b"nope"),
        ],
    )
    with pytest.raises(ValueError, match="Unsafe tarball member path"):
        generate_receipt("9.9.9", traversal_tar, skip_integrity=True)


def _assert_1_3_13_artifact_fields(receipt: dict, committed: dict) -> None:
    assert receipt["package"] == committed["package"]
    assert receipt["version"] == committed["version"]
    assert receipt["predecessor"] == "1.3.12"
    assert receipt["archive"]["registry_url"] == committed["url"]
    assert receipt["archive"]["bytes"] == committed["identical_bytes"]
    assert receipt["archive"]["sha256"] == committed["sha256"]
    assert receipt["archive"]["integrity"] == committed["integrity"]
    assert receipt["provenance"]["source_commit"] == committed["clean_source_commit"]
    assert receipt["provenance"]["source_tree_dirty"] is False
    assert {k.removeprefix("package/") for k in receipt["archive"]["members"]} == REQUIRED_PACKAGE_FILES


def test_golden_receipt_matches_published_1_3_13_artifact_fields(tmp_path: Path) -> None:
    committed = json.loads((RELEASES_DIR / "lectionary-data-1.3.13.json").read_text(encoding="utf-8"))
    tarball = _pack_from_registry("@andraws/lectionary-data@1.3.13", tmp_path)

    raw = tarball.read_bytes()
    actual_sha256 = hashlib.sha256(raw).hexdigest()
    actual_integrity = "sha512-" + base64.b64encode(hashlib.sha512(raw).digest()).decode("ascii")
    assert actual_sha256 == committed["sha256"]
    assert actual_integrity == committed["integrity"]
    assert len(raw) == committed["identical_bytes"]

    receipt = generate_receipt("1.3.13", tarball, skip_integrity=True)
    _assert_1_3_13_artifact_fields(receipt, committed)
    assert receipt["verification"]["package_integrity"] == TODO_OWNER


@pytest.mark.slow
def test_golden_receipt_matches_published_1_3_13_full_integrity(tmp_path: Path) -> None:
    committed = json.loads((RELEASES_DIR / "lectionary-data-1.3.13.json").read_text(encoding="utf-8"))
    tarball = _pack_from_registry("@andraws/lectionary-data@1.3.13", tmp_path)

    receipt = generate_receipt("1.3.13", tarball)
    _assert_1_3_13_artifact_fields(receipt, committed)
    assert receipt["verification"]["package_integrity"] == "pass"


def test_golden_receipt_matches_committed_1_3_12_members(tmp_path: Path) -> None:
    committed = json.loads((RELEASES_DIR / "lectionary-data-1.3.12.json").read_text(encoding="utf-8"))
    tarball = _pack_from_registry("@andraws/lectionary-data@1.3.12", tmp_path)

    receipt = generate_receipt("1.3.12", tarball, skip_integrity=True)
    assert receipt["package"] == committed["package"]
    assert receipt["version"] == committed["version"]
    assert receipt["predecessor"] == committed["predecessor"]
    assert receipt["repository"] == committed["repository"]
    assert receipt["archive"] == committed["archive"]
    assert receipt["provenance"]["source_commit"] == committed["provenance"]["source_commit"]
    assert receipt["provenance"]["source_tree_dirty"] == committed["provenance"]["source_tree_dirty"]
