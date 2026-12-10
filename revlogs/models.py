"""Modelos compartidos entre descubrimiento, análisis y presentación."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path

REPORT_MARKER = "<!-- revlogs:report v1 -->"
JSON_REPORT_PREFIX = '{"report_kind":"revlogs","schema_version":1,"metadata":'
CSV_REPORT_PREFIX = "revlogs_report,schema_version,record_type,"


class Severity(str, Enum):
    ERROR = "ERROR"
    WARNING = "WARNING"


@dataclass(frozen=True)
class Evidence:
    line_number: int
    text: str
    occurrences: int
    end_line_number: int | None = None
    timestamp: str | None = None
    rule_ids: tuple[str, ...] = ()


@dataclass
class CategoryResult:
    occurrences: int = 0
    matching_lines: int = 0
    evidence: list[Evidence] = field(default_factory=list)
    events: int = 0


@dataclass
class FileResult:
    path: Path
    lines_read: int = 0
    fallback_lines: int = 0
    complete: bool = False
    structured_lines: int = 0
    text_lines: int = 0
    parse_errors: int = 0
    decode_issues: int = 0
    encoding: str = "auto"
    compression: str = "none"
    categories: dict[Severity, CategoryResult] = field(
        default_factory=lambda: {severity: CategoryResult() for severity in Severity}
    )

    events_read: int = 0
    events_selected: int = 0
    events_filtered: int = 0
    events_undated: int = 0
    events_invalid_time: int = 0
    filter_errors: int = 0
    inferred_errors: int = 0


@dataclass(frozen=True)
class Issue:
    path: Path
    message: str
    blocking: bool = True
    code: str = "io_error"


@dataclass
class DiscoveryStats:
    directories: int = 0
    skipped: int = 0


@dataclass(frozen=True)
class GroupExample:
    path: Path
    line_number: int
    end_line_number: int
    text: str
    rule_ids: tuple[str, ...] = ()


@dataclass
class EventGroup:
    group_id: str
    severity: Severity
    pattern: str
    events: int = 0
    occurrences: int = 0
    first_seen: datetime | None = None
    last_seen: datetime | None = None
    examples: list[GroupExample] = field(default_factory=list)
    rule_ids: list[str] = field(default_factory=list)


@dataclass
class RuleResult:
    id: str
    description: str
    severity: Severity
    source: str
    enabled: bool = True
    events: int = 0
    occurrences: int = 0


@dataclass
class ScanResult:
    started_at: datetime
    finished_at: datetime | None = None
    files: list[FileResult] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    strict: bool = False
    bytes_read: int = 0
    issues_omitted: int = 0
    omitted_blocking: bool = False
    details_limited: bool = False
    analysis: dict[str, object] = field(default_factory=dict)
    groups: list[EventGroup] = field(default_factory=list)
    ungrouped_events: int = 0
    rule_stats: dict[str, RuleResult] = field(default_factory=dict)

    def add_issue(self, issue: Issue, maximum: int = 1000) -> None:
        if len(self.issues) < maximum:
            self.issues.append(issue)
        else:
            self.issues_omitted += 1
            self.omitted_blocking |= issue.blocking

    @property
    def operational_failed(self) -> bool:
        return (
            not self.files
            or self.omitted_blocking
            or (self.strict and self.issues_omitted > 0)
            or any(i.blocking or self.strict for i in self.issues)
        )

    def total(self, severity: Severity) -> int:
        return sum(item.categories[severity].occurrences for item in self.files)
