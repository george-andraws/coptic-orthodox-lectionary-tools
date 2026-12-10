'use strict';

const fs = require('node:fs');
const path = require('node:path');

// This fixture runs the real review pipeline, with its production source
// authentication intact. It does not enable a test-only activation mode.
module.exports = function copyReviewBuildInputs(sourceRoot, fixtureRoot) {
  function copy(relative) {
    const destination = path.join(fixtureRoot, relative);
    fs.mkdirSync(path.dirname(destination), { recursive: true });
    fs.cpSync(path.join(sourceRoot, relative), destination, { recursive: true });
  }
  for (const name of fs.readdirSync(sourceRoot)) {
    if (name.endsWith('.py')) copy(name);
  }
  for (const name of fs.readdirSync(path.join(sourceRoot, 'sources'), { withFileTypes: true })) {
    if (name.isFile() && name.name.endsWith('.json')) copy(`sources/${name.name}`);
  }
  for (const relative of [
    'scripts/apply_review_repairs.py',
    'repairs',
    'out/data/reverse_lookup_crosswalk.csv',
    'out/data/katameros_cycle_passage_index.csv',
    'out/design/reverse_lectionary_presentation.csv',
    'sources/katameros-api/Core/KatamerosDatabase.db',
    'sources/coptic-reader/holy-week-review-qualified-2026-10-29',
    'sources/coptic-reader/kiahk-23-qualified-2026-10-29',
    'sources/coptic-reader/matins-source-accepted-2026-10-07/evidence/lent-source-completion-04/attempts/2026-04-03-ready02',
    'sources/coptic-reader/lent-qualified-2026-10-07/2026-03-13',
    'sources/resolver-review-2026-10-29',
    'sources/mark-followup-1.3.8',
    'sources/metadata-followup-1.3.8',
    'sources/revelation-review-1.3.10',
    'sources/holy-week-continuation-1.3.12',
    'sources/jeremiah-followup-1.3.13',
    'tests/fixtures/jeremiah-published-1.3.12.json.gz',
    'sources/katameros-api/Core/Factories/Feasts/PaschaThursday.cs',
    'tests/fixtures/holy-week-continuation-published-1.3.11.json.gz',
    'tests/fixtures/holy-week-continuation-reverse-1.3.11.jsonl.gz',
    'tests/fixtures/good-friday-published-1.3.11.json.gz',
    'sources/coptic-reader/pascha-resolution-qualified-2026-10-25/fresh-pascha/friday--12th-hour.txt',
    'sources/katameros-api/Core/Factories/Feasts/PaschaWednesday.cs',
    'sources/katameros-api/Core/Factories/FeastsFactory.cs',
    'sources/site-review-1.3.11',
    'sources/pdfs/UK_Midlands_Katameros_Lent.txt',
    'sources/coptic-reader/bright-composites-qualified-2026-10-25/saturday--matins.txt',
    'sources/coptic-reader/bright-composites-qualified-2026-10-25/saturday--liturgy-of-the-word.txt',
    'build_special_service_reference.py',
    'cache/copticchurch_html/2023-06-25.html',
    'cache/copticchurch_html/2023-07-12.html',
    'cache/copticchurch_html/2022-11-18.html',
    'cache/copticchurch_html/2024-02-08.html',
    'sources/coptic-reader/psalmody-qualified-2026-10-25/bright-saturday-midnight-praises.full.txt',
    'sources/katameros-api/Core/Factories/Feasts/PaschaFriday.cs',
    'sources/pdfs/St_Mary_Ottawa_Katameros_Holy_Pascha_EN.pdf',
    'sources/katameros-api/Core/Repositories/ReadingsRepository.cs',
    'docs/reviews/luke-composites-1.3.8/published-1.3.7-composite-witnesses.json',
    'docs/reviews/timothy-luke-evidence-1.3.8/baseline-targets.json',
    'sources/coptic-reader/special-context-projection-2026-10-07',
    'sources/coptic-reader/covenant-thursday-qualified-2026-10-25',
    'sources/coptic-reader/special-classification-integration-2026-10-07/source-classification-verdicts.json',
    'cache/copticchurch_html/2024-08-13.html',
    'sources/pdfs/St_Mary_Ottawa_Katameros_Holy_Pascha_EN.txt',
  ]) copy(relative);
  const pins = JSON.parse(fs.readFileSync(path.join(sourceRoot, 'sources/resolver-review-2026-10-29/composite-source-pins.json'), 'utf8'));
  for (const relative of Object.keys(pins)) copy(relative);
};
