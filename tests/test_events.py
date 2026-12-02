"""Eventos multilínea: rangos, severidades, límites y compatibilidad."""

import tempfile
import unittest
from collections.abc import Callable, Iterator
from pathlib import Path

from revlogs.analyzer import LogAnalyzer
from revlogs.events import iter_events
from revlogs.models import Severity


class EventTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "app.log"

    def test_python_trace_range_and_occurrences(self) -> None:
        self.path.write_text(
            '2026-12-01T10:00:00Z ERROR failed\nTraceback (most recent call last):\n  File "synthetic.py", line 1\nValueError: synthetic failure\n2026-12-01T10:01:00Z INFO recovered\n'
        )
        result = LogAnalyzer(multiline="auto").scan([self.path])
        self.assertFalse(result.operational_failed)
        self.assertEqual(result.files[0].lines_read, 5)
        self.assertEqual(result.files[0].events_read, 2)
        category = result.files[0].categories[Severity.ERROR]
        self.assertEqual((category.occurrences, category.events), (1, 1))
        self.assertEqual(
            (category.evidence[0].line_number, category.evidence[0].end_line_number),
            (1, 4),
        )
        self.assertIn("ValueError", category.evidence[0].text)

    def test_standalone_trace_infers_one_error(self) -> None:
        self.path.write_text(
            'Traceback (most recent call last):\n  File "synthetic.py", line 1\nValueError: synthetic failure\n'
        )
        self.assertEqual(LogAnalyzer().scan([self.path]).total(Severity.ERROR), 0)
        result = LogAnalyzer(multiline="auto").scan([self.path])
        self.assertEqual(result.total(Severity.ERROR), 1)
        self.assertEqual(result.files[0].events_read, 1)

    def test_bare_exception_terminal_is_part_of_trace(self) -> None:
        self.path.write_text(
            'Traceback (most recent call last):\n  File "synthetic.py", line 1\nException: synthetic\n'
        )
        result = LogAnalyzer(multiline="auto").scan([self.path])
        self.assertEqual(result.files[0].events_read, 1)
        self.assertEqual(result.files[0].inferred_errors, 1)
        self.assertEqual(
            result.files[0].categories[Severity.ERROR].evidence[0].end_line_number, 3
        )

    def test_java_chain_is_one_event(self) -> None:
        self.path.write_text(
            'Exception in thread "main" java.lang.RuntimeException: synthetic\n\tat sample.Main.run(Main.java:42)\nCaused by: java.io.IOException: synthetic\n\t... 1 more\nINFO recovered\n'
        )
        result = LogAnalyzer(multiline="auto").scan([self.path])
        self.assertEqual(result.total(Severity.ERROR), 1)
        self.assertEqual(result.files[0].events_read, 2)
        self.assertEqual(
            result.files[0].categories[Severity.ERROR].evidence[0].end_line_number, 4
        )

    def test_occurrences_are_distinct_from_events(self) -> None:
        self.path.write_text("ERROR ERROR failed\n  context with WARN\n")
        result = LogAnalyzer(multiline="auto").scan([self.path])
        self.assertEqual(result.total(Severity.ERROR), 2)
        self.assertEqual(result.total(Severity.WARNING), 1)
        self.assertEqual(result.files[0].categories[Severity.ERROR].events, 1)
        self.assertEqual(result.files[0].categories[Severity.WARNING].events, 1)

    def test_indented_new_header_is_not_a_continuation(self) -> None:
        lines = [
            (1, "ERROR first", False),
            (2, "  ERROR second", False),
            (3, "  context", False),
        ]
        events = list(iter_events(lines, multiline="auto"))
        self.assertEqual(
            [(e.line_number, e.end_line_number) for e in events], [(1, 1), (2, 3)]
        )

    def test_info_before_standalone_trace_is_separate(self) -> None:
        lines = [
            (1, "INFO ready", False),
            (2, "Traceback (most recent call last):", False),
            (3, "ValueError: synthetic", False),
        ]
        self.assertEqual(len(list(iter_events(lines, multiline="auto"))), 2)

    def test_jsonl_auto_stays_one_event_per_line(self) -> None:
        self.path.write_text(
            '{"level":"INFO","message":"ERROR"}\n {"level":"ERROR","message":"synthetic"}\n'
        )
        result = LogAnalyzer(format="auto", multiline="auto").scan([self.path])
        self.assertFalse(result.operational_failed)
        self.assertEqual(result.total(Severity.ERROR), 1)
        self.assertEqual(result.files[0].events_read, 2)

    def test_syslog_continuation_uses_header_severity(self) -> None:
        self.path.write_text(
            "<30>1 2026-12-01T10:00:00Z synthetic INFO\n  at ERROR.sample()\n"
        )
        result = LogAnalyzer(format="syslog", multiline="auto").scan([self.path])
        self.assertFalse(result.operational_failed)
        self.assertEqual(result.total(Severity.ERROR), 0)
        self.assertEqual(result.files[0].events_read, 1)

    def test_event_limits_fail_without_counting_partial_event(self) -> None:
        self.path.write_text("ERROR first\n  continuation\n")
        for analyzer in [
            LogAnalyzer(multiline="auto", max_event_lines=1),
            LogAnalyzer(multiline="auto", max_event_chars=12),
        ]:
            with self.subTest(analyzer=analyzer):
                result = analyzer.scan([self.path])
                self.assertTrue(result.operational_failed)
                self.assertEqual(result.total(Severity.ERROR), 0)
                self.assertEqual(result.issues[0].code, "resource_limit")

    def test_generator_streams_with_one_line_lookahead(self) -> None:
        consumed: list[int] = []

        def source() -> Iterator[tuple[int, str, bool]]:
            for index in range(10000):
                consumed.append(index)
                yield index + 1, "ERROR synthetic", False

        events = iter_events(source(), multiline="auto")
        self.assertEqual(next(events).line_number, 1)
        self.assertEqual(consumed, [0, 1])
        events.close()

    def test_invalid_modes_and_combinations(self) -> None:
        factories: list[Callable[[], LogAnalyzer]] = [
            lambda: LogAnalyzer(multiline="bad"),
            lambda: LogAnalyzer(multiline="auto", format="json"),
            lambda: LogAnalyzer(max_event_lines=0),
            lambda: LogAnalyzer(max_event_chars=16777217),
        ]
        for factory in factories:
            with self.subTest(factory=factory), self.assertRaises(ValueError):
                factory()
