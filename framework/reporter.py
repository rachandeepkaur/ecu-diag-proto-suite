"""
reporter.py
-----------
Rich terminal reporting for diagnostic test results.
Produces a clean summary table after each test run.
"""

import json
import logging
import time
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional

try:
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich import box
    HAS_RICH = True
except ImportError:
    HAS_RICH = False

logger = logging.getLogger(__name__)
console = Console() if HAS_RICH else None


@dataclass
class TestResult:
    name: str
    ecu: str
    passed: bool
    duration_ms: float
    detail: str = ""
    error: Optional[str] = None


class DiagnosticReporter:
    def __init__(self):
        self.results: list[TestResult] = []
        self._start_time = time.time()

    def record(self, result: TestResult):
        self.results.append(result)

    def print_summary(self):
        if not HAS_RICH:
            self._plain_summary()
            return

        table = Table(box=box.SIMPLE_HEAD, show_header=True, header_style="bold")
        table.add_column("ECU", style="dim", width=8)
        table.add_column("Test", width=42)
        table.add_column("Result", width=8)
        table.add_column("Time (ms)", justify="right", width=10)
        table.add_column("Detail", width=30)

        passed = sum(1 for r in self.results if r.passed)
        failed = len(self.results) - passed

        for r in self.results:
            status = "[green]PASS[/green]" if r.passed else "[red]FAIL[/red]"
            detail = r.error if r.error else r.detail
            table.add_row(r.ecu, r.name, status, f"{r.duration_ms:.1f}", detail)

        elapsed = time.time() - self._start_time
        title = f"Diagnostic Test Report — {passed} passed, {failed} failed ({elapsed:.2f}s)"
        console.print(Panel(table, title=title, border_style="blue"))

    def _plain_summary(self):
        passed = sum(1 for r in self.results if r.passed)
        print(f"\n=== Diagnostic Test Report: {passed}/{len(self.results)} passed ===")
        for r in self.results:
            status = "PASS" if r.passed else "FAIL"
            print(f"  [{status}] {r.ecu} — {r.name} ({r.duration_ms:.1f}ms)")

    def save_json(self, path: str = "reports/results.json") -> str:
        """Persist results as JSON.  Raises OSError on I/O failure."""
        resolved = Path(path).resolve()
        allowed_root = Path.cwd().resolve()
        if not str(resolved).startswith(str(allowed_root)):
            raise ValueError(
                f"Report path '{path}' resolves outside the project directory"
            )
        try:
            resolved.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            logger.exception("Failed to create report directory %s", resolved.parent)
            raise

        data = {
            "timestamp": time.time(),
            "summary": {
                "total": len(self.results),
                "passed": sum(1 for r in self.results if r.passed),
                "failed": sum(1 for r in self.results if not r.passed),
            },
            "results": [
                {
                    "name": r.name,
                    "ecu": r.ecu,
                    "passed": r.passed,
                    "duration_ms": r.duration_ms,
                    "detail": r.detail,
                    "error": r.error,
                }
                for r in self.results
            ],
        }
        try:
            with open(resolved, "w") as f:
                json.dump(data, f, indent=2)
        except OSError:
            logger.exception("Failed to write report to %s", resolved)
            raise
        return str(resolved)
