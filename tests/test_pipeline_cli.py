"""Integración de opciones, TOML, incremental y reportes en un único scan."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from revlogs.cli import main


class PipelineCliTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.log = self.root / "app.log"
        self.log.write_text("2026-12-01T10:00:00Z ERROR failed\n  context\n")

    def invoke(self, *arguments: str) -> tuple[int, str]:
        output = io.StringIO()
        with (
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            try:
                code = main(list(arguments))
            except SystemExit as exc:
                code = int(exc.code or 0)
        return code, output.getvalue()

    def test_combined_toml_and_all_report_formats(self) -> None:
        config = self.root / "settings.toml"
        config.write_text(
            '[revlogs]\npaths=["app.log"]\nmultiline="auto"\nsince="2026-12-01"\nuntil="2026-12-02"\ntimezone="UTC"\nundated="error"\ngroup_similar=true\nmax_groups=2\nmax_group_examples=0\nmax_event_lines=10\nmax_event_chars=4096\ntimestamp_field=["timestamp"]\noutput="out.md"\njson_output="out.json"\ncsv_output="out.csv"\n'
        )
        code, _ = self.invoke("--config", str(config))
        self.assertEqual(code, 0)
        data = json.loads((self.root / "out.json").read_text())
        self.assertEqual(data["metadata"]["summary"]["events_read"], 1)
        self.assertEqual(data["groups"][0]["events"], 1)
        self.assertEqual(data["groups"][0]["examples"], [])
        self.assertIn("Líneas 1–2", (self.root / "out.md").read_text())

    def test_invalid_new_options_fail_diagnostics_without_files(self) -> None:
        cases = [
            ["--multiline", "auto", "--state", str(self.root / "state.json")],
            ["--multiline", "auto", "--format", "json"],
            ["--max-event-lines", "10001"],
            ["--max-event-chars", "16777217"],
            ["--max-groups", "10001"],
            ["--max-group-examples", "11"],
            ["--since", "not-a-date"],
            ["--since", "2026-12-02", "--until", "2026-12-01"],
            ["--timezone", "INVALID/ZONE"],
            ["--syslog-year", "10000"],
            ["--timestamp-field", "event..time"],
        ]
        for arguments in cases:
            with self.subTest(arguments=arguments):
                self.assertEqual(self.invoke("--check-config", *arguments)[0], 2)
        self.assertEqual(list(self.root.iterdir()), [self.log])

    def test_cli_overrides_config_without_grouping(self) -> None:
        config = self.root / "settings.toml"
        config.write_text(
            '[revlogs]\npaths=["app.log"]\ngroup_similar=true\nmultiline="auto"\ntimestamp_field=[]\nlevel_field=[]\n'
        )
        code, out = self.invoke(
            "--config",
            str(config),
            "--show-config",
            "--no-group-similar",
            "--multiline",
            "none",
        )
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertFalse(data["group_similar"])
        self.assertEqual(data["multiline"], "none")
        self.assertEqual(data["timestamp_field"]["count"], 4)
        self.assertEqual(data["level_field"]["count"], 3)

    def test_incremental_window_change_requires_reset(self) -> None:
        state = self.root / "state.json"
        self.log.write_text("2026-12-01T10:00:00Z ERROR failed\n")
        common = [
            str(self.log),
            "--state",
            str(state),
            "--group-similar",
            "--report-format",
            "json",
        ]
        self.assertEqual(
            self.invoke(
                *common, "--since", "2026-12-01", "-o", str(self.root / "a.json")
            )[0],
            0,
        )
        before = state.read_bytes()
        self.assertEqual(
            self.invoke(
                *common, "--since", "2026-12-01", "-o", str(self.root / "b.json")
            )[0],
            0,
        )
        self.assertEqual(
            json.loads((self.root / "b.json").read_text())["metadata"]["summary"][
                "errors"
            ],
            0,
        )
        self.assertEqual(
            self.invoke(
                *common, "--since", "2026-12-02", "-o", str(self.root / "c.json")
            )[0],
            2,
        )
        self.assertEqual(state.read_bytes(), before)

    def test_undated_error_does_not_advance_checkpoint(self) -> None:
        self.log.write_text("ERROR no date\n")
        state = self.root / "state.json"
        code, _ = self.invoke(
            str(self.log),
            "--state",
            str(state),
            "--since",
            "2026-12-01",
            "-o",
            str(self.root / "out.md"),
        )
        self.assertEqual(code, 2)
        self.assertFalse(state.exists())
