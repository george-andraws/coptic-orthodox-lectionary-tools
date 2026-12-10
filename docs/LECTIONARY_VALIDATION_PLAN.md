# Lectionary Data Validation Plan

Last updated: 2026-10-29

Frozen published baseline for the current repair: `@andraws/lectionary-data@1.3.6`; the unreleased `1.3.7` candidate and its separate publication gates are documented in [the current release record](history/LECTIONARY_1_3_7_RELEASE.md). See [the earlier artifact/source reconciliation](history/LECTIONARY_1_3_5_RECONCILIATION.md) and [Synaxarium runtime contract and release workflow](SYNAXARIUM_RELEASE.md). Research/design-layer gates below still describe their own artifacts; they do not authorize shipping a Synaxarium reading bridge or private review fields. Reconciliation does not clear recorded baseline failures or authorize a new npm publication.

## Purpose

This document defines the release validation plan for the Coptic lectionary data package and generated design artifacts. The goal is to prove, with repeatable checks, that the data is structurally valid, source-backed, findable by date and passage, free of unclassified duplicates/loss, and honestly classified against available authority sources.

This is not a one-file diff. The lectionary data has multiple layers:

1. raw and copied source files
2. parsed source indexes under `out/data/`
3. design-layer artifacts under `out/design/`
4. runtime package files under `packages/lectionary-data/`
5. optional npm tarball produced from the package directory

Each layer has a separate validation gate.

## Authority model

Use source authority tiers. Do not merge all sources into one undifferentiated truth set.

| Tier | Source | Role |
|---|---|---|
| 1 | Coptic Reader locked fixtures | Current-practice authority only inside captured fixture scope |
| 2 | copticchurch.net date-resolved readings | Public current-practice reference for daily readings |
| 3 | Katameros SQLite/API source | Structured cycle source for annual, Sunday, Great Lent, and Holy Fifty readings |
| 4 | St. Mary Ottawa / UKMID Katameros PDFs and extracted text | Printed witness, Pascha source text, and historical comparison |
| 5 | Curated special-service, Bright Saturday, and Agpeya data | Local structured source with explicit provenance |
| 6 | Legacy Synaxarium bridge | Internal research/discovery only, not a production public-catalog input or proof of assigned proper readings |

Rules:

- Coptic Reader governs only where fixture/captured data exists.
- Do not invent Coptic Reader extraction. Use locked fixtures or a documented reproducible access path.
- Printed Pascha witnesses are retained and classified. They are not automatically current authority when Coptic Reader differs.
- Internal legacy bridge rows retain their research basis/confidence. The 1.3.0 public catalog has no bridge fields or reading associations; its separate audited Coptic Reader scope is all 366 fixed days in capture year 1743, not confirmation of every lectionary reading.
- Psalm comparisons must normalize MT/LXX numbering before diffing.

## Release validation commands

Run from repo root. The full list covers research/design rebuilds as well as the npm package. For a Synaxarium-only change, follow the narrower current release guide rather than rerunning unrelated research generators:

```bash
# Complete Python and Node inventories in the pinned test environment:
npm test
python3 scripts/validate_synaxarium.py
python3 -m py_compile \
  scripts/verify_calendar_coverage.py \
  scripts/verify_package_integrity.py \
  scripts/verify_source_manifest.py \
  scripts/compare_external_sources.py \
  scripts/compare_package_active_equivalence.py \
  tests/test_validation_scripts.py
python3 verify_design_deliverables.py
python3 verify_lectionary_queries.py
python3 scripts/verify_source_manifest.py
python3 scripts/verify_calendar_coverage.py --strict-complete-calendar
python3 scripts/compare_external_sources.py
python3 scripts/verify_package_integrity.py
# For releases that add inactive/removed provenance rows, install the previous package version
# into a temporary baseline dir and compare active behavior against the candidate package.
python3 scripts/compare_package_active_equivalence.py <previous-package-dir> packages/lectionary-data
python3 scripts/verify_package_integrity.py --tarball packages/lectionary-data/andraws-lectionary-data-<version>.tgz
git diff --check
```

For a JSON/CSV audit packet, run:

```bash
mkdir -p audit_artifacts/validation_release_gate_YYYY-MM-DD
python3 scripts/verify_source_manifest.py \
  --output audit_artifacts/validation_release_gate_YYYY-MM-DD/source_manifest.json
python3 scripts/verify_calendar_coverage.py \
  --strict-complete-calendar \
  --output audit_artifacts/validation_release_gate_YYYY-MM-DD/calendar_coverage.json
python3 scripts/compare_external_sources.py \
  --output audit_artifacts/validation_release_gate_YYYY-MM-DD/copticchurch_comparison.json \
  --csv-output audit_artifacts/validation_release_gate_YYYY-MM-DD/copticchurch_comparison.csv
python3 scripts/verify_package_integrity.py \
  --output audit_artifacts/validation_release_gate_YYYY-MM-DD/package_integrity.json
python3 scripts/compare_package_active_equivalence.py \
  <previous-package-dir> packages/lectionary-data \
  --output audit_artifacts/validation_release_gate_YYYY-MM-DD/active_equivalence.json
python3 scripts/verify_package_integrity.py \
  --tarball packages/lectionary-data/andraws-lectionary-data-<version>.tgz \
  --output audit_artifacts/validation_release_gate_YYYY-MM-DD/package_tarball_integrity.json
```

## Gate 1: source manifest integrity

Script: `scripts/verify_source_manifest.py`

Validates:

- `out/sources/SOURCE_MANIFEST.json` parses as JSON.
- Manifest entries are unique basenames (the historical `out/sources/<name>` provenance names).
- Each entry's `path` names its single canonical file under `sources/` (`sources/pdfs/`, `sources/katameros-api/Core/KatamerosDatabase.db` or `sources/lectionary_corrections.json`). The path must stay inside the repository, match the entry name and not be a symlink. Sources are read in place and no longer copied into `out/sources/`.
- The manifest does not list itself or SQLite runtime sidecars (`-wal`, `-shm`, `-journal`). Self-hashes are unstable and are not valid evidence.
- Every manifest entry exists.
- Byte counts match.
- SHA-256 hashes match.
- No source files exist under `out/sources/` without a manifest entry.

Evidence and fingerprint maps written before this change still cite `out/sources/<name>`. Those hash-pinned files are not rewritten; `source_paths.py` (and `canonicalSourcePath` in `scripts/build_npm_package.mjs`) resolve such citations to the canonical file.

Hard failures:

- missing source file
- byte-count mismatch
- SHA-256 mismatch
- duplicate manifest file
- self-entry for `SOURCE_MANIFEST.json`
- unmanifested source files

## Gate 2: generated design deliverables

Script: `verify_design_deliverables.py`

Validates:

- schema vocabularies and field contracts
- row counts against `out/design/BUILD_DESIGN_SUMMARY.json`
- reverse-index no-loss materialization from presentation rows
- duplicate reverse-index keys
- source disclosure aggregation
- status/removed-marker disagreement handling
- daily JSON exact match against dated presentation rows
- Psalm crosswalk coverage
- Pascha attestation/residue classifications
- Synaxarium and bridge integrity

Hard failures include malformed schema, missing required fields, duplicate reverse-index keys, status disagreements not classified, missing source disclosure, malformed removed markers, and stale generated daily files.

## Gate 3: query/reverse-lookup behavior

Script: `verify_lectionary_queries.py`

Validates:

- required artifacts exist
- query helper source and packaged helper are in sync
- false-positive guards such as `John 2` not matching `John 20` or `1 John 2`
- Pascha regression rows
- parser edge cases
- malformed raw-reference repair report
- duplicate source reading tuples
- canonical span validity
- Pascha source-text dedupe invariants
- chapter occurrence labels and row counts

Hard failures include parser gaps, invalid canonical spans, duplicate source tuples, known Pascha regression loss, and query false positives.

## Gate 4: daily calendar coverage

Script: `scripts/verify_calendar_coverage.py`

Validates:

- package daily files exist for all `meta.shipped_years`
- `meta.json` exposes `schemaVersion` / `schema_version`
- every shipped civil date exists as a daily JSON key, including Holy Week and Bright Saturday dates
- structural Holy Week/Bright Saturday rows materialized into daily files are documented in `meta.structural_date_resolver.structural_daily_additions_by_year`
- every key is an ISO date in the correct year
- every date maps to an array of readings
- package daily arrays are sorted by unique `reading_order`; `slot_order` may repeat for split Psalm/reading fragments
- package metadata count fields match actual file contents

Hard failure:

- any missing shipped civil date, including Holy Week or Bright Saturday

Strict mode is required for release validation:

```bash
python3 scripts/verify_calendar_coverage.py --strict-complete-calendar
```

## Gate 5: current-source cached preservation comparison

Script: `scripts/compare_external_sources.py`

The default input is `out/data/copticchurch_passage_index_current_2020_2035.csv`. The unqualified passage-index CSV/JSONL files are preserved historical snapshots; diagnose them only through `--legacy-snapshot` or explicit source selection. Do not silently replace or promote these snapshots as current outputs.

Validates:

- Full dated occasion/service/hour/raw-slot/reference/family keys and occurrence multiplicity against the reconciled current sidecar.
- Exact source-backed prophecy order and physical consumer order, including rejection of order99, omitted/duplicate/reordered/truncated or wrong-context rows.
- Package-only inline LXX annotations are stripped for canonical-reference comparison, without changing the captured printed Psalm citation.
- Current calendar overlays are compared symmetrically on both source and package sides.
- Source-only suppression dispositions require exact documented Nineveh **Vespers** context, seasonal date, source identity, authority/reason and authenticated evidence hashes. Vespers evidence cannot authorize suppression of Matins or another service.
- Structural-only Pascha/Bright Saturday rows outside cached-source scope are disclosed separately and checked for eligible date/occasion/hour/family/current-state/duplicate metadata, not silently counted as cached parity.

This is **not a fresh live scrape or independent primary-source completeness oracle**. Its preserved current-cache agreement does not authenticate the endpoints or completeness of the excluded structural service tables. Exact Coptic Reader rendered-table/direct-service evidence and independent source-derived expectations are separate required gates.

Hard failures:

- Missing or extra comparable occurrences, wrong boundaries/context/order, invalid removed-state visibility or duplicate occurrences.
- Invalid or unauthenticated suppression/structural exclusion contexts.
- Missing current sidecar; no automatic legacy fallback.

## Gate 6: package and tarball integrity

Script: `scripts/verify_package_integrity.py`

Validates:

- `package.json` and `meta.json` agree on package name and version
- required runtime files exist
- reverse-index JSONL parses
- `meta.occasion_index_rows` matches actual JSONL row count
- reverse-index duplicate active keys are zero
- inactive source-priority provenance rows are marked with `active: false`, `status: "removed"`, a removal reason, preferred reading fields, and a user-facing `consumer_note`
- package reverse-index rows have no legacy `Kiak` or `Baba` spellings in consumer-facing labels; runtime labels use `Kiahk` and `Babah`
- package reverse-index rows have no unresolved source-priority passage conflicts where lower-priority cycle rows overlap current copticchurch.net rows for the same normalized consumer context/service/hour/slot but disagree on the passage span
- every row has required runtime fields
- `spans_json` and `source_disclosure` parse
- `source_disclosure_count` matches parsed disclosure length
- daily `rows`, `date_count`, and `reading_count` match actual files
- CommonJS exports resolve package paths, the Synaxarium lookup/meta and the pure calendar converter
- Synaxarium integrity passes the same acceptance path, including exact source fingerprints, public field allowlists, all 366 day keys and 868 unique records
- tarball file set is exactly the expected runtime set when `--tarball` is supplied

Expected runtime tarball file set:

```text
LICENSE
README.md
calendar.js
data/synaxarium/synaxarium.json
data/daily/lectionary-2026.json
data/daily/lectionary-2027.json
data/daily/lectionary-2028.json
data/reverse_lectionary_index.jsonl
index.js
meta.json
package.json
```

## Gate 7: active package equivalence for provenance-only releases

Script: `scripts/compare_package_active_equivalence.py`

Use this gate when a release adds inactive/removed provenance rows but should not change active consumer behavior.

Validates:

- active reverse-index rows match the previous published baseline
- daily files match the previous published baseline
- candidate-only additions are limited to rows marked inactive/removed

Hard failures:

- any active row added, removed, or changed unexpectedly
- any shipped daily file changed unexpectedly
- missing baseline package directory

## Gate 8: audited Synaxarium catalog

Script: `scripts/validate_synaxarium.py`, called by package integrity. Builder: `scripts/build_synaxarium.py`. Source fingerprint fixture: `tests/fixtures/synaxarium-1743.json`, outside npm files.

Require 366 exact frozen Coptic keys and 868 unique records. Preserve source IDs, canonical titles, types and order. Rank/displayOrder are capture priority, not liturgical precedence. Group IDs remain null. Nasie 6 must be leap-only.

Reject missing/substituted days, duplicate/malformed IDs, invalid slugs, per-day count mismatches even with an unchanged total, changed source projections, malformed records, invalid types/order/grouping, incorrect year flags and any unknown/private field at day or record level. Run all seeded mutation tests, not just the passing catalog check.

Verify the one package calendar converter against source-index civil dates, independent conversion samples, early years, Gregorian centuries, Coptic new year/Nasie 6 and multiple timezones. No bounded captured-year map or timezone-dependent offset is acceptable.

The 1.3.0 release recorded 58 passing Python tests, 3 passing Node tests, all 366 capture dates matching, and 5,716 independent convertdate samples with zero mismatches. These are historical release results to rerun for relevant changes.

## High-confidence fixes policy

Fix immediately when:

- a generated manifest is internally invalid
- metadata labels are demonstrably ambiguous or wrong
- package projection does not match verified design outputs
- a validator can prove row loss, duplicate keys, invalid spans, or malformed JSON
- a source typo correction is backed by concrete source evidence

Do not auto-fix when:

- the difference requires Coptic Reader confirmation but no locked fixture exists
- a Psalm mismatch has not been normalized across MT/LXX conventions
- a printed witness and current-practice source disagree but the correct status is not source-backed
- a Synaxarium association is thematic rather than explicit

## Current known limitations

1. Shipped daily files cover 2026-2028 with complete civil-date coverage, including Holy Week and Bright Saturday structural rows where copticchurch.net daily cache lacks date-resolved rows.
2. Structural-only occasions outside the shipped civil-year daily scope remain available through the reverse/supporting layers, not daily files.
3. Coptic Reader reading validation remains fixture-limited. The separate Synaxarium title catalog covers all 366 fixed days of capture year 1743; this does not broaden the authority of uncaptured reading rows.
4. `rows` in `meta.daily_files` is retained as a legacy alias for `date_count`. Use `date_count` and `reading_count` going forward.

## Package update decision rule

Recommend an npm package update when any runtime package file changes:

- `package.json`
- `meta.json`
- `README.md`
- `index.js`
- `calendar.js`
- `data/synaxarium/synaxarium.json`
- `data/reverse_lectionary_index.jsonl`
- `data/daily/*.json`

Do not recommend an npm package update for repo-only validation scripts, docs, or audit artifacts unless the package runtime files also changed.

Because npm versions are immutable, choose an appropriate new semantic version and revalidate before an explicitly authorized publication. Backward-compatible data/API additions used a minor bump for 1.3.0; documentation-only or corrective releases may use a patch. Updating source docs alone does not publish a new artifact. Stop on publication failure, and distinguish npm processing/availability from site installation, Git push, deployment and phone acceptance.
