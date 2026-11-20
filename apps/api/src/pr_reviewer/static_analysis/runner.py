"""Static analysis runner for Ruff and Bandit with capability detection and fallback staging."""

import json
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from pr_reviewer.diff.schemas import FileDiff
from pr_reviewer.schemas.findings import Severity

logger = logging.getLogger(__name__)


class StaticAnalysisAlert(BaseModel):
    """Normalized alert produced by a static analysis tool."""

    tool: Literal["ruff", "bandit"]
    rule_code: str
    file_path: str
    line_number: int = Field(ge=0)
    column: int | None = None
    message: str
    severity: Severity = Severity.MEDIUM


class StaticAnalysisRunner:
    """Discovers and executes static analysis tools (Ruff, Bandit) against changed files."""

    def __init__(
        self,
        ruff_path: str | None = None,
        bandit_path: str | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.ruff_bin = ruff_path or shutil.which("ruff")
        self.bandit_bin = bandit_path or shutil.which("bandit")
        self.timeout_seconds = timeout_seconds

    def has_ruff(self) -> bool:
        """Check if ruff is available on PATH or configured."""
        return bool(self.ruff_bin and os.path.exists(self.ruff_bin))

    def has_bandit(self) -> bool:
        """Check if bandit is available on PATH or configured."""
        return bool(self.bandit_bin and os.path.exists(self.bandit_bin))

    def run_ruff(
        self, target_dir: Path, files: list[str] | None = None
    ) -> list[StaticAnalysisAlert]:
        """Execute Ruff linter in JSON format and parse alerts."""
        if not self.has_ruff():
            logger.warning("Static analysis tool 'ruff' not found on PATH; skipping.")
            return []

        assert self.ruff_bin is not None
        cmd = [self.ruff_bin, "check", "--output-format=json"]

        if files:
            cmd.extend(files)
        else:
            cmd.append(".")

        try:
            res = subprocess.run(
                cmd,
                cwd=str(target_dir),
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
            )
            # Exit code 0 means no issues; exit code 1 means issues found with valid JSON
            if res.returncode not in (0, 1):
                logger.warning(
                    "Ruff exited with unexpected error code %d: %s; skipping.",
                    res.returncode,
                    res.stderr,
                )
                return []

            if not res.stdout.strip():
                return []

            raw_alerts = json.loads(res.stdout)
            if not isinstance(raw_alerts, list):
                return []

            alerts: list[StaticAnalysisAlert] = []
            for item in raw_alerts:
                code = item.get("code", "UNKNOWN")
                msg = item.get("message", "")
                filename = item.get("filename", "")
                loc = item.get("location", {})
                line = loc.get("row", 0)
                col = loc.get("column")

                # Normalize file path relative to target_dir if absolute
                rel_file = self._normalize_filepath(filename, target_dir)

                severity = self._map_ruff_severity(code)
                alerts.append(
                    StaticAnalysisAlert(
                        tool="ruff",
                        rule_code=code,
                        file_path=rel_file,
                        line_number=line,
                        column=col,
                        message=msg,
                        severity=severity,
                    )
                )
            return alerts
        except subprocess.TimeoutExpired:
            logger.warning(
                "Ruff execution timed out after %.1f seconds; skipping.",
                self.timeout_seconds,
            )
            return []
        except Exception as exc:
            logger.warning("Failed to execute or parse Ruff output: %s; skipping.", exc)
            return []

    def run_bandit(
        self, target_dir: Path, files: list[str] | None = None
    ) -> list[StaticAnalysisAlert]:
        """Execute Bandit security scanner in JSON format and parse alerts."""
        if not self.has_bandit():
            logger.warning("Static analysis tool 'bandit' not found on PATH; skipping.")
            return []

        assert self.bandit_bin is not None
        cmd = [self.bandit_bin, "-f", "json", "-q"]

        if files:
            cmd.extend(files)
        else:
            cmd.extend(["-r", "."])

        try:
            res = subprocess.run(
                cmd,
                cwd=str(target_dir),
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
            )
            # Exit code 0 means clean, 1 means issues found with valid JSON
            if res.returncode not in (0, 1):
                logger.warning(
                    "Bandit exited with unexpected error code %d: %s; skipping.",
                    res.returncode,
                    res.stderr,
                )
                return []

            if not res.stdout.strip():
                return []

            data = json.loads(res.stdout)
            results = data.get("results", [])
            alerts: list[StaticAnalysisAlert] = []

            for item in results:
                test_id = item.get("test_id", "UNKNOWN")
                text = item.get("issue_text", "")
                filename = item.get("filename", "")
                line = item.get("line_number", 0)
                col = item.get("col_offset")
                sev_raw = item.get("issue_severity", "MEDIUM")

                rel_file = self._normalize_filepath(filename, target_dir)
                severity = self._map_bandit_severity(sev_raw)

                alerts.append(
                    StaticAnalysisAlert(
                        tool="bandit",
                        rule_code=test_id,
                        file_path=rel_file,
                        line_number=line,
                        column=col,
                        message=text,
                        severity=severity,
                    )
                )
            return alerts
        except subprocess.TimeoutExpired:
            logger.warning(
                "Bandit execution timed out after %.1f seconds; skipping.",
                self.timeout_seconds,
            )
            return []
        except Exception as exc:
            logger.warning(
                "Failed to execute or parse Bandit output: %s; skipping.", exc
            )
            return []

    def analyze(
        self,
        file_diffs: list[FileDiff],
        repo_path: str | None = None,
        raw_diff: str = "",
    ) -> list[StaticAnalysisAlert]:
        """Run available static analysis tools against repository or standalone staging."""
        # Filter python files only
        py_files = [
            f
            for f in file_diffs
            if f.filename.endswith(".py") and not f.is_binary and f.status != "deleted"
        ]
        if not py_files:
            return []

        rel_paths = [f.filename for f in py_files]

        # Check if local repository directory exists on disk
        if repo_path and os.path.isdir(repo_path):
            work_dir = Path(repo_path)
            alerts: list[StaticAnalysisAlert] = []
            alerts.extend(self.run_ruff(work_dir, rel_paths))
            alerts.extend(self.run_bandit(work_dir, rel_paths))
            return alerts

        # Standalone diff fallback (Gap 4): Stage files in temp directory with coordinate padding
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            staged_files = self._stage_standalone_files(temp_path, py_files)

            if not staged_files:
                return []

            alerts = []
            alerts.extend(self.run_ruff(temp_path, staged_files))
            alerts.extend(self.run_bandit(temp_path, staged_files))
            return alerts

    def _stage_standalone_files(
        self, temp_dir: Path, file_diffs: list[FileDiff]
    ) -> list[str]:
        """Reconstruct changed files into temporary directory with newline padding."""
        staged: list[str] = []

        for fd in file_diffs:
            target_file = temp_dir / fd.filename
            target_file.parent.mkdir(parents=True, exist_ok=True)

            lines_buffer: list[str] = []

            for hunk in fd.hunks:
                # Pad empty lines preceding the hunk so coordinates match diff's new_start
                needed_padding = hunk.new_start - 1 - len(lines_buffer)
                if needed_padding > 0:
                    lines_buffer.extend([""] * needed_padding)

                for line in hunk.lines:
                    if line.startswith("+") or line.startswith(" "):
                        lines_buffer.append(line[1:])
                    # lines starting with '-' are omitted

            content = "\n".join(lines_buffer) + "\n"
            target_file.write_text(content, encoding="utf-8")
            staged.append(fd.filename)

        return staged

    def _normalize_filepath(self, reported_path: str, base_dir: Path) -> str:
        """Normalize reported file path to relative path."""
        p = Path(reported_path)
        if p.is_absolute():
            try:
                return str(p.relative_to(base_dir))
            except ValueError:
                return p.name
        return reported_path

    def _map_ruff_severity(self, rule_code: str) -> Severity:
        """Map Ruff rule codes to Severity enum."""
        code_upper = rule_code.upper()
        if code_upper.startswith("S") or code_upper in ("E999", "F821", "F822"):
            return Severity.HIGH
        if code_upper.startswith("E") or code_upper.startswith("F"):
            return Severity.MEDIUM
        return Severity.LOW

    def _map_bandit_severity(self, raw_severity: str) -> Severity:
        """Map Bandit severity to Severity enum."""
        s = raw_severity.upper()
        if s == "HIGH":
            return Severity.HIGH
        if s == "LOW":
            return Severity.LOW
        return Severity.MEDIUM
