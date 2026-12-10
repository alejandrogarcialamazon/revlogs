# Cambios

## 1.4.0 — 10/12/2026

- Mejora 21: reglas TOML identificadas con descripción, severidad y exclusiones;
  perfiles explícitos nginx/ssh/python, desactivación por ID y defaults opcionales.
- Evaluación aislada con límites de tiempo/memoria, totales por unión de patrones
  y atribución independiente visible en evidencias, catálogo y grupos.
- Mejora 20 revalidada e integrada: IDs en grupos/ejemplos sin modificar sus claves.
- Extensiones aditivas JSON/CSV, diagnósticos sanitizados y guía consolidada 1–21.
- Sin funciones nuevas se preservan firma incremental y comportamiento previo.


## 1.3.0 — 01/12/2026

- Mejora 18: eventos multilínea Python/Java, rangos, conteos de eventos y errores
  inferidos, streaming y límites de tamaño/cantidad de líneas.
- Mejora 19: ventanas [since,until), zona IANA, timestamp JSON configurable,
  syslog con año explícito y políticas de eventos sin fecha.
- Mejora 20: grupos conservadores, frecuencia, extremos UTC y ejemplos acotados,
  con redacción previa, sin alterar las detecciones globales.
- Extensiones aditivas de JSON/CSV y guía consolidada actualizada con ejemplos.
- Multilínea optativa incompatible con --state; filtros/grupos incrementales
  requieren firma propia. Estados v2 de 1.2.0 compatibles sin funciones nuevas.


## 1.2.0 — 01/12/2026

- Mejora 16: checkpoints v2 con hash completo, validación estricta, apertura segura,
  administración show/reset/prune y migración explícita desde v1.
- Mejora 17: --version, --check-config, --show-config sin exponer valores sensibles,
  exclusión del TOML activo y documentación consolidada sin restricciones obsoletas.
- E/S de verificación incremental sujeta a los presupuestos globales de lectura.
- La CLI instalada se prueba con diagnósticos, versión y deltas incrementales v2.


## Mejoras 11 y 12 — 2026-11-13

- Configuración TOML validada con precedencia CLI, rutas relativas y compatibilidad Python3.10.
- Reportes JSON/CSV de esquema v1 y exportaciones simultáneas con exclusión de reportes propios.

## Mejoras 9 y 10 — 2026-11-13

- Parsers de severidad JSONL y syslog con PRI, modo auto y errores de parseo explícitos.
- Lectura gzip por descriptor, codificaciones configurables y políticas de pérdida visibles.

## Mejoras 7 y 8 — 2026-11-13

- Presupuestos de lectura, recorrido, muestras e incidencias y estado parcial explícito.
- Búsqueda literal y regex personalizadas en proceso separado con timeout y memoria acotada.

## Mejoras 5 y 6 — 2026-11-13

- Estados operativos: rutas predeterminadas opcionales, selección vacía y modo estricto.
- Apertura Linux validada por descriptor, sin seguir symlinks ni reabrir el log por nombre.
- Pruebas de sustitución, FIFO sin bloqueos, rotación y liberación de recursos.

## Mejora 4 — 2026-11-06

- GitHub Actions para pruebas Python 3.10–3.14, Ruff, mypy y empaquetado.
- Smoke test del wheel instalado en un entorno temporal fuera del fuente.
- Dependencias de desarrollo fijadas y permisos de CI limitados a lectura.

## Mejora 3 — 2026-11-06

- Exclusión automática de reportes por marca/cabecera, incluidos nombres propios.
- Inclusiones/exclusiones glob repetibles y poda de directorios excluidos.
- Regresiones de conteos estables y conservación de logs en formato Markdown.

## Mejora 2 — preparada el 2026-11-05

- Diagnóstico sanitizado de autenticación GitHub, identidad, helper HTTPS,
  instrucciones globales de Codex/OpenCode y perfil github cargado por OpenCode.
- Pruebas aisladas de fallos, overrides y ausencia de herramientas.
- Guía de uso entre sesiones y recuperación sin duplicar credenciales.

## 1.0.0 — Preparación de publicación, 2026-11-05

- Analizador modular de errores y advertencias, lectura incremental y Markdown.
- CLI configurable, tratamiento de fallos parciales y codificación UTF-8/latin-1.
- Licencia MIT, metadatos de distribución y documentación de publicación.
- Publicación diferida de commits explícitos, con validación y comprobantes.

Nota histórica de 1.0.0: las mejoras posteriores incorporaron filtros, parsers y
las funciones detalladas en las entradas siguientes.

## 1.1.0 — 13/11/2026

- Redacción optativa de evidencias y análisis incremental con checkpoints.
- Distribución verificable SHA-256, ejemplos sintéticos y guías operativas.
