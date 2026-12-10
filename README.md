# revlogs

Analizador de errores y advertencias para **Linux y Python >=3.10**, sin
bibliotecas externas de ejecución. Versión **1.4.0**. Lee texto, JSONL y syslog
con PRI; admite gzip y codificaciones UTF-8/latin-1, entre otras. Genera
reportes Markdown, JSON y CSV sin modificar los logs.

[Guía consolidada](docs/GUIA-CONSOLIDADA.md) ·
[Cambios](CHANGELOG.md) · [Contribuir](CONTRIBUTING.md) ·
[Repositorio](https://github.com/alejandrogarcialamazon/revlogs)

## Instalación y primer análisis

```bash
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/revlogs --version
.venv/bin/revlogs examples/sample.log --redact -o informe.md
```

Sin instalar: `python3 -m revlogs --help`. Sin rutas se prueban ubicaciones
habituales de Linux; los permisos de lectura deben estar concedidos a la cuenta.
No requiere root. Un destino existente nunca se sobrescribe.

```bash
python3 -m revlogs /ruta/logs -r --include '*.log' --exclude 'archive' \
  --redact -o informe.md --json-output informe.json --csv-output informe.csv
python3 -m revlogs --config examples/revlogs.toml --check-config
python3 -m revlogs --config examples/revlogs.toml --show-config
```

`--check-config` valida configuración y opciones sin leer logs ni crear reportes
o checkpoints. `--show-config` muestra las opciones efectivas y oculta rutas,
patrones, campos y literales. La precedencia es CLI > TOML > predeterminados.
Ninguno de esos diagnósticos comprueba accesibilidad de entradas o destinos.

## Eventos, fechas y grupos

```bash
python3 -m revlogs --config examples/events.toml -o eventos.md \
  --json-output eventos.json --csv-output eventos.csv
```

El ejemplo es sintético. `--multiline auto` reúne trazas Python/Java y muestra su
rango de líneas; `--since`/`--until` seleccionan un intervalo con inicio incluido y
fin excluido; `--group-similar` resume patrones repetidos con frecuencia, fechas y
ejemplos. Las tres funciones son optativas y tienen límites explícitos. Consultar
[mejora 18](docs/MEJORA-18-MULTILINEA.md),
[19](docs/MEJORA-19-FILTRO-TEMPORAL.md) y [20](docs/MEJORA-20-AGRUPACION.md).

Fechas sin offset usan `--timezone UTC` por defecto. Con filtro, eventos sin fecha
fallan salvo `--undated include|exclude`; fechas inválidas se informan. Multilínea
requiere archivos estables y no se combina con `--state` ni `--format json`.

## Reglas identificadas y perfiles

```bash
python3 -m revlogs --config examples/rules.toml -o reglas.md \
  --json-output reglas.json --csv-output reglas.csv
python3 -m revlogs /ruta/auth.log --profile ssh -o ssh.md
```

Los perfiles `nginx`, `ssh` y `python` son explícitos. `[[rules]]` en TOML permite
agregar identificador, descripción, severidad, patrón y exclusiones. Los reportes
muestran qué reglas coinciden con cada evidencia y grupo. `--disable-rule ID`
desactiva una regla; `--no-default-rules` permite clasificar solo con entradas
propias. Los contadores por regla pueden superponerse; los totales globales no
suman esas duplicaciones. Ver [mejora 21](docs/MEJORA-21-REGLAS-PERFILES.md).

## Análisis incremental

```bash
python3 -m revlogs /ruta/app.log --state /ruta/privada/estado.json -o primera.md
python3 -m revlogs /ruta/app.log --state /ruta/privada/estado.json -o segunda.md
python3 -m revlogs --state /ruta/privada/estado.json --state-action show
python3 -m revlogs --state /ruta/privada/estado.json --state-action prune
```

El segundo reporte cuenta solamente líneas nuevas completas. Verifica con SHA-256
**todos los bytes procesados**, por bloques de 1 MiB: reduce parseo y clasificación,
pero relee contenido previo para detectar reescrituras. Esas lecturas consumen el
presupuesto global de bytes. Usa archivos sin comprimir UTF-8/latin-1/ASCII.

**Migración desde 1.1.0:** los checkpoints v1 se pueden consultar, pero deben
reiniciarse explícitamente para analizar con v2. Esto vuelve a procesar el archivo
desde el principio; conservar una copia del estado anterior si se necesita:

```bash
python3 -m revlogs --state /ruta/privada/estado.json --state-action reset
```

La guía detalla rotación, concurrencia, fallos, límites y semántica de al menos una vez.

## Verificaciones y documentación

```bash
python3 -m unittest discover -s tests -v
```

La CI comprueba Python 3.10–3.14, Ruff, mypy, construcción y CLI instalada en un
entorno limpio. Cada mejora tiene su documento `docs/MEJORA-NN-*.md`.
Las mejoras [16](docs/MEJORA-16-CHECKPOINTS.md)–[21](docs/MEJORA-21-REGLAS-PERFILES.md)
se describen junto con los procedimientos vigentes
en la [guía consolidada](docs/GUIA-CONSOLIDADA.md). Licencia MIT.
