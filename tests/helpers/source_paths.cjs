'use strict';
// Mirrors source_paths.canonical_relative: evidence cites packaged sources as
// out/sources/<name>, while the bytes live once under sources/.
module.exports = function canonicalSourcePath(relative) {
  const parts = String(relative).split('/');
  if (parts.length !== 3 || parts[0] !== 'out' || parts[1] !== 'sources' || parts[2] === 'SOURCE_MANIFEST.json') return String(relative);
  if (parts[2] === 'KatamerosDatabase.sqlite') return 'sources/katameros-api/Core/KatamerosDatabase.db';
  if (parts[2] === 'lectionary_corrections.json') return 'sources/lectionary_corrections.json';
  return `sources/pdfs/${parts[2]}`;
};
