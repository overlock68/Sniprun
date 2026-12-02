"""CLI entrypoint for sniprun."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time

from sniprun.adapters import get_adapter

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sniprun",
        description="Run any command and return a compact, context-saving summary.",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    parser.add_argument(
        "cmd",
        nargs=argparse.REMAINDER,
        help="Command to execute (prefix with -- if needed).",
    )
    args = parser.parse_args(argv)

    cmd = args.cmd
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        parser.print_help()
        return 2

    start = time.perf_counter()
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    duration_s = round(time.perf_counter() - start, 2)
    cleaned = strip_ansi(proc.stdout or "")

    adapter = get_adapter(cmd)
    summary = adapter.parse(cleaned, proc.returncode, duration_s)

    if args.json:
        print(
            json.dumps(
                {
                    "status": summary.status,
                    "adapter": adapter.name,
                    "duration_s": summary.duration_s,
                    "summary": summary.summary_line,
                    "errors": summary.errors,
                }
            )
        )
    else:
        print(f"[{summary.status}] ({adapter.name}, {summary.duration_s}s) {summary.summary_line}")
        for err in summary.errors:
            print(f"  {err}")

    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
