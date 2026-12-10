# Coptic Orthodox Lectionary Tools

Source pipelines, validation tools and the published `@andraws/lectionary-data` runtime package for Coptic Orthodox reading lookup and date-based Synaxarium display.

## Current runtime release

**`@andraws/lectionary-data@1.3.13` is the verified published runtime release.** It corrects Holy Week appointments using Coptic Reader, retains differing API and Ottawa witnesses as separately labeled history, and clarifies Bright Saturday's Brenton Psalm annotation without moving its MT coordinates. The unresolved Jeremiah 8 endpoint stays on hold. Synaxarium remains 366 Coptic days and 868 titles.

See the [1.3.13 reading changes](docs/releases/lectionary-data-1.3.13.md), [verified registry receipt](docs/releases/lectionary-data-1.3.13.json), and [changelog](CHANGELOG.md). The [1.3.12 release receipt](docs/releases/lectionary-data-1.3.12.json) remains historical evidence.

- [Package API and schema](packages/lectionary-data/README.md)
- [Declarative repair corrections workflow](docs/REPAIR_CORRECTIONS.md)
- [Current Synaxarium contract and release workflow](docs/SYNAXARIUM_RELEASE.md)
- [Broader lectionary validation plan](docs/LECTIONARY_VALIDATION_PLAN.md)
- [Previous canonical-appointment release](docs/history/LECTIONARY_1_3_3_RELEASE.md)

The consuming site is `george-andraws/coptic-corpus` (`stgeorge-lessons`). It pins the published version exactly and displays Synaxarium after Praxis using one shared date service. This does not create a saint-to-reading relationship.

The repository has distinct layers: research/capture material, generated reference data under `out/`, and the npm runtime under `packages/lectionary-data`. Do not confuse research Synaxarium bridges with the public titles catalog. Older execution briefs and generated internal specs are historical records, not the current npm contract.

The runtime builder applies the Jeremiah corrections after the 1.3.12 service-order corrections. Use the declared Python dependencies and recorded hash seed to reproduce the 1.3.13 reading files:

```bash
PYTHONHASHSEED=0 uv run --python 3.11 --with-requirements requirements-test.txt \
  node scripts/build_npm_package.mjs
```

For future releases, freeze source writers, build from a clean source checkout, run the full Python and Node suites, validate the exact packed archive, and compare the registry bytes after authorized publication. The 1.3.13 archive records clean source at `ea34b90`; the metadata-only commit `80e8262` does not change reading bytes. Consumer upgrades require separate parser, validator and site-build checks; a successful npm release does not deploy the site.

<!-- DATA_CONFIDENCE_START -->
## Data confidence

Counts below are generated directly from `packages/lectionary-data/data/` and verified in CI (`npm run report:confidence -- --check`). See the [prioritized review queue](docs/review-queue/README.md) to work through unconfirmed items.

### Daily Reader-confirmed coverage

| Year | Total daily rows | Reader-confirmed (`current_confirmed_coptic_reader`) | Confirmed % |
| --- | ---: | ---: | ---: |
| 2026 | 4,101 | 154 | 3.76% |
| 2027 | 4,092 | 145 | 3.54% |
| 2028 | 4,119 | 158 | 3.84% |
| **2026–2028 total** | **12,312** | **457** | **3.71%** |

### Counts by `current_status`

| `current_status` | Reverse index | Daily 2026 | Daily 2027 | Daily 2028 |
| --- | ---: | ---: | ---: | ---: |
| `current_public_or_local_reference` | 11,639 | 3,800 | 3,782 | 3,814 |
| `current_confirmed_coptic_reader` | 180 | 154 | 145 | 158 |
| `historical_witness` | 165 | 0 | 0 | 0 |
| `current_working_source_not_coptic_reader_checked` | 158 | 139 | 139 | 139 |
| `historical_candidate_removed` | 93 | 0 | 0 | 0 |
| `pending_psalm_equivalence_unresolved` | 34 | 8 | 26 | 8 |
| `pending_coptic_reader_review` | 31 | 0 | 0 | 0 |
| `superseded_by_annual_reader_identity_repair` | 7 | 0 | 0 | 0 |
| `current_confirmed_by_fixture_equivalence` | 1 | 0 | 0 | 0 |
| **Total** | **12,308** | **4,101** | **4,092** | **4,119** |
<!-- DATA_CONFIDENCE_END -->

## Tests

Run `npm test` from the repository root for the complete Python and Node suites.
It uses Python 3.11 with pinned test dependencies through uv and runs Node files
with bounded concurrency. See [testing and coverage](docs/TESTING.md) for focused
commands, the test review, research sources and the authenticated 1.3.6 calendar
baseline fixture, which runs with no skips.

## Research-layer build

Run from this directory:

```bash
python3 build_lectionary_reference.py
PYTHONDONTWRITEBYTECODE=1 python3 verify_lectionary_queries.py
```

Vault publishing is opt-in via `LECTIONARY_VAULT_DIR`: when unset, builders skip external vault writes as if `LECTIONARY_DISABLE_VAULT_PUBLISH=1` were set. When `LECTIONARY_VAULT_DIR` is set, builders publish under that directory (`LECTIONARY_VAULT_DATA` overrides the `data/` target for the crosswalk and chapter-index builders, and `LECTIONARY_DISABLE_VAULT_PUBLISH=1` always disables vault publishing). Note that `build_special_service_reference.py` remains untouched because its SHA-256 is pinned in immutable `sources/` manifests; `build_lectionary_reference.py` automatically passes `LECTIONARY_DISABLE_VAULT_PUBLISH=1` to it when `LECTIONARY_VAULT_DIR` is unset (pass `LECTIONARY_DISABLE_VAULT_PUBLISH=1` explicitly if invoking it standalone).

The main generated package lives under `out/`:

- `out/data/` - generated CSV/JSONL data
- `out/scripts/query_lectionary.py` - query helper copied from tracked `query_lectionary.py`
- `out/scripts/passage_normalization.py` - copied from tracked `passage_normalization.py`

Pascha and Bright Saturday artifacts are treated as required canonical package inputs in `out/data/`.

## Malformed source refs

Some copticchurch.net source rows contain malformed raw refs such as `Mk 14:-39`. These are repaired for indexing, but not silently: repaired rows are reported in `out/data/source_ref_repair_report.csv` and carry warning metadata in `copticchurch_passage_index_2020_2035.csv`.

## Synaxarium

The production catalog is built by `scripts/build_synaxarium.py` from the audited `synaxarium_from_coptic_reader.jsonl` and `coptic_reader_index.json` files, then checked by `scripts/validate_synaxarium.py` and the existing package-integrity gate. See the [current release workflow](docs/SYNAXARIUM_RELEASE.md).

`build_synaxarium_index.py` is a separate legacy research tool producing a St-Takla source map under `out_synaxarium/`. It is not the source of the published Coptic Reader catalog and is not integrated into `BUILD_SUMMARY.json` or `query_lectionary.py`. Preserve its evidence separately; do not ship its raw text, review metadata or bridge records as public catalog fields.

## Bible chapter index

The build also generates a chapter-level index from the reverse passage crosswalk:

- `out/data/bible_chapter_lectionary_index.csv` - one row per supported Bible chapter, including unread chapters
- `out/data/bible_chapter_lectionary_occurrences.csv` - detailed occurrence rows for chapter coverage

Query example:

```bash
python3 out/scripts/query_lectionary.py --chapter "John 2"
```
