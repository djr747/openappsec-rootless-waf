from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "snyk_container_gate.py"
SPEC = importlib.util.spec_from_file_location("snyk_container_gate", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
GATE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GATE)


class SnykContainerGateTests(unittest.TestCase):
    def test_empty_vulnerability_array_passes(self) -> None:
        counts, blocking, unfixable = GATE.evaluate({"vulnerabilities": []})
        self.assertEqual(counts, {})
        self.assertEqual(blocking, [])
        self.assertEqual(unfixable, [])

    def test_fixable_high_finding_blocks(self) -> None:
        report = {
            "vulnerabilities": [
                {"id": "SNYK-1", "severity": "high", "fixInfo": {"version": "2.0"}}
            ]
        }
        _, blocking, _ = GATE.evaluate(report)
        self.assertEqual([item["id"] for item in blocking], ["SNYK-1"])

    def test_nested_uppercase_critical_finding_blocks(self) -> None:
        report = {
            "scan": {
                "vulnerabilities": [
                    {"id": "SNYK-2", "severity": "CRITICAL", "fixedIn": ["3.1"]}
                ]
            }
        }
        _, blocking, _ = GATE.evaluate(report)
        self.assertEqual([item["id"] for item in blocking], ["SNYK-2"])

    def test_unfixable_high_finding_stays_visible_but_does_not_block(self) -> None:
        finding = {"id": "SNYK-3", "severity": "HIGH", "packageName": "libx", "version": "1.0"}
        counts, blocking, unfixable = GATE.evaluate({"vulnerabilities": [finding]})
        self.assertEqual(counts["high"], 1)
        self.assertEqual(blocking, [])
        self.assertEqual(unfixable, [finding])
        self.assertIn("SNYK-3", GATE.render_summary(counts, blocking, unfixable))

    def test_duplicate_ids_are_counted_once(self) -> None:
        finding = {"id": "SNYK-4", "severity": "medium"}
        counts, _, _ = GATE.evaluate({"vulnerabilities": [finding, finding]})
        self.assertEqual(counts["medium"], 1)

    def test_fixable_duplicate_blocks_regardless_of_report_order(self) -> None:
        unfixable = {"id": "SNYK-DUP", "severity": "high", "packageName": "libx", "version": "1.0"}
        fixable = {"id": "SNYK-DUP", "severity": "high", "packageName": "libx", "version": "1.0", "fixInfo": {"version": "2.0"}}
        for findings in ([unfixable, fixable], [fixable, unfixable]):
            with self.subTest(order=[item["fixInfo"] if "fixInfo" in item else "none" for item in findings]):
                counts, blocking, unfixable_findings = GATE.evaluate({"vulnerabilities": findings})
                self.assertEqual(counts["high"], 1)
                self.assertEqual(blocking, [fixable])
                self.assertEqual(unfixable_findings, [unfixable])

    def test_invalid_finding_shape_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "non-object finding"):
            GATE.evaluate({"vulnerabilities": ["not-a-finding"]})

    def test_missing_collection_and_report_error_are_rejected(self) -> None:
        for report in ({"ok": True}, {"error": "scan failed", "vulnerabilities": []}):
            with self.subTest(report=report), self.assertRaises(ValueError):
                GATE.evaluate(report)

    def test_unsuccessful_scan_status_is_rejected_even_with_empty_findings(self) -> None:
        with self.assertRaisesRegex(ValueError, "scan was not successful"):
            GATE.evaluate({"ok": False, "vulnerabilities": []})

    def test_cli_blocks_fixable_high_and_writes_summary(self) -> None:
        report = {
            "vulnerabilities": [
                {"id": "SNYK-CLI", "severity": "high", "fixInfo": {"version": "2.0"}}
            ]
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            summary = Path(directory) / "summary.md"
            path.write_text(json.dumps(report), encoding="utf-8")
            with patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(summary)}):
                self.assertEqual(GATE.main([str(SCRIPT), str(path)]), 1)
            self.assertIn("Blocking fixable high/critical findings: 1", summary.read_text(encoding="utf-8"))

    def test_cli_rejects_missing_empty_and_malformed_report(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            self.assertEqual(GATE.main([str(SCRIPT), str(path)]), 2)
            path.write_text("", encoding="utf-8")
            self.assertEqual(GATE.main([str(SCRIPT), str(path)]), 2)
            path.write_text("{broken", encoding="utf-8")
            self.assertEqual(GATE.main([str(SCRIPT), str(path)]), 2)


if __name__ == "__main__":
    unittest.main()
