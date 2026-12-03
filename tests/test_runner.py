import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from sniprun.adapters import CppAdapter, PythonAdapter, RustAdapter, GenericAdapter
from sniprun.cli import main
from sniprun.mcp_server import _handle_request, _run_sniprun
from sniprun.runner import run_command


class TestRunner(unittest.TestCase):
    def test_default_and_full_raw_log(self):
        with tempfile.TemporaryDirectory() as directory:
            cmd = [sys.executable, '-c', "import os; os.write(1, b'\\x1b[31mhello\\x1b[0m\\r\\n'); os.write(2, b'warning: detail\\xff\\n')"]
            result = run_command(cmd, cwd=directory)
            self.assertNotIn('log_path', result)
            self.assertFalse((Path(directory) / '.sniprun').exists())
            result = run_command(cmd, cwd=directory, keep_log=True)
            path = Path(result['log_path'])
            self.assertTrue(path.is_absolute())
            self.assertEqual(path.read_bytes(), b'\x1b[31mhello\x1b[0m\r\nwarning: detail\xff\n')
            self.assertIn('warning: detail', result['warnings'][0])
            second = run_command(cmd, cwd=directory, log_dir='custom')
            self.assertNotEqual(second['log_path'], result['log_path'])
            self.assertEqual(Path(second['log_path']).parent, Path(directory) / 'custom')

    def test_evidence_and_stale_file(self):
        with tempfile.TemporaryDirectory() as directory:
            cmd = [sys.executable, '-c', "from pathlib import Path; Path('done.txt').write_text('done'); print('COMPLETE')"]
            result = run_command(cmd, cwd=directory, expect_marker='COMPLETE', expect_file='done.txt')
            self.assertEqual(result['status'], 'PASS')
            changed = run_command([sys.executable, '-c', "from pathlib import Path; Path('done.txt').write_text('updated output')"],
                                  cwd=directory, expect_file='done.txt')
            self.assertEqual(changed['status'], 'PASS')
            for marker, file in [('missing', None), (None, 'done.txt'), (None, 'absent.txt')]:
                result = run_command([sys.executable, '-c', "print('ok')"], cwd=directory,
                                     expect_marker=marker, expect_file=file)
                self.assertEqual(result['status'], 'FAIL')
                self.assertEqual(result['exit_code'], 0)
            result = run_command([sys.executable, '-c', "import sys; print('COMPLETE'); sys.exit(7)"],
                                 cwd=directory, expect_marker='COMPLETE')
            self.assertEqual((result['status'], result['exit_code']), ('FAIL', 7))

    def test_cli_compatibility_and_opt_in_exit(self):
        def invoke(options, script):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = main(options + ['--', sys.executable, '-c', script])
            return code, output.getvalue()
        code, output = invoke(['--json'], "print('ok')")
        self.assertEqual(code, 0)
        self.assertEqual(set(json.loads(output)), {'status', 'adapter', 'duration_s', 'summary', 'errors'})
        self.assertEqual(invoke([], 'import sys; sys.exit(7)')[0], 7)
        self.assertEqual(invoke(['--expect-marker', 'DONE'], "print('ok')")[0], 1)
        self.assertEqual(invoke(['--expect-marker', 'DONE'], "print('DONE')")[0], 0)

    def test_mcp_options_schema_and_error(self):
        schema = _handle_request({'id': 1, 'method': 'tools/list'})['result']['tools'][0]['inputSchema']
        self.assertTrue({'keep_log', 'log_dir', 'expect_marker', 'expect_file'} <= schema['properties'].keys())
        with patch('sniprun.mcp_server.run_command', return_value={'status': 'FAIL'}) as run:
            response = _handle_request({'id': 2, 'method': 'tools/call', 'params': {
                'name': 'run_and_summarize', 'arguments': {'command': 'echo ok', 'cwd': '.',
                'keep_log': True, 'expect_marker': 'done', 'expect_file': 'out'}}})
            self.assertTrue(response['result']['isError'])
            self.assertEqual(run.call_args.kwargs['expect_file'], 'out')
            self.assertTrue(run.call_args.kwargs['keep_log'])
        result = _run_sniprun('echo SNIPRUN_COMPLETE', cwd='', expect_marker='SNIPRUN_COMPLETE')
        self.assertEqual(result['status'], 'PASS')

    def test_diagnostics_and_counts(self):
        fixtures = [
            (PythonAdapter(), 'warning: deprecated\n1 failed, 12 passed, 2 skipped in 1.0s', 1, '12 passed'),
            (PythonAdapter(), 'Ran 17 tests in 0.1s\nOK', 0, '17 tests'),
            (CppAdapter(), 'main.cpp:2: warning: unused\n100% tests passed, 0 tests failed out of 4', 0, 'out of 4'),
            (RustAdapter(), 'warning: unused\ntest result: FAILED. 2 passed; 1 failed', 1, '2 passed'),
            (GenericAdapter(), 'warning: old\nerror: partial failure', 0, 'ok'),
        ]
        for adapter, output, code, count in fixtures:
            with self.subTest(adapter=adapter.name, output=output):
                summary = adapter.parse(output, code, 0.1)
                self.assertIn(count, summary.summary_line)
                if 'warning:' in output:
                    self.assertTrue(summary.warnings)
                if code == 0 and adapter.name != 'generic':
                    self.assertEqual(summary.errors, [])
        summary = PythonAdapter().parse('Traceback\nValueError: bad input', 1, 0.1)
        self.assertIn('ValueError: bad input', summary.errors)
        summary = GenericAdapter().parse(('warning: ' + 'x' * 2000 + '\n') * 100, 0, 0.1)
        self.assertLessEqual(len(summary.warnings), 8)
        self.assertLessEqual(len(summary.warnings[0]), 500)

    def test_benchmark_is_reproducible(self):
        from benchmark import benchmark
        rows = benchmark()
        self.assertEqual(rows, benchmark())
        self.assertEqual(len(rows), 6)
        for row in rows:
            self.assertGreater(row['raw_bytes'], row['summary_bytes'])
            self.assertGreater(row['reduction_percent'], 90)


if __name__ == '__main__':
    unittest.main()
