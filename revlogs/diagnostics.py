"""Vista de opciones efectivas con valores sensibles omitidos por construcción."""

import argparse

from .reader import DEFAULT_PATHS

_VISIBLE_STRINGS = {
    "multiline",
    "undated",
    "timezone",
    "since",
    "until",
    "report_format",
    "format",
    "numeric_levels",
    "compression",
    "encoding",
    "decode_errors",
    "fail_on",
}
_CONTROL = {"check_config", "show_config", "state_action"}


def effective_configuration(args: argparse.Namespace) -> dict[str, object]:
    result: dict[str, object] = {}
    for name, value in sorted(vars(args).items()):
        if name in _CONTROL:
            continue
        if name == "level_field" and not value:
            value = ["level", "severity", "log.level"]
        if name == "timestamp_field" and not value:
            value = ["timestamp", "@timestamp", "time", "ts"]
        if name == "paths":
            result[name] = {
                "count": len(value or DEFAULT_PATHS),
                "values": "[REDACTED]",
            }
        elif value is None or isinstance(value, (bool, int, float)):
            result[name] = value
        elif isinstance(value, list):
            result[name] = {"count": len(value), "values": "[REDACTED]"}
        elif name in _VISIBLE_STRINGS:
            result[name] = value
        else:
            result[name] = "[REDACTED]"
    return result
