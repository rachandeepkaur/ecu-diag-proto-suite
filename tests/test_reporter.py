"""
test_reporter.py
----------------
Unit tests for the DiagnosticReporter module.

Covers:
  - TestResult dataclass construction
  - DiagnosticReporter record and summary
  - Rich-based print_summary
  - Plain-text fallback _plain_summary
  - JSON export via save_json
"""

import json
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from framework.reporter import DiagnosticReporter, TestResult, HAS_RICH


# =============================================================================
# TestResult dataclass
# =============================================================================

class TestTestResult:

    def test_basic_construction(self):
        """TestResult should store all provided fields."""
        r = TestResult(name="read_soc", ecu="BMS", passed=True, duration_ms=12.5)
        assert r.name == "read_soc"
        assert r.ecu == "BMS"
        assert r.passed is True
        assert r.duration_ms == 12.5
        assert r.detail == ""
        assert r.error is None

    def test_construction_with_detail_and_error(self):
        """TestResult should accept optional detail and error fields."""
        r = TestResult(
            name="thermal_check",
            ecu="MCU",
            passed=False,
            duration_ms=55.3,
            detail="overtemp detected",
            error="NRC 0x22",
        )
        assert r.passed is False
        assert r.detail == "overtemp detected"
        assert r.error == "NRC 0x22"


# =============================================================================
# DiagnosticReporter — record & state
# =============================================================================

class TestDiagnosticReporterRecord:

    def test_empty_reporter(self):
        """A fresh reporter should have no results."""
        reporter = DiagnosticReporter()
        assert reporter.results == []

    def test_record_single_result(self):
        """Recording one result should populate the results list."""
        reporter = DiagnosticReporter()
        r = TestResult(name="test_a", ecu="BMS", passed=True, duration_ms=10.0)
        reporter.record(r)
        assert len(reporter.results) == 1
        assert reporter.results[0] is r

    def test_record_multiple_results(self):
        """Multiple records should accumulate in order."""
        reporter = DiagnosticReporter()
        results = [
            TestResult(name=f"test_{i}", ecu="BMS", passed=(i % 2 == 0), duration_ms=i * 5.0)
            for i in range(5)
        ]
        for r in results:
            reporter.record(r)
        assert len(reporter.results) == 5
        assert reporter.results[2].name == "test_2"


# =============================================================================
# DiagnosticReporter — print_summary (rich)
# =============================================================================

class TestDiagnosticReporterPrintSummary:

    def test_print_summary_with_rich(self):
        """print_summary should not raise when rich is available."""
        reporter = DiagnosticReporter()
        reporter.record(TestResult(name="t1", ecu="BMS", passed=True, duration_ms=5.0, detail="ok"))
        reporter.record(TestResult(name="t2", ecu="MCU", passed=False, duration_ms=8.0, error="timeout"))
        # Should not raise
        reporter.print_summary()

    def test_print_summary_without_rich(self):
        """print_summary should fall back to _plain_summary when rich is unavailable."""
        reporter = DiagnosticReporter()
        reporter.record(TestResult(name="t1", ecu="BMS", passed=True, duration_ms=5.0))
        reporter.record(TestResult(name="t2", ecu="MCU", passed=False, duration_ms=8.0, error="err"))

        with patch("framework.reporter.HAS_RICH", False):
            reporter.print_summary()

    def test_plain_summary_output(self, capsys):
        """_plain_summary should print pass/fail counts and individual results."""
        reporter = DiagnosticReporter()
        reporter.record(TestResult(name="a", ecu="BMS", passed=True, duration_ms=1.0))
        reporter.record(TestResult(name="b", ecu="MCU", passed=False, duration_ms=2.0))

        reporter._plain_summary()
        captured = capsys.readouterr()
        assert "1/2 passed" in captured.out
        assert "[PASS]" in captured.out
        assert "[FAIL]" in captured.out
        assert "BMS" in captured.out
        assert "MCU" in captured.out


# =============================================================================
# DiagnosticReporter — save_json
# =============================================================================

class TestDiagnosticReporterSaveJson:

    def test_save_json_creates_file(self, tmp_path):
        """save_json should create a valid JSON file at the specified path."""
        reporter = DiagnosticReporter()
        reporter.record(TestResult(name="t1", ecu="BMS", passed=True, duration_ms=12.0, detail="ok"))
        reporter.record(TestResult(name="t2", ecu="MCU", passed=False, duration_ms=3.5, error="nrc"))

        out_path = str(tmp_path / "reports" / "results.json")
        returned_path = reporter.save_json(out_path)

        assert returned_path == out_path
        assert Path(out_path).exists()

        with open(out_path) as f:
            data = json.load(f)

        assert data["summary"]["total"] == 2
        assert data["summary"]["passed"] == 1
        assert data["summary"]["failed"] == 1
        assert len(data["results"]) == 2
        assert data["results"][0]["name"] == "t1"
        assert data["results"][1]["error"] == "nrc"
        assert "timestamp" in data

    def test_save_json_creates_parent_dirs(self, tmp_path):
        """save_json should create nested parent directories if they don't exist."""
        reporter = DiagnosticReporter()
        reporter.record(TestResult(name="x", ecu="VCU", passed=True, duration_ms=1.0))

        deep_path = str(tmp_path / "a" / "b" / "c" / "out.json")
        reporter.save_json(deep_path)

        assert Path(deep_path).exists()

    def test_save_json_all_fields_serialized(self, tmp_path):
        """All TestResult fields should appear in the JSON output."""
        reporter = DiagnosticReporter()
        reporter.record(TestResult(
            name="full_test",
            ecu="BMS",
            passed=False,
            duration_ms=99.9,
            detail="some detail",
            error="some error",
        ))

        out_path = str(tmp_path / "out.json")
        reporter.save_json(out_path)

        with open(out_path) as f:
            data = json.load(f)

        result = data["results"][0]
        assert result["name"] == "full_test"
        assert result["ecu"] == "BMS"
        assert result["passed"] is False
        assert result["duration_ms"] == 99.9
        assert result["detail"] == "some detail"
        assert result["error"] == "some error"
