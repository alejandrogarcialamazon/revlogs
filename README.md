# revlogs

Analizador de errores y advertencias para **Linux y Python >=3.10**, sin
bibliotecas externas de ejecución. Versión **1.2.0**. Lee texto, JSONL y syslog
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
Las mejoras [16](docs/MEJORA-16-CHECKPOINTS.md) y
[17](docs/MEJORA-17-DIAGNOSTICO.md) se describen junto con los procedimientos vigentes
en la [guía consolidada](docs/GUIA-CONSOLIDADA.md). Licencia MIT.
