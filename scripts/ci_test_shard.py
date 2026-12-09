#!/usr/bin/env python3
"""Print the Python test files for one CI shard.

Every tests/test_*.py file belongs to exactly one shard, so a new test file is
always run even before it has a recorded duration. Files are balanced by the
per-file seconds in tests/ci_durations.json (longest first onto the lightest
shard); unknown files use the median. Refresh the durations from a junit report
with --update-from when the balance drifts; correctness never depends on them.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DURATIONS = ROOT / 'tests' / 'ci_durations.json'


def test_files(root: Path = ROOT) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in (root / 'tests').glob('test_*.py'))


def load_durations(path: Path = DURATIONS) -> dict[str, float]:
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def assign(files: list[str], durations: dict[str, float], shards: int) -> list[list[str]]:
    if shards < 1:
        raise ValueError('shard count must be positive')
    known = [durations[f] for f in files if f in durations]
    default = statistics.median(known) if known else 1.0
    weights = {f: float(durations.get(f, default)) for f in files}
    buckets: list[list[str]] = [[] for _ in range(shards)]
    loads = [0.0] * shards
    for name in sorted(files, key=lambda f: (-weights[f], f)):
        index = min(range(shards), key=lambda i: (loads[i], i))
        buckets[index].append(name)
        loads[index] += weights[name]
    return [sorted(bucket) for bucket in buckets]


def durations_from_junit(report: Path) -> dict[str, float]:
    totals: dict[str, float] = defaultdict(float)
    for case in ET.parse(report).getroot().iter('testcase'):
        module = case.get('classname', '').split('.')
        # classname is tests.test_x[.Class]; map back to the file path.
        if len(module) >= 2 and module[0] == 'tests':
            totals[f'tests/{module[1]}.py'] += float(case.get('time') or 0)
    return {name: round(seconds, 2) for name, seconds in sorted(totals.items())}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shard', type=int, help='1-based shard number')
    parser.add_argument('--of', type=int, help='total shard count')
    parser.add_argument('--update-from', type=Path, help='rewrite tests/ci_durations.json from a pytest junit XML report')
    args = parser.parse_args(argv)
    if args.update_from:
        DURATIONS.write_text(json.dumps(durations_from_junit(args.update_from), indent=2) + '\n', encoding='utf-8')
        return 0
    if not args.of or not args.shard or not 1 <= args.shard <= args.of:
        parser.error('--shard N --of M with 1 <= N <= M is required')
    files = assign(test_files(), load_durations(), args.of)[args.shard - 1]
    print('\n'.join(files))
    return 0


if __name__ == '__main__':
    sys.exit(main())
