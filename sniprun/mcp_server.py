"""Zero-dependency stdio MCP server exposing sniprun as a tool."""

from __future__ import annotations

import json
import sys
from typing import Any

from sniprun.runner import run_command, timeout_seconds


def _run_sniprun(command: str, cwd: str | None = None, **options) -> dict[str, Any]:
    # The shell must receive the original string to preserve quoting and operators.
    return run_command(command, cwd=cwd, shell=True, **options)


def _error(req_id, code, message):
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _handle_request(req: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(req, dict):
        return _error(None, -32600, "Request must be an object.")
    req_id = req.get("id")
    method = req.get("method")
    if not isinstance(method, str):
        return _error(req_id, -32600, "Request method must be a string.")
    params = req.get("params", {})
    if not isinstance(params, dict):
        return _error(req_id, -32602, "Parameters must be an object.")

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
                                "timeout_s": {"type": "number", "exclusiveMinimum": 0,
                                              "description": "Optional runtime limit in seconds. Timeout returns FAIL, exit_code 124, timed_out and partial log_path. Default: unlimited."},
                                "keep_log": {"type": "boolean", "description": "Retain complete merged output; returns log_path."},
                                "log_dir": {"type": "string", "description": "Log directory relative to cwd; implies keep_log."},
                                "expect_marker": {"type": "string", "description": "Literal output marker required for completion."},
                                "expect_file": {"type": "string", "description": "Require a new or changed output file relative to cwd."},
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
        args = params.get("arguments", {})
        if name != "run_and_summarize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Unknown tool: {name}"},
            }
        if not isinstance(args, dict):
            return _error(req_id, -32602, "Tool arguments must be an object.")
        if not isinstance(args.get("command"), str) or not args["command"].strip():
            return _error(req_id, -32602, "command must be a nonempty string.")
        if args.get("cwd") is not None and not isinstance(args["cwd"], str):
            return _error(req_id, -32602, "cwd must be a string.")
        for key in ("log_dir", "expect_marker", "expect_file"):
            if key in args and (not isinstance(args[key], str) or not args[key].strip()):
                return _error(req_id, -32602, f"{key} must be a nonempty string.")
        if "keep_log" in args and not isinstance(args["keep_log"], bool):
            return _error(req_id, -32602, "keep_log must be a boolean.")
        if "timeout_s" in args:
            try:
                if not isinstance(args["timeout_s"], (int, float)):
                    raise ValueError('timeout_s must be a number.')
                timeout_seconds(args["timeout_s"])
            except (ValueError, OverflowError) as exc:
                return _error(req_id, -32602, str(exc))
        try:
            result = _run_sniprun(args["command"], args.get("cwd"), **{
                key: args[key] for key in ("keep_log", "log_dir", "expect_marker", "expect_file", "timeout_s") if key in args
            })
        except (OSError, ValueError) as exc:
            result = {"status": "FAIL", "errors": [str(exc)]}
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
            resp = _error(None, -32700, "Invalid JSON.")
        else:
            resp = _handle_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
