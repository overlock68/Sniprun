# sniprun

Run any command and return a compact, context-saving summary for AI agents.

## CLI Usage

```bash
python -m sniprun.cli -- pytest
python -m sniprun.cli --json -- cargo test
python -m sniprun.cli -- g++ main.cpp -o main
```

## MCP Server

Zero-dependency stdio MCP server exposing `run_and_summarize`:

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
