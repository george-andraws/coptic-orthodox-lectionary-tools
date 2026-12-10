#!/usr/bin/env python3
"""Generate a candidate release receipt JSON from an @andraws/lectionary-data tarball."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.verify_package_integrity import validate_package_integrity

DEFAULT_RELEASES_DIR = ROOT / "docs" / "releases"
DEFAULT_REPOSITORY = "https://github.com/george-andraws/coptic-orthodox-lectionary-tools"
SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
RECEIPT_NAME_RE = re.compile(r"^lectionary-data-(\d+)\.(\d+)\.(\d+)\.json$")
TODO_OWNER = "TODO(owner)"


def parse_semver(version: str) -> tuple[int, int, int]:
    match = SEMVER_RE.fullmatch(version.strip())
    if not match:
        raise ValueError(f"Version must be X.Y.Z semver, got: {version!r}")
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def _normalize_repository_url(package_json: dict[str, Any]) -> str:
    repo = package_json.get("repository")
    if isinstance(repo, dict):
        raw = str(repo.get("url") or "").strip()
    elif isinstance(repo, str):
        raw = repo.strip()
    else:
        raw = ""
    if not raw:
        return DEFAULT_REPOSITORY
    if raw.startswith("git+"):
        raw = raw[4:]
    if raw.endswith(".git"):
        raw = raw[:-4]
    return raw


def _registry_tarball_url(package_name: str, version: str) -> str:
    short_name = package_name.rsplit("/", 1)[-1]
    return f"https://registry.npmjs.org/{package_name}/-/{short_name}-{version}.tgz"


def _validate_member_name(name: str) -> str:
    if not name.startswith("package/"):
        raise ValueError(f"Tarball member must live under package/: {name!r}")
    rel = name.removeprefix("package/")
    rel_path = Path(rel)
    if not rel or rel_path.is_absolute() or ".." in rel_path.parts or "\\" in rel:
        raise ValueError(f"Unsafe tarball member path: {name!r}")
    return name


def inspect_tarball(tarball_path: Path) -> dict[str, Any]:
    """Compute archive digests, safe member inventory, and parsed package metadata."""
    tarball_path = Path(tarball_path)
    if not tarball_path.is_file():
        raise FileNotFoundError(f"Tarball not found: {tarball_path}")

    raw_bytes = tarball_path.read_bytes()
    sha1_hex = hashlib.sha1(raw_bytes).hexdigest()
    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    sha512_b64 = base64.b64encode(hashlib.sha512(raw_bytes).digest()).decode("ascii")

    members: dict[str, dict[str, Any]] = {}
    raw_contents: dict[str, bytes] = {}
    with tarfile.open(tarball_path, "r:gz") as archive:
        for member in archive.getmembers():
            if member.isdir():
                continue
            if not member.isfile():
                raise ValueError(f"Unsupported non-regular tarball entry: {member.name!r}")
            member_name = _validate_member_name(member.name)
            if member_name in members:
                raise ValueError(f"Duplicate tarball entry: {member_name!r}")
            extracted = archive.extractfile(member)
            if extracted is None:
                raise ValueError(f"Could not read tarball entry: {member_name!r}")
            payload = extracted.read()
            members[member_name] = {
                "sha256": hashlib.sha256(payload).hexdigest(),
                "bytes": len(payload),
            }
            raw_contents[member_name] = payload

    if "package/package.json" not in raw_contents:
        raise ValueError("Tarball missing package/package.json")
    package_json = json.loads(raw_contents["package/package.json"].decode("utf-8"))
    meta_json: dict[str, Any] = {}
    if "package/meta.json" in raw_contents:
        meta_json = json.loads(raw_contents["package/meta.json"].decode("utf-8"))

    sorted_members = {key: members[key] for key in sorted(members)}
    return {
        "bytes": len(raw_bytes),
        "sha1": sha1_hex,
        "sha256": sha256_hex,
        "integrity": f"sha512-{sha512_b64}",
        "members": sorted_members,
        "package_json": package_json,
        "meta_json": meta_json,
    }


def extract_tarball_safe(tarball_path: Path, dest_dir: Path) -> Path:
    """Safely extract regular package/ files from a tarball into dest_dir."""
    dest_root = dest_dir.resolve()
    with tarfile.open(tarball_path, "r:gz") as archive:
        for member in archive.getmembers():
            if member.isdir():
                continue
            if not member.isfile():
                raise ValueError(f"Unsupported non-regular tarball entry: {member.name!r}")
            member_name = _validate_member_name(member.name)
            target = (dest_root / member_name).resolve()
            target.relative_to(dest_root)
            target.parent.mkdir(parents=True, exist_ok=True)
            extracted = archive.extractfile(member)
            if extracted is None:
                raise ValueError(f"Could not read tarball entry: {member_name!r}")
            target.write_bytes(extracted.read())
    return dest_root / "package"


def find_predecessor_version(version: str, releases_dir: Path = DEFAULT_RELEASES_DIR) -> str:
    """Return the highest released version strictly less than `version` in docs/releases/."""
    target = parse_semver(version)
    if not releases_dir.is_dir():
        return TODO_OWNER
    candidates: list[tuple[tuple[int, int, int], str]] = []
    for path in releases_dir.iterdir():
        if not path.is_file():
            continue
        match = RECEIPT_NAME_RE.fullmatch(path.name)
        if not match:
            continue
        ver_str = f"{match.group(1)}.{match.group(2)}.{match.group(3)}"
        parsed = parse_semver(ver_str)
        if parsed < target:
            candidates.append((parsed, ver_str))
    if not candidates:
        return TODO_OWNER
    candidates.sort(key=lambda item: item[0])
    return candidates[-1][1]


def generate_receipt(
    version: str,
    tarball: Path,
    *,
    predecessor: str | None = None,
    releases_dir: Path = DEFAULT_RELEASES_DIR,
    skip_integrity: bool = False,
) -> dict[str, Any]:
    """Build a schema_version 1 candidate release receipt from a packed tarball."""
    parse_semver(version)
    inspected = inspect_tarball(tarball)
    package_json = inspected["package_json"]
    meta_json = inspected["meta_json"]

    package_name = str(package_json.get("name") or "")
    package_version = str(package_json.get("version") or "")
    if not package_name:
        raise ValueError("package/package.json missing name")
    if package_version != version:
        raise ValueError(f"Tarball package.json version {package_version!r} does not match --version {version!r}")

    resolved_predecessor = predecessor or find_predecessor_version(version, releases_dir=releases_dir)

    if skip_integrity:
        package_integrity = TODO_OWNER
    else:
        with tempfile.TemporaryDirectory(prefix="lectionary-receipt-") as tmp:
            pkg_dir = extract_tarball_safe(tarball, Path(tmp))
            summary = validate_package_integrity(pkg_dir, tarball=tarball, strict_file_set=True)
            package_integrity = summary.get("status", "fail")

    source_commit = meta_json.get("source_repo_commit")
    source_tree_dirty = meta_json.get("source_tree_dirty")

    return {
        "schema_version": 1,
        "package": package_name,
        "version": version,
        "predecessor": resolved_predecessor,
        "repository": _normalize_repository_url(package_json),
        "archive": {
            "registry_url": _registry_tarball_url(package_name, version),
            "bytes": inspected["bytes"],
            "sha1": inspected["sha1"],
            "sha256": inspected["sha256"],
            "integrity": inspected["integrity"],
            "members": inspected["members"],
        },
        "provenance": {
            "source_commit": source_commit if isinstance(source_commit, str) and source_commit else TODO_OWNER,
            "metadata_commit": TODO_OWNER,
            "source_tree_dirty": source_tree_dirty if isinstance(source_tree_dirty, bool) else TODO_OWNER,
            "qualification": TODO_OWNER,
        },
        "verification": {
            "registry_latest": TODO_OWNER,
            "registry_shasum": TODO_OWNER,
            "installed_member_mismatches": TODO_OWNER,
            "package_integrity": package_integrity,
            "full_python_suite": TODO_OWNER,
            "full_node_suite": TODO_OWNER,
        },
        "limits": [
            TODO_OWNER,
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate a candidate release receipt from a packed .tgz tarball.")
    parser.add_argument("--version", required=True, help="Expected package version X.Y.Z.")
    parser.add_argument("--tarball", required=True, type=Path, help="Path to the packed .tgz tarball.")
    parser.add_argument("--output", type=Path, help="Optional output JSON path.")
    parser.add_argument("--predecessor", help="Optional explicit predecessor version X.Y.Z.")
    parser.add_argument("--releases-dir", type=Path, default=DEFAULT_RELEASES_DIR, help="Directory searched for predecessor receipts.")
    parser.add_argument("--skip-integrity", action="store_true", help="Skip validate_package_integrity (intended for synthetic tests).")
    args = parser.parse_args(argv)

    try:
        receipt = generate_receipt(
            args.version,
            args.tarball,
            predecessor=args.predecessor,
            releases_dir=args.releases_dir,
            skip_integrity=args.skip_integrity,
        )
    except (FileNotFoundError, ValueError, tarfile.TarError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    text = json.dumps(receipt, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
