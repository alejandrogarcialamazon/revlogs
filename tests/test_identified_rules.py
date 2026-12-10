"""Reglas identificadas: atribución, perfiles, límites y privacidad."""

import contextlib
import csv
import io
import json
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest.mock import MagicMock, patch

from revlogs.analyzer import LogAnalyzer
from revlogs.cli import main
from revlogs.exports import CsvRenderer, JsonRenderer
from revlogs.incremental import Checkpoints
from revlogs.models import Severity
from revlogs.reports import MarkdownRenderer, ReportRenderer
from revlogs.rule_matching import RuleWorker
from revlogs.rules import RuleSpec, parse_rules


class IdentifiedRuleTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "app.log"
        self.config = self.root / "settings.toml"

    def invoke(self, *args: str) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                code = main(list(args))
            except SystemExit as exc:
                code = int(exc.code or 0)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_literal_rule_classifies_without_default_words(self) -> None:
        self.path.write_text("database unavailable\n")
        rule = RuleSpec(
            "app.database",
            "Base de datos no disponible",
            Severity.ERROR,
            "database unavailable",
        )
        result = LogAnalyzer(rules=[rule]).scan([self.path])
        self.assertEqual(result.total(Severity.ERROR), 1)
        evidence = result.files[0].categories[Severity.ERROR].evidence[0]
        self.assertEqual(evidence.rule_ids, ("app.database",))
        self.assertEqual(result.rule_stats["app.database"].events, 1)

    def test_overlapping_rules_do_not_double_global_totals(self) -> None:
        self.path.write_text("[error] synthetic\n")
        result = LogAnalyzer(profiles=["nginx"]).scan([self.path])
        self.assertEqual(result.total(Severity.ERROR), 1)
        self.assertEqual(result.rule_stats["revlogs.error"].occurrences, 1)
        self.assertEqual(result.rule_stats["nginx.error"].occurrences, 1)
        self.assertEqual(
            set(result.files[0].categories[Severity.ERROR].evidence[0].rule_ids),
            {"nginx.error", "revlogs.error"},
        )

    def test_identical_rules_both_attributed_once(self) -> None:
        self.path.write_text("synthetic failure\n")
        rules = [
            RuleSpec("app.first", "Primera", Severity.ERROR, "synthetic failure"),
            RuleSpec("app.second", "Segunda", Severity.ERROR, "synthetic failure"),
        ]
        result = LogAnalyzer(rules=rules).scan([self.path])
        self.assertEqual(result.total(Severity.ERROR), 1)
        self.assertEqual(result.rule_stats["app.first"].events, 1)
        self.assertEqual(result.rule_stats["app.second"].events, 1)

    def test_exclusions_are_local_case_insensitive_literals(self) -> None:
        self.path.write_text("ERROR expected maintenance\nERROR unexpected\n")
        rule = RuleSpec(
            "app.failure",
            "Fallo",
            Severity.ERROR,
            "ERROR",
            exclude=("EXPECTED MAINTENANCE",),
        )
        result = LogAnalyzer(rules=[rule]).scan([self.path])
        self.assertEqual(result.total(Severity.ERROR), 2)
        self.assertEqual(result.rule_stats["app.failure"].events, 1)
        self.assertNotIn(
            "app.failure",
            result.files[0].categories[Severity.ERROR].evidence[0].rule_ids,
        )
        self.assertIn(
            "app.failure",
            result.files[0].categories[Severity.ERROR].evidence[1].rule_ids,
        )

    def test_no_default_rules_can_suppress_expected_events(self) -> None:
        self.path.write_text("ERROR expected maintenance\nERROR unexpected\n")
        rule = RuleSpec(
            "app.failure",
            "Fallo",
            Severity.ERROR,
            "ERROR",
            exclude=("expected maintenance",),
        )
        result = LogAnalyzer(rules=[rule], default_rules=False).scan([self.path])
        self.assertEqual(result.total(Severity.ERROR), 1)
        self.assertNotIn("revlogs.error", result.rule_stats)

    def test_profile_ssh_and_disable_single_rule(self) -> None:
        self.path.write_text(
            "sshd: Failed password for synthetic\nsshd: Invalid user synthetic\nsshd: Connection closed by synthetic\n"
        )
        result = LogAnalyzer(
            profiles=["ssh"], disabled_rules=["ssh.invalid_user"]
        ).scan([self.path])
        self.assertEqual(result.total(Severity.ERROR), 1)
        self.assertEqual(result.total(Severity.WARNING), 1)
        self.assertFalse(result.rule_stats["ssh.invalid_user"].enabled)
        self.assertEqual(result.rule_stats["ssh.invalid_user"].events, 0)

    def test_python_profile_multiline_and_group_attribution(self) -> None:
        self.path.write_text(
            'Traceback (most recent call last):\n  File "synthetic.py", line 1\nValueError: synthetic\n'
        )
        result = LogAnalyzer(
            profiles=["python"], multiline="auto", group_similar=True
        ).scan([self.path])
        self.assertEqual(result.files[0].categories[Severity.ERROR].events, 1)
        self.assertEqual(result.total(Severity.ERROR), 2)
        self.assertEqual(
            set(result.groups[0].rule_ids), {"python.traceback", "python.exception"}
        )
        self.assertEqual(
            set(result.groups[0].examples[0].rule_ids),
            {"python.traceback", "python.exception"},
        )

    def test_auto_structured_levels_do_not_use_textual_rules_or_stale_hits(
        self,
    ) -> None:
        self.path.write_text(
            'Failed password for synthetic\n{"level":"INFO","message":"Failed password ERROR"}\n{"level":"ERROR","message":"synthetic"}\n'
        )
        result = LogAnalyzer(profiles=["ssh"], format="auto").scan([self.path])
        self.assertEqual(result.total(Severity.ERROR), 2)
        self.assertEqual(result.rule_stats["ssh.failed_password"].events, 1)
        self.assertEqual(result.rule_stats["revlogs.structured_error"].events, 1)
        self.assertEqual(
            result.files[0].categories[Severity.ERROR].evidence[1].rule_ids,
            ("revlogs.structured_error",),
        )

    def test_rule_metrics_follow_date_selection(self) -> None:
        self.path.write_text(
            "2026-12-01T00:00:00Z Failed password\n2026-12-02T00:00:00Z Failed password\n"
        )
        result = LogAnalyzer(profiles=["ssh"], until="2026-12-02").scan([self.path])
        self.assertEqual(result.rule_stats["ssh.failed_password"].events, 1)

    def test_rule_stats_do_not_require_evidence(self) -> None:
        self.path.write_text("Failed password\n")
        result = LogAnalyzer(profiles=["ssh"], max_details=0).scan([self.path])
        self.assertEqual(result.files[0].categories[Severity.ERROR].evidence, [])
        self.assertEqual(result.rule_stats["ssh.failed_password"].events, 1)

    def test_toml_rules_and_all_exports(self) -> None:
        self.path.write_text("database unavailable\n")
        self.config.write_text(
            '[revlogs]\npaths=["app.log"]\nprofiles=["ssh"]\noutput="out.md"\njson_output="out.json"\ncsv_output="out.csv"\ngroup_similar=true\n[[rules]]\nid="app.database"\ndescription="Base no disponible"\nseverity="ERROR"\npattern="database unavailable"\nexclude=["expected"]\n'
        )
        self.assertEqual(self.invoke("--config", str(self.config))[0], 0)
        record = json.loads((self.root / "out.json").read_text())
        self.assertEqual(
            record["files"][0]["categories"]["ERROR"]["evidence"][0]["rule_ids"],
            ["app.database"],
        )
        self.assertIn("app.database", record["groups"][0]["rule_ids"])
        self.assertEqual(
            next(row for row in record["rules"] if row["id"] == "app.database")[
                "events"
            ],
            1,
        )
        with (self.root / "out.csv").open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(
            next(
                row
                for row in rows
                if row["record_type"] == "rule" and row["rule_id"] == "app.database"
            )["events"],
            "1",
        )
        self.assertIn(
            "app.database", (self.root / "out.md").read_text().replace("\\", "")
        )

    def test_sanitized_config_catalogue_hides_patterns_exclusions_descriptions(
        self,
    ) -> None:
        secret = "PRIVATE_SYNTHETIC_VALUE"
        self.config.write_text(
            '[revlogs]\nprofiles=["ssh"]\n[[rules]]\nid="app.custom"\ndescription="'
            + secret
            + '"\nseverity="ERROR"\npattern="'
            + secret
            + '"\nexclude=["'
            + secret
            + '"]\n'
        )
        code, output, stderr = self.invoke(
            "--config", str(self.config), "--show-config"
        )
        self.assertEqual(code, 0)
        self.assertNotIn(secret, output + stderr)
        self.assertIn("app.custom", output)

    def test_privacy_and_formula_safe_rule_descriptions(self) -> None:
        self.path.write_text("ERROR token=PRIVATE_SYNTHETIC\n")
        rule = RuleSpec(
            "app.custom", "=token=PRIVATE_SYNTHETIC", Severity.ERROR, "ERROR"
        )
        result = LogAnalyzer(rules=[rule], redact=True).scan([self.path])
        renderers: list[ReportRenderer] = [
            JsonRenderer(),
            CsvRenderer(),
            MarkdownRenderer(),
        ]
        for renderer in renderers:
            text = "".join(renderer.render(result))
            self.assertNotIn("PRIVATE_SYNTHETIC", text)
        rows = list(csv.DictReader(io.StringIO("".join(CsvRenderer().render(result)))))
        description = next(
            row["description"]
            for row in rows
            if row["record_type"] == "rule" and row["rule_id"] == "app.custom"
        )
        self.assertTrue(description.startswith("'="))

    def test_invalid_schema_rejected_without_values(self) -> None:
        cases: list[object] = [
            None,
            {},
            [{"id": "bad"}],
            [
                {
                    "id": "app.test",
                    "description": "x",
                    "severity": "PRIVATE",
                    "pattern": "x",
                }
            ],
            [
                {
                    "id": "revlogs.error",
                    "description": "x",
                    "severity": "ERROR",
                    "pattern": "x",
                }
            ],
            [
                {
                    "id": "app.test",
                    "description": "x",
                    "severity": "ERROR",
                    "pattern": "x",
                    "exclude": [1],
                }
            ],
            [
                {
                    "id": "app.test",
                    "description": "x",
                    "severity": "ERROR",
                    "pattern": "x",
                    "unknown": "PRIVATE",
                }
            ],
        ]
        for raw in cases:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_rules(raw)

    def test_invalid_regex_and_captures_fail_before_scan(self) -> None:
        for expression in ["(", "(x)", "x*", "(?m)^ERROR"]:
            self.config.write_text(
                '[revlogs]\n[[rules]]\nid="app.bad"\ndescription="Bad"\nseverity="ERROR"\nkind="regex"\npattern='
                + json.dumps(expression)
                + "\n"
            )
            code, output, stderr = self.invoke(
                "--config", str(self.config), "--check-config"
            )
            self.assertEqual(code, 2)
            self.assertNotIn(expression, output + stderr)

    def test_catastrophic_rule_is_bounded_and_does_not_checkpoint(self) -> None:
        self.path.write_text("a" * 20000 + "!\n")
        rule = RuleSpec(
            "app.timeout", "Timeout sintético", Severity.ERROR, "(?:a+)+$", "regex"
        )
        state_path = self.root / "state.json"
        with Checkpoints(state_path) as state:
            result = LogAnalyzer(
                rules=[rule], regex_timeout=0.05, checkpoints=state
            ).scan([self.path])
            self.assertTrue(result.operational_failed)
            self.assertEqual(result.issues[0].code, "regex_timeout")
            self.assertEqual(state.entries, {})
        self.assertFalse(state_path.exists())

    def test_duplicate_profiles_do_not_duplicate_rules(self) -> None:
        self.path.write_text("[error] synthetic\n")
        result = LogAnalyzer(profiles=["nginx", "nginx"]).scan([self.path])
        self.assertEqual(result.total(Severity.ERROR), 1)
        self.assertEqual(result.rule_stats["nginx.error"].events, 1)

    def test_legacy_patterns_with_no_defaults(self) -> None:
        self.path.write_text("WARNING\nonly this\n")
        code, _, _ = self.invoke(
            str(self.path),
            "--no-default-rules",
            "--error-literal",
            "only this",
            "--report-format",
            "json",
            "-o",
            str(self.root / "out.json"),
        )
        self.assertEqual(code, 0)
        summary = json.loads((self.root / "out.json").read_text())["metadata"][
            "summary"
        ]
        self.assertEqual((summary["errors"], summary["warnings"]), (1, 0))

    def test_scoped_regex_flags_and_literals_are_distinct(self) -> None:
        self.path.write_text("Exact exact a+b aab\n")
        rules = [
            RuleSpec("app.exact", "Exacto", Severity.ERROR, "(?-i:Exact)", "regex"),
            RuleSpec("app.literal", "Literal", Severity.WARNING, "a+b"),
        ]
        result = LogAnalyzer(rules=rules).scan([self.path])
        self.assertEqual(
            (result.total(Severity.ERROR), result.total(Severity.WARNING)), (1, 1)
        )

    def test_invalid_duplicates_profiles_limits_and_disable_ids(self) -> None:
        rule = RuleSpec("app.one", "Una", Severity.ERROR, "one")
        factories: list[Callable[[], LogAnalyzer]] = [
            lambda: LogAnalyzer(rules=[rule, rule]),
            lambda: LogAnalyzer(profiles=["unknown"]),
            lambda: LogAnalyzer(profiles=["ssh"], disabled_rules=["ssh.typo"]),
            lambda: LogAnalyzer(default_rules=False),
            lambda: LogAnalyzer(profiles=["ssh"], format="json"),
            lambda: LogAnalyzer(
                rules=[
                    RuleSpec("app.r" + str(i), "Regla", Severity.ERROR, "x")
                    for i in range(64)
                ]
            ),
        ]
        for factory in factories:
            with self.subTest(factory=factory), self.assertRaises(ValueError):
                factory()

    def test_rule_configuration_change_requires_new_checkpoint(self) -> None:
        self.path.write_text("synthetic failure\n")
        path = self.root / "state.json"
        rule = RuleSpec("app.custom", "Primera", Severity.ERROR, "synthetic failure")
        with Checkpoints(path) as state:
            result = LogAnalyzer(rules=[rule], checkpoints=state).scan([self.path])
            self.assertFalse(result.operational_failed)
            state.save()
        before = path.read_bytes()
        changed = RuleSpec("app.custom", "Primera", Severity.ERROR, "different failure")
        with Checkpoints(path) as state:
            with self.assertRaisesRegex(ValueError, "reglas"):
                LogAnalyzer(rules=[changed], checkpoints=state).scan([self.path])
        self.assertEqual(path.read_bytes(), before)

    def test_cli_profiles_replace_toml_and_keep_custom_rules(self) -> None:
        self.config.write_text(
            '[revlogs]\nprofiles=["ssh"]\n[[rules]]\nid="app.custom"\ndescription="Custom"\nseverity="ERROR"\npattern="synthetic failure"\n'
        )
        code, out, _ = self.invoke(
            "--config", str(self.config), "--profile", "nginx", "--show-config"
        )
        self.assertEqual(code, 0)
        ids = {rule["id"] for rule in json.loads(out)["rule_catalogue"]}
        self.assertIn("app.custom", ids)
        self.assertIn("nginx.error", ids)
        self.assertNotIn("ssh.failed_password", ids)

    def test_worker_startup_eof_is_reported_without_leaking_resources(self) -> None:
        context = MagicMock()
        parent, child, process = MagicMock(), MagicMock(), MagicMock()
        context.Pipe.return_value = (parent, child)
        context.Process.return_value = process
        parent.poll.return_value = True
        parent.recv.side_effect = EOFError
        process.pid = 123
        process.is_alive.return_value = False
        with patch(
            "revlogs.rule_matching.multiprocessing.get_context", return_value=context
        ):
            with self.assertRaisesRegex(ValueError, "Worker"):
                RuleWorker((), 0.5, 256)
        parent.close.assert_called_once()
        child.close.assert_called()
        process.close.assert_called_once()
