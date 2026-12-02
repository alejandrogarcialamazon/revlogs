"""Agrupación de líneas en eventos con límites explícitos y sin leer archivos enteros."""

import re
from collections.abc import Generator, Iterable
from dataclasses import dataclass

from .limits import ResourceLimitError

_START = re.compile(
    r"^\s*(?:[0-9]{4}-[0-9]{2}-[0-9]{2}[T ]|<[0-9]{1,3}>|\{|\[?(?:ERROR|CRITICAL|FATAL|WARN(?:ING)?|INFO|DEBUG|TRACE)\b)",
    re.I,
)
_EXCEPTION = re.compile(
    r"^(?:[A-Za-z_$][\w.$]{0,180})?(?:Error|Exception|Failure)(?::|$)"
)
_LEVEL = re.compile(r"\b(?:ERROR|CRITICAL|FATAL|WARN(?:ING)?)\b", re.I)


@dataclass(frozen=True)
class Event:
    line_number: int
    end_line_number: int
    text: str
    head: str
    traceback: bool = False


def is_trace(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith(
        (
            "Traceback (most recent call last):",
            "Exception in thread ",
            "Caused by:",
            "Suppressed:",
        )
    ) or bool(_EXCEPTION.match(stripped))


def iter_events(
    lines: Iterable[tuple[int, str, bool]],
    *,
    multiline: str = "none",
    max_lines: int = 200,
    max_chars: int = 1024 * 1024,
) -> Generator[Event, None, None]:
    """auto adjunta continuaciones Python/Java; JSONL permanece por línea."""
    if multiline not in {"none", "auto"} or max_lines < 1 or max_chars < 1:
        raise ValueError("Modo o límites de eventos inválidos")
    buffer: list[str] = []
    first = last = chars = 0
    trace = False
    for number, text, _ in lines:
        if multiline == "none":
            yield Event(number, number, text, text)
            continue
        stripped = text.strip()
        json_head = bool(buffer and buffer[0].lstrip().startswith("{"))
        trace_header = stripped.startswith(
            ("Traceback (most recent call last):", "Exception in thread ")
        )
        continuation = (
            bool(buffer)
            and not json_head
            and not _START.match(text)
            and (
                text.startswith((" ", "\t"))
                or is_trace(text)
                or stripped.startswith(
                    (
                        "During handling of the above exception",
                        "The above exception was the direct cause",
                        "... ",
                    )
                )
                or (not stripped and trace)
            )
        )
        if trace_header and buffer and not trace and not _LEVEL.search(buffer[0]):
            continuation = False
        if buffer and not continuation:
            yield Event(first, last, "\n".join(buffer), buffer[0], trace)
            buffer = []
            chars = 0
            trace = False
        if not buffer:
            first = number
        added = len(text) + int(bool(buffer))
        if len(buffer) + 1 > max_lines or chars + added > max_chars:
            raise ResourceLimitError(
                "Evento multilínea supera límite de líneas o caracteres"
            )
        buffer.append(text)
        last = number
        chars += added
        trace |= is_trace(text)
    if buffer:
        yield Event(first, last, "\n".join(buffer), buffer[0], trace)
