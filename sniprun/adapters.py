"""Language/toolchain adapters for summarizing command output."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class Summary:
    status: str  # "PASS" or "FAIL"
    duration_s: float
    summary_line: str
    errors: list[str]


class Adapter(ABC):
    name: str = "generic"

    @abstractmethod
    def matches(self, cmd: list[str]) -> bool:
        """Return True if this adapter handles the given command."""

    @abstractmethod
    def parse(self, output: str, exit_code: int, duration_s: float) -> Summary:
        """Parse stripped command output into a compact Summary."""


class PythonAdapter(Adapter):
    name = "python"

    def matches(self, cmd: list[str]) -> bool:
        joined = " ".join(cmd).lower()
        return any(tok in joined for tok in ("pytest", "python", "unittest"))

    def parse(self, output: str, exit_code: int, duration_s: float) -> Summary:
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

    def parse(self, output: str, exit_code: int, duration_s: float) -> Summary:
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

    def parse(self, output: str, exit_code: int, duration_s: float) -> Summary:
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

    def parse(self, output: str, exit_code: int, duration_s: float) -> Summary:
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
