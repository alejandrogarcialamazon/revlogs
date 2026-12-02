"""Ventanas UTC, offsets, DST, syslog y políticas explícitas de fechas."""

import json
import tempfile
import unittest
from collections.abc import Callable
from datetime import timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from revlogs.analyzer import LogAnalyzer
from revlogs.models import Severity
from revlogs.time_filter import TimeFilter, parse_time


class TimeFilterTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "app.log"

    def test_inclusive_since_and_exclusive_until(self) -> None:
        self.path.write_text(
            "2026-12-01T09:59:59Z ERROR before\n2026-12-01T10:00:00Z ERROR included\n2026-12-01T11:00:00Z ERROR until\n"
        )
        result = LogAnalyzer(
            since="2026-12-01T10:00:00Z", until="2026-12-01T11:00:00Z"
        ).scan([self.path])
        self.assertEqual(result.total(Severity.ERROR), 1)
        self.assertEqual(
            (result.files[0].events_selected, result.files[0].events_filtered), (1, 2)
        )
        self.assertEqual(
            result.files[0].categories[Severity.ERROR].evidence[0].line_number, 2
        )

    def test_offset_and_naive_timezone(self) -> None:
        self.path.write_text(
            "2026-12-01 10:00:00 ERROR local\n2026-12-01T13:00:00Z ERROR utc\n"
        )
        result = LogAnalyzer(
            since="2026-12-01T12:59:59Z",
            until="2026-12-01T13:00:01Z",
            timezone="America/Argentina/Buenos_Aires",
        ).scan([self.path])
        self.assertFalse(result.operational_failed)
        self.assertEqual(result.total(Severity.ERROR), 2)
        self.assertEqual(
            result.files[0].categories[Severity.ERROR].evidence[0].timestamp,
            "2026-12-01T13:00:00+00:00",
        )

    def test_json_nested_custom_timestamp(self) -> None:
        self.path.write_text(
            json.dumps({"level": "ERROR", "event": {"created": "2026-12-01T10:00:00Z"}})
            + "\n"
        )
        result = LogAnalyzer(
            format="json", timestamp_fields=["event.created"], since="2026-12-01"
        ).scan([self.path])
        self.assertFalse(result.operational_failed)
        self.assertEqual(result.total(Severity.ERROR), 1)

    def test_equivalent_multiple_json_dates(self) -> None:
        self.path.write_text(
            '{"level":"ERROR","timestamp":"2026-12-01T10:00:00Z","time":"2026-12-01T07:00:00-03:00"}\n'
        )
        self.assertFalse(
            LogAnalyzer(format="json", since="2026-12-01")
            .scan([self.path])
            .operational_failed
        )

    def test_conflicting_invalid_and_nonstring_json_dates_fail(self) -> None:
        cases: list[dict[str, object]] = [
            {"timestamp": 123},
            {"timestamp": None},
            {"timestamp": "2026-02-30"},
            {"timestamp": "2026-12-01", "time": "2026-12-02"},
        ]
        for fields in cases:
            self.path.write_text(json.dumps({"level": "ERROR", **fields}) + "\n")
            with self.subTest(fields=fields):
                result = LogAnalyzer(format="json", since="2026-01-01").scan(
                    [self.path]
                )
                self.assertTrue(result.operational_failed)
                self.assertEqual(result.files[0].events_invalid_time, 1)
                self.assertEqual(result.total(Severity.ERROR), 0)
                self.assertEqual(result.issues[0].code, "timestamp_error")

    def test_undated_policies(self) -> None:
        self.path.write_text("ERROR no date\n")
        for policy, expected, failed in [
            ("include", 1, False),
            ("exclude", 0, False),
            ("error", 0, True),
        ]:
            with self.subTest(policy=policy):
                result = LogAnalyzer(since="2026-12-01", undated=policy).scan(
                    [self.path]
                )
                self.assertEqual(result.total(Severity.ERROR), expected)
                self.assertEqual(result.operational_failed, failed)
                self.assertEqual(result.files[0].events_undated, 1)

    def test_invalid_text_timestamp_is_not_undated(self) -> None:
        self.path.write_text("2026-12-01T99:00:00Z ERROR invalid\n")
        result = LogAnalyzer(since="2026-01-01", undated="include").scan([self.path])
        self.assertTrue(result.operational_failed)
        self.assertEqual(result.files[0].events_invalid_time, 1)
        self.assertEqual(result.files[0].events_undated, 0)

    def test_syslog_rfc5424_and_traditional_explicit_year(self) -> None:
        self.path.write_text(
            "<27>1 2026-12-01T10:00:00Z host app - - - synthetic\n<27>Dec  1 10:00:00 host app: synthetic\n"
        )
        result = LogAnalyzer(
            format="syslog", since="2026-12-01", until="2026-12-02", syslog_year=2026
        ).scan([self.path])
        self.assertFalse(result.operational_failed)
        self.assertEqual(result.total(Severity.ERROR), 2)
        without_year = LogAnalyzer(format="syslog", since="2026-12-01").scan(
            [self.path]
        )
        self.assertTrue(without_year.operational_failed)
        self.assertEqual(without_year.files[0].events_undated, 1)

    def test_dst_ambiguous_and_nonexistent_dates_require_offset(self) -> None:
        zone = ZoneInfo("America/New_York")
        for value in ["2026-11-01T01:30:00", "2026-03-08T02:30:00"]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_time(value, zone)
        self.assertEqual(
            parse_time("2026-11-01T01:30:00-04:00", zone).tzinfo, timezone.utc
        )

    def test_invalid_configuration_rejected(self) -> None:
        factories: list[Callable[[], TimeFilter]] = [
            lambda: TimeFilter(since="tomorrow"),
            lambda: TimeFilter(since="2026-12-02", until="2026-12-01"),
            lambda: TimeFilter(since="2026-12-01", until="2026-12-01"),
            lambda: TimeFilter(timezone_name="INVALID/SYNTHETIC"),
            lambda: TimeFilter(syslog_year=10000),
            lambda: TimeFilter(timestamp_fields=("",)),
            lambda: TimeFilter(undated="ignore"),
        ]
        for factory in factories:
            with self.subTest(factory=factory), self.assertRaises(ValueError):
                factory()

    def test_unordered_events_are_filtered_independently(self) -> None:
        self.path.write_text(
            "2026-12-03T00:00:00Z ERROR late\n2026-12-01T00:00:00Z ERROR included\n"
        )
        result = LogAnalyzer(until="2026-12-02").scan([self.path])
        self.assertEqual(result.total(Severity.ERROR), 1)

    def test_multiline_uses_header_timestamp(self) -> None:
        self.path.write_text(
            "2026-12-01T10:00:00Z ERROR failed\n  context 2020-01-01T00:00:00Z\nValueError: synthetic\n"
        )
        result = LogAnalyzer(
            multiline="auto", since="2026-12-01", until="2026-12-02"
        ).scan([self.path])
        self.assertEqual(result.files[0].events_selected, 1)
        self.assertEqual(result.total(Severity.ERROR), 1)
