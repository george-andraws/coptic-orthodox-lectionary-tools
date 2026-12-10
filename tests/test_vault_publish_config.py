"""Tests for environment-configured Obsidian vault publishing (LECTIONARY_VAULT_DIR)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
REF_SUBPATH = Path('Hermes/04-Reference/Coptic Orthodox Lessons/References/Lectionary')
PACKAGE_SUBPATH = REF_SUBPATH / 'Coptic Orthodox Lectionary Reference'
DATA_SUBPATH = PACKAGE_SUBPATH / 'data'

BUILDERS = (
    'build_agpeya_reference',
    'build_bible_chapter_lectionary_index',
    'build_lectionary_crosswalk',
    'build_lectionary_reference',
    'build_pascha_source_text_index',
)


def _clean_env(home: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if k not in {'LECTIONARY_VAULT_DIR', 'LECTIONARY_VAULT_DATA', 'LECTIONARY_DISABLE_VAULT_PUBLISH'}}
    env['HOME'] = str(home)
    if extra:
        env.update(extra)
    return env


def test_unset_vault_dir_disables_publish_and_creates_nothing_outside_repo(tmp_path):
    home = tmp_path / 'isolated_home'
    home.mkdir()
    script = (
        "import importlib, json; "
        f"mods = [importlib.import_module(m) for m in {BUILDERS!r}]; "
        "print(json.dumps([{"
        "'name': m.__name__, "
        "'disabled': m.DISABLE_VAULT_PUBLISH, "
        "'targets': [str(getattr(m, a)) if getattr(m, a) is not None else None "
        "for a in ('VAULT', 'VAULT_DATA', 'VAULT_PACKAGE') if hasattr(m, a)]"
        "} for m in mods]))"
    )
    res = subprocess.run(
        [sys.executable, '-c', script],
        cwd=ROOT,
        env=_clean_env(home),
        check=True,
        capture_output=True,
        text=True,
    )
    states = json.loads(res.stdout)
    for item in states:
        assert item['disabled'] is True, item
        assert all(t is None for t in item['targets']), item
    assert list(home.iterdir()) == []


def test_unset_vault_dir_builder_run_skips_external_writes(tmp_path):
    home = tmp_path / 'isolated_home'
    home.mkdir()
    out_dir = tmp_path / 'out'
    (out_dir / 'data').mkdir(parents=True)
    (out_dir / 'scripts').mkdir()
    (out_dir / 'sources').mkdir()
    (out_dir / 'BUILD_SUMMARY.json').write_text('{"ok": true}\n', encoding='utf-8')
    (out_dir / 'data' / 'sample.csv').write_text('a,b\n1,2\n', encoding='utf-8')

    script = (
        "import build_agpeya_reference as agpeya, build_lectionary_reference as ref, "
        "build_pascha_source_text_index as pascha; "
        f"from pathlib import Path; out = Path({str(out_dir)!r}); "
        "agpeya.OUT = out / 'data'; agpeya.main(); "
        "pascha.DATA = out / 'data'; pascha.main(); "
        "ref.OUT = out; ref.DATA = out / 'data'; "
        "assert ref.publish_verified_package() == 0"
    )
    subprocess.run(
        [sys.executable, '-c', script],
        cwd=ROOT,
        env=_clean_env(home),
        check=True,
        capture_output=True,
        text=True,
    )
    assert list(home.iterdir()) == []
    assert (out_dir / 'data' / 'agpeya_hour_readings.csv').is_file()
    assert (out_dir / 'data' / 'pascha_source_text_index.csv').is_file()


def test_set_vault_dir_publishes_to_subpaths_and_respects_disable_flag(tmp_path):
    home = tmp_path / 'isolated_home'
    home.mkdir()
    vault = tmp_path / 'my_vault'
    out_dir = tmp_path / 'out'
    (out_dir / 'data').mkdir(parents=True)
    (out_dir / 'scripts').mkdir()
    (out_dir / 'sources').mkdir()
    (out_dir / 'BUILD_SUMMARY.json').write_text('{"ok": true}\n', encoding='utf-8')
    shutil.copy2(ROOT / 'out' / 'data' / 'reverse_lookup_crosswalk.csv', out_dir / 'data' / 'reverse_lookup_crosswalk.csv')

    def _script(expected_published: str) -> str:
        return (
            "import build_agpeya_reference as agpeya, "
            "build_bible_chapter_lectionary_index as chap, "
            "build_lectionary_reference as ref, "
            "build_pascha_source_text_index as pascha; "
            f"from pathlib import Path; out = Path({str(out_dir)!r}); "
            "agpeya.OUT = out / 'data'; agpeya.main(); "
            "pascha.DATA = out / 'data'; pascha.main(); "
            "chap.DATA = out / 'data'; chap.main(); "
            "ref.OUT = out; ref.DATA = out / 'data'; "
            "ref.packaged_source_files = lambda: {}; "
            f"assert {expected_published}"
        )

    subprocess.run(
        [sys.executable, '-c', _script('ref.publish_verified_package() > 0')],
        cwd=ROOT,
        env=_clean_env(home, {'LECTIONARY_VAULT_DIR': str(vault)}),
        check=True,
        capture_output=True,
        text=True,
    )
    assert (vault / REF_SUBPATH / 'agpeya_hour_readings.csv').is_file()
    assert (vault / DATA_SUBPATH / 'pascha_source_text_index.csv').is_file()
    assert (vault / DATA_SUBPATH / 'bible_chapter_lectionary_index.csv').is_file()
    assert (vault / PACKAGE_SUBPATH / 'BUILD_SUMMARY.json').is_file()
    assert list(home.iterdir()) == []

    # Setting LECTIONARY_DISABLE_VAULT_PUBLISH=1 suppresses publishing even when LECTIONARY_VAULT_DIR is set
    disabled_vault = tmp_path / 'disabled_vault'
    subprocess.run(
        [sys.executable, '-c', _script('ref.publish_verified_package() == 0')],
        cwd=ROOT,
        env=_clean_env(home, {'LECTIONARY_VAULT_DIR': str(disabled_vault), 'LECTIONARY_DISABLE_VAULT_PUBLISH': '1'}),
        check=True,
        capture_output=True,
        text=True,
    )
    assert not disabled_vault.exists()


def test_lectionary_vault_data_override_still_works(tmp_path):
    home = tmp_path / 'isolated_home'
    home.mkdir()
    custom_data = tmp_path / 'custom_vault_data'
    out_dir = tmp_path / 'out_data'
    out_dir.mkdir()
    shutil.copy2(ROOT / 'out' / 'data' / 'reverse_lookup_crosswalk.csv', out_dir / 'reverse_lookup_crosswalk.csv')

    script = (
        "import build_bible_chapter_lectionary_index as chap; "
        f"from pathlib import Path; chap.DATA = Path({str(out_dir)!r}); chap.main()"
    )
    subprocess.run(
        [sys.executable, '-c', script],
        cwd=ROOT,
        env=_clean_env(home, {'LECTIONARY_VAULT_DATA': str(custom_data)}),
        check=True,
        capture_output=True,
        text=True,
    )
    assert (custom_data / 'bible_chapter_lectionary_index.csv').is_file()
    assert (custom_data / 'bible_chapter_lectionary_occurrences.csv').is_file()
    assert list(home.iterdir()) == []


def test_run_special_service_build_forwards_disable_flag(monkeypatch):
    import build_lectionary_reference as ref

    monkeypatch.setattr(ref, 'DISABLE_VAULT_PUBLISH', True)
    with patch.dict(os.environ, {}, clear=False):
        os.environ.pop('LECTIONARY_DISABLE_VAULT_PUBLISH', None)
        with patch.object(ref.subprocess, 'run') as mock_run:
            ref.run_special_service_build()
    mock_run.assert_called_once()
    forwarded_env = mock_run.call_args.kwargs['env']
    assert forwarded_env['LECTIONARY_DISABLE_VAULT_PUBLISH'] == '1'
