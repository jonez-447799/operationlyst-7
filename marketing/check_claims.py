"""Flag copy that breaks marketing/guardrails.md before it reaches the founder.

    python -m marketing.check_claims caption.txt [more.txt ...]

Exit code 1 and one line per problem if anything is flagged. It is a safety net,
not a substitute for reading guardrails.md.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

BANNED: list[tuple[str, str]] = [
    (r"\bguarantee(d|s)?\b(?!.{0,40}\bno fee\b)", "no guarantees of results (the no-fee promise is the only allowed one)"),
    (r"\bsave(s|d)? up to\b", "no savings claims"),
    (r"\b(our|happy|satisfied|existing)\s+(clients|customers)\b", "no client claims until real, permitted case studies exist"),
    (r"\b(clients|customers|factories|plants|companies)\s+(have\s+)?(saved|recovered|unlocked|freed)\b",
     "no invented results"),
    (r"\btrusted by\b", "no 'trusted by' claims"),
    (r"#\s?1\b|\bnumber one\b|\b(india'?s|chennai'?s)\s+(best|leading|top|first)\b", "no ranking claims"),
    (r"\bmost (factories|manufacturers|msmes|plants)\b", "no unsupported industry generalisations"),
    (r"\b\d{1,3}\s?%\s+of\s+(factories|manufacturers|msmes|plants|stock)\b", "no unsupported industry percentages"),
    (r"\b(only|last)\s+\d+\s+(slots?|spots?|seats?)\s+left\b", "no scarcity unless the founder confirms the real number"),
    (r"OP-2026-001|9\.87\s?Cr|44\.62\s?L|27\.40\s?L", "internal QA figures must never appear in marketing"),
    (r"testimonial|case study", "testimonials and case studies need the client's written permission: remove or confirm"),
]

REQUIRED_IF: list[tuple[str, str, str]] = [
    (r"\b(backtest|test registers|tested on|241,217)\b", r"\bsynthetic\b",
     "test results must say they are on synthetic data"),
    (r"\b43B\(h\)|37\(2\)\(g\)", r"\bCA\b|chartered accountant",
     "43B(h) posts must tell readers to check their own case with their CA"),
]


def check_text(text: str) -> list[str]:
    problems: list[str] = []
    for pattern, why in BANNED:
        for m in re.finditer(pattern, text, re.IGNORECASE):
            problems.append(f"{why}: '{m.group(0)}'")
    for trigger, needed, why in REQUIRED_IF:
        if re.search(trigger, text, re.IGNORECASE) and not re.search(needed, text, re.IGNORECASE):
            problems.append(why)
    return problems


def main(argv: list[str] | None = None) -> int:
    paths = [Path(p) for p in (argv if argv is not None else sys.argv[1:])]
    bad = 0
    for path in paths:
        for problem in check_text(path.read_text(encoding="utf-8")):
            print(f"{path}: {problem}")
            bad += 1
    if not bad:
        print("OK: no guardrail problems found")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
