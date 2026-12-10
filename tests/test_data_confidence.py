"""CI check ensuring README.md Data confidence numbers match the committed package."""
from __future__ import annotations

from pathlib import Path

from scripts.update_data_confidence import (
    DEFAULT_PACKAGE_DATA_DIR,
    DEFAULT_README_PATH,
    check_readme,
    compute_counts,
    render_section,
    update_readme_text,
)


def test_readme_data_confidence_matches_committed_package() -> None:
    ok, message = check_readme(DEFAULT_README_PATH, DEFAULT_PACKAGE_DATA_DIR)
    assert ok, message


def test_readme_data_confidence_detects_stale_drift(tmp_path: Path) -> None:
    counts = compute_counts(DEFAULT_PACKAGE_DATA_DIR)
    rendered = render_section(counts)
    readme_copy = tmp_path / "README.md"
    readme_copy.write_text("# Repo\n\n## Tests\n\nSome tests.\n", encoding="utf-8")

    ok_missing, _ = check_readme(readme_copy, DEFAULT_PACKAGE_DATA_DIR)
    assert ok_missing is False

    readme_copy.write_text(
        update_readme_text(readme_copy.read_text(encoding="utf-8"), rendered),
        encoding="utf-8",
    )
    ok_fresh, _ = check_readme(readme_copy, DEFAULT_PACKAGE_DATA_DIR)
    assert ok_fresh is True

    stale = readme_copy.read_text(encoding="utf-8").replace("3.76%", "99.99%")
    readme_copy.write_text(stale, encoding="utf-8")
    ok_stale, msg = check_readme(readme_copy, DEFAULT_PACKAGE_DATA_DIR)
    assert ok_stale is False
    assert "out of date" in msg
