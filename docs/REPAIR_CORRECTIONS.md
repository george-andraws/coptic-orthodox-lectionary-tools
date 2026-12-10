# Declarative Repair Corrections Workflow

Future release corrections that authenticate pinned sources, edit a bounded set of reverse/daily rows against a frozen predecessor fixture, and require an exact inverse should be authored as declarative JSON specs under `repairs/` executed by `repair_engine.py` rather than new bespoke Python repair modules.

## 1. Data-First vs. Computational Code

Use a declarative `repairs/*.json` spec when a release adjustment consists of:
- Retiring rows (`active`, `status`, `current_status`, `removed_marker`, `removal_effective_version`).
- Attaching source disclosure metadata or JSON proof fields.
- Adding source-derived rows or expanding variant groups against pinned source receipts.
- Removing rows from daily lists (optionally scoped to `dates`) and renumbering `reading_order`.
- Reordering bounded daily slots or applying exact snapshot transitions against an authenticated predecessor snapshot.

Keep logic in Python only when a layer is genuinely computational or couples deeply to shared algorithmic helpers — for example:
- Calendar K1-K6 metadata and display labels (`calendar_review_repairs.py`).
- Algorithmic composite merges (`composite_followup_repairs.py`).
- Shared LXX / Psalm coordinate alignment and cross-layer helpers (`evidence_followup_repairs.py`, `metadata_followup_repairs.py`).
- Cycle-year selectors, multiset collapse, or dynamic group materialization (`site_review_repairs.py`, `final_site_review_repairs.py`).

## 2. Spec Format Reference (`lectionary-repair-spec-v1`)

Every declarative spec uses `"schema": "lectionary-repair-spec-v1"`. The engine organizes all specs into four modes:

1. `row_edits` (default when `mode` is omitted or `"row_edits"`): sparse reverse row edits plus daily list edits with derived minimal-diff inverses (`repairs/pk6_release.json`). Most new corrections belong here.
2. `variant_groups`: 3-way context matching with 1->N group expansion and conflicting-foreign-field inverse reconciliation (`repairs/revelation_release.json`).
3. `daily_reorder`: daily-only slot permutation with successor-order detection (`repairs/good_friday_order.json`).
4. `exact_snapshot`: full-array or keyed-subset exact predecessor/successor snapshot transitions (`repairs/holy_week_continuation.json`, `repairs/jeremiah_followup.json`).

### Top-level keys

| Key | Required | Purpose |
| --- | --- | --- |
| `schema` | Yes | Must be `"lectionary-repair-spec-v1"`. |
| `name` | Yes | Layer identifier (`spec_name` in `repairs/registry.json`). |
| `error_prefix` | Recommended | Prefix used in all fail-closed `ValueError` messages. |
| `mode` | Optional | `"row_edits"` (default), `"variant_groups"`, `"daily_reorder"`, or `"exact_snapshot"`. |
| `fixture` | Yes | `{"path": "<repo-relative>", "sha256": "<64 lowercase hex>"}` for the frozen predecessor JSON/JSON.GZ fixture. |
| `secondary_fixtures` | Optional | Additional pinned fixtures (e.g. `published_reverse` in `jsonl.gz` format). |
| `proof` | Optional | Either `{"path": "...", "sha256": "...", "pinned_files_field": "files"}` or `{"literal": {...}}`. |
| `assertions` | Recommended | List of fail-closed source assertions checked fresh on every `authenticate()` call. |
| `lifecycle_fields` | Optional | Overrides the default lifecycle completeness guard fields (`active`, `status`, `state`, `include_in_current_index`, `removal_effective_version`). |
| `reverse` / `daily` | For `row_edits` | Target edits, matching mode, `forbidden_disclosure_keys`, and renumbering rules (or mode sub-object `variant_groups`+`variant_rules`, `daily_reorder`, or `exact_snapshot`). |

### Supported row operations (`row_edits` mode)

Inside `reverse.edits` and `daily.edits`:

- `retire_row`: sets `active`, `status`, `removed_marker`, `removal_effective_version`, and optional `current_status` / `extra_fields`.
- `attach_disclosure_note`: parses `source_disclosure` JSON and either merges `disclosure_key` into existing source objects (`"mode": "merge_into_sources"`) or appends a new source object (`"mode": "append"`), updating `source_disclosure_count` when present. Supports `$proof.path`, `$proof.sha256`, `$original.<field>`, and `$new.<field>` placeholders.
- `set_fields`: merges `fields` onto matched rows.
- `add_row`: materializes a new row from an inline `row` object or by cloning `from_identity_key`, applying `fields` and `post_edits`, and inserting at `position` (`"append"`, `{"index": N}`, `{"after_identity_key": "..."}`, or `{"before_identity_key": "..."}`).
- `remove_from_daily`: removes `target_identity_key` / `target_identity_keys` (optionally scoped by `"dates"`) and renumbers `reading_order` when `renumber_reading_order` is true (default).

## 3. Starting from the Correction Template

Start a typical new correction by copying [docs/templates/correction-template.json](templates/correction-template.json). It uses only `row_edits` building blocks and needs zero new Python:

1. **Predecessor `fixture` & `proof` + `assertions`**: pin the frozen predecessor snapshot (`sha256`), optional review receipt (`proof`), and any source file or read-only SQLite assertions that must still match before edits run.
2. **Reverse `edits`**:
   - Attach a disclosure note (`attach_disclosure_note`) referencing `$proof.path` / `$proof.sha256` on companion rows.
   - Retire superseded rows (`retire_row`) with explicit `removed_marker` and `removal_effective_version` while leaving inactive history in reverse.
   - Add source-qualified replacements (`add_row` cloning `from_identity_key` at `{"after_identity_key": ...}`, setting a distinct `source_locator` so `identity_or_locator` matching stays unambiguous, plus `post_edits` disclosure).
3. **Daily `edits`**:
   - Remove retired appointments (`remove_from_daily`) on the affected `"dates"` and keep `"renumber_reading_order": true` so `reading_order` stays contiguous (`1..N`).
4. **Fail-closed guards**: setting `forbidden_disclosure_keys` on `reverse` and `daily` rejects forged notes on unqualified rows or non-target dates.

## 4. Worked Example: The `pk6_release` Pilot

`repairs/pk6_release.json` replaced the hand-coded projection/inverse logic in `pk6_release_repairs.py`:

```json
{
  "schema": "lectionary-repair-spec-v1",
  "name": "PK6",
  "error_prefix": "PK6",
  "fixture": {
    "path": "sources/revelation-review-1.3.10/published-1.3.9-PK6-targets.json.gz",
    "sha256": "92dfe0ff360c8a10b7771ec089d76a734b1585f0979202f83a8829354c48857a"
  },
  "proof": {
    "path": "sources/revelation-review-1.3.10/PK6-source-review.json",
    "sha256": "337e30219dd476a21d7cc98734589efe1cb766acbc896d02866ec432555f35eb",
    "pinned_files_field": "files"
  },
  "reverse": {
    "fixture_key": "reverse_rows",
    "match_mode": "identity_or_locator",
    "require_all_targets": true,
    "forbidden_disclosure_keys": ["historical_reference_review"],
    "edits": [
      {
        "op": "attach_disclosure_note",
        "target_identity_key": "rid_51b705f0fe56936ed731",
        "disclosure_key": "historical_reference_review",
        "mode": "merge_into_sources",
        "include_proof": true,
        "extra": {
          "disposition": "local_transcription_error_inactive_audit_witness",
          "source_review_path": "$proof.path",
          "source_review_sha256": "$proof.sha256"
        }
      },
      {
        "op": "retire_row",
        "target_identity_key": "rid_51b705f0fe56936ed731",
        "active": false,
        "status": "removed",
        "current_status": "historical_witness",
        "removed_marker": "removed_by_PK6_local_transcription_error_review",
        "removal_effective_version": "1.3.10"
      }
    ]
  },
  "daily": {
    "fixture_key": "daily",
    "forbidden_disclosure_keys": ["historical_reference_review"],
    "edits": [
      {
        "op": "remove_from_daily",
        "target_identity_key": "rid_51b705f0fe56936ed731",
        "renumber_reading_order": true
      }
    ]
  }
}
```

In `pk6_release_repairs.py`, the public entry points simply delegate to `_LAYER = repair_engine.load_layer('repairs/pk6_release.json')`, preserving the existing module interface imported by frozen replay scripts and tests.

## 5. Source Assertions

`RepairLayer.authenticate()` rejects path escapes or symlinks and verifies every declared assertion before any row is projected or inverted:

- `pinned_sha256`: verifies exact SHA-256 digest of `path` (supports `out/sources/...` resolution via `source_paths.py`).
- `file_contains`: asserts `substring` exists in `path` (or `path_from_proof`).
- `file_line_equals`: asserts line `line` (1-based, optional `"strip": true`) equals `expected`.
- `file_line_contains`: asserts line `line` contains `substring`.
- `file_line_startswith`: asserts line `line` starts with `prefix`.
- `sqlite_query`: opens SQLite database `path` read-only with `?mode=ro&immutable=1` and asserts `[list(r) for r in conn.execute(query).fetchall()] == expected`.

## 6. How the Derived Inverse Works

Every layer derives its exact inverse from the declaration plus its authenticated predecessor fixture — never hand-written reverse code:

1. **Predecessor baseline authentication**: `baseline()` reads and SHA-256-verifies the frozen `fixture` JSON.
2. **Forward vs. inverse state check**: For each matched row (or ordered daily array), `_check()` enforces exact cell and `lifecycle_fields` equality against `originals` (forward) or `expected` (inverse).
3. **Minimal field rewriting**: `_rewrite()` replaces only the fields introduced or modified by the edit, removes fields added strictly by that edit, and preserves unrelated foreign fields attached by neighboring layers.
4. **Daily removals & additions**: `restore_daily()` restores removed rows from `originals` into their original positions and restores original `reading_order` values when `renumber_reading_order` is enabled, dropping rows added by `add_row`.
5. **Completeness, replay & wrong-date guards**: Missing or duplicated targets, `forbidden_disclosure_keys` on unrelated contexts/dates, or tampered post-edit rows fail closed with `ValueError`. Replaying an already-projected input restores to the predecessor first and re-projects to guarantee idempotency.

## 7. Adding a New Correction & Registry Ordering

To add a release correction for version `1.3.x`:

1. Freeze any new source receipts under `sources/` and generate an immutable predecessor fixture snapshot if needed (never edit existing hash-pinned files under `sources/` or `tests/fixtures/`).
2. Create `repairs/<correction_name>.json` from [docs/templates/correction-template.json](templates/correction-template.json) using `lectionary-repair-spec-v1`.
3. Register the spec at the appropriate position in [repairs/registry.json](../repairs/registry.json) with `id`, `spec`, `spec_name`, `module`, `release_version`, `scope`, and `apply_stage`.
4. Add a thin wrapper module if release scripts or tests import by module name, and wire it into [scripts/apply_review_repairs.py](../scripts/apply_review_repairs.py) and [scripts/review_release_contract.py](../scripts/review_release_contract.py) in registry order.
5. Verify staging: `repairs/` is copied as a directory by `tests/helpers/copy_review_build_inputs.cjs` so isolated Node/build sandboxes load every spec and `repairs/registry.json`.
6. Run `tests/test_repair_validation.py`, `tests/test_repair_registry.py`, and `tests/test_declarative_correction_workflow.py` plus dedicated unit/parity tests.

### Strict Schema Validation (`repair_schema.py`)

Every declarative spec and registry manifest is strictly validated on load (`RepairLayer.__init__`, `load_spec`, and `repair_schema.validate_registry`) using standard-library checks (no runtime schema dependency):

- **Unknown keys rejected at every level**: top-level keys must match the chosen `mode`, and nested blocks (`fixture`, `secondary_fixtures.*`, `proof`, `assertions[*]`, `reverse`/`daily` sections and edits, `variant_groups`/`variant_rules[*]`, `daily_reorder`, `exact_snapshot`, and `repairs/registry.json` entries) fail closed on unknown or missing required keys.
- **Exact SHA-256 and path hygiene**: all structural `sha256` / literal `*_sha256` digests must be 64 lowercase hexadecimal characters (`$proof.*` template references excepted), and every path must be normalized repository-relative, free of `..` traversal or symlinks, and resolve to an existing file (or directory for `source_dir`).
- **1-to-1 Registry Contract**: loading any `repairs/*.json` spec when `repairs/registry.json` is present verifies every `repairs/*.json` file (other than `registry.json`) appears exactly once in `repairs/registry.json` with a matching `spec_name`.
- **Template Parity**: `tests/test_repair_validation.py` validates `docs/templates/correction-template.json` and the test-only demo spec through `repair_schema.validate_spec` so documentation templates cannot drift from the schema.

## 8. Verification (Rule 3 Package Invariance)

After any change to repair specs, `repair_engine.py`, `repair_schema.py`, or build scripts, prove that existing published package bytes are unchanged (or inspect any intended release diff):

1. Commit all changes so the git tree is clean (the verifier refuses dirty trees).
2. Run the automated reproducibility check (this is the same command run by the `package` job in CI):
   ```bash
   npm run verify:package
   ```
   `scripts/verify_package_reproducible.mjs` rebuilds `@andraws/lectionary-data` inside `uv` with `LECTIONARY_DISABLE_VAULT_PUBLISH=1` and `PYTHONHASHSEED=0`, verifies every file under `packages/lectionary-data` is byte-identical except `meta.json`'s `source_repo_commit` and `generated_at`, prints a summary (or byte/line diff details on mismatch), and always restores `packages/lectionary-data`.
3. Run `LECTIONARY_DISABLE_VAULT_PUBLISH=1 npm test` before pushing.

## 9. From a Completed Checklist to a Correction Spec

Use `npm run report:upcoming -- --days 60` (or `docs/review-queue/review_queue.csv`) to check unconfirmed appointments side by side with the Coptic Reader app. Once the owner completes a checklist, turn those verified items into a declarative correction spec as follows (never modify existing hash-pinned files under `sources/` or `tests/fixtures/`):

1. **Capture the evidence**: For every checked reading or service, capture:
   - a screenshot of the Coptic Reader view (recording app version, navigation path, and date/service heading), and
   - a verbatim UTF-8 text transcript (`.txt`) of the Coptic Reader headings and passage text, plus a structured JSON receipt summarizing each checked reading, its line numbers, and printed reference.
2. **Store under `sources/`**: Place new captures in a new release-scoped directory such as `sources/coptic-reader/<review-slug>-YYYY-MM-DD/` (with raw `.txt` and screenshot files alongside a `source-manifest.json` or `source-facts.json` receipt). Keep full private captures outside the npm tarball if rights-restricted, and commit only the allowed factual receipt + verified reference metadata.
3. **Fingerprint every file**: Compute SHA-256 digests and byte counts for each captured file and receipt:
   ```bash
   shasum -a 256 sources/coptic-reader/<review-slug>-YYYY-MM-DD/*
   ```
   Record those exact 64-char lowercase hex digests in `proof.sha256` and `assertions` (`pinned_sha256`, `file_contains`, `file_line_equals`) inside the new `repairs/<correction>.json` spec, and pin the predecessor release snapshot under `fixture` (`tests/fixtures/<predecessor>.json.gz`).
4. **Map checklist answers to `repair_engine.py` building blocks (`row_edits`)**:
   - **If ticked `[x] matches`**: Use `set_fields` to promote `current_status` to `"current_confirmed_coptic_reader"` and `attach_disclosure_note` (`mode: "merge_into_sources"`, `include_proof: true`) referencing `$proof.path` and `$proof.sha256`.
   - **If ticked `[x] differs: correct reading is ___`**: Use `attach_disclosure_note` + `retire_row` (`active: false`, `status: "removed"`, `current_status: "historical_witness"`, explicit `removed_marker` and `removal_effective_version`) on the superseded row, `add_row` (`from_identity_key`, `position: {"after_identity_key": ...}`, distinct `source_locator`, `current_status: "current_confirmed_coptic_reader"`) for the Reader-confirmed reading, and update `daily.edits` (`remove_from_daily` + `add_row` / `set_fields` with `"renumber_reading_order": true`).
   - **If ticked `[x] not in Reader`**: Use `attach_disclosure_note` + `retire_row` (retaining the inactive witness in reverse history) and `remove_from_daily` (with `"renumber_reading_order": true`).

### Worked Example from an Existing Reader Confirmation (`1.3.13` Jeremiah Follow-up)

In release `1.3.13` (`repairs/jeremiah_followup.json`), retained Coptic Reader captures resolved three Holy Week appointments against working API and Ottawa witnesses without changing older source files:

- **Captured evidence & fingerprints**:
  - `sources/coptic-reader/holy-week-review-qualified-2026-10-29/thursday--thursday-day--6th-hour.txt` (`39,810` bytes, `sha256`: `4318fbbce5db75e4033b7f56f9487be2b4d9ffa051dfea33d78051984add367e`, documenting Covenant Thursday Sixth Hour `Jeremiah 7:1-15` at line 12 and `Sirach 12:13-13:1` at line 106)
  - `sources/coptic-reader/holy-week-review-qualified-2026-10-29/friday--11th-hour.txt` (`77,790` bytes, `sha256`: `32e1cab53d275e25ff1b574c5bdaa624a95fecc935f19c38ef69f64835816d1b`, documenting Great Friday Eleventh Hour `Exodus 12:1-14` at line 12)
  - `sources/jeremiah-followup-1.3.13/source-facts.json` (`sha256`: `de85c7763eb0f0b221c30f8423152eb8ac210fa48a98d07e047ed43b6614d465`, pinned as `proof` and via `pinned_sha256` assertions)
- **Predecessor fixture**: `tests/fixtures/jeremiah-published-1.3.12.json.gz` (`sha256`: `51459e51f14f3a6593acd3c43e45ce0db6d35e0fd61b73afaeadfa334a6e16a6`).
- **Outcome**: Reader appointments (`Jer 7:1-15`, `Sir 12:13-13:1`, `Exod 12:1-14`, `Jer 9:7-11`) were promoted as `current_confirmed_coptic_reader`, unsupported companion `Lev 23:5-12` was kept inactive (not in Reader daily output), and differing API/Ottawa witnesses were retained as labeled inactive witnesses — all enforced deterministically and reversibly by `repair_engine.py`. For typical single-appointment checklist updates going forward, author a `mode: "row_edits"` spec starting from [docs/templates/correction-template.json](templates/correction-template.json).
