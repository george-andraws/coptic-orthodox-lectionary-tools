"""CI sharding must run every Python test file exactly once."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import ci_test_shard as shard  # noqa: E402


class CiTestShardTests(unittest.TestCase):
    def test_every_test_file_lands_in_exactly_one_shard(self) -> None:
        files = shard.test_files()
        self.assertIn('tests/test_ci_test_shard.py', files)
        for count in (1, 3, 8):
            buckets = shard.assign(files, shard.load_durations(), count)
            flat = [name for bucket in buckets for name in bucket]
            self.assertEqual(sorted(flat), files, count)
            self.assertEqual(len(flat), len(set(flat)), count)

    def test_unknown_files_are_still_assigned_and_balance_is_greedy(self) -> None:
        files = ['tests/test_a.py', 'tests/test_b.py', 'tests/test_c.py', 'tests/test_new.py']
        buckets = shard.assign(files, {'tests/test_a.py': 10, 'tests/test_b.py': 6, 'tests/test_c.py': 4}, 2)
        self.assertEqual(sorted(n for b in buckets for n in b), files)
        # Unknown test_new takes the median (6): a(10) | b(6) new(6) | then c(4) joins the lighter a.
        self.assertEqual(buckets, [['tests/test_a.py', 'tests/test_c.py'], ['tests/test_b.py', 'tests/test_new.py']])

    def test_recorded_durations_name_real_files(self) -> None:
        stale = sorted(set(shard.load_durations()) - set(shard.test_files()))
        self.assertEqual(stale, [], 'refresh tests/ci_durations.json with --update-from')

    def test_rejects_invalid_shard_arguments(self) -> None:
        with self.assertRaises(ValueError):
            shard.assign(['tests/test_a.py'], {}, 0)
        with self.assertRaises(SystemExit):
            shard.main(['--shard', '3', '--of', '2'])


if __name__ == '__main__':
    unittest.main()
