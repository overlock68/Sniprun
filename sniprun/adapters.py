"""Language/toolchain adapters for summarizing command output."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class Summary:
    status: str  # "PASS" or "FAIL"
    duration_s: float
    summary_line: str
    errors: list[str]
    warnings: list[str] = field(default_factory=list)


class Adapter(ABC):
    name: str = "generic"

    @abstractmethod
    def matches(self, cmd: list[str]) -> bool:
        """Return True if this adapter handles the given command."""

    def parse(self, output: str, exit_code: int, duration_s: float) -> Summary:
        """Parse stripped command output into a compact Summary."""
        summary = self._parse(output, exit_code, duration_s)
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        summary.warnings = list(dict.fromkeys(
            line for line in lines if re.search(r"\bwarn(?:ing)?s?\b|\w+Warning:", line, re.I)
        ))[:8]
        diagnostics = [line for line in lines if re.search(
            r"\berror\b|\bfailed\b|\bexception\b|\bfatal\b|\w+(?:Error|Exception):",
            re.sub(r"\b0 (?:failed|errors?)\b", "", line, flags=re.I), re.I
        )]
        counts = [line.strip("= ") for line in lines if re.search(
            r"\d+ (?:passed|failed|skipped|deselected|xfailed|xpassed)\b|"
            r"Ran \d+ tests?\b|\d+% tests passed|test result:", line
        )]
        if counts:
            # Keep multiple Rust suites and unittest/ctest totals, with a fixed budget.
            summary.summary_line = "; ".join(dict.fromkeys(counts[-4:]))
            if exit_code:
                summary.summary_line = f"exit {exit_code}; " + summary.summary_line
        # Prioritize actual errors over traceback locations before applying the budget.
        summary.errors = [line for line in dict.fromkeys(diagnostics + summary.errors)
                          if line.strip("= ") not in counts][:15]
        summary.summary_line = summary.summary_line[:1000]
        summary.errors = [line[:500] for line in summary.errors]
        summary.warnings = [line[:500] for line in summary.warnings]
        return summary

    @abstractmethod
    def _parse(self, output: str, exit_code: int, duration_s: float) -> Summary:
        """Adapter-specific summary and failure locations."""


class PythonAdapter(Adapter):
    name = "python"

    def matches(self, cmd: list[str]) -> bool:
        joined = " ".join(cmd).lower()
        return any(tok in joined for tok in ("pytest", "python", "unittest"))

    def _parse(self, output: str, exit_code: int, duration_s: float) -> Summary:
        if exit_code == 0:
            passed = re.search(r"(\d+\s+passed[^\n]*)", output)
            detail = passed.group(1).strip() if passed else "ok"
            return Summary("PASS", duration_s, detail, [])

        errors: list[str] = []
        for line in output.splitlines():
            s = line.strip()
            if s.startswith(("FAILED ", "ERROR ", "E   ")) or re.match(
                r"^File \".*\", line \d+", s
            ):
                errors.append(s)
        if not errors:
            errors = _tail_lines(output, 8)
        return Summary("FAIL", duration_s, f"exit {exit_code}", errors[:15])


class CppAdapter(Adapter):
    name = "cpp"

    def matches(self, cmd: list[str]) -> bool:
        joined = " ".join(cmd).lower()
        return any(tok in joined for tok in ("g++", "clang++", "gcc", "cmake", "ctest"))

    def _parse(self, output: str, exit_code: int, duration_s: float) -> Summary:
        if exit_code == 0:
            return Summary("PASS", duration_s, "build/tests ok", [])

        errors: list[str] = []
        for line in output.splitlines():
            s = line.strip()
            if re.search(r":\d+:\d+:\s*(fatal )?error:", s) or "FAILED:" in s:
                errors.append(s)
        if not errors:
            errors = _tail_lines(output, 8)
        return Summary("FAIL", duration_s, f"exit {exit_code}", errors[:15])


class RustAdapter(Adapter):
    name = "rust"

    def matches(self, cmd: list[str]) -> bool:
        return bool(cmd) and "cargo" in cmd[0].lower()

    def _parse(self, output: str, exit_code: int, duration_s: float) -> Summary:
        if exit_code == 0:
            result = re.search(r"test result: ok\.[^\n]*", output)
            detail = result.group(0).strip() if result else "ok"
            return Summary("PASS", duration_s, detail, [])

        errors: list[str] = []
        for line in output.splitlines():
            s = line.strip()
            if s.startswith(("error[", "error:", "--> ", "thread '")) or "panicked at" in s:
                errors.append(s)
        if not errors:
            errors = _tail_lines(output, 8)
        return Summary("FAIL", duration_s, f"exit {exit_code}", errors[:15])


class GenericAdapter(Adapter):
    name = "generic"

    def matches(self, cmd: list[str]) -> bool:
        return True

    def _parse(self, output: str, exit_code: int, duration_s: float) -> Summary:
        if exit_code == 0:
            return Summary("PASS", duration_s, "ok", [])

        errors = [
            line.strip()
            for line in output.splitlines()
            if re.search(r"\b(error|fail|exception|fatal)\b", line, re.IGNORECASE)
        ]
        if not errors:
            errors = _tail_lines(output, 8)
        return Summary("FAIL", duration_s, f"exit {exit_code}", errors[:15])


def _tail_lines(text: str, n: int) -> list[str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-n:]


ADAPTERS: list[Adapter] = [
    PythonAdapter(),
    CppAdapter(),
    RustAdapter(),
    GenericAdapter(),
]


def get_adapter(cmd: list[str]) -> Adapter:
    for adapter in ADAPTERS:
        if adapter.matches(cmd):
            return adapter
    return GenericAdapter()
