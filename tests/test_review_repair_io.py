"""The npm builder hands review-repair payloads over a read-only file, not stdin."""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import apply_review_repairs as repairs  # noqa: E402


class ReviewRepairFileTransport(unittest.TestCase):
    def run_main(self, argv, stdin_text=None):
        stdin = io.StringIO(stdin_text) if stdin_text is not None else mock.Mock(spec=io.TextIOBase)
        stdout = io.StringIO()
        with mock.patch.object(sys, 'stdin', stdin), mock.patch.object(sys, 'stdout', stdout):
            repairs.main(argv)
        return stdin, stdout.getvalue()

    def test_input_file_is_read_and_result_goes_to_stdout_only(self) -> None:
        seen = {}

        def fake_project(mode, payload):
            seen['mode'], seen['payload'] = mode, payload
            return {'rows': payload['rows'], 'note': 'é'}

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'in.json'
            source.write_text(json.dumps({'mode': 'reverse', 'rows': [{'a': 1}]}), encoding='utf-8')
            with mock.patch.object(repairs, 'project', fake_project):
                stdin, out = self.run_main(['--input', str(source)])
            self.assertEqual(seen, {'mode': 'reverse', 'payload': {'rows': [{'a': 1}]}})
            self.assertEqual(json.loads(out), {'rows': [{'a': 1}], 'note': 'é'})
            stdin.read.assert_not_called()
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ['in.json'], 'child writes no files')

    def test_runpy_wrapper_script_path_is_tolerated_but_other_arguments_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'in.json'
            source.write_text('{"mode": "daily"}', encoding='utf-8')
            with mock.patch.object(repairs, 'project', lambda mode, payload: {'mode': mode}):
                _, out = self.run_main([repairs.__file__, '--input', str(source)])
                self.assertEqual(json.loads(out), {'mode': 'daily'})
                with self.assertRaises(SystemExit), mock.patch.object(sys, 'stderr', io.StringIO()):
                    self.run_main(['--output', 'x.json', '--input', str(source)])

    def test_stdin_fallback_is_preserved(self) -> None:
        with mock.patch.object(repairs, 'project', lambda mode, payload: {'mode': mode}):
            _, out = self.run_main([], stdin_text='{"mode": "daily"}')
        self.assertEqual(json.loads(out), {'mode': 'daily'})

    def test_unknown_mode_still_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'in.json'
            source.write_text('{"mode": "unknown"}', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'Unknown review projection mode'):
                self.run_main(['--input', str(source)])


if __name__ == '__main__':
    unittest.main()
