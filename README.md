# sniprun

**Zero-dependency CLI and MCP server that executes code and returns compact summaries to save AI context windows.**

When AI coding agents run builds or tests, raw terminal logs (progress bars, boilerplate, full stack traces) can easily burn 500–10,000+ tokens per iteration. `sniprun` wraps any command, strips ANSI formatting, and returns only the signal:

- **Passing runs**: 1-line `PASS` summary with duration (~95%+ token savings).
- **Failing runs**: `FAIL` status with extracted file/line/error lines (~80–90% token savings).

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
