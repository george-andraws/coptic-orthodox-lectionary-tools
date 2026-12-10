#!/usr/bin/env python3
"""Verify a published @andraws/lectionary-data release against the npm registry and receipt."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.generate_release_receipt import (
    DEFAULT_RELEASES_DIR,
    inspect_tarball,
    parse_semver,
)
from scripts.verify_package_integrity import validate_tarball_file_set

DEFAULT_PACKAGE_NAME = "@andraws/lectionary-data"


@dataclass
class VerifyCheck:
    name: str
    passed: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "passed": self.passed, "detail": self.detail}


def _default_run(cmd: list[str], *, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def extract_receipt_expectations(receipt: dict[str, Any]) -> dict[str, Any]:
    """Normalize both schema_version=1 and compact 1.3.13 readback receipts."""
    if "archive" in receipt and isinstance(receipt["archive"], dict):
        archive = receipt["archive"]
        return {
            "format": "schema_version_1",
            "package": receipt.get("package"),
            "version": receipt.get("version"),
            "bytes": archive.get("bytes"),
            "sha1": archive.get("sha1"),
            "sha256": archive.get("sha256"),
            "integrity": archive.get("integrity"),
            "registry_url": archive.get("registry_url"),
            "members": archive.get("members"),
        }
    return {
        "format": "compact_readback",
        "package": receipt.get("package"),
        "version": receipt.get("version"),
        "bytes": receipt.get("identical_bytes"),
        "sha1": None,
        "sha256": receipt.get("sha256"),
        "integrity": receipt.get("integrity"),
        "registry_url": receipt.get("url"),
        "members": None,
    }


def verify_published_data(
    version: str,
    receipt: dict[str, Any],
    tarball: Path,
    version_view: dict[str, Any],
    dist_tags: dict[str, Any],
) -> dict[str, Any]:
    """Verify inspected tarball and registry metadata against a receipt."""
    parse_semver(version)
    expected = extract_receipt_expectations(receipt)
    inspected = inspect_tarball(tarball)
    file_set = validate_tarball_file_set(tarball)
    package_name = str(expected.get("package") or inspected["package_json"].get("name") or DEFAULT_PACKAGE_NAME)

    checks: list[VerifyCheck] = []

    # 1. Receipt metadata matches requested package/version
    if expected.get("package") == package_name and expected.get("version") == version:
        checks.append(VerifyCheck("receipt_identity", True, f"Receipt identifies {package_name}@{version} ({expected['format']})"))
    else:
        checks.append(
            VerifyCheck(
                "receipt_identity",
                False,
                f"Receipt identity mismatch: package={expected.get('package')!r}, version={expected.get('version')!r}",
            )
        )

    # 2. Tarball package.json matches
    pkg_json = inspected["package_json"]
    if pkg_json.get("name") == package_name and pkg_json.get("version") == version:
        checks.append(VerifyCheck("tarball_package_json", True, f"Tarball package.json is {package_name}@{version}"))
    else:
        checks.append(
            VerifyCheck(
                "tarball_package_json",
                False,
                f"Tarball package.json mismatch: {pkg_json.get('name')}@{pkg_json.get('version')}",
            )
        )

    # 3. Tarball digests & byte count match receipt
    digest_mismatches = []
    if expected.get("bytes") != inspected["bytes"]:
        digest_mismatches.append(f"bytes expected {expected.get('bytes')} != actual {inspected['bytes']}")
    if expected.get("sha256") != inspected["sha256"]:
        digest_mismatches.append(f"sha256 expected {expected.get('sha256')} != actual {inspected['sha256']}")
    if expected.get("integrity") != inspected["integrity"]:
        digest_mismatches.append(f"integrity expected {expected.get('integrity')} != actual {inspected['integrity']}")
    if expected.get("sha1") is not None and expected.get("sha1") != inspected["sha1"]:
        digest_mismatches.append(f"sha1 expected {expected.get('sha1')} != actual {inspected['sha1']}")
    if not digest_mismatches:
        checks.append(
            VerifyCheck(
                "tarball_matches_receipt",
                True,
                f"bytes={inspected['bytes']}, sha256={inspected['sha256'][:12]}..., integrity matches receipt",
            )
        )
    else:
        checks.append(VerifyCheck("tarball_matches_receipt", False, "; ".join(digest_mismatches)))

    # 4. npm view dist.integrity & dist.shasum (& dist.tarball) match inspected tarball
    reg_mismatches = []
    if version_view.get("version") != version:
        reg_mismatches.append(f"npm view version {version_view.get('version')!r} != {version!r}")
    if version_view.get("dist.integrity") != inspected["integrity"]:
        reg_mismatches.append(
            f"dist.integrity {version_view.get('dist.integrity')!r} != {inspected['integrity']!r}"
        )
    if version_view.get("dist.shasum") != inspected["sha1"]:
        reg_mismatches.append(f"dist.shasum {version_view.get('dist.shasum')!r} != {inspected['sha1']!r}")
    if expected.get("registry_url") and version_view.get("dist.tarball") != expected["registry_url"]:
        reg_mismatches.append(
            f"dist.tarball {version_view.get('dist.tarball')!r} != {expected['registry_url']!r}"
        )
    if not reg_mismatches:
        checks.append(
            VerifyCheck(
                "registry_dist_matches",
                True,
                f"npm view dist.integrity and dist.shasum ({inspected['sha1']}) match tarball",
            )
        )
    else:
        checks.append(VerifyCheck("registry_dist_matches", False, "; ".join(reg_mismatches)))

    # 5. Registry dist-tags.latest == version
    latest_tag = dist_tags.get("latest")
    if latest_tag == version:
        checks.append(VerifyCheck("registry_latest_tag", True, f"dist-tags.latest == {version}"))
    else:
        checks.append(VerifyCheck("registry_latest_tag", False, f"dist-tags.latest is {latest_tag!r}, expected {version!r}"))

    # 6. Required file set
    if file_set["status"] == "pass":
        checks.append(
            VerifyCheck(
                "tarball_file_set",
                True,
                f"All {len(file_set['files'])} required package files present with no extras",
            )
        )
    else:
        checks.append(
            VerifyCheck(
                "tarball_file_set",
                False,
                f"File set mismatch (missing={file_set['missing']}, extra={file_set['extra']})",
            )
        )

    # 7. Member-by-member verification against receipt
    receipt_members = expected.get("members")
    if isinstance(receipt_members, dict):
        actual_members = inspected["members"]
        missing_members = sorted(set(receipt_members) - set(actual_members))
        extra_members = sorted(set(actual_members) - set(receipt_members))
        changed_members = sorted(
            name
            for name in set(receipt_members) & set(actual_members)
            if receipt_members[name] != actual_members[name]
        )
        if not missing_members and not extra_members and not changed_members:
            checks.append(
                VerifyCheck(
                    "receipt_members",
                    True,
                    f"All {len(actual_members)} archive members match receipt sha256 and byte counts",
                )
            )
        else:
            checks.append(
                VerifyCheck(
                    "receipt_members",
                    False,
                    f"Member mismatch (missing={missing_members}, extra={extra_members}, changed={changed_members})",
                )
            )
    else:
        checks.append(
            VerifyCheck(
                "receipt_members",
                True,
                f"Compact historical receipt omits archive.members; verified {len(inspected['members'])} member hashes cleanly computed",
            )
        )

    passed = all(c.passed for c in checks)
    return {
        "package": package_name,
        "version": version,
        "status": "pass" if passed else "fail",
        "checks": [c.to_dict() for c in checks],
        "tarball_sha256": inspected["sha256"],
        "tarball_sha1": inspected["sha1"],
        "tarball_integrity": inspected["integrity"],
        "tarball_bytes": inspected["bytes"],
        "member_count": len(inspected["members"]),
    }


def verify_published_release(
    version: str,
    *,
    receipt_path: Path | None = None,
    releases_dir: Path = DEFAULT_RELEASES_DIR,
    package_name: str = DEFAULT_PACKAGE_NAME,
    runner: Callable[..., subprocess.CompletedProcess[str]] = _default_run,
) -> dict[str, Any]:
    """Fetch the published tarball & npm metadata for `version` and verify against its receipt."""
    parse_semver(version)
    resolved_receipt = receipt_path or (releases_dir / f"lectionary-data-{version}.json")
    if not resolved_receipt.is_file():
        raise FileNotFoundError(f"Receipt not found: {resolved_receipt}")
    receipt = json.loads(resolved_receipt.read_text(encoding="utf-8"))
    target_pkg = str(receipt.get("package") or package_name)

    view_proc = runner(
        ["npm", "view", f"{target_pkg}@{version}", "version", "dist.integrity", "dist.shasum", "dist.tarball", "--json"],
        cwd=ROOT,
    )
    if view_proc.returncode != 0:
        raise RuntimeError(f"npm view {target_pkg}@{version} failed: {view_proc.stderr.strip()}")
    version_view = json.loads(view_proc.stdout)

    tags_proc = runner(["npm", "view", target_pkg, "dist-tags", "--json"], cwd=ROOT)
    if tags_proc.returncode != 0:
        raise RuntimeError(f"npm view {target_pkg} dist-tags failed: {tags_proc.stderr.strip()}")
    dist_tags = json.loads(tags_proc.stdout)

    with tempfile.TemporaryDirectory(prefix="lectionary-verify-pub-") as tmp:
        tmp_dir = Path(tmp)
        pack_proc = runner(
            ["npm", "pack", f"{target_pkg}@{version}", "--pack-destination", str(tmp_dir), "--ignore-scripts"],
            cwd=ROOT,
        )
        if pack_proc.returncode != 0:
            raise RuntimeError(f"npm pack {target_pkg}@{version} failed: {pack_proc.stderr.strip()}")
        tarballs = list(tmp_dir.glob("*.tgz"))
        if len(tarballs) != 1:
            raise RuntimeError(f"Expected 1 packed tarball in {tmp_dir}, found {len(tarballs)}")
        return verify_published_data(version, receipt, tarballs[0], version_view, dist_tags)


def format_report(report: dict[str, Any]) -> str:
    lines = [f"Published release verification for {report['package']}@{report['version']}: {report['status'].upper()}", ""]
    for check in report["checks"]:
        badge = "PASS" if check["passed"] else "FAIL"
        lines.append(f"  [{badge}] {check['name']}: {check['detail']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify published @andraws/lectionary-data tarball and registry tags.")
    parser.add_argument("--version", required=True, help="Published package version X.Y.Z.")
    parser.add_argument("--receipt", type=Path, help="Optional path to receipt JSON (defaults to docs/releases/lectionary-data-X.Y.Z.json).")
    parser.add_argument("--json", action="store_true", help="Emit structured JSON report.")
    args = parser.parse_args(argv)

    try:
        report = verify_published_release(args.version, receipt_path=args.receipt)
    except (FileNotFoundError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_report(report))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
