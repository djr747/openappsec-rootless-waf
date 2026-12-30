#!/usr/bin/env python3
"""Fail the image CVE gate on fixable HIGH or CRITICAL Snyk findings."""

from __future__ import annotations

import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any

BLOCKING = {"high", "critical"}
SEVERITIES = ("critical", "high", "medium", "low")


def load_findings(report: Any) -> list[dict[str, Any]]:
    if not isinstance(report, (dict, list)):
        raise ValueError("Snyk report root must be an object or array")

    findings: list[dict[str, Any]] = []
    found_collection = False

    def visit(value: Any) -> None:
        nonlocal found_collection
        if isinstance(value, dict):
            if value.get("error"):
                raise ValueError("Snyk report contains a scan error")
            if value.get("ok") is False:
                raise ValueError("Snyk report scan was not successful")
            for key, child in value.items():
                if key == "vulnerabilities":
                    if not isinstance(child, list):
                        raise ValueError("Snyk vulnerabilities field is not an array")
                    found_collection = True
                    if any(not isinstance(item, dict) for item in child):
                        raise ValueError("Snyk vulnerabilities array contains a non-object finding")
                    findings.extend(child)
                else:
                    visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(report)
    if not found_collection:
        raise ValueError("Snyk report has no vulnerabilities array")
    return findings


def has_fix(finding: dict[str, Any]) -> bool:
    fix_info = finding.get("fixInfo") or {}
    if not isinstance(fix_info, dict):
        fix_info = {}
    return bool(
        fix_info.get("name")
        or fix_info.get("version")
        or finding.get("fixedIn")
        or finding.get("patches")
        or finding.get("isPatchable")
        or finding.get("isUpgradable")
    )


def evaluate(report: Any) -> tuple[Counter[str], list[dict[str, Any]], list[dict[str, Any]]]:
    findings = load_findings(report)
    counts: Counter[str] = Counter()
    blocking: list[dict[str, Any]] = []
    unfixable: list[dict[str, Any]] = []
    seen_counts: set[tuple[str, str]] = set()
    seen_dispositions: set[tuple[str, str]] = set()
    for index, finding in enumerate(findings):
        identity = str(finding.get("id") or f"unnamed-{index}")
        severity = str(finding.get("severity") or "unknown").lower()
        count_key = (identity, severity)
        if severity in SEVERITIES and count_key not in seen_counts:
            counts[severity] += 1
            seen_counts.add(count_key)
        if severity not in BLOCKING:
            continue
        disposition = "unfixable" if not has_fix(finding) else "blocking"
        disposition_key = (identity, disposition)
        if disposition_key in seen_dispositions:
            continue
        seen_dispositions.add(disposition_key)
        (unfixable if disposition == "unfixable" else blocking).append(finding)
    return counts, blocking, unfixable


def render_summary(counts: Counter[str], blocking: list[dict[str, Any]], unfixable: list[dict[str, Any]]) -> str:
    rows = ["### Snyk container CVE scan", "", "| Severity | Findings |", "|---|---:|"]
    rows.extend(f"| {severity.title()} | {counts[severity]} |" for severity in SEVERITIES)
    rows.extend(("", f"Blocking fixable high/critical findings: {len(blocking)}", f"Unfixed high/critical findings retained for tracking: {len(unfixable)}"))
    if unfixable:
        rows.extend(("", "High/critical findings with no published fix (visible; not silently excluded):"))
        for finding in unfixable:
            rows.append(f"- `{finding.get('id', '?')}` {finding.get('packageName', '?')} {finding.get('version', '?')}")
    return "\n".join(rows) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(f"usage: {Path(argv[0]).name} SNYK_JSON_REPORT", file=sys.stderr)
        return 2
    path = Path(argv[1])
    if not path.is_file() or path.stat().st_size == 0:
        print("Snyk JSON report is missing or empty", file=sys.stderr)
        return 2
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
        counts, blocking, unfixable = evaluate(report)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        print(f"Invalid Snyk JSON report: {exc}", file=sys.stderr)
        return 2
    summary = render_summary(counts, blocking, unfixable)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as stream:
            stream.write(summary)
    print(summary, end="")
    if blocking:
        print("Fixable high/critical vulnerabilities block this image:", file=sys.stderr)
        for finding in blocking:
            print(f"- {finding.get('id', '?')} {finding.get('packageName', '?')} {finding.get('version', '?')}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
