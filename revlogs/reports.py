"""Presentaciones intercambiables del resultado del análisis."""

import html
import os
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Protocol

from .grouping import ranked_groups
from .models import REPORT_MARKER, ScanResult, Severity


class ReportRenderer(Protocol):
    """Contrato para incorporar nuevos formatos sin modificar el analizador."""

    def render(self, result: ScanResult) -> Iterator[str]: ...


def _safe(value: str) -> str:
    """Escapa texto no confiable para mostrarlo como contenido Markdown literal."""
    value = "".join(
        char if char.isprintable() else f"\\x{ord(char):02x}" for char in value
    )
    value = html.escape(value, quote=True)
    for character in "\\`*_{}[]()#+-.!|~":
        value = value.replace(character, f"\\{character}")
    return value


def _event_text(text: str) -> str:
    return "<br>".join(_safe(line) for line in text.split("\n"))


def console_summary(result: ScanResult) -> str:
    rows = [
        "RESUMEN DE LOGS",
        f"Errores inferidos por trazas: {sum(f.inferred_errors for f in result.files)}",
        f"Eventos leídos: {sum(f.events_read for f in result.files)} | Seleccionados: {sum(f.events_selected for f in result.files)} | Filtrados: {sum(f.events_filtered for f in result.files)}",
        f"Eventos ERROR: {sum(f.categories[Severity.ERROR].events for f in result.files)} | Eventos WARNING: {sum(f.categories[Severity.WARNING].events for f in result.files)} | Grupos: {len(result.groups)} | Eventos/categoría sin agrupar: {result.ungrouped_events}",
        f"Líneas estructuradas: {sum(f.structured_lines for f in result.files)} | Texto: {sum(f.text_lines for f in result.files)} | Fallos de parseo: {sum(f.parse_errors for f in result.files)}",
        f"Bytes leídos: {result.bytes_read} | Incidencias sin detalle: {result.issues_omitted} | Muestras limitadas globalmente: {result.details_limited}",
        (
            f"Archivos: {len(result.files)} | "
            f"Líneas: {sum(item.lines_read for item in result.files)} | "
            f"Errores: {result.total(Severity.ERROR)} | "
            f"Advertencias: {result.total(Severity.WARNING)} | "
            f"Incidencias de lectura/rutas: {len(result.issues)}"
        ),
        "",
        f"Estado operativo: {'fallido' if result.operational_failed else 'completo'} | Avisos: {sum(not i.blocking for i in result.issues)} | Estricto: {result.strict}",
        "ERRORES  WARNINGS  LÍNEAS  ESTADO     ARCHIVO",
    ]
    for item in result.files:
        state = "completo" if item.complete else "parcial"
        # ascii evita secuencias de control introducidas por nombres de archivo.
        rows.append(
            f"{item.categories[Severity.ERROR].occurrences:7d}  "
            f"{item.categories[Severity.WARNING].occurrences:8d}  "
            f"{item.lines_read:6d}  {state:9s}  {str(item.path)!a}"
        )
    if result.rule_stats:
        rows.append(
            f"Reglas identificadas: {len(result.rule_stats)} | Con coincidencias: {sum(rule.events > 0 for rule in result.rule_stats.values())}"
        )
    if result.groups:
        rows.append("GRUPOS MÁS FRECUENTES (máximo 5)")
        for group in ranked_groups(result)[:5]:
            rows.append(
                f"{group.severity.value} | eventos={group.events} | ocurrencias={group.occurrences} | {group.pattern!a}"
            )
    return "\n".join(rows)


class MarkdownRenderer:
    def render(self, result: ScanResult) -> Iterator[str]:
        yield f"{REPORT_MARKER}\n"
        yield "# Reporte de análisis de logs\n\n"
        yield f"Inicio: {result.started_at.isoformat(timespec='seconds')}\n\n"
        if result.finished_at is not None:
            yield f"Fin: {result.finished_at.isoformat(timespec='seconds')}\n\n"
        yield "## Resumen ejecutivo\n\n"
        yield f"Errores inferidos por trazas: {sum(f.inferred_errors for f in result.files)}.\n\n"
        yield f"Eventos leídos: {sum(f.events_read for f in result.files)}; seleccionados: {sum(f.events_selected for f in result.files)}; filtrados: {sum(f.events_filtered for f in result.files)}; sin fecha: {sum(f.events_undated for f in result.files)}; fecha inválida: {sum(f.events_invalid_time for f in result.files)}.\n\n"
        yield f"Modo multilínea: {_safe(str(result.analysis.get('multiline', 'none')))}.\n\n"
        time_options = result.analysis.get("time_filter")
        if isinstance(time_options, dict) and (
            time_options.get("since") or time_options.get("until")
        ):
            yield f"Ventana: desde {_safe(str(time_options.get('since') or 'sin límite'))} incluido; hasta {_safe(str(time_options.get('until') or 'sin límite'))} excluido. Zona para fechas locales: {_safe(str(time_options.get('timezone')))}; eventos sin fecha: {_safe(str(time_options.get('undated')))}.\n\n"
        else:
            yield "Filtro temporal desactivado.\n\n"
        yield f"Líneas estructuradas: {sum(f.structured_lines for f in result.files)}; texto: {sum(f.text_lines for f in result.files)}; fallos de parseo: {sum(f.parse_errors for f in result.files)}.\n\n"
        yield f"Bytes leídos: {result.bytes_read}; incidencias sin detalle: {result.issues_omitted}; muestras limitadas globalmente: {result.details_limited}.\n\n"
        yield f"Estado operativo: **{'fallido' if result.operational_failed else 'completo'}**; modo estricto: {result.strict}.\n\n"
        yield "| Métrica | Total |\n| --- | ---: |\n"
        yield f"| Archivos procesados (incluye parciales) | {len(result.files)} |\n"
        yield f"| Líneas leídas | {sum(f.lines_read for f in result.files)} |\n"
        yield f"| Errores | {result.total(Severity.ERROR)} |\n"
        yield f"| Advertencias | {result.total(Severity.WARNING)} |\n"
        yield f"| Incidencias de lectura/rutas | {len(result.issues)} |\n"
        yield (
            "\nLos totales cuentan coincidencias no superpuestas por categoría, "
            "sin distinguir mayúsculas. Un evento puede aportar varias "
            "coincidencias y pertenecer a ambas categorías. Sin multilínea cada línea es un evento; las trazas reconocidas pueden inferir un ERROR. Las evidencias son "
            "muestras limitadas; los contadores incluyen todas las coincidencias "
            "de las líneas clasificadas correctamente. Los archivos parciales pueden "
            "incluir líneas leídas sin clasificar.\n\n"
        )
        yield "## Desglose por archivo\n\n"
        for item in result.files:
            yield f"- {_safe(str(item.path))}: codificación {_safe(item.encoding)}, compresión {item.compression}, líneas con pérdida {item.decode_issues}.\n"
        yield "\n"
        yield "| Archivo | Líneas | Errores | Warnings | Estado | Latin-1 |\n"
        yield "| --- | ---: | ---: | ---: | --- | ---: |\n"
        for item in result.files:
            yield (
                f"| {_safe(str(item.path))} | {item.lines_read} | "
                f"{item.categories[Severity.ERROR].occurrences} | "
                f"{item.categories[Severity.WARNING].occurrences} | "
                f"{'Completo' if item.complete else 'Parcial'} | "
                f"{item.fallback_lines} |\n"
            )
        for severity, title in (
            (Severity.ERROR, "Errores"),
            (Severity.WARNING, "Warnings"),
        ):
            yield f"\n## {title} ({result.total(severity)})\n\n"
            if not result.total(severity):
                yield "Sin coincidencias.\n\n"
            for item in result.files:
                category = item.categories[severity]
                if not category.occurrences:
                    continue
                yield f"### {_safe(str(item.path))}\n\n"
                yield (
                    f"Coincidencias: **{category.occurrences}**; "
                    f"eventos afectados: **{category.events}**.\n\n"
                )
                for evidence in category.evidence:
                    yield (
                        f"- Líneas {evidence.line_number}–{evidence.end_line_number or evidence.line_number} "
                        f"({evidence.occurrences} coincidencias): "
                        f"{_event_text(evidence.text)}"
                        + (
                            "; reglas: " + _safe(", ".join(evidence.rule_ids))
                            if evidence.rule_ids
                            else ""
                        )
                        + "\n"
                    )
                omitted = category.matching_lines - len(category.evidence)
                if omitted:
                    if result.analysis.get("multiline", "none") == "none":
                        yield f"\nOtras {omitted} líneas con coincidencias sin detalle.\n"
                    else:
                        yield f"\nOtros {omitted} eventos con coincidencias sin detalle.\n"
                yield "\n"
        yield "## Grupos de eventos similares\n\n"
        yield f"Grupos: {len(result.groups)}; eventos/categoría sin agrupar por límite: {result.ungrouped_events}. La normalización es heurística y no identifica causas.\n\n"
        for group in ranked_groups(result):
            yield f"### {_safe(group.severity.value)} — {group.group_id[:12]}\n\n"
            yield f"Patrón: {_safe(group.pattern)}\n\n"
            if group.rule_ids:
                yield f"Reglas coincidentes: {_safe(', '.join(group.rule_ids))}.\n\n"
            yield f"Eventos: {group.events}; ocurrencias: {group.occurrences}; primera aparición: {group.first_seen.isoformat() if group.first_seen else 'sin fecha'}; última: {group.last_seen.isoformat() if group.last_seen else 'sin fecha'}.\n\n"
            for example in group.examples:
                yield f"- {_safe(str(example.path))}, líneas {example.line_number}–{example.end_line_number}: {_event_text(example.text)}\n"
            yield "\n"
        if result.rule_stats:
            yield "## Reglas identificadas\n\n"
            yield "Las coincidencias por regla son independientes: pueden superponerse y no se suman para reconstruir los totales globales. Las exclusiones solo afectan la regla correspondiente.\n\n"
            yield "| ID | Severidad | Origen | Activa | Eventos | Ocurrencias | Descripción |\n| --- | --- | --- | --- | ---: | ---: | --- |\n"
            for rule in result.rule_stats.values():
                yield f"| {_safe(rule.id)} | {rule.severity.value} | {_safe(rule.source)} | {rule.enabled} | {rule.events} | {rule.occurrences} | {_safe(rule.description)} |\n"
            yield "\n"
        yield "## Incidencias de lectura y rutas\n\n"
        if not result.issues:
            yield "Sin incidencias.\n"
        for issue in result.issues:
            level = "Error" if issue.blocking else "Aviso"
            yield f"- {level} [{_safe(issue.code)}] {_safe(str(issue.path))}: {_safe(issue.message)}\n"


def write_report(path: Path, result: ScanResult, renderer: ReportRenderer) -> None:
    """Publica el reporte completo atómicamente, sin sobrescribir archivos.

    El enlace duro evita la carrera entre comprobar existencia y publicar.
    El temporal se crea en el mismo directorio, con permisos privados (0600).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            for chunk in renderer.render(result):
                stream.write(chunk)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
