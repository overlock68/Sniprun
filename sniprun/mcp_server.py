"""Zero-dependency stdio MCP server exposing sniprun as a tool."""

from __future__ import annotations

import json
import shlex
import subprocess
import sys
import time
from typing import Any

from sniprun.adapters import get_adapter
from sniprun.cli import strip_ansi


def _run_sniprun(command: str, cwd: str | None = None) -> dict[str, Any]:
    cmd = shlex.split(command, posix=False)
    start = time.perf_counter()
    proc = subprocess.run(
        cmd,
        cwd=cwd or None,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=True,
    )
    duration_s = round(time.perf_counter() - start, 2)
    cleaned = strip_ansi(proc.stdout or "")
    adapter = get_adapter(cmd)
    summary = adapter.parse(cleaned, proc.returncode, duration_s)
    return {
        "status": summary.status,
        "adapter": adapter.name,
        "duration_s": summary.duration_s,
        "summary": summary.summary_line,
        "errors": summary.errors,
        "exit_code": proc.returncode,
    }


def _handle_request(req: dict[str, Any]) -> dict[str, Any] | None:
    req_id = req.get("id")
    method = req.get("method")
    params = req.get("params") or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "sniprun", "version": "0.1.0"},
            },
        }
    if method == "notifications/initialized":
        return None
    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "tools": [
                    {
                        "name": "run_and_summarize",
                        "description": "Run a shell command and return a compact pass/fail summary with key errors.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "command": {
                                    "type": "string",
                                    "description": "The command to execute (e.g. 'pytest', 'cargo test').",
                                },
                                "cwd": {
                                    "type": "string",
                                    "description": "Optional working directory.",
                                },
                            },
                            "required": ["command"],
                        },
                    }
                ]
            },
        }
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if name != "run_and_summarize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Unknown tool: {name}"},
            }
        result = _run_sniprun(args["command"], args.get("cwd"))
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(result)}],
                "isError": result["status"] == "FAIL",
            },
        }
    if req_id is not None:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }
    return None


def main() -> int:
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = _handle_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
