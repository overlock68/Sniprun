import contextlib
import ctypes
import io
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from sniprun.cli import main
from sniprun.mcp_server import _handle_request
from sniprun.runner import run_command


def shell_command(argv):
    return subprocess.list2cmdline(argv) if os.name == 'nt' else shlex.join(argv)


def is_running(pid):
    if os.name == 'nt':
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
        if not handle:
            if ctypes.get_last_error() == 87:  # Process no longer exists.
                return False
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return kernel.WaitForSingleObject(handle, 0) == 258
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        # A terminated Linux child may remain a zombie until its parent reaps it.
        stat = Path(f'/proc/{pid}/stat')
        return not (stat.exists() and stat.read_text().split(') ')[1].startswith('Z'))
    except ProcessLookupError:
        return False


class TestTimeouts(unittest.TestCase):
    def test_timeout_stops_children_and_preserves_partial_logs(self):
        worker = '''import os, subprocess, sys, time
from pathlib import Path
role = int(sys.argv[1])
Path(f'pid-{role}').write_text(str(os.getpid()))
if role < 2:
    subprocess.Popen([sys.executable, __file__, str(role + 1)])
else:
    os.write(1, b'COMPLETE\\r\\n')
    os.write(2, b'\\x1b[31mwarning: partial output\\x1b[0m\\n')
    Path('done.txt').write_text('partial artifact')
time.sleep(30)
'''
        for shell in (False, True):
            with self.subTest(shell=shell), tempfile.TemporaryDirectory() as directory:
                script = Path(directory) / 'worker with spaces.py'
                script.write_text(worker)
                argv = [sys.executable, str(script), '0']
                started = time.monotonic()
                result = run_command(shell_command(argv) if shell else argv,
                                     cwd=directory, shell=shell, timeout_s=1.5,
                                     keep_log=shell, expect_marker='COMPLETE', expect_file='done.txt')
                self.assertLess(time.monotonic() - started, 10)
                pids = [int(path.read_text()) for path in Path(directory).glob('pid-*')]
                try:
                    self.assertEqual(len(pids), 3, 'Fixture must start all descendants before the timeout')
                    deadline = time.monotonic() + 2
                    while any(is_running(pid) for pid in pids) and time.monotonic() < deadline:
                        time.sleep(0.02)
                    self.assertFalse(any(is_running(pid) for pid in pids), 'A descendant survived timeout cleanup')
                    self.assertEqual((result['status'], result['exit_code'], result['timed_out']), ('FAIL', 124, True))
                    self.assertIn('Timed out', result['summary'])
                    self.assertEqual(result['timeout_s'], 1.5)
                    self.assertTrue(all(item['satisfied'] for item in result['completion_evidence']))
                    self.assertFalse(any('cleanup' in warning for warning in result.get('warnings', [])))
                    log = Path(result['log_path'])
                    self.assertTrue(log.is_absolute())
                    self.assertEqual(log.read_bytes(), b'COMPLETE\r\n\x1b[31mwarning: partial output\x1b[0m\n')
                finally:
                    for pid in pids:
                        if is_running(pid):
                            if os.name == 'nt':
                                subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'],
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                            else:
                                os.kill(pid, signal.SIGKILL)

    def test_fast_runs_keep_child_exit_codes_and_do_not_retain_logs(self):
        with tempfile.TemporaryDirectory() as directory:
            for timeout_s in (None, 5):
                for code in (0, 7, 124):
                    result = run_command([sys.executable, '-c', f'import sys; sys.exit({code})'],
                                         cwd=directory, timeout_s=timeout_s)
                    self.assertEqual(result['exit_code'], code)
                    self.assertNotIn('log_path', result)
                    if timeout_s is None:
                        self.assertNotIn('timed_out', result)
                    else:
                        self.assertFalse(result['timed_out'])
            self.assertFalse((Path(directory) / '.sniprun').exists())

    def test_cli_timeout_and_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = main(['--json', '--timeout', '0.5', '--log-dir', directory, '--',
                             sys.executable, '-u', '-c', "import time; print('started'); time.sleep(30)"])
            result = json.loads(stdout.getvalue())
            self.assertEqual(code, 124)
            self.assertTrue(result['timed_out'])
            self.assertIn(b'started', Path(result['log_path']).read_bytes())
        for value in ('0', '-1', 'nan', 'inf', 'nonsense'):
            with self.subTest(value=value), patch('sniprun.cli.run_command') as run:
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
                    main(['--timeout', value, '--', sys.executable])
                self.assertEqual(exc.exception.code, 2)
                run.assert_not_called()

    def test_mcp_rejects_bad_timeouts_and_advertises_option(self):
        schema = _handle_request({'id': 1, 'method': 'tools/list'})['result']['tools'][0]['inputSchema']
        self.assertIn('timeout_s', schema['properties'])
        for value in (0, -1, True, None, '5', float('nan'), float('inf')):
            with self.subTest(value=value), patch('sniprun.mcp_server.run_command') as run:
                response = _handle_request({'id': 2, 'method': 'tools/call', 'params': {
                    'name': 'run_and_summarize', 'arguments': {'command': 'echo ok', 'timeout_s': value}}})
                self.assertEqual(response['error']['code'], -32602)
                run.assert_not_called()

    def test_cleanup_failure_is_reported_with_partial_log(self):
        target = 'sniprun.runner.subprocess.run' if os.name == 'nt' else 'sniprun.runner.os.killpg'
        with tempfile.TemporaryDirectory() as directory:
            with patch(target, side_effect=PermissionError('cleanup denied')):
                result = run_command([sys.executable, '-u', '-c',
                                      "import time; print('partial'); time.sleep(30)"],
                                     cwd=directory, timeout_s=0.5)
            self.assertTrue(result['timed_out'])
            self.assertEqual(result['exit_code'], 124)
            self.assertTrue(any('cleanup denied' in warning for warning in result['warnings']))
            self.assertIn(b'partial', Path(result['log_path']).read_bytes())

    def test_stdio_server_accepts_next_command_after_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            command = shell_command([sys.executable, '-u', '-c', "import time; print('partial'); time.sleep(30)"])
            requests = []
            for command, timeout_s in ((command, 0.5), ('echo RECOVERED', 5)):
                requests.append({'id': len(requests) + 1, 'method': 'tools/call', 'params': {
                    'name': 'run_and_summarize', 'arguments': {
                        'command': command, 'timeout_s': timeout_s, 'cwd': directory}}})
            proc = subprocess.run([sys.executable, '-m', 'sniprun.mcp_server'],
                                  input='\n'.join(json.dumps(req) for req in requests) + '\n',
                                  text=True, capture_output=True, timeout=10, check=True)
            responses = [json.loads(line) for line in proc.stdout.splitlines()]
            self.assertEqual(len(responses), 2)
            first = json.loads(responses[0]['result']['content'][0]['text'])
            self.assertTrue(responses[0]['result']['isError'])
            self.assertTrue(first['timed_out'])
            self.assertEqual(first['exit_code'], 124)
            self.assertIn(b'partial', Path(first['log_path']).read_bytes())
            second = json.loads(responses[1]['result']['content'][0]['text'])
            self.assertFalse(responses[1]['result']['isError'])
            self.assertEqual(second['exit_code'], 0)
            self.assertFalse(second['timed_out'])


if __name__ == '__main__':
    unittest.main()
