#!/usr/bin/env python3
"""Read-only preflight check before the owner publishes @andraws/lectionary-data."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.generate_release_receipt import (
    DEFAULT_RELEASES_DIR,
    TODO_OWNER,
    find_predecessor_version,
    parse_semver,
)
from scripts.update_data_confidence import (
    check_readme,
    compute_counts,
    validate_quality_ratchet,
)
from scripts.verify_package_integrity import REQUIRED_PACKAGE_FILES
from scripts.verify_source_manifest import verify_source_manifest

PACKAGE_DIR = ROOT / "packages" / "lectionary-data"
PACKAGE_JSON_PATH = PACKAGE_DIR / "package.json"
CHANGELOG_PATH = ROOT / "CHANGELOG.md"


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "passed": self.passed, "detail": self.detail}


def owner_commands(package_name: str, version: str) -> list[str]:
    short_name = package_name.lstrip("@").replace("/", "-")
    tarball_rel = f"packages/lectionary-data/{short_name}-{version}.tgz"
    return [
        "cd packages/lectionary-data && npm pack --ignore-scripts",
        f"npm run release:receipt -- --version {version} --tarball {tarball_rel} --output docs/releases/lectionary-data-{version}.json",
        f"npm publish {tarball_rel} --access public",
        f"npm run release:verify-published -- --version {version}",
    ]


def _default_run(
    cmd: list[str],
    *,
    cwd: Path = ROOT,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)


def has_changelog_entry(changelog_text: str, version: str) -> bool:
    pattern = re.compile(rf"^##\s+v?{re.escape(version)}(?:\s|$)", re.MULTILINE)
    return bool(pattern.search(changelog_text))


def run_preflight(
    version: str,
    *,
    repo_root: Path = ROOT,
    package_dir: Path = PACKAGE_DIR,
    changelog_path: Path = CHANGELOG_PATH,
    releases_dir: Path = DEFAULT_RELEASES_DIR,
    runner: Callable[..., subprocess.CompletedProcess[str]] = _default_run,
    source_manifest_verifier: Callable[[], dict[str, Any]] | None = None,
    confidence_checker: Callable[[Path, Path], tuple[bool, str]] | None = None,
    ratchet_checker: Callable[[Path, Path], list[str]] | None = None,
) -> dict[str, Any]:
    """Run all read-only preflight checks and return a structured report."""
    parse_semver(version)
    checks: list[CheckResult] = []

    # 1. git_clean
    status_proc = runner(["git", "status", "--porcelain=v1"], cwd=repo_root)
    dirty_lines = [line for line in status_proc.stdout.splitlines() if line.strip()]
    is_clean = status_proc.returncode == 0 and not dirty_lines
    if status_proc.returncode != 0:
        checks.append(CheckResult("git_clean", False, f"git status failed: {status_proc.stderr.strip()}"))
    elif dirty_lines:
        checks.append(CheckResult("git_clean", False, f"Working tree is dirty ({len(dirty_lines)} item(s))"))
    else:
        checks.append(CheckResult("git_clean", True, "Working tree is clean"))

    # 2. git_branch_main
    branch_proc = runner(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root)
    branch = branch_proc.stdout.strip()
    if branch_proc.returncode != 0:
        checks.append(CheckResult("git_branch_main", False, f"Could not determine branch: {branch_proc.stderr.strip()}"))
    elif branch != "main":
        checks.append(CheckResult("git_branch_main", False, f"Current branch is {branch!r}, expected 'main'"))
    else:
        checks.append(CheckResult("git_branch_main", True, "On branch 'main'"))

    # 3. git_up_to_date
    fetch_proc = runner(["git", "fetch", "origin", "--quiet"], cwd=repo_root)
    if fetch_proc.returncode != 0:
        checks.append(CheckResult("git_up_to_date", False, f"git fetch origin failed: {fetch_proc.stderr.strip()}"))
    else:
        head_proc = runner(["git", "rev-parse", "HEAD"], cwd=repo_root)
        remote_proc = runner(["git", "rev-parse", "origin/main"], cwd=repo_root)
        if head_proc.returncode != 0 or remote_proc.returncode != 0:
            checks.append(CheckResult("git_up_to_date", False, "Could not resolve HEAD or origin/main"))
        elif head_proc.stdout.strip() != remote_proc.stdout.strip():
            checks.append(
                CheckResult(
                    "git_up_to_date",
                    False,
                    f"HEAD ({head_proc.stdout.strip()[:7]}) != origin/main ({remote_proc.stdout.strip()[:7]})",
                )
            )
        else:
            checks.append(CheckResult("git_up_to_date", True, f"Up to date with origin/main ({head_proc.stdout.strip()[:7]})"))

    # 4. package_json_version
    package_json_path = package_dir / "package.json"
    package_name = "@andraws/lectionary-data"
    try:
        package_json = json.loads(package_json_path.read_text(encoding="utf-8"))
        package_name = str(package_json.get("name") or package_name)
        pkg_version = str(package_json.get("version") or "")
        if pkg_version == version:
            checks.append(CheckResult("package_json_version", True, f"{package_json_path.relative_to(repo_root)} is {version}"))
        else:
            checks.append(CheckResult("package_json_version", False, f"package.json has {pkg_version!r}, expected {version!r}"))
    except (FileNotFoundError, json.JSONDecodeError, ValueError) as exc:
        checks.append(CheckResult("package_json_version", False, f"Could not read {package_json_path}: {exc}"))

    # 5. version_greater_than_registry
    registry_latest: str | None = None
    npm_view_proc = runner(["npm", "view", package_name, "dist-tags", "--json"], cwd=repo_root)
    if npm_view_proc.returncode != 0:
        checks.append(CheckResult("version_greater_than_registry", False, f"npm view failed: {npm_view_proc.stderr.strip()}"))
    else:
        try:
            dist_tags = json.loads(npm_view_proc.stdout)
            registry_latest = str(dist_tags.get("latest") or "")
            if not registry_latest:
                checks.append(CheckResult("version_greater_than_registry", False, "Registry dist-tags missing 'latest'"))
            elif parse_semver(version) > parse_semver(registry_latest):
                checks.append(
                    CheckResult("version_greater_than_registry", True, f"{version} > registry latest {registry_latest}")
                )
            else:
                checks.append(
                    CheckResult(
                        "version_greater_than_registry",
                        False,
                        f"{version} is not greater than registry latest {registry_latest}",
                    )
                )
        except (json.JSONDecodeError, ValueError) as exc:
            checks.append(CheckResult("version_greater_than_registry", False, f"Invalid npm view output: {exc}"))

    # 6. changelog_entry
    try:
        changelog_text = changelog_path.read_text(encoding="utf-8")
        if has_changelog_entry(changelog_text, version):
            checks.append(CheckResult("changelog_entry", True, f"CHANGELOG.md contains entry for {version}"))
        else:
            checks.append(CheckResult("changelog_entry", False, f"CHANGELOG.md has no '## {version}' heading"))
    except FileNotFoundError as exc:
        checks.append(CheckResult("changelog_entry", False, f"Missing {changelog_path}: {exc}"))

    # 7. predecessor_receipt_exists
    predecessor: str | None = None
    if registry_latest:
        try:
            if parse_semver(registry_latest) < parse_semver(version):
                predecessor = registry_latest
        except ValueError:
            predecessor = None
    if predecessor is None:
        candidate = find_predecessor_version(version, releases_dir=releases_dir)
        predecessor = None if candidate == TODO_OWNER else candidate
    if predecessor is None:
        checks.append(CheckResult("predecessor_receipt_exists", False, f"No predecessor receipt found before {version}"))
    else:
        receipt_path = releases_dir / f"lectionary-data-{predecessor}.json"
        if receipt_path.is_file():
            checks.append(CheckResult("predecessor_receipt_exists", True, f"Found {receipt_path.relative_to(repo_root)}"))
        else:
            checks.append(CheckResult("predecessor_receipt_exists", False, f"Missing predecessor receipt {receipt_path}"))

    # 8. verify_package
    if not is_clean:
        checks.append(CheckResult("verify_package", False, "Skipped/failed because working tree is dirty"))
    else:
        env = dict(os.environ)
        env.pop("LECTIONARY_VAULT_DIR", None)
        env["LECTIONARY_DISABLE_VAULT_PUBLISH"] = "1"
        vp_proc = runner(["npm", "run", "verify:package"], cwd=repo_root, env=env)
        if vp_proc.returncode == 0:
            checks.append(CheckResult("verify_package", True, "npm run verify:package passed"))
        else:
            detail = (vp_proc.stderr or vp_proc.stdout).strip().splitlines()[-1:] or ["failed"]
            checks.append(CheckResult("verify_package", False, f"npm run verify:package failed: {detail[0]}"))

    # 9. verify_source_manifest
    try:
        verifier = source_manifest_verifier or (lambda: verify_source_manifest(repo_root / "out" / "sources", repo_root))
        manifest_summary = verifier()
        if manifest_summary.get("status") == "pass":
            checks.append(
                CheckResult(
                    "verify_source_manifest",
                    True,
                    f"Source manifest passed ({manifest_summary.get('files_checked', '?')} files checked)",
                )
            )
        else:
            checks.append(CheckResult("verify_source_manifest", False, "Source manifest status != pass"))
    except AssertionError as exc:
        checks.append(CheckResult("verify_source_manifest", False, f"Source manifest failed: {exc}"))

    # 10. npm_pack_dry_run
    pack_proc = runner(["npm", "pack", "--dry-run", "--json", "--ignore-scripts"], cwd=package_dir)
    if pack_proc.returncode != 0:
        checks.append(CheckResult("npm_pack_dry_run", False, f"npm pack --dry-run failed: {pack_proc.stderr.strip()}"))
    else:
        try:
            pack_info = json.loads(pack_proc.stdout)
            packed_files = {entry["path"] for entry in pack_info[0]["files"]}
            missing = sorted(REQUIRED_PACKAGE_FILES - packed_files)
            extra = sorted(packed_files - REQUIRED_PACKAGE_FILES)
            if not missing and not extra:
                checks.append(
                    CheckResult(
                        "npm_pack_dry_run",
                        True,
                        f"npm pack --dry-run matches all {len(REQUIRED_PACKAGE_FILES)} expected public files",
                    )
                )
            else:
                checks.append(
                    CheckResult(
                        "npm_pack_dry_run",
                        False,
                        f"npm pack file mismatch (missing={missing}, extra={extra})",
                    )
                )
        except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
            checks.append(CheckResult("npm_pack_dry_run", False, f"Invalid npm pack --json output: {exc}"))

    # 11. data_confidence_fresh
    readme_path = repo_root / "README.md"
    data_dir = package_dir / "data"
    try:
        conf_fn = confidence_checker or check_readme
        conf_ok, conf_msg = conf_fn(readme_path, data_dir)
        checks.append(CheckResult("data_confidence_fresh", conf_ok, conf_msg))
    except (FileNotFoundError, OSError, json.JSONDecodeError) as exc:
        checks.append(CheckResult("data_confidence_fresh", False, f"Data confidence check failed: {exc}"))

    # 12. quality_ratchet
    baseline_path = repo_root / "tests" / "quality_baseline.json"
    try:
        if ratchet_checker is not None:
            ratchet_errors = ratchet_checker(data_dir, baseline_path)
        else:
            baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
            actual = compute_counts(data_dir)
            ratchet_errors = validate_quality_ratchet(actual, baseline)
        if not ratchet_errors:
            checks.append(CheckResult("quality_ratchet", True, "Quality ratchet matches tests/quality_baseline.json"))
        else:
            checks.append(CheckResult("quality_ratchet", False, "; ".join(ratchet_errors)))
    except (FileNotFoundError, OSError, json.JSONDecodeError, KeyError) as exc:
        checks.append(CheckResult("quality_ratchet", False, f"Quality ratchet check failed: {exc}"))

    passed = all(c.passed for c in checks)
    return {
        "package": package_name,
        "version": version,
        "status": "pass" if passed else "fail",
        "checks": [c.to_dict() for c in checks],
        "owner_commands": owner_commands(package_name, version),
    }


def format_report(report: dict[str, Any]) -> str:
    lines = [f"Release preflight for {report['package']}@{report['version']}: {report['status'].upper()}", ""]
    for check in report["checks"]:
        badge = "PASS" if check["passed"] else "FAIL"
        lines.append(f"  [{badge}] {check['name']}: {check['detail']}")
    lines.append("")
    lines.append("Owner publish & post-publish commands (not executed):")
    for cmd in report["owner_commands"]:
        lines.append(f"  {cmd}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only preflight checks for @andraws/lectionary-data release.")
    parser.add_argument("--version", required=True, help="Target release version X.Y.Z.")
    parser.add_argument("--json", action="store_true", help="Emit structured JSON report instead of human checklist.")
    args = parser.parse_args(argv)

    try:
        report = run_preflight(args.version)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_report(report))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
