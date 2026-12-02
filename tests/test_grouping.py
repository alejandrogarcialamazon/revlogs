"""Grupos acotados y normalización sin sustituir conteos ni revelar secretos."""

import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

from revlogs.analyzer import LogAnalyzer
from revlogs.exports import CsvRenderer, JsonRenderer
from revlogs.grouping import normalize
from revlogs.models import Severity
from revlogs.reports import MarkdownRenderer, ReportRenderer, console_summary


class GroupingTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "app.log"

    def test_dates_ids_and_uuid_normalize_to_same_group(self) -> None:
        self.path.write_text(
            "2026-12-01T11:00:00Z ERROR request_id=alpha failed user=123456\n2026-12-01T10:00:00Z ERROR request_id=beta failed user=987654\n"
        )
        result = LogAnalyzer(group_similar=True).scan([self.path])
        self.assertFalse(result.operational_failed)
        self.assertEqual(result.total(Severity.ERROR), 2)
        self.assertEqual(len(result.groups), 1)
        group = result.groups[0]
        self.assertEqual((group.events, group.occurrences), (2, 2))
        assert group.first_seen is not None and group.last_seen is not None
        self.assertEqual(group.first_seen.isoformat(), "2026-12-01T10:00:00+00:00")
        self.assertEqual(group.last_seen.isoformat(), "2026-12-01T11:00:00+00:00")
        self.assertEqual(
            normalize("failure 12345678-1234-1234-1234-123456789abc"), "failure <uuid>"
        )

    def test_error_codes_and_severities_remain_distinct(self) -> None:
        self.path.write_text("ERROR status=404\nERROR status=500\nWARNING status=500\n")
        result = LogAnalyzer(group_similar=True).scan([self.path])
        self.assertEqual(len(result.groups), 3)
        self.assertEqual(result.total(Severity.ERROR), 2)
        self.assertEqual(result.total(Severity.WARNING), 1)

    def test_full_normalized_pattern_is_hashed_before_display_truncation(self) -> None:
        self.path.write_text(
            "ERROR " + "x" * 600 + " alpha\nERROR " + "x" * 600 + " beta\n"
        )
        result = LogAnalyzer(group_similar=True).scan([self.path])
        self.assertEqual(len(result.groups), 2)
        self.assertNotEqual(result.groups[0].group_id, result.groups[1].group_id)
        self.assertLess(len(result.groups[0].pattern), 550)

    def test_group_and_example_limits_keep_global_totals(self) -> None:
        self.path.write_text("ERROR alpha\nERROR beta\nERROR alpha\n")
        result = LogAnalyzer(
            group_similar=True, max_groups=1, max_group_examples=1
        ).scan([self.path])
        self.assertEqual(result.total(Severity.ERROR), 3)
        self.assertEqual(len(result.groups), 1)
        self.assertEqual(result.groups[0].events, 2)
        self.assertEqual(len(result.groups[0].examples), 1)
        self.assertEqual(result.ungrouped_events, 1)
        self.assertFalse(result.operational_failed)

    def test_redaction_precedes_grouping_and_all_exports(self) -> None:
        self.path.write_text(
            "ERROR token=PRIVATE_ALPHA failed\nERROR token=PRIVATE_BETA failed\n"
        )
        result = LogAnalyzer(
            group_similar=True, redact=True, max_excerpt_chars=30
        ).scan([self.path])
        self.assertEqual(len(result.groups), 1)
        renderers: list[ReportRenderer] = [
            MarkdownRenderer(),
            JsonRenderer(),
            CsvRenderer(),
        ]
        for renderer in renderers:
            rendered = "".join(renderer.render(result))
            self.assertNotIn("PRIVATE_ALPHA", rendered)
            self.assertNotIn("PRIVATE_BETA", rendered)
        self.assertNotIn("PRIVATE_", console_summary(result))

    def test_json_groups_use_message_and_min_max_dates(self) -> None:
        self.path.write_text(
            '{"level":"ERROR","timestamp":"2026-12-01T10:00:00Z","message":"request_id=a failed"}\n{"timestamp":"2026-12-01T11:00:00Z","message":"request_id=b failed","level":"ERROR"}\n'
        )
        result = LogAnalyzer(format="json", group_similar=True).scan([self.path])
        self.assertEqual(len(result.groups), 1)
        self.assertEqual(result.groups[0].events, 2)

    def test_filtering_happens_before_grouping(self) -> None:
        self.path.write_text(
            "2026-12-01T10:00:00Z ERROR old\n2026-12-02T10:00:00Z ERROR selected\n"
        )
        result = LogAnalyzer(group_similar=True, since="2026-12-02").scan([self.path])
        self.assertEqual(len(result.groups), 1)
        self.assertIn("selected", result.groups[0].pattern)
        self.assertEqual(result.groups[0].events, 1)

    def test_groups_merge_across_files_and_without_evidence(self) -> None:
        self.path.write_text("ERROR synthetic\n")
        other = self.path.with_name("other.log")
        other.write_text("ERROR synthetic\n")
        result = LogAnalyzer(
            group_similar=True, max_details=0, max_group_examples=0
        ).scan([self.path, other])
        self.assertEqual(len(result.groups), 1)
        self.assertEqual(result.groups[0].events, 2)
        self.assertEqual(result.groups[0].examples, [])

    def test_json_and_csv_export_ranges_events_and_groups(self) -> None:
        self.path.write_text("2026-12-01T10:00:00Z ERROR ERROR failed\n  context\n")
        result = LogAnalyzer(multiline="auto", group_similar=True).scan([self.path])
        record = json.loads("".join(JsonRenderer().render(result)))
        self.assertEqual(record["metadata"]["summary"]["error_events"], 1)
        self.assertEqual(record["metadata"]["summary"]["errors"], 2)
        self.assertEqual(
            record["files"][0]["categories"]["ERROR"]["evidence"][0]["end_line_number"],
            2,
        )
        self.assertEqual(record["groups"][0]["events"], 1)
        rows = list(csv.DictReader(io.StringIO("".join(CsvRenderer().render(result)))))
        group = next(row for row in rows if row["record_type"] == "group")
        evidence = next(row for row in rows if row["record_type"] == "evidence")
        self.assertEqual(group["events"], "1")
        self.assertEqual(group["occurrences"], "2")
        self.assertEqual(evidence["end_line_number"], "2")
        self.assertEqual(
            next(
                row
                for row in rows
                if row["record_type"] == "category" and row["severity"] == "ERROR"
            )["events"],
            "1",
        )

    def test_csv_neutralizes_formula_like_patterns(self) -> None:
        self.path.write_text("=ERROR synthetic\n")
        result = LogAnalyzer(group_similar=True).scan([self.path])
        rows = list(csv.DictReader(io.StringIO("".join(CsvRenderer().render(result)))))
        self.assertTrue(
            next(
                row["text"] for row in rows if row["record_type"] == "group"
            ).startswith("'=")
        )

    def test_invalid_timestamp_is_warning_without_window(self) -> None:
        self.path.write_text("2026-99-01T00:00:00Z ERROR failed\n")
        result = LogAnalyzer(group_similar=True).scan([self.path])
        self.assertFalse(result.operational_failed)
        self.assertEqual(result.total(Severity.ERROR), 1)
        self.assertIsNone(result.groups[0].first_seen)
        strict = LogAnalyzer(group_similar=True).scan([self.path], strict=True)
        self.assertTrue(strict.operational_failed)

    def test_grouping_is_opt_in(self) -> None:
        self.path.write_text("ERROR synthetic\n")
        self.assertEqual(LogAnalyzer().scan([self.path]).groups, [])
