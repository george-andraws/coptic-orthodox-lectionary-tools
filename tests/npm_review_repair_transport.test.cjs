'use strict';
// The builder's Python repair bridge must never hang on a stdin pipe: the
// payload travels in a private temp file, stdin is closed and a stalled child
// is stopped by a timeout. Exercise the real applyReviewRepairs source.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const { execFileSync } = require('node:child_process');

const root = path.resolve(__dirname, '..');
const text = fs.readFileSync(path.join(root, 'scripts/build_npm_package.mjs'), 'utf8');

function bridge(script, env = {}) {
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), 'repair-transport-repo-'));
  fs.mkdirSync(path.join(repo, 'scripts'));
  fs.writeFileSync(path.join(repo, 'scripts/apply_review_repairs.py'), script);
  const staged = [];
  const ctx = {
    path, REPO_ROOT: repo, execFileSync, writeFileSync: fs.writeFileSync, rmSync: fs.rmSync, tmpdir: os.tmpdir,
    mkdtempSync: prefix => { const dir = fs.mkdtempSync(prefix); staged.push(dir); return dir; },
    process: { env },
  };
  const start = text.indexOf('function reviewRepairTimeoutMs(');
  const end = text.indexOf('\n}\n', text.indexOf('function applyReviewRepairs(')) + 3;
  const apply = vm.runInNewContext(text.slice(start, end) + '\napplyReviewRepairs;', ctx);
  return { apply, staged, cleanup: () => fs.rmSync(repo, { recursive: true, force: true }) };
}

test('payload is passed as a read-only file with stdin closed, result read from stdout', () => {
  const { apply, staged, cleanup } = bridge([
    'import json, sys',
    'assert sys.argv[1] == "--input"',
    'assert sys.stdin is None or sys.stdin.read() == ""',
    'payload = json.load(open(sys.argv[2], encoding="utf-8"))',
    'print(json.dumps({"mode": payload["mode"], "rows": payload["rows"][::-1]}))',
  ].join('\n'));
  try {
    const rows = Array.from({ length: 20000 }, (_, i) => ({ i, text: 'x'.repeat(200) }));
    const result = apply('reverse', { rows });
    assert.equal(result.mode, 'reverse');
    assert.equal(result.rows.length, rows.length);
    assert.equal(result.rows[0].i, rows.length - 1);
    assert.equal(staged.length, 1);
    assert.equal(fs.existsSync(staged[0]), false, 'temp payload removed after success');
  } finally { cleanup(); }
});

test('a stalled repair child is stopped by the timeout and its temp payload removed', () => {
  const { apply, staged, cleanup } = bridge('import time\ntime.sleep(60)\n', { LECTIONARY_REVIEW_REPAIR_TIMEOUT_MS: '1500' });
  try {
    const started = Date.now();
    assert.throws(() => apply('daily', { days: {} }), /Review repair projection \(daily\) exceeded 1500 ms and was stopped/);
    assert.ok(Date.now() - started < 20000, 'timeout fired promptly');
    assert.equal(fs.existsSync(staged[0]), false, 'temp payload removed after timeout');
  } finally { cleanup(); }
});

test('a projection refusal surfaces the child stderr in the thrown error', () => {
  const { apply, cleanup } = bridge('import sys\nsys.stderr.write("Source drift refused\\n")\nsys.exit(3)\n');
  try {
    assert.throws(() => apply('daily', {}), /Source drift refused/);
  } finally { cleanup(); }
});
