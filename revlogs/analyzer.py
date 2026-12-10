"""Reglas de búsqueda configurables y acumulación acotada de evidencias."""

import codecs
import hashlib
import json
import logging
from collections.abc import Iterator, Sequence
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path

from .events import Event, iter_events
from .grouping import GroupCollector
from .incremental import Checkpoints
from .input_formats import InputFormatError, ReadOptions
from .limits import ResourceLimitError, ScanBudget, ScanLimits
from .matching import (
    DEFAULT_ERROR_PATTERNS as DEFAULT_ERROR_PATTERNS,
)
from .matching import (
    DEFAULT_WARNING_PATTERNS as DEFAULT_WARNING_PATTERNS,
)
from .matching import (
    Counter,
    PatternMatcher,
    SearchError,
)
from .models import DiscoveryStats, Evidence, FileResult, Issue, ScanResult, Severity
from .parsers import LogParser, ParseError
from .reader import discover_sources, read_lines
from .redaction import Redactor
from .rule_matching import RuleCounter, RuleHit, RuleMatcher
from .rules import RuleSpec, resolve_rules
from .safe_io import LogSource
from .time_filter import DEFAULT_TIMESTAMP_FIELDS, TimeFilter

LOGGER = logging.getLogger(__name__)


class LogAnalyzer:
    """Cuenta coincidencias no superpuestas de cada categoría, sin distinguir caso.

    Una línea puede pertenecer a ambas categorías. Alternativas repetidas en
    una misma categoría no duplican una coincidencia en la misma posición.
    """

    def __init__(
        self,
        *,
        error_patterns: Sequence[str] | None = None,
        warning_patterns: Sequence[str] | None = None,
        max_details: int = 50,
        max_excerpt_chars: int = 1000,
        limits: ScanLimits | None = None,
        error_literals: Sequence[str] = (),
        warning_literals: Sequence[str] = (),
        regex_timeout: float = 0.5,
        regex_memory_mib: int = 256,
        format: str = "text",
        level_fields: Sequence[str] = ("level", "severity", "log.level"),
        numeric_levels: str = "python",
        read_options: ReadOptions | None = None,
        redact: bool = False,
        redact_literals: Sequence[str] = (),
        checkpoints: Checkpoints | None = None,
        multiline: str = "none",
        max_event_lines: int = 200,
        max_event_chars: int = 1024 * 1024,
        since: str | None = None,
        until: str | None = None,
        timezone: str = "UTC",
        undated: str = "error",
        timestamp_fields: Sequence[str] = DEFAULT_TIMESTAMP_FIELDS,
        syslog_year: int | None = None,
        group_similar: bool = False,
        max_groups: int = 1000,
        max_group_examples: int = 3,
        profiles: Sequence[str] = (),
        rules: Sequence[RuleSpec] = (),
        disabled_rules: Sequence[str] = (),
        default_rules: bool = True,
    ) -> None:
        error_patterns = (
            tuple(error_patterns)
            if error_patterns is not None
            else (DEFAULT_ERROR_PATTERNS if default_rules else ())
        )
        warning_patterns = (
            tuple(warning_patterns)
            if warning_patterns is not None
            else (DEFAULT_WARNING_PATTERNS if default_rules else ())
        )
        selected_rules = resolve_rules(profiles, rules)
        rule_mode = bool(selected_rules or disabled_rules or not default_rules)
        if rule_mode and format in {"json", "syslog"}:
            raise ValueError(
                "Reglas y perfiles textuales requieren --format text o auto"
            )
        self.profiles = tuple(dict.fromkeys(profiles))
        self.default_rules = default_rules
        self.disabled_rules = tuple(sorted(set(disabled_rules)))
        self.rule_matcher: RuleMatcher | None = None
        if max_details < 0 or max_excerpt_chars < 1:
            raise ValueError("Límites de evidencias inválidos")
        if (
            multiline not in {"none", "auto"}
            or not 1 <= max_event_lines <= 10000
            or not 1 <= max_event_chars <= 16 * 1024 * 1024
        ):
            raise ValueError(
                "Multilínea: modo inválido, líneas 1–10000 y caracteres 1–16777216"
            )
        if multiline != "none" and (format == "json" or checkpoints is not None):
            raise ValueError("Multilínea no se combina con --format json ni --state")
        if not 1 <= max_groups <= 10000 or not 0 <= max_group_examples <= 10:
            raise ValueError("Grupos: máximo 1–10000; ejemplos 0–10")
        self.multiline = multiline
        self.max_event_lines = max_event_lines
        self.max_event_chars = max_event_chars
        self.time_filter = TimeFilter(
            since=since,
            until=until,
            timezone_name=timezone,
            undated=undated,
            timestamp_fields=tuple(timestamp_fields),
            syslog_year=syslog_year,
        )
        self.group_similar = group_similar
        self.max_groups = max_groups
        self.max_group_examples = max_group_examples
        signature_parts: list[object] = [
            list(error_patterns),
            list(warning_patterns),
            list(error_literals),
            list(warning_literals),
            format,
            list(level_fields),
            numeric_levels,
            repr(read_options or ReadOptions()),
            redact,
            list(redact_literals),
        ]
        # Mantiene los checkpoints 1.2.0 cuando no se activan opciones nuevas.
        if multiline != "none" or self.time_filter.enabled or group_similar:
            signature_parts.append(
                [
                    multiline,
                    max_event_lines,
                    max_event_chars,
                    self.time_filter.metadata(),
                    list(timestamp_fields),
                    group_similar,
                    max_groups,
                    max_group_examples,
                ]
            )
        if rule_mode:
            signature_parts.append(
                {
                    "rules": [asdict(rule) for rule in selected_rules],
                    "disabled": self.disabled_rules,
                    "default_rules": default_rules,
                }
            )
        self.checkpoint_signature = hashlib.sha256(
            json.dumps(signature_parts, sort_keys=True).encode()
        ).hexdigest()
        self.redactor = Redactor(redact, redact_literals)
        self.checkpoints = checkpoints
        self.parser = LogParser(format, level_fields, numeric_levels)
        self.read_options = read_options or ReadOptions()
        self.matcher: PatternMatcher | RuleMatcher
        if rule_mode:
            self.rule_matcher = RuleMatcher(
                error_patterns,
                warning_patterns,
                error_literals=error_literals,
                warning_literals=warning_literals,
                rules=selected_rules,
                disabled=self.disabled_rules,
                timeout=regex_timeout,
                memory_mib=regex_memory_mib,
            )
            self.matcher = self.rule_matcher
        else:
            self.matcher = PatternMatcher(
                error_patterns,
                warning_patterns,
                error_literals=error_literals,
                warning_literals=warning_literals,
                timeout=regex_timeout,
                memory_mib=regex_memory_mib,
            )
        self.max_details = max_details
        self.max_excerpt_chars = max_excerpt_chars
        self.limits = limits or ScanLimits()

    def rule_catalogue(self) -> list[dict[str, object]]:
        return (
            [
                {
                    "id": rule.id,
                    "severity": rule.severity.value,
                    "source": rule.source,
                    "enabled": rule.enabled,
                }
                for rule in self.rule_matcher.catalogue
            ]
            if self.rule_matcher
            else []
        )

    def _prepare_rule_stats(self, result: ScanResult) -> None:
        if self.rule_matcher is not None and not result.rule_stats:
            result.rule_stats = {
                rule.id: replace(
                    rule, description=self.redactor.apply(rule.description)
                )
                for rule in self.rule_matcher.catalogue
            }

    def _analyze_event(
        self,
        event: Event,
        file: FileResult,
        result: ScanResult,
        budget: ScanBudget,
        counter: Counter,
        grouper: GroupCollector | None,
    ) -> None:
        self._prepare_rule_stats(result)
        if isinstance(counter, RuleCounter):
            counter.reset()
        file.events_read += 1
        text = event.text
        if self.multiline != "none" and self.parser.mode_for(event.head) != "text":
            text = event.head
        try:
            parsed = self.parser.parse(text, counter)
        except ParseError as exc:
            file.parse_errors += 1
            result.add_issue(
                Issue(
                    file.path, f"Línea {event.line_number}: {exc}", code="parse_error"
                ),
                self.limits.max_issues,
            )
            return
        hits = list(counter.last_hits) if isinstance(counter, RuleCounter) else []
        if self.rule_matcher is not None and parsed.format != "text":
            hits = [
                RuleHit("revlogs.structured_" + severity.value.lower(), count)
                for severity, count in parsed.counts.items()
                if count
            ]
        inferred = False
        if (
            self.multiline != "none"
            and parsed.format == "text"
            and event.traceback
            and not parsed.counts.get(Severity.ERROR)
        ):
            parsed = replace(parsed, counts={**parsed.counts, Severity.ERROR: 1})
            inferred = True
            if self.rule_matcher is not None:
                hits.append(RuleHit("revlogs.traceback", 1))
        extent = event.end_line_number - event.line_number + 1
        file.structured_lines += extent * int(parsed.format != "text")
        file.text_lines += extent * int(parsed.format == "text")
        timestamp = None
        if self.time_filter.enabled or self.group_similar:
            try:
                timestamp = self.time_filter.extract(event.head, parsed)
            except ValueError as exc:
                file.events_invalid_time += 1
                result.add_issue(
                    Issue(
                        file.path,
                        f"Línea {event.line_number}: {exc}",
                        blocking=self.time_filter.enabled,
                        code="timestamp_error",
                    ),
                    self.limits.max_issues,
                )
                if self.time_filter.enabled:
                    file.filter_errors += 1
                    file.events_filtered += 1
                    return
            else:
                file.events_undated += int(timestamp is None)
            try:
                accepted = self.time_filter.accepts(timestamp)
            except ValueError as exc:
                file.filter_errors += 1
                file.events_filtered += 1
                result.add_issue(
                    Issue(
                        file.path,
                        f"Línea {event.line_number}: {exc}",
                        code="undated_event",
                    ),
                    self.limits.max_issues,
                )
                return
            if not accepted:
                file.events_filtered += 1
                return
        rule_ids: dict[Severity, tuple[str, ...]] = {
            severity: tuple(
                sorted(
                    hit.id
                    for hit in hits
                    if result.rule_stats[hit.id].severity == severity
                )
            )
            for severity in Severity
        }
        for hit in hits:
            stat = result.rule_stats[hit.id]
            stat.events += 1
            stat.occurrences += hit.occurrences
        file.events_selected += 1
        file.inferred_errors += int(inferred)
        for severity, count in parsed.counts.items():
            if not count:
                continue
            category = file.categories[severity]
            category.occurrences += count
            category.events += 1
            category.matching_lines += 1
            if len(category.evidence) < self.max_details:
                if budget.details >= self.limits.max_total_details:
                    result.details_limited = True
                    continue
                safe_line = self.redactor.apply(event.text)
                excerpt = safe_line[: self.max_excerpt_chars]
                if len(safe_line) > self.max_excerpt_chars:
                    excerpt += " … [truncado]"
                category.evidence.append(
                    Evidence(
                        event.line_number,
                        excerpt,
                        count,
                        event.end_line_number,
                        timestamp.isoformat() if timestamp else None,
                        rule_ids[severity],
                    )
                )
                budget.details += 1
        if grouper is not None:
            message = (
                parsed.record.get("message") if parsed.record is not None else None
            )
            grouper.add(
                file.path,
                event,
                parsed.counts,
                timestamp,
                self.redactor,
                message=message if isinstance(message, str) else None,
                rule_ids=rule_ids,
            )

    def analyze_file(
        self,
        path: Path,
        result: ScanResult,
        *,
        source: LogSource | None = None,
        budget: ScanBudget | None = None,
        counter: Counter | None = None,
        grouper: GroupCollector | None = None,
    ) -> FileResult:
        if grouper is None and self.group_similar:
            grouper = GroupCollector(
                result,
                maximum=self.max_groups,
                examples=self.max_group_examples,
                excerpt_chars=self.max_excerpt_chars,
            )
        if counter is None:
            with self.matcher.session() as active_counter:
                return self.analyze_file(
                    path,
                    result,
                    source=source,
                    budget=budget,
                    counter=active_counter,
                    grouper=grouper,
                )
        file_result = FileResult(path)
        file_result.compression = (
            source.compression if source is not None else self.read_options.compression
        )
        file_result.encoding = self.read_options.encoding

        def on_encoding(name: str) -> None:
            file_result.encoding = name

        def on_decode_issue(number: int) -> None:
            file_result.decode_issues += 1
            result.add_issue(
                Issue(
                    path,
                    f"Línea {number}: decodificación con {self.read_options.errors}",
                    blocking=False,
                    code="decode_loss",
                ),
                self.limits.max_issues,
            )

        def consume_raw(data: bytes) -> None:
            assert self.checkpoints is not None and source is not None
            self.checkpoints.consume(source, data)

        budget = budget if budget is not None else ScanBudget(self.limits)
        offset, start_line = 0, 0
        try:
            if self.checkpoints is not None and source is not None:
                if self.read_options.encoding != "auto" and codecs.lookup(
                    self.read_options.encoding
                ).name not in {"utf-8", "iso8859-1", "ascii"}:
                    raise ValueError("Incremental admite UTF-8, latin-1 y ASCII")
                prefix = source.stream.read(4)
                source.stream.seek(0)
                if prefix.startswith((b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")):
                    raise ValueError("Incremental no admite UTF-16/32")
                offset, start_line = self.checkpoints.start(source, budget=budget)

            def physical_lines() -> Iterator[tuple[int, str, bool]]:
                for number, line, fallback in read_lines(
                    source if source is not None else path,
                    budget=budget,
                    offset=offset,
                    start_line=start_line,
                    complete_lines_only=self.checkpoints is not None,
                    on_raw_line=consume_raw
                    if self.checkpoints is not None and source is not None
                    else None,
                    options=self.read_options,
                    on_decode_issue=on_decode_issue,
                    on_encoding=on_encoding,
                ):
                    file_result.lines_read += 1
                    file_result.fallback_lines += int(fallback)
                    yield number, line, fallback

            for event in iter_events(
                physical_lines(),
                multiline=self.multiline,
                max_lines=self.max_event_lines,
                max_chars=self.max_event_chars,
            ):
                self._analyze_event(
                    event, file_result, result, budget, counter, grouper
                )
            file_result.complete = (
                file_result.parse_errors == 0 and file_result.filter_errors == 0
            )
            if (
                file_result.complete
                and self.checkpoints is not None
                and source is not None
            ):
                self.checkpoints.record(
                    source, start_line + file_result.lines_read, budget=budget
                )
        except OSError as exc:
            file_result.complete = False
            limited = isinstance(exc, ResourceLimitError)
            if isinstance(exc, ResourceLimitError) and exc.stop_scan:
                budget.stopped = True
            if isinstance(exc, SearchError):
                budget.stopped = True
            issue = Issue(
                path,
                str(exc),
                code=exc.code
                if isinstance(exc, (SearchError, InputFormatError))
                else "resource_limit"
                if limited
                else "io_error",
            )
            result.add_issue(issue, self.limits.max_issues)
            LOGGER.warning("Lectura incompleta de %s: %s", path, exc)
        if file_result.fallback_lines:
            LOGGER.warning(
                "%s: %d líneas decodificadas con latin-1",
                path,
                file_result.fallback_lines,
            )
        return file_result

    def scan(
        self,
        paths: Sequence[Path],
        *,
        recursive: bool = False,
        excluded: Sequence[Path] = (),
        include_patterns: Sequence[str] = (),
        exclude_patterns: Sequence[str] = (),
        skip_reports: bool = True,
        optional_paths: bool = False,
        strict: bool = False,
    ) -> ScanResult:
        if self.checkpoints is not None and self.multiline != "none":
            raise ValueError("Multilínea no se combina con --state")
        if self.checkpoints is not None:
            self.checkpoints.bind(self.checkpoint_signature)
        result = ScanResult(started_at=datetime.now().astimezone(), strict=strict)
        self._prepare_rule_stats(result)
        result.analysis = {
            "profiles": list(self.profiles),
            "default_rules": self.default_rules,
            "rule_catalogue": self.rule_catalogue(),
            "multiline": self.multiline,
            "group_similar": self.group_similar,
            "time_filter": self.time_filter.metadata(),
            "time_evaluated": self.time_filter.enabled or self.group_similar,
            "max_event_lines": self.max_event_lines,
            "max_event_chars": self.max_event_chars,
            "max_groups": self.max_groups,
            "max_group_examples": self.max_group_examples,
        }
        grouper = (
            GroupCollector(
                result,
                maximum=self.max_groups,
                examples=self.max_group_examples,
                excerpt_chars=self.max_excerpt_chars,
            )
            if self.group_similar
            else None
        )
        stats = DiscoveryStats()
        budget = ScanBudget(self.limits)

        def on_issue(issue: Issue) -> None:
            if optional_paths and issue.code == "missing_path":
                issue = replace(issue, blocking=False, code="optional_missing")
            result.add_issue(issue, self.limits.max_issues)
            LOGGER.warning("%s: %s", issue.path, issue.message)

        sources = discover_sources(
            paths,
            recursive=recursive,
            on_issue=on_issue,
            excluded=excluded,
            include_patterns=include_patterns,
            exclude_patterns=exclude_patterns,
            skip_reports=skip_reports,
            stats=stats,
            budget=budget,
            read_options=self.read_options,
        )
        with self.matcher.session() as active_counter:
            try:
                for source in sources:
                    LOGGER.info("Analizando %s", source.path)
                    result.files.append(
                        self.analyze_file(
                            source.path,
                            result,
                            source=source,
                            budget=budget,
                            counter=active_counter,
                            grouper=grouper,
                        )
                    )
                    if budget.stopped:
                        break
            finally:
                sources.close()
        if not result.files:
            if stats.skipped:
                code, message = (
                    "empty_selection",
                    "Sin archivos elegibles tras aplicar filtros",
                )
            elif stats.directories:
                code, message = "empty_directory", "Directorio sin archivos analizables"
            else:
                code, message = "no_readable_inputs", "No hay entradas legibles"
            on_issue(Issue(paths[0] if paths else Path("."), message, code=code))
        result.finished_at = datetime.now().astimezone()
        result.bytes_read = budget.bytes_read
        return result
