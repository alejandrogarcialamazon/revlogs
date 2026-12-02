"""Fechas ISO8601, syslog con año explícito y filtros UTC independientes del host."""

import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .parsers import ParsedLine, _field

_ISO = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[T ][0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.,][0-9]{1,6})?(?:Z|[+-][0-9]{2}:?[0-9]{2})?)?"
)
_SYSLOG = re.compile(r"^(?:<[0-9]{1,3}>)(?:[0-9]{1,3} )?")
_TRADITIONAL = re.compile(
    r"^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+([0-9]{1,2}) ([0-9]{2}):([0-9]{2}):([0-9]{2})(?=\s|$)"
)
_MONTHS = {
    name: index
    for index, name in enumerate(
        (
            "Jan",
            "Feb",
            "Mar",
            "Apr",
            "May",
            "Jun",
            "Jul",
            "Aug",
            "Sep",
            "Oct",
            "Nov",
            "Dec",
        ),
        1,
    )
}
DEFAULT_TIMESTAMP_FIELDS = ("timestamp", "@timestamp", "time", "ts")


def _localize(value: datetime, zone: ZoneInfo) -> datetime:
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc)
    a, b = value.replace(tzinfo=zone, fold=0), value.replace(tzinfo=zone, fold=1)
    valid = [
        candidate
        for candidate in (a, b)
        if candidate.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)
        == value
    ]
    if not valid or (len(valid) == 2 and a.utcoffset() != b.utcoffset()):
        raise ValueError("Fecha local ambigua o inexistente; indicar offset UTC")
    return valid[0].astimezone(timezone.utc)


def parse_time(text: str, zone: ZoneInfo) -> datetime:
    if len(text) > 64 or not _ISO.fullmatch(text):
        raise ValueError("Se requiere fecha ISO8601 con segundos, opcionalmente offset")
    try:
        return _localize(
            datetime.fromisoformat(text.replace("Z", "+00:00").replace(",", ".")), zone
        )
    except (ValueError, OverflowError) as exc:
        raise ValueError(
            "Fecha inválida o ambigua; revisar fecha y offset UTC"
        ) from exc


class TimeFilter:
    def __init__(
        self,
        *,
        since: str | None = None,
        until: str | None = None,
        timezone_name: str = "UTC",
        undated: str = "error",
        timestamp_fields: tuple[str, ...] = DEFAULT_TIMESTAMP_FIELDS,
        syslog_year: int | None = None,
    ) -> None:
        try:
            self.zone = ZoneInfo(timezone_name)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("Zona horaria IANA desconocida") from exc
        if undated not in {"include", "exclude", "error"}:
            raise ValueError("Política de eventos sin fecha inválida")
        if (
            not timestamp_fields
            or len(timestamp_fields) > 16
            or any(
                not x or len(x) > 128 or any(not part for part in x.split("."))
                for x in timestamp_fields
            )
        ):
            raise ValueError("Se requieren 1–16 campos de timestamp válidos")
        if syslog_year is not None and (
            type(syslog_year) is not int or not 1 <= syslog_year <= 9999
        ):
            raise ValueError("Año syslog debe ser 1–9999")
        self.since = parse_time(since, self.zone) if since is not None else None
        self.until = parse_time(until, self.zone) if until is not None else None
        if (
            self.since is not None
            and self.until is not None
            and self.since >= self.until
        ):
            raise ValueError("--since debe ser anterior a --until")
        self.undated = undated
        self.timestamp_fields = timestamp_fields
        self.syslog_year = syslog_year

    @property
    def enabled(self) -> bool:
        return self.since is not None or self.until is not None

    def extract(self, head: str, parsed: ParsedLine) -> datetime | None:
        if parsed.record is not None:
            dates = []
            for name in self.timestamp_fields:
                present, value = _field(parsed.record, name)
                if present:
                    if not isinstance(value, str):
                        raise ValueError("Timestamp JSON requiere una cadena ISO8601")
                    dates.append(parse_time(value, self.zone))
            if not dates:
                return None
            if any(value != dates[0] for value in dates):
                raise ValueError("Campos de timestamp contradictorios")
            return dates[0]
        text = _SYSLOG.sub("", head.lstrip(), count=1)
        match = _ISO.match(text)
        if match is not None:
            # Una fecha candidata inválida no se rebaja silenciosamente a fecha sin hora.
            candidate = text.split(maxsplit=1)[0]
            if (
                len(text) > 10
                and text[10] == " "
                and len(text) > 11
                and text[11].isdigit()
            ):
                parts = text.split(maxsplit=2)
                candidate = parts[0] + " " + parts[1]
            return parse_time(candidate, self.zone)
        traditional = _TRADITIONAL.match(text)
        if traditional is not None and self.syslog_year is not None:
            try:
                value = datetime(
                    self.syslog_year,
                    _MONTHS[traditional[1]],
                    int(traditional[2]),
                    int(traditional[3]),
                    int(traditional[4]),
                    int(traditional[5]),
                )
                return _localize(value, self.zone)
            except (ValueError, OverflowError) as exc:
                raise ValueError("Fecha syslog inválida o ambigua") from exc
        return None

    def accepts(self, timestamp: datetime | None) -> bool:
        if not self.enabled:
            return True
        if timestamp is None:
            if self.undated == "error":
                raise ValueError(
                    "Evento sin fecha; use --undated include o exclude explícitamente"
                )
            return self.undated == "include"
        return (self.since is None or timestamp >= self.since) and (
            self.until is None or timestamp < self.until
        )

    def metadata(self) -> dict[str, object]:
        return {
            "since": self.since.isoformat() if self.since else None,
            "until": self.until.isoformat() if self.until else None,
            "timezone": self.zone.key,
            "undated": self.undated,
            "syslog_year": self.syslog_year,
        }
