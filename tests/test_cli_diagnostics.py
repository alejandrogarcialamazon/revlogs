"""Diagnóstico sin efectos sobre logs, reportes ni checkpoints, y sin secretos."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from revlogs import __version__
from revlogs.cli import main


class DiagnosticsTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config = self.root / "settings.toml"

    def invoke(self, *arguments: str) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                code = main(list(arguments))
            except SystemExit as exc:
                code = int(exc.code or 0)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_version_ignores_missing_config(self) -> None:
        code, output, _ = self.invoke(
            "--config", str(self.root / "missing"), "--version"
        )
        self.assertEqual(code, 0)
        self.assertEqual(output.strip(), "revlogs " + __version__)

    def test_diagnostics_do_not_touch_logs_outputs_or_state(self) -> None:
        for flag in ["--check-config", "--show-config"]:
            with (
                self.subTest(flag=flag),
                patch(
                    "revlogs.cli.LogAnalyzer.scan",
                    side_effect=AssertionError("no scan"),
                ),
                patch(
                    "revlogs.cli.write_report", side_effect=AssertionError("no report")
                ),
                patch(
                    "revlogs.cli.Checkpoints", side_effect=AssertionError("no state")
                ),
            ):
                code, _, _ = self.invoke(
                    str(self.root / "missing.log"),
                    flag,
                    "--state",
                    str(self.root / "state.json"),
                    "-o",
                    str(self.root / "out.md"),
                )
                self.assertEqual(code, 0)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_effective_values_and_cli_precedence(self) -> None:
        self.config.write_text(
            '[revlogs]\nstrict=true\nmax_details=9\nreport_format="json"\n'
        )
        code, output, _ = self.invoke(
            "--config",
            str(self.config),
            "--show-config",
            "--no-strict",
            "--max-details",
            "3",
        )
        self.assertEqual(code, 0)
        data = json.loads(output)
        self.assertFalse(data["strict"])
        self.assertEqual(data["max_details"], 3)
        self.assertEqual(data["report_format"], "json")
        self.assertEqual(data["paths"]["count"], 6)
        self.assertEqual(data["level_field"]["count"], 3)

    def test_sensitive_values_and_paths_are_hidden(self) -> None:
        secret = "SUPER_PRIVATE_SYNTHETIC"
        self.config.write_text(
            '[revlogs]\nredact_literal=["'
            + secret
            + '"]\nerror_literal=["'
            + secret
            + '"]\ninclude=["'
            + secret
            + '"]\npaths=["'
            + secret
            + '"]\nstate="'
            + secret
            + '.json"\noutput="'
            + secret
            + '.md"\n'
        )
        code, output, stderr = self.invoke(
            "--config", str(self.config), "--show-config"
        )
        self.assertEqual(code, 0)
        self.assertNotIn(secret, output + stderr)
        self.assertEqual(json.loads(output)["redact_literal"]["count"], 1)

    def test_invalid_limits_encoding_and_combinations(self) -> None:
        cases = [
            ["--max-depth", "129"],
            ["--encoding", "UNKNOWN_SYNTHETIC"],
            ["--regex-timeout", "nan"],
            ["--regex-memory-mib", "1"],
            ["--format", "json", "--error-literal", "x"],
            ["--state", str(self.root / "s.json"), "--compression", "gzip"],
            ["--state", str(self.root / "s.json"), "--encoding", "utf-16"],
            ["--output", "bad.extension"],
            [
                "--state",
                "same.json",
                "--output",
                "same.json",
                "--report-format",
                "json",
            ],
            [
                "--output",
                "same.json",
                "--report-format",
                "json",
                "--json-output",
                "./same.json",
            ],
        ]
        for arguments in cases:
            with self.subTest(arguments=arguments):
                self.assertEqual(self.invoke("--check-config", *arguments)[0], 2)

    def test_invalid_regex_does_not_leak_value(self) -> None:
        code, output, stderr = self.invoke(
            "--check-config", "--error-pattern", "(?P<PRIVATE_SECRET>"
        )
        self.assertEqual(code, 2)
        self.assertNotIn("PRIVATE_SECRET", output + stderr)

    def test_missing_and_invalid_toml_fail_without_leaking_values(self) -> None:
        self.assertEqual(
            self.invoke("--check-config", "--config", str(self.config))[0], 2
        )
        self.config.write_text('[revlogs]\nunknown="PRIVATE_SECRET"')
        code, output, stderr = self.invoke(
            "--check-config", "--config", str(self.config)
        )
        self.assertEqual(code, 2)
        self.assertNotIn("PRIVATE_SECRET", output + stderr)

    def test_modes_are_mutually_exclusive(self) -> None:
        self.assertEqual(self.invoke("--check-config", "--show-config")[0], 2)
        self.assertEqual(self.invoke("--show-config", "--state-action", "reset")[0], 2)
        self.assertEqual(self.invoke("--state-action", "show")[0], 2)

    def test_existing_output_is_not_inspected_in_diagnostic_mode(self) -> None:
        output = self.root / "existing.md"
        output.write_text("keep")
        self.assertEqual(self.invoke("--check-config", "-o", str(output))[0], 0)
        self.assertEqual(output.read_text(), "keep")

    def test_configuration_file_is_not_analyzed_as_log(self) -> None:
        self.config.write_text('[revlogs]\npaths=["."]\nredact_literal=["ERROR"]\n')
        (self.root / "app.log").write_text("WARNING\n")
        code, output, _ = self.invoke(
            "--config", str(self.config), "-o", str(self.root / "out.md")
        )
        self.assertEqual(code, 0)
        self.assertIn("Errores: 0", output)
        self.assertIn("Advertencias: 1", output)
