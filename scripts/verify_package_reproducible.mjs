#!/usr/bin/env node
/**
 * Automated Rule 3 verification: rebuild @andraws/lectionary-data from a clean
 * working tree, prove every file under packages/lectionary-data matches the
 * committed bytes (except meta.json's source_repo_commit and generated_at),
 * and always restore the working tree afterwards.
 */
import { execFileSync, spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readdirSync, readFileSync, rmSync, statSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const REPO_ROOT = path.resolve(__dirname, '..');
const PACKAGE_REL = 'packages/lectionary-data';
const PACKAGE_DIR = path.join(REPO_ROOT, PACKAGE_REL);
const BUILD_SCRIPT = path.join(REPO_ROOT, 'scripts', 'build_npm_package.mjs');

function git(args) {
  return execFileSync('git', args, { cwd: REPO_ROOT, encoding: 'utf8' });
}

function dirtyEntries() {
  const raw = git(['status', '--porcelain=v1']);
  return raw ? raw.split('\n').filter(Boolean) : [];
}

function sha256(buf) {
  return createHash('sha256').update(buf).digest('hex');
}

function walkFiles(dir, prefix = '') {
  const files = new Map();
  const entries = readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name));
  for (const entry of entries) {
    const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      for (const [k, v] of walkFiles(full, rel)) {
        files.set(k, v);
      }
    } else if (entry.isFile()) {
      files.set(rel, readFileSync(full));
    }
  }
  return files;
}

function firstDiffSnippet(beforeBuf, afterBuf) {
  const beforeLines = beforeBuf.toString('utf8').split('\n');
  const afterLines = afterBuf.toString('utf8').split('\n');
  const limit = Math.max(beforeLines.length, afterLines.length);
  for (let i = 0; i < limit; i += 1) {
    if (beforeLines[i] !== afterLines[i]) {
      const b = (beforeLines[i] ?? '<EOF>').slice(0, 120);
      const a = (afterLines[i] ?? '<EOF>').slice(0, 120);
      return `first diff at line ${i + 1}: before=${JSON.stringify(b)} after=${JSON.stringify(a)}`;
    }
  }
  return 'binary or trailing-newline mismatch';
}

function compareMetaJson(beforeBuf, afterBuf, expectedHead) {
  const errors = [];
  let beforeMeta;
  let afterMeta;
  try {
    beforeMeta = JSON.parse(beforeBuf.toString('utf8'));
    afterMeta = JSON.parse(afterBuf.toString('utf8'));
  } catch (error) {
    return [`meta.json could not be parsed as JSON: ${error.message}`];
  }

  if (!/^[0-9a-f]{40}$/.test(String(afterMeta.source_repo_commit || '')) || afterMeta.source_repo_commit !== expectedHead) {
    errors.push(`meta.json source_repo_commit=${JSON.stringify(afterMeta.source_repo_commit)} expected HEAD ${expectedHead}`);
  }
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$/.test(String(afterMeta.generated_at || ''))) {
    errors.push(`meta.json generated_at is not an ISO-8601 UTC timestamp: ${JSON.stringify(afterMeta.generated_at)}`);
  }
  if (afterMeta.source_tree_dirty !== false) {
    errors.push(`meta.json source_tree_dirty=${JSON.stringify(afterMeta.source_tree_dirty)}, expected false`);
  }

  const normalized = {
    ...afterMeta,
    source_repo_commit: beforeMeta.source_repo_commit,
    generated_at: beforeMeta.generated_at,
  };
  const normalizedBuf = Buffer.from(`${JSON.stringify(normalized, null, 2)}\n`, 'utf8');
  if (!beforeBuf.equals(normalizedBuf)) {
    const allKeys = [...new Set([...Object.keys(beforeMeta), ...Object.keys(normalized)])].sort();
    const changedKeys = allKeys.filter(
      (key) => JSON.stringify(beforeMeta[key]) !== JSON.stringify(normalized[key]),
    );
    errors.push(
      `meta.json differs beyond source_repo_commit and generated_at (keys: ${changedKeys.join(', ') || 'formatting'})`,
    );
  }
  return errors;
}

function main() {
  const initialDirty = dirtyEntries();
  if (initialDirty.length > 0) {
    console.error('Refusing to verify package reproducibility on a dirty working tree:');
    for (const line of initialDirty) console.error(`  ${line}`);
    process.exit(1);
  }

  const headCommit = git(['rev-parse', 'HEAD']).trim();
  const beforeFiles = walkFiles(PACKAGE_DIR);
  const failures = [];
  let checkedCount = 0;

  try {
    const result = spawnSync(process.execPath, [BUILD_SCRIPT], {
      cwd: REPO_ROOT,
      env: {
        ...process.env,
        LECTIONARY_DISABLE_VAULT_PUBLISH: '1',
        PYTHONHASHSEED: '0',
      },
      stdio: ['ignore', 'pipe', 'pipe'],
      encoding: 'utf8',
      maxBuffer: 64 * 1024 * 1024,
    });

    if (result.status !== 0) {
      failures.push(`build_npm_package.mjs failed with exit code ${result.status ?? result.signal}`);
      if (result.stdout) console.error(result.stdout.trimEnd());
      if (result.stderr) console.error(result.stderr.trimEnd());
    } else {
      const afterFiles = walkFiles(PACKAGE_DIR);

      for (const rel of afterFiles.keys()) {
        if (!beforeFiles.has(rel)) {
          failures.push(`Unexpected new file under ${PACKAGE_REL}: ${rel}`);
        }
      }

      for (const [rel, beforeBuf] of beforeFiles.entries()) {
        const afterBuf = afterFiles.get(rel);
        if (!afterBuf) {
          failures.push(`Missing file under ${PACKAGE_REL} after rebuild: ${rel}`);
          continue;
        }
        checkedCount += 1;
        if (rel === 'meta.json') {
          failures.push(...compareMetaJson(beforeBuf, afterBuf, headCommit));
        } else if (!beforeBuf.equals(afterBuf)) {
          const isText = /\.(json|jsonl|js|cjs|mjs|md|txt)$/i.test(rel);
          const detail = isText ? `; ${firstDiffSnippet(beforeBuf, afterBuf)}` : '';
          failures.push(
            `Byte mismatch in ${PACKAGE_REL}/${rel}: before=${beforeBuf.length}B (${sha256(beforeBuf).slice(0, 12)}) after=${afterBuf.length}B (${sha256(afterBuf).slice(0, 12)})${detail}`,
          );
        }
      }

      for (const line of dirtyEntries()) {
        const entryPath = line.slice(3).trim();
        if (!entryPath.startsWith(`${PACKAGE_REL}/`) && entryPath !== PACKAGE_REL) {
          failures.push(`Rebuild touched file outside ${PACKAGE_REL}: ${line}`);
        }
      }
    }
  } finally {
    try {
      const postFiles = walkFiles(PACKAGE_DIR);
      for (const rel of postFiles.keys()) {
        if (!beforeFiles.has(rel)) {
          rmSync(path.join(PACKAGE_DIR, rel), { force: true });
        }
      }
      execFileSync('git', ['checkout', '--', PACKAGE_REL], { cwd: REPO_ROOT, stdio: 'inherit' });
    } catch (cleanupErr) {
      failures.push(`Failed to restore ${PACKAGE_REL}: ${cleanupErr.message}`);
    }
  }

  const remainingDirty = dirtyEntries();
  if (remainingDirty.length > 0) {
    failures.push(`Working tree still dirty after restore:\n  ${remainingDirty.join('\n  ')}`);
  }

  if (failures.length > 0) {
    console.error(`FAIL: package reproducibility check failed (${failures.length} issue(s)):`);
    for (const issue of failures) console.error(`  - ${issue}`);
    process.exit(1);
  }

  if (!statSync(PACKAGE_DIR).isDirectory()) {
    console.error(`FAIL: ${PACKAGE_REL} missing`);
    process.exit(1);
  }

  console.log(
    `PASS: ${checkedCount} files under ${PACKAGE_REL} are byte-identical (meta.json differs only in source_repo_commit and generated_at); tree restored clean.`,
  );
}

main();
