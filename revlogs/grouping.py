"""Agrupación conservadora y acotada de eventos; no diagnostica causas."""

import hashlib
import re
from datetime import datetime
from pathlib import Path

from .events import Event
from .models import EventGroup, GroupExample, ScanResult, Severity
from .redaction import Redactor

_DATE = re.compile(
    r"\b[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[T ][0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.,][0-9]{1,6})?(?:Z|[+-][0-9]{2}:?[0-9]{2})?)?"
)
_UUID = re.compile(r"\b[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\b")
_HEX = re.compile(r"\b0x[0-9a-fA-F]{1,64}\b|\b[0-9a-fA-F]{16,64}\b")
_ID = re.compile(
    r'(?i)(\b(?:request|trace|span|session|transaction|correlation|job)[_-]?id\s*[=:]\s*)[^\s,;"\'}]{1,256}'
)
_NUMBER = re.compile(r"\b[0-9]{6,64}\b")
_SPACE = re.compile(r"\s+")


def normalize(text: str) -> str:
    text = _DATE.sub("<timestamp>", text)
    text = _UUID.sub("<uuid>", text)
    text = _HEX.sub("<hex>", text)
    text = _ID.sub(lambda match: match[1] + "<id>", text)
    text = _NUMBER.sub("<number>", text)
    return _SPACE.sub(" ", text).strip()


class GroupCollector:
    def __init__(
        self,
        result: ScanResult,
        *,
        maximum: int = 1000,
        examples: int = 3,
        excerpt_chars: int = 1000,
    ) -> None:
        if not 1 <= maximum <= 10000 or not 0 <= examples <= 10:
            raise ValueError("Grupos: máximo 1–10000; ejemplos por grupo 0–10")
        self.result = result
        self.maximum = maximum
        self.examples = examples
        self.excerpt_chars = min(excerpt_chars, 4096)
        self.index = {group.group_id: group for group in result.groups}

    def add(
        self,
        path: Path,
        event: Event,
        counts: dict[Severity, int],
        timestamp: datetime | None,
        redactor: Redactor,
        message: str | None = None,
        rule_ids: dict[Severity, tuple[str, ...]] | None = None,
    ) -> None:
        if not any(counts.values()):
            return
        normalized = normalize(
            redactor.apply(message if message is not None else event.text)
        )
        for severity, occurrences in counts.items():
            if not occurrences:
                continue
            group_id = hashlib.sha256(
                (severity.value + "\0" + normalized).encode(
                    "utf-8", errors="surrogatepass"
                )
            ).hexdigest()
            group = self.index.get(group_id)
            if group is None:
                if len(self.index) >= self.maximum:
                    self.result.ungrouped_events += 1
                    continue
                group = EventGroup(
                    group_id,
                    severity,
                    normalized[:512]
                    + (" … [truncado]" if len(normalized) > 512 else ""),
                )
                self.index[group_id] = group
                self.result.groups.append(group)
            identifiers = rule_ids.get(severity, ()) if rule_ids is not None else ()
            group.rule_ids = sorted(set(group.rule_ids).union(identifiers))
            group.events += 1
            group.occurrences += occurrences
            if timestamp is not None:
                group.first_seen = (
                    min(group.first_seen, timestamp) if group.first_seen else timestamp
                )
                group.last_seen = (
                    max(group.last_seen, timestamp) if group.last_seen else timestamp
                )
            if len(group.examples) < self.examples:
                text = redactor.apply(event.text)
                excerpt = text[: self.excerpt_chars]
                if len(text) > self.excerpt_chars:
                    excerpt += " … [truncado]"
                group.examples.append(
                    GroupExample(
                        path,
                        event.line_number,
                        event.end_line_number,
                        excerpt,
                        identifiers,
                    )
                )


def ranked_groups(result: ScanResult) -> list[EventGroup]:
    return sorted(
        result.groups,
        key=lambda group: (-group.events, -group.occurrences, group.group_id),
    )
