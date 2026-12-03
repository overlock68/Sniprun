"""Shared execution, optional log retention, and completion evidence."""

from __future__ import annotations

from pathlib import Path
import math
import os
import re
import signal
import subprocess
import tempfile
import time

from sniprun.adapters import get_adapter

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def _file_state(path: Path):
    if not path.is_file():
        return None
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size


def timeout_seconds(value):
    """Validate timeouts for the runner and argparse without accepting NaN/inf."""
    if isinstance(value, bool):
        raise ValueError('timeout must be a positive, finite number of seconds')
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError('timeout must be a positive, finite number of seconds')
    return seconds


def _new_log(base, log_dir=None):
    directory = base / (log_dir if log_dir is not None else '.sniprun/logs')
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=directory, prefix='run-', suffix='.log', delete=False) as log:
        return Path(log.name).resolve()


def _terminate_tree(proc):
    warnings = []
    try:
        if os.name == 'nt':
            killed = subprocess.run(
                [str(Path(os.environ['SystemRoot']) / 'System32/taskkill.exe'),
                 '/PID', str(proc.pid), '/T', '/F'],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if killed.returncode:
                warnings.append('Could not confirm process-tree cleanup (taskkill failed).')
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except (OSError, subprocess.TimeoutExpired) as exc:
        warnings.append(f'Could not confirm process-tree cleanup: {exc}')
    # Reap the parent even if tree cleanup failed; never wait indefinitely here.
    try:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired) as exc:
        warnings.append(f'Could not confirm parent process cleanup: {exc}')
    return warnings


def _timed_run(cmd, cwd, shell, timeout_s, log_path):
    # Disk capture avoids blocking on pipes inherited by descendants after a timeout.
    capture = log_path.open('w+b') if log_path else tempfile.TemporaryFile()
    with capture:
        proc = subprocess.Popen(
            cmd, cwd=cwd or None, shell=shell, stdout=capture, stderr=subprocess.STDOUT,
            start_new_session=os.name != 'nt',
        )
        timed_out = False
        warnings = []
        try:
            proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            timed_out = True
            warnings = _terminate_tree(proc)
        except BaseException:
            _terminate_tree(proc)
            raise
        capture.seek(0)
        raw = capture.read(os.fstat(capture.fileno()).st_size)
    return raw, 124 if timed_out else proc.returncode, timed_out, warnings


def run_command(cmd, cwd=None, *, shell=False, keep_log=False, log_dir=None,
                expect_marker=None, expect_file=None, timeout_s=None):
    if timeout_s is not None:
        timeout_s = timeout_seconds(timeout_s)
    base = Path(cwd or Path.cwd()).resolve()
    target = (base / expect_file).resolve() if expect_file is not None else None
    before = _file_state(target) if target else None
    # Reserve the log before executing so a bad destination cannot hide a run.
    log_path = None
    if keep_log or log_dir is not None:
        log_path = _new_log(base, log_dir)
    start = time.perf_counter()
    timed_out = False
    cleanup_warnings = []
    if timeout_s is None:
        proc = subprocess.run(cmd, cwd=cwd or None, shell=shell, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT)
        raw, exit_code = proc.stdout or b'', proc.returncode
        if log_path:
            log_path.write_bytes(raw)
    else:
        raw, exit_code, timed_out, cleanup_warnings = _timed_run(cmd, cwd, shell, timeout_s, log_path)
        if timed_out and not log_path:
            try:
                log_path = _new_log(base)
                log_path.write_bytes(raw)
            except OSError as exc:
                cleanup_warnings.append(f'Could not retain partial log: {exc}')
    duration = round(time.perf_counter() - start, 2)
    cleaned = strip_ansi(raw.decode('utf-8', errors='replace'))
    adapter = get_adapter([cmd] if isinstance(cmd, str) else cmd)
    summary = adapter.parse(cleaned, exit_code, duration)
    result = dict(status=summary.status, adapter=adapter.name, duration_s=duration,
                  summary=summary.summary_line, errors=summary.errors,
                  exit_code=exit_code)
    if timeout_s is not None:
        result.update(timeout_s=timeout_s, timed_out=timed_out)
    if timed_out:
        result['status'] = 'FAIL'
        result['summary'] = f'Timed out after {timeout_s:g}s; ' + result['summary']
    if summary.warnings or cleanup_warnings:
        result['warnings'] = summary.warnings + cleanup_warnings
    if log_path:
        result['log_path'] = str(log_path)
    evidence = []
    if expect_marker is not None:
        evidence.append(dict(kind='marker', expected=expect_marker,
                             satisfied=expect_marker in cleaned))
    if target:
        after = _file_state(target)
        evidence.append(dict(kind='file', expected=str(target),
                             satisfied=after is not None and after != before))
    if evidence:
        result['completion_evidence'] = evidence
        if not all(item['satisfied'] for item in evidence):
            result['status'] = 'FAIL'
            result['errors'].append('Expected completion evidence missing (marker or new/changed output file).')
    return result


def format_text(result):
    lines = [f"[{result['status']}] ({result['adapter']}, {result['duration_s']}s) {result['summary']}"]
    lines.extend(f'  {line}' for line in result['errors'])
    lines.extend(f'  {line}' for line in result.get('warnings', []))
    if 'log_path' in result:
        lines.append(f"  Full log: {result['log_path']}")
    for item in result.get('completion_evidence', []):
        lines.append(f"  Evidence {item['kind']}: {'met' if item['satisfied'] else 'MISSING'} ({item['expected']})")
    return '\n'.join(lines)
