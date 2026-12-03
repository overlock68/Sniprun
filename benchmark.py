"""Deterministic context-size comparison: python benchmark.py (no dependencies)."""

import json
import math

from sniprun.adapters import get_adapter
from sniprun.runner import format_text


def benchmark():
    noise = ''.join(f'Building module {i:04d}: checking dependencies and compiling sources\n' for i in range(500))
    cases = [
        ('pytest-pass', ['pytest'], 0, noise + 'warning: deprecated API\n120 passed, 3 skipped in 1.20s\n'),
        ('cpp-fail', ['cmake'], 2, noise + 'main.cpp:4:5: error: missing symbol\nwarning: unused variable\n'),
        ('rust-tests', ['cargo', 'test'], 0, noise + 'test result: ok. 80 passed; 0 failed; 2 ignored\n'),
    ]
    rows = []
    for name, cmd, code, raw in cases:
        adapter = get_adapter(cmd)
        summary = adapter.parse(raw, code, 1.2)
        result = dict(status=summary.status, adapter=adapter.name, duration_s=1.2,
                      summary=summary.summary_line, errors=summary.errors, warnings=summary.warnings,
                      exit_code=code)
        text = format_text(result)
        payloads = {'text': text, 'mcp_json': json.dumps(result)}
        for mode, payload in payloads.items():
            rows.append(dict(case=name, format=mode, raw_chars=len(raw), summary_chars=len(payload),
                             raw_bytes=len(raw.encode()), summary_bytes=len(payload.encode()),
                             raw_tokens_estimate=math.ceil(len(raw) / 4),
                             summary_tokens_estimate=math.ceil(len(payload) / 4),
                             reduction_percent=round(100 * (1 - len(payload) / len(raw)), 2)))
    return rows


if __name__ == '__main__':
    print(json.dumps({'token_method': 'ceil(characters / 4), estimate only; no model tokenizer',
                      'cases': benchmark()}, indent=2))
