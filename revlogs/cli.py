"""Interfaz de línea de comandos y códigos de salida para automatización."""

import argparse
import codecs
import json
import logging
import os
import re
import sys
from collections.abc import Sequence
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path

from . import __version__
from .analyzer import (
    DEFAULT_ERROR_PATTERNS,
    DEFAULT_WARNING_PATTERNS,
    LogAnalyzer,
)
from .configuration import load_config
from .diagnostics import effective_configuration
from .exports import RENDERERS
from .incremental import Checkpoints
from .input_formats import ReadOptions
from .limits import ScanLimits
from .models import Severity
from .reader import DEFAULT_PATHS
from .reports import console_summary, write_report

LOGGER = logging.getLogger(__name__)


def _nonnegative(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("Debe ser mayor o igual a cero")
    return number


def _positive(value: str) -> int:
    number = _nonnegative(value)
    if number == 0:
        raise argparse.ArgumentTypeError("Debe ser mayor que cero")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Analiza logs de texto/JSONL/syslog y genera reportes Markdown/JSON/CSV."
    )
    parser.add_argument("--version", action="version", version=f"revlogs {__version__}")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--check-config",
        action="store_true",
        help="Valida opciones sin leer logs ni escribir reportes",
    )
    modes.add_argument(
        "--show-config",
        action="store_true",
        help="Muestra configuración efectiva con valores sensibles ocultos",
    )
    modes.add_argument(
        "--state-action",
        choices=("show", "reset", "prune"),
        help="Administra --state sin analizar logs",
    )
    parser.add_argument(
        "--redact", action=argparse.BooleanOptionalAction, default=False
    )
    parser.add_argument("--redact-literal", action="append", default=[])
    parser.add_argument("--state", type=Path, help="Checkpoint incremental privado")
    parser.add_argument("--multiline", choices=("none", "auto"), default="none")
    parser.add_argument("--max-event-lines", type=_positive, default=200)
    parser.add_argument("--max-event-chars", type=_positive, default=1024 * 1024)
    parser.add_argument("--since", help="Inicio ISO8601 inclusivo")
    parser.add_argument("--until", help="Fin ISO8601 exclusivo")
    parser.add_argument(
        "--timezone", default="UTC", help="Zona IANA para fechas sin offset"
    )
    parser.add_argument(
        "--undated", choices=("include", "exclude", "error"), default="error"
    )
    parser.add_argument("--timestamp-field", action="append", default=None)
    parser.add_argument("--syslog-year", type=_positive)
    parser.add_argument(
        "--group-similar", action=argparse.BooleanOptionalAction, default=False
    )
    parser.add_argument("--max-groups", type=_positive, default=1000)
    parser.add_argument("--max-group-examples", type=_nonnegative, default=3)
    parser.add_argument("--config", type=Path, help="Archivo TOML explícito")
    parser.add_argument(
        "--profile",
        dest="profiles",
        action="append",
        choices=("nginx", "ssh", "python"),
        default=[],
    )
    parser.add_argument(
        "--disable-rule",
        dest="disabled_rules",
        action="append",
        default=[],
        metavar="ID",
    )
    parser.add_argument(
        "--default-rules", action=argparse.BooleanOptionalAction, default=True
    )
    parser.add_argument(
        "--report-format", choices=("markdown", "json", "csv"), default="markdown"
    )
    parser.add_argument("--json-output", type=Path)
    parser.add_argument("--csv-output", type=Path)
    parser.add_argument(
        "paths",
        nargs="*",
        type=Path,
        help="Archivos/directorios; por defecto se usan rutas típicas de Linux",
    )
    parser.add_argument(
        "-r", "--recursive", action=argparse.BooleanOptionalAction, default=False
    )
    parser.add_argument(
        "--strict",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Tratar avisos operativos como errores",
    )
    parser.add_argument(
        "--include",
        action="append",
        default=[],
        metavar="GLOB",
        help="Incluir archivos por nombre o ruta relativa; repetible",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="GLOB",
        help="Excluir archivos o directorios; prevalece sobre --include",
    )
    parser.add_argument(
        "--include-reports",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Permitir explícitamente el análisis de reportes de revlogs",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Reporte de destino (.md, .json o .csv según --report-format)",
    )
    parser.add_argument(
        "--max-details",
        type=_nonnegative,
        default=50,
        help="Máximo de líneas de evidencia por archivo/categoría (50; 0: ninguna)",
    )
    parser.add_argument(
        "--max-excerpt-chars",
        type=_positive,
        default=1000,
        help="Máximo de caracteres por evidencia (1000)",
    )
    parser.add_argument(
        "--error-pattern",
        action="append",
        default=[],
        metavar="REGEX",
        help="Agrega un patrón de error; se puede repetir",
    )
    parser.add_argument(
        "--warning-pattern",
        action="append",
        default=[],
        metavar="REGEX",
        help="Agrega un patrón de advertencia; se puede repetir",
    )
    parser.add_argument(
        "--fail-on",
        choices=("error", "warning"),
        help="Devuelve 1 si hay errores, o errores/advertencias respectivamente",
    )
    parser.add_argument(
        "-v", "--verbose", action=argparse.BooleanOptionalAction, default=False
    )
    parser.add_argument(
        "--compression", choices=("auto", "none", "gzip"), default="auto"
    )
    parser.add_argument("--encoding", default="auto")
    parser.add_argument(
        "--decode-errors", choices=("strict", "replace", "ignore"), default="strict"
    )
    parser.add_argument(
        "--format", choices=("text", "auto", "json", "syslog"), default="text"
    )
    parser.add_argument("--level-field", action="append", default=None)
    parser.add_argument(
        "--numeric-levels", choices=("python", "syslog"), default="python"
    )
    parser.add_argument("--error-literal", action="append", default=[], metavar="TEXT")
    parser.add_argument(
        "--warning-literal", action="append", default=[], metavar="TEXT"
    )
    parser.add_argument(
        "--regex-timeout",
        type=float,
        default=0.5,
        help="Timeout por línea en segundos (0,60]",
    )
    parser.add_argument("--regex-memory-mib", type=_positive, default=256)
    defaults = ScanLimits()
    for name in (
        "max_line_bytes",
        "max_file_bytes",
        "max_compressed_bytes",
        "max_total_bytes",
        "max_files",
        "max_entries",
        "max_depth",
        "max_total_details",
        "max_issues",
    ):
        parser.add_argument(
            "--" + name.replace("_", "-"),
            type=_nonnegative
            if name in ("max_depth", "max_total_details")
            else _positive,
            default=getattr(defaults, name),
        )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    arguments = list(sys.argv[1:] if argv is None else argv)
    if any(flag in arguments for flag in ("--help", "-h", "--version")):
        parser.parse_args(arguments)
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--config", type=Path)
    config_args, _ = pre.parse_known_args(arguments)
    try:
        configured = load_config(config_args.config) if config_args.config else {}
    except OSError:
        parser.error("No se pudo leer el archivo de configuración")
    except (ValueError, RuntimeError) as exc:
        parser.error(f"No se pudo cargar la configuración: {exc}")
    defaults = vars(parser.parse_args([]))
    explicit_parser = build_parser()
    for action in explicit_parser._actions:
        action.default = argparse.SUPPRESS
    explicit = vars(explicit_parser.parse_args(arguments))
    args = argparse.Namespace(**(defaults | configured | explicit))
    args.rules = getattr(args, "rules", [])
    if args.state_action is not None:
        if args.state is None:
            parser.error("--state-action requiere --state")
        try:
            with Checkpoints(
                args.state,
                reset=args.state_action == "reset",
                create=args.state_action == "reset",
            ) as managed_state:
                if args.state_action == "show":
                    print(
                        json.dumps(
                            managed_state.inspect(), ensure_ascii=True, sort_keys=True
                        )
                    )
                elif args.state_action == "reset":
                    managed_state.save()
                    print(
                        "Estado reiniciado a v2; el próximo análisis comenzará desde el inicio"
                    )
                else:
                    removed = managed_state.prune()
                    managed_state.save()
                    print(f"Checkpoints eliminados: {removed}")
        except (OSError, ValueError, RuntimeError):
            LOGGER.error(
                "No se pudo administrar el estado; revise permisos, esquema y lock"
            )
            return 2
        return 0
    if args.format in ("json", "syslog") and any(
        (
            args.error_pattern,
            args.warning_pattern,
            args.error_literal,
            args.warning_literal,
        )
    ):
        parser.error("Patrones y literales solo se aplican a --format text o auto")
    if any(not pattern.strip() for pattern in (*args.include, *args.exclude)):
        parser.error("Los patrones de inclusión/exclusión no pueden estar vacíos")
    try:
        if args.state is not None and (
            args.compression == "gzip"
            or (
                args.encoding != "auto"
                and codecs.lookup(args.encoding).name
                not in {"utf-8", "iso8859-1", "ascii"}
            )
        ):
            raise ValueError(
                "Incremental requiere archivos sin comprimir y UTF-8/latin-1/ASCII"
            )
        if args.state is not None and args.multiline != "none":
            raise ValueError("Multilínea no se combina con --state")
        analyzer = LogAnalyzer(
            error_patterns=(
                *(DEFAULT_ERROR_PATTERNS if args.default_rules else ()),
                *args.error_pattern,
            ),
            warning_patterns=(
                *(DEFAULT_WARNING_PATTERNS if args.default_rules else ()),
                *args.warning_pattern,
            ),
            profiles=args.profiles,
            rules=getattr(args, "rules", []),
            disabled_rules=args.disabled_rules,
            default_rules=args.default_rules,
            multiline=args.multiline,
            max_event_lines=args.max_event_lines,
            max_event_chars=args.max_event_chars,
            since=args.since,
            until=args.until,
            timezone=args.timezone,
            undated=args.undated,
            timestamp_fields=args.timestamp_field
            or ("timestamp", "@timestamp", "time", "ts"),
            syslog_year=args.syslog_year,
            group_similar=args.group_similar,
            max_groups=args.max_groups,
            max_group_examples=args.max_group_examples,
            redact=args.redact,
            redact_literals=args.redact_literal,
            max_details=args.max_details,
            max_excerpt_chars=args.max_excerpt_chars,
            error_literals=args.error_literal,
            warning_literals=args.warning_literal,
            regex_timeout=args.regex_timeout,
            regex_memory_mib=args.regex_memory_mib,
            format=args.format,
            level_fields=args.level_field or ("level", "severity", "log.level"),
            numeric_levels=args.numeric_levels,
            read_options=ReadOptions(
                args.compression, args.encoding, args.decode_errors
            ),
            limits=ScanLimits(
                **{
                    name: getattr(args, name)
                    for name in ScanLimits.__dataclass_fields__
                }
            ),
        )
    except re.error:
        parser.error("Patrón regular inválido")
    except LookupError:
        parser.error("Codificación desconocida")
    except ValueError as exc:
        parser.error(f"Patrones o límites inválidos: {exc}")
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s: %(message)s",
    )
    suffixes = {"markdown": ".md", "json": ".json", "csv": ".csv"}
    output = args.output or Path("reports") / (
        f"revlogs_{datetime.now().astimezone():%Y%m%d_%H%M%S_%f}{suffixes[args.report_format]}"
    )
    requested = [(output, args.report_format)]
    if args.json_output is not None:
        requested.append((args.json_output, "json"))
    if args.csv_output is not None:
        requested.append((args.csv_output, "csv"))
    try:
        outputs = [
            (Path(os.path.abspath(path.expanduser())), kind) for path, kind in requested
        ]
    except (OSError, RuntimeError):
        parser.error("Destino de reporte inválido")
    try:
        if len({str(path) for path, _ in outputs}) != len(outputs):
            parser.error("Los destinos de reportes deben ser diferentes")
        if args.state is not None and any(
            str(path) == os.path.abspath(args.state.expanduser()) for path, _ in outputs
        ):
            parser.error("El estado no puede ser un reporte")
        for path, kind in outputs:
            if path.suffix.lower() != suffixes[kind]:
                parser.error(f"Extensión de salida incompatible con {kind}")
    except (OSError, RuntimeError):
        parser.error("Destino de reporte inválido")
    if args.check_config or args.show_config:
        if args.show_config:
            print(
                json.dumps(
                    {
                        **effective_configuration(args),
                        "rule_catalogue": analyzer.rule_catalogue(),
                    },
                    ensure_ascii=True,
                    sort_keys=True,
                    indent=2,
                )
            )
        else:
            print("Configuración válida; no se leyeron logs ni se escribieron reportes")
        return 0
    try:
        if len({path.resolve() for path, _ in outputs}) != len(outputs):
            parser.error("Los destinos de reportes deben ser diferentes")
        for path, kind in outputs:
            if path.suffix.lower() != suffixes[kind]:
                parser.error(f"Extensión de salida incompatible con {kind}")
            if path.exists() or path.is_symlink():
                parser.error(f"El destino ya existe: {path}")
    except (OSError, RuntimeError) as exc:
        parser.error(f"Destino de reporte inválido: {exc}")
    try:
        with ExitStack() as stack:
            state = stack.enter_context(Checkpoints(args.state)) if args.state else None
            if state is not None and any(
                state.path.resolve() == p.resolve() for p, _ in outputs
            ):
                raise ValueError("El estado no puede ser un reporte")
            analyzer.checkpoints = state
            result = analyzer.scan(
                args.paths or DEFAULT_PATHS,
                recursive=args.recursive,
                excluded=tuple(path for path, _ in outputs)
                + ((args.config,) if args.config is not None else ())
                + ((state.path, state.lock_path) if state is not None else ()),
                include_patterns=args.include,
                exclude_patterns=args.exclude,
                skip_reports=not args.include_reports,
                optional_paths=not args.paths,
                strict=args.strict,
            )
            print(console_summary(result))
            for path, kind in outputs:
                write_report(path, result, RENDERERS[kind]())
                print(f"\nReporte {kind}: {path}")
            if state is not None and not result.operational_failed:
                state.save()
    except (OSError, ValueError) as exc:
        LOGGER.error("No se pudo completar la operación: %s", exc)
        return 2
    except KeyboardInterrupt:
        LOGGER.warning("Análisis interrumpido")
        return 130
    if result.operational_failed:
        return 2
    if args.fail_on and result.total(Severity.ERROR):
        return 1
    if args.fail_on == "warning" and result.total(Severity.WARNING):
        return 1
    return 0
