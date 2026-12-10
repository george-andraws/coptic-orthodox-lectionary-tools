# Coptic Lectionary Research Runbook

Operational notes for rebuilding, validating, querying, and maintaining George's local Coptic Orthodox lectionary reference package.

## Project location

```bash
cd "$HOME/workspace/coptic-lectionary-research"
```

## What this package contains

Main generated package:

- `out/data/` - generated CSV/JSONL data files
- `out/scripts/query_lectionary.py` - generated query helper copied from tracked `query_lectionary.py`
- `out/scripts/passage_normalization.py` - generated copy of tracked `passage_normalization.py`
- Obsidian-published copies when `LECTIONARY_VAULT_DIR` is configured (see below)

Primary data families:

- Katameros cycle data from the local SQLite source
- Date-resolved readings from copticchurch.net cache/scrape, 2020-2035
- Pascha day/hour data
- Bright Saturday service order
- Special-service readings
- Agpeya hour/watch readings
- Reverse passage crosswalk

Synaxarium is separate. See [Synaxarium](#synaxarium).

## Release workflow

Use this ordered workflow for every `@andraws/lectionary-data` release (`X.Y.Z`). Publishing to npm stays a manual step performed by the repository owner.

1. **Prepare corrections**: Author source-backed data corrections as declarative specs under `repairs/` and register them in `repairs/registry.json` (see [docs/REPAIR_CORRECTIONS.md](docs/REPAIR_CORRECTIONS.md)), then merge those changes to `main`. Use [docs/review-queue/README.md](docs/review-queue/README.md) (`npm run report:review-queue`) and `npm run report:upcoming -- --days 60` for the live review queue (`coptic-reader-check-sheet.md` is the preserved historical `1.3.8` check sheet).
2. **Version bump branch**: From an up-to-date `main`, create a branch, bump `packages/lectionary-data/package.json` to `X.Y.Z`, add a `## X.Y.Z` section to `CHANGELOG.md` and release notes in `docs/releases/lectionary-data-X.Y.Z.md`, rebuild cleanly (`PYTHONHASHSEED=0 uv run --python 3.11 --with-requirements requirements-test.txt node scripts/build_npm_package.mjs`, leaving `LECTIONARY_VAULT_DIR` unset), refresh `README.md` (`npm run report:confidence -- --write`) and `tests/quality_baseline.json` (with a written `reason`), verify `npm run verify:package` and full `npm test`, open a PR, merge to `main`, and sync `main` (`git checkout main && git pull --ff-only`).
3. **Release preflight**: Run the read-only preflight check on clean `main`:
   ```bash
   npm run release:check -- --version X.Y.Z
   ```
   Confirm all 12 checks report `PASS` (`git_clean`, `git_branch_main`, `git_up_to_date`, `package_json_version`, `version_greater_than_registry`, `changelog_entry`, `predecessor_receipt_exists`, `verify_package`, `verify_source_manifest`, `npm_pack_dry_run`, `data_confidence_fresh`, and `quality_ratchet`).
4. **Owner publishes (manual owner step)**: Using the commands printed by `release:check`, the owner packs and publishes the exact tarball:
   ```bash
   cd packages/lectionary-data && npm pack --ignore-scripts
   npm publish packages/lectionary-data/andraws-lectionary-data-X.Y.Z.tgz --access public
   ```
5. **Post-publish verification**: Generate the candidate receipt, fill all `"TODO(owner)"` fields (`metadata_commit`, `qualification`, `registry_latest`, `registry_shasum`, `installed_member_mismatches`, `full_python_suite`, `full_node_suite`, `limits`), and verify the published registry tarball against the receipt:
   ```bash
   npm run release:receipt -- --version X.Y.Z --tarball packages/lectionary-data/andraws-lectionary-data-X.Y.Z.tgz --output docs/releases/lectionary-data-X.Y.Z.json
   npm run release:verify-published -- --version X.Y.Z
   ```
6. **Commit the receipt**: On a new branch from `main`, commit `docs/releases/lectionary-data-X.Y.Z.json` (and remove any temporary local `.tgz`), open a PR, wait for CI, and merge to `main`.

## Historical manual release procedures (superseded)

> The manual isolation and registry-comparison notes below predate `release:check`, `release:receipt`, and `release:verify-published` and are preserved as historical reference. For current releases, follow [Release workflow](#release-workflow) above.

The reconciled implementation/release checkout is `coptic-lectionary-research`, on `main`. `synaxarium-package-release` is a separate historical worktree, not the current release authority. Resolve the actual repository root and Git state before running commands. Isolate changes when a checkout contains unrelated work.

Resolve the current published runtime with `npm view @andraws/lectionary-data dist-tags --json`; do not infer registry state from the working package directory. Authenticate exact registry integrity and all packed members before consumer upgrades. Authenticated 1.3.6 is the predecessor for the source-qualified repairs documented in [the 1.3.7 release report](docs/history/LECTIONARY_1_3_7_RELEASE.md), including current-only daily output, retained inactive witnesses and source-only Psalm coordinates. The [1.3.5 artifact/source reconciliation](docs/history/LECTIONARY_1_3_5_RECONCILIATION.md) remains immutable predecessor evidence, including its original dirty-source provenance and stale packed README. Do not rewrite predecessor metadata or republish older versions merely to record source history. Rebuild into disposable storage for comparison; a newly generated `meta.json` legitimately differs in execution provenance.

The unqualified `out/data/copticchurch_passage_index_2020_2035.csv/.jsonl` files are **preserved historical snapshots**, not freshly reconciled exports. Current query helpers, crosswalks and release preservation checks use `copticchurch_passage_index_current_2020_2035.csv/.jsonl` and the corresponding current-date sidecars. Do not silently fall back to historical snapshots when verifying current behavior. Historical Today/handoff/prose snapshots likewise do not prove current runtime completeness.

For isolated reading reconciliations, use explicit preservation modes:

```bash
LECTIONARY_DISABLE_VAULT_PUBLISH=1 python3 build_lectionary_reference.py --preserve-legacy-passage-snapshot
LECTIONARY_DISABLE_VAULT_PUBLISH=1 python3 build_design_deliverables.py --data-only
node scripts/build_npm_package.mjs
npm run verify:package
```

`npm run verify:package` automates Rule 3 reproducibility checks from a clean working tree: it runs `scripts/verify_package_reproducible.mjs` inside `uv`, rebuilds the npm package, verifies every file under `packages/lectionary-data` matches committed bytes (allowing only `meta.json`'s `source_repo_commit` and `generated_at` to differ), and restores the working tree.

The source builder still writes generated/cache artifacts; disabling vault publication is not a read-only switch. Vault publishing is controlled by `LECTIONARY_VAULT_DIR`: when unset (or when `LECTIONARY_DISABLE_VAULT_PUBLISH=1` is set), builders skip vault writes without creating directories outside the repository. When `LECTIONARY_VAULT_DIR` is set, builders append the standard reference sub-paths under that root (`LECTIONARY_VAULT_DATA` can override the `data/` copy destination for `build_lectionary_crosswalk.py` and `build_bible_chapter_lectionary_index.py`). Note that `build_special_service_reference.py` remains untouched because its SHA-256 is pinned in immutable `sources/` manifests; `build_lectionary_reference.py` forwards `LECTIONARY_DISABLE_VAULT_PUBLISH=1` to it when `LECTIONARY_VAULT_DIR` is unset (set `LECTIONARY_DISABLE_VAULT_PUBLISH=1` when running `build_special_service_reference.py` directly). The design `--data-only` mode retains historical prose and the date-specific Today snapshot while regenerating current data. The npm builder preserves current calendar/catalog APIs, exports, schema, Synaxarium, README and license; verify its supported-version guard before changing a release version.

`compare_external_sources.py` defaults to the reconciled current sidecar. Its `--legacy-snapshot` option is an explicit historical diagnostic, not the release parity oracle. The strict preservation gate qualifies full date/occasion/service/hour/slot/reference/order/family contexts, retains multiplicity, and authenticates exact Vespers no-service evidence before disposition. It discloses structural rows outside cached-source scope. A pass proves preservation within that scope, **not primary-source reading completeness**; independent rendered Coptic Reader/direct-service oracles must cover the excluded structural lane.

Daily calendar-overlay OT metadata must carry the direct source's positive `source_order`. OT labels only validate that existing order; they must not manufacture missing order or replace the unknown-order sentinel during validation. The design oracle independently joins current-date appointments to direct Pascha context/order and retains exact daily equality.

## Standard full rebuild

Run this from the project root:

```bash
python3 build_lectionary_reference.py
```

This rebuilds the main package and runs verification as part of the build.

Expected outputs include:

- `out/BUILD_SUMMARY.json`
- `out/data/katameros_cycle_readings.csv`
- `out/data/katameros_cycle_passage_index.csv`
- `out/data/copticchurch_date_readings_2020_2035.csv`
- `out/data/copticchurch_passage_index_2020_2035.csv`
- `out/data/special_service_readings_curated.csv`
- `out/data/special_service_passage_index.csv`
- `out/data/agpeya_hour_readings.csv`
- `out/data/agpeya_passage_index.csv`
- `out/data/reverse_lookup_crosswalk.csv`
- `out/data/reverse_lookup_summary.csv`
- `out/data/bible_chapter_lectionary_index.csv`
- `out/data/bible_chapter_lectionary_occurrences.csv`
- `out/data/source_ref_repair_report.csv`
- `out/scripts/query_lectionary.py`
- `out/scripts/passage_normalization.py`

## Verification

Run the explicit verifier after any meaningful code or data change:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 verify_lectionary_queries.py
```

The verifier checks:

- required artifacts exist
- known-good lookups work
- false positives stay fixed, especially:
  - `John 2` must not match `John 20`, `John 21`, or `1Jn 2`
  - `Isa 5` must not match `Isa 50`, `Isa 52`, `Isa 53`, or `Isa 58`
- parser edge cases behave intentionally
- malformed raw refs are accounted for
- generated helper copies do not drift from source

## Recommended sanity checks

After a rebuild, run:

```bash
cmp -s passage_normalization.py out/scripts/passage_normalization.py
cmp -s query_lectionary.py out/scripts/query_lectionary.py

test -f out/data/reverse_lookup_crosswalk.csv
test -f out/data/pascha_day_hour_index.csv
test -f out/data/bright_saturday_service_order.csv
test -f out/data/source_ref_repair_report.csv
test -f out/scripts/query_lectionary.py
```

Suspicious-ref scan:

```bash
rg -n ':-|--|[0-9]+:[0-9]+\s*[-–—]\s*$' out/data/*.csv
```

Expected result:

- matches may appear in raw source fields and in `source_ref_repair_report.csv`
- normalized refs and `reverse_lookup_crosswalk.csv` should remain clean
- `verify_lectionary_queries.py` is the authority on whether these defects are properly accounted for

## Query examples

Use the generated helper, or the identical source template at the repository root. Data paths are relative to the script location, not the current working directory: root defaults to `out/data`, generated `out/scripts` defaults to its sibling `out/data`. Override with `--data-dir` for isolated datasets; missing directories fail with an actionable error.

```bash
python3 query_lectionary.py --data-dir ./out/data --chapter "Nahum 1"
python3 out/scripts/query_lectionary.py --help
```

`--include-crosswalk` remains supported. Regeneration must keep the source and generated helper byte-identical.

Date-resolved readings:

```bash
python3 out/scripts/query_lectionary.py --date 2032-04-07
```

Passage lookup:

```bash
python3 out/scripts/query_lectionary.py --passage "John 2"
python3 out/scripts/query_lectionary.py --passage "Isaiah 53"
```

Passage lookup with reverse crosswalk:

```bash
python3 out/scripts/query_lectionary.py --passage "John 2" --include-crosswalk --limit 10
```

With `--include-crosswalk`, output is split into:

- `## date results`
- `## reverse crosswalk results`

This prevents cycle, Pascha, Agpeya, and special-service hits from being hidden behind many date rows.

Katameros cycle lookup:

```bash
python3 out/scripts/query_lectionary.py --cycle-passage "Matt 5:1"
python3 out/scripts/query_lectionary.py --cycle-passage "40.5"
```

Pascha lookup:

```bash
python3 out/scripts/query_lectionary.py --pascha-day "Good Friday" --hour "Sixth Hour"
python3 out/scripts/query_lectionary.py --pascha-day "Great Thursday" --hour "Eleventh Hour"
```

Special-service lookup:

```bash
python3 out/scripts/query_lectionary.py --special-service "palm sunday procession"
python3 out/scripts/query_lectionary.py --special-service "palm sunday liturgy"
python3 out/scripts/query_lectionary.py --special-service "general funeral"
```

Chapter-level lookup:

```bash
python3 out/scripts/query_lectionary.py --chapter "John 2"
python3 out/scripts/query_lectionary.py --chapter "Genesis 1"
```

The aggregate chapter table is `out/data/bible_chapter_lectionary_index.csv`; the detailed occurrence table is `out/data/bible_chapter_lectionary_occurrences.csv`. The aggregate includes unread chapters with `is_read=no`.

Agpeya lookup:

```bash
python3 out/scripts/query_lectionary.py --agpeya "first hour"
python3 out/scripts/query_lectionary.py --agpeya "veil"
python3 out/scripts/query_lectionary.py --passage "John 14:26-15:4" --include-crosswalk --limit 50
```

## Malformed source refs

Some copticchurch.net rows contain malformed raw refs, for example:

- `Mk 14:-3-9`
- `Mk 14:-39`

Policy:

- direct parsing rejects malformed forms
- known source defects are repaired for indexing
- every repair is explicit and reported

Generated repair files:

- `out/data/source_ref_repair_report.csv`
- `out/data/source_ref_repair_report.jsonl`

Relevant fields:

- `source_ref_status`
- `parse_status`
- `normalization_warning`
- `raw_ref`
- `repaired_ref`

Current expected repair count after the last validation pass: **19 rows**.

Do not delete raw malformed refs from source fields unless the source data itself is corrected. The raw values are evidence. The repair report is the audit trail.

## Parser rules worth preserving

The verifier asserts these behaviors:

```python
passage_matches("John 2", "Jn 20:1-18") is False
passage_matches("John 2", "1Jn 2:1-6") is False
passage_matches("Isa 5", "Isa 58:1-11") is False
passage_matches("Isa 53", "Isa 52:13-53:12") is True
parse_passage("John 3:16--18") is None
parse_passage("Mk 14:-39") is None
parse_passage("John 19:1-") is None
extract_text_ref_tokens("John 19:1- John 19:16") == ["Jn 19:1-16"]
extract_text_ref_tokens("Mk 14:-39") == ["Mark 14:39"]
```

The distinction is intentional:

- direct parser should be strict
- extraction can repair known source glitches while emitting/reporting metadata at the build layer

## Build inputs and reproducibility

The main build is repo-relative.

Pascha and Bright Saturday artifacts are treated as required package inputs and read directly from canonical copies in `out/data/`:

- `out/data/pascha_day_hour_index.csv` and `.jsonl`
- `out/data/bright_saturday_service_order.csv` and `.jsonl`

If these artifacts are missing, restore or regenerate them before running the full package build.

Required artifacts checked by the verifier include:

- `out/data/pascha_day_hour_index.csv`
- `out/data/bright_saturday_service_order.csv`

## Query helper maintenance

Tracked source files:

- `query_lectionary.py`
- `passage_normalization.py`

Generated copies:

- `out/scripts/query_lectionary.py`
- `out/scripts/passage_normalization.py`

Do not maintain generated copies independently. Edit the tracked source, then use the existing builder's copy step. For a helper-only refresh without rebuilding readings or publishing to the vault, run:

```bash
uv run --python 3.11 --with beautifulsoup4 --with requests --with convertdate python -c 'from build_lectionary_reference import copy_support_modules; copy_support_modules()'
```

This writes the helper copies only. Verify the function still has that bounded scope before using it after future builder changes.

Check drift with:

```bash
cmp -s query_lectionary.py out/scripts/query_lectionary.py
cmp -s passage_normalization.py out/scripts/passage_normalization.py
```

## Synaxarium

The published titles catalog is maintained by `scripts/build_synaxarium.py` and validated by `scripts/validate_synaxarium.py`. It is already included in the npm runtime. See [the public catalog contract](docs/SYNAXARIUM_RELEASE.md).

`build_synaxarium_index.py` is intentionally separate: it builds a legacy research source map, not the public catalog.

Run it only when you want the St-Takla Synaxarium source map:

```bash
python3 build_synaxarium_index.py
```

Output:

- `out_synaxarium/`

It is not currently included in:

- `out/BUILD_SUMMARY.json`
- `query_lectionary.py`
- the main verifier

Reason: Synaxarium is a related text/source-map corpus, not a reading-table dataset. Integrating it into queries is a future enhancement, not part of the current finalized lectionary package.

## When adding new lectionary data

For release-layer data corrections (retiring rows, attaching source disclosures, adding verified witnesses, or reordering/removing daily rows), author a declarative JSON spec in `repairs/` and register it in `repairs/registry.json` rather than writing new imperative repair modules; see [docs/REPAIR_CORRECTIONS.md](docs/REPAIR_CORRECTIONS.md).

1. Use explicit source-backed rows only.
2. Preserve raw source references.
3. Add normalized/canonical refs for lookup.
4. Add source status/warning metadata if any repair is needed.
5. Rebuild:

```bash
python3 build_lectionary_reference.py
```

6. Verify:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 verify_lectionary_queries.py
```

7. Run drift checks.
8. Update Obsidian notes if the change affects the reference state.

## Last known good validation snapshot

Historical research-layer snapshot, not current 1.3.5 acceptance totals. Use the reconciliation record for fresh runtime and validation results:

- `source_ref_repair_report.csv`: 19 rows
- `copticchurch_date_readings_2020_2035.csv`: 50,382 rows
- `copticchurch_passage_index_2020_2035.csv`: 59,340 rows
- `reverse_lookup_crosswalk.csv`: 66,208 rows
- `bible_chapter_lectionary_index.csv`: generated one row per supported Bible chapter
- `bible_chapter_lectionary_occurrences.csv`: generated detailed chapter occurrence rows
- date scrape errors: 0
- generated helper drift checks: passed
