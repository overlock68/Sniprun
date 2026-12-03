import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from sniprun.adapters import GenericAdapter, PythonAdapter
from sniprun.mcp_server import _handle_request, _run_sniprun, main


class TestRegressions(unittest.TestCase):
    def test_shell_quoting_and_redirection(self):
        with tempfile.TemporaryDirectory(prefix='sniprun space ') as directory:
            script = Path(directory) / 'script with spaces.py'
            script.write_text("import sys; print(sys.argv[1])")
            argv = [sys.executable, str(script), 'argument with spaces']
            command = subprocess.list2cmdline(argv) if os.name == 'nt' else shlex.join(argv)
            result = _run_sniprun(command, cwd=directory, expect_marker='argument with spaces')
            self.assertEqual(result['status'], 'PASS', result)
            self.assertEqual(result['adapter'], 'python')
            result = _run_sniprun(command + ' > "output file.txt"', cwd=directory,
                                 expect_file='output file.txt')
            self.assertEqual(result['status'], 'PASS', result)
            self.assertEqual((Path(directory) / 'output file.txt').read_text().strip(), 'argument with spaces')
            script.write_text('import sys; sys.exit(7)')
            result = _run_sniprun(command, cwd=directory)
            self.assertEqual((result['status'], result['exit_code']), ('FAIL', 7))

    def test_invalid_requests_do_not_crash(self):
        requests = [None, [], {'id': 1}, {'id': 1, 'method': 'tools/call', 'params': []}]
        arguments = [{}, [], {'command': 1}, {'command': ' '}, {'command': 'echo ok', 'cwd': []},
                     {'command': 'echo ok', 'keep_log': 'false'}, {'command': 'echo ok', 'expect_marker': ''},
                     {'command': 'echo ok', 'log_dir': 2}, {'command': 'echo ok', 'expect_file': None}]
        requests += [{'id': 1, 'method': 'tools/call', 'params': {
            'name': 'run_and_summarize', 'arguments': args}} for args in arguments]
        with patch('sniprun.mcp_server.run_command') as run:
            for request in requests:
                with self.subTest(request=request):
                    self.assertIn('error', _handle_request(request))
            run.assert_not_called()

    def test_server_recovers_after_bad_input_and_execution_failure(self):
        def call(arguments):
            return {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {
                'name': 'run_and_summarize', 'arguments': arguments}}
        with tempfile.TemporaryDirectory() as directory:
            requests = [call({'command': 'echo ok', 'cwd': str(Path(directory) / 'absent')}),
                        call({'command': 'echo RECOVERED', 'expect_marker': 'RECOVERED'})]
            incoming = io.StringIO('{bad json\n[]\n' + '\n'.join(json.dumps(req) for req in requests) + '\n')
            outgoing = io.StringIO()
            with patch('sys.stdin', incoming), patch('sys.stdout', outgoing):
                self.assertEqual(main(), 0)
            responses = [json.loads(line) for line in outgoing.getvalue().splitlines()]
            self.assertEqual(len(responses), 4)
            self.assertEqual(responses[0]['error']['code'], -32700)
            self.assertEqual(responses[1]['error']['code'], -32600)
            self.assertTrue(responses[2]['result']['isError'])
            self.assertFalse(responses[3]['result']['isError'])

    def test_root_cause_survives_long_traceback(self):
        output = '\n'.join(f'File "module{i}.py", line 1' for i in range(30))
        result = PythonAdapter().parse(output + '\nValueError: actual root cause', 1, 0)
        self.assertIn('ValueError: actual root cause', result.errors)
        self.assertLessEqual(len(result.errors), 15)

    def test_zero_counts_do_not_hide_errors(self):
        adapter = GenericAdapter()
        message = 'error: deployment failed; 0 errors recovered'
        self.assertIn(message, adapter.parse(message, 0, 0).errors)
        self.assertEqual(adapter.parse('0 errors, 0 failed', 0, 0).errors, [])
        output = '\n'.join(f'{i} passed; 1 failed' for i in range(20)) + '\nerror: real failure'
        self.assertIn('error: real failure', adapter.parse(output, 1, 0).errors)


if __name__ == '__main__':
    unittest.main()
