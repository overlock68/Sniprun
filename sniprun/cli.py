"""CLI entrypoint for sniprun."""

from __future__ import annotations

import argparse
import json
import sys

from sniprun.runner import format_text, run_command, strip_ansi, timeout_seconds


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sniprun",
        description="Run any command and return a compact, context-saving summary.",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    parser.add_argument("--timeout", type=timeout_seconds, metavar="SECONDS",
                        help="Stop the process tree after this many seconds; default: unlimited.")
    parser.add_argument("--keep-log", action="store_true", help="Retain complete merged output in .sniprun/logs.")
    parser.add_argument("--log-dir", help="Retain logs in this directory (implies --keep-log).")
    parser.add_argument("--expect-marker", help="Require this literal marker in command output.")
    parser.add_argument("--expect-file", help="Require a new or changed output file relative to the working directory.")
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

    result = run_command(cmd, keep_log=args.keep_log, log_dir=args.log_dir,
                         expect_marker=args.expect_marker, expect_file=args.expect_file,
                         timeout_s=args.timeout)
    if args.json:
        # Preserve the original JSON fields unless an option adds metadata.
        payload = {key: value for key, value in result.items() if key != "exit_code"}
        print(json.dumps(payload))
    else:
        print(format_text(result))
    return result["exit_code"] or (1 if result["status"] == "FAIL" else 0)


if __name__ == "__main__":
    sys.exit(main())
