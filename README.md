# sniprun

**Zero-dependency CLI and MCP server that executes code and returns compact summaries to save AI context windows.**

When AI coding agents run builds or tests, raw terminal logs (progress bars, boilerplate, full stack traces) can easily burn 500–10,000+ tokens per iteration. `sniprun` wraps any command, strips ANSI formatting, and returns only the signal:

- **Passing runs**: compact `PASS` summary with duration, test totals and useful diagnostics.
- **Failing runs**: `FAIL` status with extracted file/line/error lines and available test totals.

## Installation

```bash
pip install --no-build-isolation -e .
```

## CLI Usage

```bash
sniprun -- pytest
sniprun --json -- cargo test
sniprun -- g++ main.cpp -o main
```

If `sniprun` isn't on your `PATH` in an existing shell session, run it as a module:

```bash
python -m sniprun.cli -- pytest
```

## Supported Languages & Adapters

- **Python** (`pytest`, `python`, `unittest`): Summarizes pass counts or extracts `FAILED` / `ERROR` / `File "...", line ...` lines.
- **C++** (`g++`, `clang++`, `gcc`, `cmake`, `ctest`): Extracts `file:line:col: error:` lines and drops verbose template/include noise.
- **Rust** (`cargo`): Summarizes `test result: ok.` or extracts `error[...]`, `-->`, and panic lines.
- **Generic Fallback**: Works with any other language or tool (Java, Go, Node, etc.)—returns `PASS` on exit `0` or extracts `error`/`fail`/`exception` lines on failure.

## MCP Server

`sniprun` includes a zero-dependency stdio MCP server exposing `run_and_summarize`:

```json
{
  "mcpServers": {
    "sniprun": {
      "command": "python",
      "args": ["-m", "sniprun.mcp_server"]
    }
  }
}
```

## Retain full logs and check completion

```bash
sniprun --keep-log -- pytest
sniprun --json --log-dir ./logs -- cargo test
sniprun --expect-marker "BUILD COMPLETE" --expect-file dist/app.exe -- python build.py
```

Logs are **opt-in**. `--keep-log` writes a uniquely named file under
`.sniprun/logs` in the command's working directory. `--log-dir` selects another
directory and implies retention. The summary prints the absolute `Full log:` path;
JSON and MCP return `log_path`. The log contains the complete merged stdout/stderr
bytes, including ANSI codes; the summary strips ANSI and decodes UTF-8 with
replacement. Logs may contain secrets printed by the command. No automatic cleanup
is performed; remove retained logs when no longer needed. Without a timeout, output
is buffered in memory until the command exits. Timed runs capture to disk; with
`--keep-log` or `--log-dir`, the retained file receives output while the command runs.
The child tool may still buffer its own output; unflushed data cannot be recovered.

Without evidence options, PASS means exit code zero. `--expect-marker` additionally
requires a literal, case-sensitive substring in the cleaned output. `--expect-file`
requires a regular file created or changed during the run, resolved against the
command's working directory. Change detection uses modification/creation timestamps
and size; it is an operational check, not content validation. Existing unchanged files
and directories do not satisfy it. When both options are supplied, both must pass.
Missing evidence makes status FAIL and makes the CLI return 1 if the command returned
zero. A nonzero child exit code is always preserved. MCP keeps the actual child
`exit_code`, reports individual `completion_evidence` results, and sets `isError` on
FAIL. A marker or file does not establish correctness of its contents.

Warnings and errors are retained even on successful exits, without overriding the
child's success status. Diagnostics are deduplicated and bounded to 8 warning and
15 error lines, 500 characters each; available pytest, unittest, ctest and Rust totals
are included in the summary. Use the full log for omitted detail. Existing CLI syntax,
default child exit codes and baseline JSON fields remain supported; `warnings` is
added only when present and option metadata only when requested.

The MCP `run_and_summarize` tool accepts the same options as `keep_log` (boolean),
`log_dir`, `expect_marker`, and `expect_file` (strings), alongside `command` and `cwd`.
The command is passed unchanged to the system shell, preserving quoted arguments,
pipes and redirection. Invalid requests receive protocol errors; execution failures
(such as a missing working directory) return an error result without stopping the server.
For example, tool arguments can be:

```json
{"command": "python build.py", "cwd": "E:/Projects/example", "keep_log": true, "expect_marker": "BUILD COMPLETE", "expect_file": "dist/app.exe"}
```

## Optional timeouts

```bash
sniprun --timeout 60 -- pytest
sniprun --json --timeout 10 --keep-log -- python build.py
```

The default is unlimited runtime. `--timeout SECONDS` accepts a positive finite
number, including fractional seconds. MCP exposes the same option as `timeout_s`:

```json
{"command": "python build.py", "timeout_s": 60, "keep_log": true}
```

When the deadline is reached, Sniprun reports `FAIL`, `timed_out: true`,
`timeout_s`, and exit code **124**. The CLI returns 124; MCP returns `exit_code: 124`
and `isError: true`. Completion markers and output files never override a timeout.
Successful timed runs report `timed_out: false` and preserve the child's exit code,
including an ordinary child exit of 124. Existing runs without a timeout keep their
original fields and exit behavior.

Partial merged output is retained on timeout even without `--keep-log`, under
`.sniprun/logs` (or `--log-dir` when supplied); the absolute `log_path` is returned.
Successful runs only retain logs when requested. Timed commands use disk capture
so inherited output pipes cannot block the timeout response.

Cleanup force-stops the launched process tree on Windows using the PID-specific
`taskkill /T /F` command, or the new process group on POSIX. Cleanup waits are bounded
and may add up to 10 seconds after the runtime limit; initial OS process creation
can also take additional time. If permissions prevent cleanup, a warning is returned;
do not assume all descendants stopped when that warning appears. Processes that
deliberately escape their process group/tree are outside this cleanup guarantee.
The MCP server can accept the next request after the timed request returns.
Choose a Sniprun timeout shorter than the MCP client's own request timeout so the
client can receive the partial log path and result. Client cancellation and client
timeouts do not themselves cancel an unlimited Sniprun command.

## Reproducible context benchmark

```bash
python benchmark.py
python -m unittest discover -s tests -v
```

The benchmark uses three deterministic synthetic logs (pytest success, compiler
failure, Rust tests), each with 500 noisy progress lines. It compares raw output
against CLI text and the MCP JSON result payload, reporting exact UTF-8 bytes and
characters plus estimated tokens (`ceil(characters / 4)`). These estimates do not
use a model tokenizer. MCP protocol envelopes and agent instructions are excluded.
The fixtures show about 99.4–99.8% character reduction; actual savings depend on
command output, diagnostics and the consumer's tokenizer. No Antigravity integration
configuration needs changing: the editable package supplies the updated MCP tool
on its next server start.
