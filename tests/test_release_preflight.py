"""Offline tests for scripts/check_release_preflight.py."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from scripts.check_release_preflight import (
    format_report,
    has_changelog_entry,
    owner_commands,
    run_preflight,
)
from scripts.update_data_confidence import compute_counts, render_section, update_readme_text
from scripts.verify_package_integrity import REQUIRED_PACKAGE_FILES


def _setup_fake_repo(
    tmp_path: Path,
    *,
    pkg_version: str = "1.3.14",
    changelog_version: str = "1.3.14",
    predecessor: str = "1.3.13",
    stale_readme: bool = False,
    regressed_ratchet: bool = False,
) -> tuple[Path, Path, Path, Path]:
    repo_root = tmp_path / "repo"
    package_dir = repo_root / "packages" / "lectionary-data"
    daily_dir = package_dir / "data" / "daily"
    daily_dir.mkdir(parents=True)
    (package_dir / "package.json").write_text(
        json.dumps({"name": "@andraws/lectionary-data", "version": pkg_version}),
        encoding="utf-8",
    )
    (package_dir / "data" / "reverse_lectionary_index.jsonl").write_text(
        json.dumps({"current_status": "current_confirmed_coptic_reader"}) + "\n",
        encoding="utf-8",
    )
    (daily_dir / "lectionary-2026.json").write_text(
        json.dumps({"2026-01-01": [{"current_status": "current_confirmed_coptic_reader"}]}),
        encoding="utf-8",
    )
    counts = compute_counts(package_dir / "data")
    readme_text = update_readme_text("# Repo\n\n## Tests\n", render_section(counts))
    if stale_readme:
        readme_text = readme_text.replace("100.00%", "0.00%")
    (repo_root / "README.md").write_text(readme_text, encoding="utf-8")

    tests_dir = repo_root / "tests"
    tests_dir.mkdir(parents=True)
    baseline = {
        "schema_version": 1,
        "package_version": pkg_version,
        "confirmed_statuses": ["current_confirmed_coptic_reader"],
        "reason": "Synthetic baseline",
        **counts,
    }
    if regressed_ratchet:
        baseline["daily"]["2026"]["by_status"]["current_confirmed_coptic_reader"] = 2
        baseline["daily"]["2026"]["total"] = 2
    (tests_dir / "quality_baseline.json").write_text(json.dumps(baseline), encoding="utf-8")

    changelog_path = repo_root / "CHANGELOG.md"
    changelog_path.write_text(f"# Changelog\n\n## {changelog_version}\n\n- Changes.\n", encoding="utf-8")
    releases_dir = repo_root / "docs" / "releases"
    releases_dir.mkdir(parents=True)
    if predecessor:
        (releases_dir / f"lectionary-data-{predecessor}.json").write_text("{}", encoding="utf-8")
    return repo_root, package_dir, changelog_path, releases_dir


def _fake_runner_factory(
    *,
    dirty: bool = False,
    branch: str = "main",
    head: str = "abc1234",
    remote_head: str = "abc1234",
    registry_latest: str = "1.3.13",
    verify_package_ok: bool = True,
    pack_files: set[str] | None = None,
):
    recorded: list[list[str]] = []
    expected_pack = pack_files if pack_files is not None else set(REQUIRED_PACKAGE_FILES)

    def runner(cmd: list[str], *, cwd: Path = Path("."), env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        recorded.append(cmd)
        if cmd[:2] == ["git", "status"]:
            return subprocess.CompletedProcess(cmd, 0, " M README.md\n" if dirty else "", "")
        if cmd[:3] == ["git", "rev-parse", "--abbrev-ref"]:
            return subprocess.CompletedProcess(cmd, 0, f"{branch}\n", "")
        if cmd[:2] == ["git", "fetch"]:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if cmd == ["git", "rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(cmd, 0, f"{head}\n", "")
        if cmd == ["git", "rev-parse", "origin/main"]:
            return subprocess.CompletedProcess(cmd, 0, f"{remote_head}\n", "")
        if cmd[:2] == ["npm", "view"]:
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"latest": registry_latest}), "")
        if cmd == ["npm", "run", "verify:package"]:
            assert env is not None
            assert env.get("LECTIONARY_DISABLE_VAULT_PUBLISH") == "1"
            assert "LECTIONARY_VAULT_DIR" not in env
            return subprocess.CompletedProcess(cmd, 0 if verify_package_ok else 1, "PASS\n" if verify_package_ok else "", "err" if not verify_package_ok else "")
        if cmd[:2] == ["npm", "pack"]:
            payload = [{"files": [{"path": name} for name in sorted(expected_pack)]}]
            return subprocess.CompletedProcess(cmd, 0, json.dumps(payload), "")
        raise AssertionError(f"Unexpected command executed by preflight: {cmd}")

    return runner, recorded


def test_preflight_all_checks_pass_and_never_publishes(tmp_path: Path) -> None:
    repo_root, package_dir, changelog_path, releases_dir = _setup_fake_repo(tmp_path)
    runner, recorded = _fake_runner_factory()

    report = run_preflight(
        "1.3.14",
        repo_root=repo_root,
        package_dir=package_dir,
        changelog_path=changelog_path,
        releases_dir=releases_dir,
        runner=runner,
        source_manifest_verifier=lambda: {"status": "pass", "files_checked": 14},
    )

    assert report["status"] == "pass"
    assert len(report["checks"]) == 12
    assert all(item["passed"] for item in report["checks"])
    assert not any("publish" in cmd for cmd in recorded)

    rendered = format_report(report)
    for expected_cmd in owner_commands("@andraws/lectionary-data", "1.3.14"):
        assert expected_cmd in rendered


def test_preflight_fails_when_checks_fail(tmp_path: Path) -> None:
    repo_root, package_dir, changelog_path, releases_dir = _setup_fake_repo(
        tmp_path,
        pkg_version="1.3.13",
        changelog_version="1.3.13",
        predecessor="",
        stale_readme=True,
        regressed_ratchet=True,
    )
    runner, _ = _fake_runner_factory(
        dirty=True,
        branch="feat/something",
        head="aaaa111",
        remote_head="bbbb222",
        registry_latest="1.3.14",
        pack_files=set(REQUIRED_PACKAGE_FILES) - {"README.md"} | {"extra.txt"},
    )

    def failing_manifest() -> dict:
        raise AssertionError("sha256_mismatch")

    report = run_preflight(
        "1.3.14",
        repo_root=repo_root,
        package_dir=package_dir,
        changelog_path=changelog_path,
        releases_dir=releases_dir,
        runner=runner,
        source_manifest_verifier=failing_manifest,
    )

    assert report["status"] == "fail"
    failed = {item["name"]: item for item in report["checks"] if not item["passed"]}
    assert set(failed) == {
        "git_clean",
        "git_branch_main",
        "git_up_to_date",
        "package_json_version",
        "version_greater_than_registry",
        "changelog_entry",
        "predecessor_receipt_exists",
        "verify_package",
        "verify_source_manifest",
        "npm_pack_dry_run",
        "data_confidence_fresh",
        "quality_ratchet",
    }
    assert "missing=['README.md']" in failed["npm_pack_dry_run"]["detail"]
    assert "extra=['extra.txt']" in failed["npm_pack_dry_run"]["detail"]


def test_has_changelog_entry_requires_exact_version_heading() -> None:
    assert has_changelog_entry("## 1.3.14\n- x\n", "1.3.14") is True
    assert has_changelog_entry("## v1.3.14\n- x\n", "1.3.14") is True
    assert has_changelog_entry("## 1.3.140\n- x\n", "1.3.14") is False
    assert has_changelog_entry("## 1.3.1\n- x\n", "1.3.14") is False
