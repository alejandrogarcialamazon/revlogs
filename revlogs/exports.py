"""Exportadores de esquema v1; conteos separados de muestras e incidencias."""

import csv
import io
import json
from collections.abc import Iterator
from dataclasses import asdict

from .grouping import ranked_groups
from .models import (
    JSON_REPORT_PREFIX,
    EventGroup,
    FileResult,
    ScanResult,
    Severity,
)
from .reports import MarkdownRenderer, ReportRenderer


def summary(result: ScanResult) -> dict[str, int | bool]:
    return {
        "files": len(result.files),
        "lines_read": sum(f.lines_read for f in result.files),
        "inferred_errors": sum(f.inferred_errors for f in result.files),
        "events_read": sum(f.events_read for f in result.files),
        "events_selected": sum(f.events_selected for f in result.files),
        "events_filtered": sum(f.events_filtered for f in result.files),
        "events_undated": sum(f.events_undated for f in result.files),
        "events_invalid_time": sum(f.events_invalid_time for f in result.files),
        "error_events": sum(f.categories[Severity.ERROR].events for f in result.files),
        "warning_events": sum(
            f.categories[Severity.WARNING].events for f in result.files
        ),
        "rules": len(result.rule_stats),
        "matched_rules": sum(rule.events > 0 for rule in result.rule_stats.values()),
        "groups": len(result.groups),
        "ungrouped_events": result.ungrouped_events,
        "errors": result.total(Severity.ERROR),
        "warnings": result.total(Severity.WARNING),
        "bytes_read": result.bytes_read,
        "operational_failed": result.operational_failed,
        "strict": result.strict,
        "issues": len(result.issues),
        "issues_omitted": result.issues_omitted,
        "omitted_blocking": result.omitted_blocking,
        "details_limited": result.details_limited,
    }


def file_record(file: FileResult) -> dict[str, object]:
    return {
        "path": str(file.path),
        "lines_read": file.lines_read,
        "complete": file.complete,
        "inferred_errors": file.inferred_errors,
        "events_read": file.events_read,
        "events_selected": file.events_selected,
        "events_filtered": file.events_filtered,
        "events_undated": file.events_undated,
        "events_invalid_time": file.events_invalid_time,
        "filter_errors": file.filter_errors,
        "fallback_lines": file.fallback_lines,
        "structured_lines": file.structured_lines,
        "text_lines": file.text_lines,
        "parse_errors": file.parse_errors,
        "decode_issues": file.decode_issues,
        "encoding": file.encoding,
        "compression": file.compression,
        "categories": {
            severity.value: {
                "occurrences": category.occurrences,
                "events": category.events,
                "matching_lines": category.matching_lines,
                "omitted_lines": category.matching_lines - len(category.evidence),
                "evidence": [asdict(evidence) for evidence in category.evidence],
            }
            for severity, category in file.categories.items()
        },
    }


def group_record(group: EventGroup) -> dict[str, object]:
    return {
        "group_id": group.group_id,
        "severity": group.severity.value,
        "pattern": group.pattern,
        "rule_ids": group.rule_ids,
        "events": group.events,
        "occurrences": group.occurrences,
        "first_seen": group.first_seen.isoformat() if group.first_seen else None,
        "last_seen": group.last_seen.isoformat() if group.last_seen else None,
        "examples": [
            {
                "path": str(example.path),
                "line_number": example.line_number,
                "end_line_number": example.end_line_number,
                "text": example.text,
                "rule_ids": example.rule_ids,
            }
            for example in group.examples
        ],
    }


class JsonRenderer:
    def render(self, result: ScanResult) -> Iterator[str]:
        encoder = json.JSONEncoder(ensure_ascii=True, allow_nan=False)
        yield JSON_REPORT_PREFIX
        header = {
            "started_at": result.started_at.isoformat(),
            "finished_at": result.finished_at.isoformat()
            if result.finished_at
            else None,
            "summary": summary(result),
            "analysis": result.analysis,
        }
        yield from encoder.iterencode(header)
        # La cabecera anterior se integra como objeto metadata para mantener streaming.
        yield ',"files":['
        for index, file in enumerate(result.files):
            if index:
                yield ","
            yield from encoder.iterencode(file_record(file))
        yield '],"issues":['
        for index, issue in enumerate(result.issues):
            if index:
                yield ","
            yield from encoder.iterencode(
                {
                    "path": str(issue.path),
                    "message": issue.message,
                    "code": issue.code,
                    "blocking": issue.blocking,
                }
            )
        yield '],"groups":['
        for index, group in enumerate(ranked_groups(result)):
            if index:
                yield ","
            yield from encoder.iterencode(group_record(group))
        yield '],"rules":['
        for index, rule in enumerate(result.rule_stats.values()):
            if index:
                yield ","
            yield from encoder.iterencode(asdict(rule))
        yield "]}\n"


CSV_FIELDS = (
    "revlogs_report",
    "schema_version",
    "record_type",
    "path",
    "severity",
    "occurrences",
    "matching_lines",
    "omitted_lines",
    "line_number",
    "text",
    "metric",
    "value",
    "code",
    "blocking",
    "complete",
    "encoding",
    "compression",
    "lines_read",
    "events",
    "end_line_number",
    "timestamp",
    "group_id",
    "first_seen",
    "last_seen",
    "rule_ids",
    "rule_id",
    "description",
    "source",
    "enabled",
)


def _cell(value: object) -> object:
    if not isinstance(value, str):
        return value
    text = "".join(
        char if char.isprintable() or char in "\t\r\n" else f"\\u{ord(char):04x}"
        for char in value
    )
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def csv_records(result: ScanResult) -> Iterator[dict[str, object]]:
    for key, value in summary(result).items():
        yield {"record_type": "summary", "metric": key, "value": value}
    yield {
        "record_type": "metadata",
        "metric": "started_at",
        "value": result.started_at.isoformat(),
    }
    yield {
        "record_type": "metadata",
        "metric": "finished_at",
        "value": result.finished_at.isoformat() if result.finished_at else "",
    }
    for key, analysis_value in result.analysis.items():
        yield {
            "record_type": "metadata",
            "metric": "analysis." + key,
            "value": json.dumps(analysis_value, ensure_ascii=True, sort_keys=True),
        }
    for file in result.files:
        yield {
            "record_type": "file",
            "path": str(file.path),
            "complete": file.complete,
            "encoding": file.encoding,
            "compression": file.compression,
            "lines_read": file.lines_read,
            "events": file.events_read,
        }
        for severity, category in file.categories.items():
            yield {
                "record_type": "category",
                "path": str(file.path),
                "severity": severity.value,
                "occurrences": category.occurrences,
                "events": category.events,
                "matching_lines": category.matching_lines,
                "omitted_lines": category.matching_lines - len(category.evidence),
            }
            for evidence in category.evidence:
                yield {
                    "record_type": "evidence",
                    "path": str(file.path),
                    "severity": severity.value,
                    "line_number": evidence.line_number,
                    "end_line_number": evidence.end_line_number or evidence.line_number,
                    "timestamp": evidence.timestamp or "",
                    "rule_ids": json.dumps(evidence.rule_ids),
                    "occurrences": evidence.occurrences,
                    "text": evidence.text,
                }
    for group in ranked_groups(result):
        yield {
            "record_type": "group",
            "rule_ids": json.dumps(group.rule_ids),
            "group_id": group.group_id,
            "severity": group.severity.value,
            "text": group.pattern,
            "events": group.events,
            "occurrences": group.occurrences,
            "first_seen": group.first_seen.isoformat() if group.first_seen else "",
            "last_seen": group.last_seen.isoformat() if group.last_seen else "",
        }
        for example in group.examples:
            yield {
                "record_type": "group_example",
                "rule_ids": json.dumps(example.rule_ids),
                "group_id": group.group_id,
                "severity": group.severity.value,
                "path": str(example.path),
                "line_number": example.line_number,
                "end_line_number": example.end_line_number,
                "text": example.text,
            }
    for rule in result.rule_stats.values():
        yield {
            "record_type": "rule",
            "rule_id": rule.id,
            "description": rule.description,
            "severity": rule.severity.value,
            "source": rule.source,
            "enabled": rule.enabled,
            "events": rule.events,
            "occurrences": rule.occurrences,
        }
    for issue in result.issues:
        yield {
            "record_type": "issue",
            "path": str(issue.path),
            "text": issue.message,
            "code": issue.code,
            "blocking": issue.blocking,
        }


class CsvRenderer:
    def render(self, result: ScanResult) -> Iterator[str]:
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=CSV_FIELDS, lineterminator="\r\n")
        writer.writeheader()
        yield buffer.getvalue()
        buffer.seek(0)
        buffer.truncate(0)
        for record in csv_records(result):
            writer.writerow(
                {
                    "revlogs_report": "revlogs",
                    "schema_version": 1,
                    **{key: _cell(value) for key, value in record.items()},
                }
            )
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate(0)


RENDERERS: dict[str, type[ReportRenderer]] = {
    "markdown": MarkdownRenderer,
    "json": JsonRenderer,
    "csv": CsvRenderer,
}
