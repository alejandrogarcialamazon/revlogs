# Guía consolidada de revlogs 1.2.0

Esta guía describe el comportamiento vigente de las mejoras 1–17. Los documentos
MEJORA-NN registran decisiones históricas; ante diferencias de versión, usar esta
guía y las notas de migración. Linux y Python >=3.10; sin dependencias de ejecución.

## Instalación y diagnóstico

```bash
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/revlogs --version
.venv/bin/revlogs --help
.venv/bin/revlogs --config examples/revlogs.toml --check-config
.venv/bin/revlogs --config examples/revlogs.toml --show-config
```

También se puede usar `python3 -m revlogs` desde el fuente. La versión tiene una
única definición en revlogs/__init__.py, compartida por la CLI y el paquete.

La configuración TOML es explícita, UTF-8, hasta 64 KiB y esquema 1. Solo se admite
la tabla [revlogs] y sus claves conocidas; no ejecuta código. Rutas relativas se
resuelven desde el TOML. CLI reemplaza valores y listas de TOML; TOML reemplaza
predeterminados. Los indicadores de diagnóstico y administración son exclusivos
de CLI y no se pueden guardar como acciones en TOML.

`--check-config` valida esquema, tipos, límites, codificación, regex, combinaciones
y sintaxis de salidas. `--show-config` además devuelve JSON de opciones efectivas.
Oculta valores de rutas y listas (incluidos patrones, literales y campos de nivel),
mostrando solo sus cantidades; conserva booleanos, límites y opciones enumeradas.
Los patrones personalizados se validan en el worker aislado habitual.

Estos modos no leen logs, no inspeccionan ni modifican checkpoints y no crean
reportes. Leer el TOML y arrancar un worker de regex cuando corresponde sí forma
parte de la validación. No comprueban existencia/permisos, compatibilidad real del
contenido ni espacio disponible; un diagnóstico válido no garantiza el análisis.
`--help` y `--version` funcionan aunque el TOML indicado no exista. Un diagnóstico
incorrecto devuelve 2. Los modos de diagnóstico y --state-action son excluyentes.

## Selección y apertura de entradas

```bash
python3 -m revlogs /ruta/app.log /ruta/otro.log -o informe.md
python3 -m revlogs /ruta/logs -r --include '*.log' --exclude 'archive' -o lote.md
```

Sin rutas se usan /var/log/syslog, /var/log/messages, /var/log/auth.log,
/var/log/kern.log, /var/log/nginx/error.log y /var/log/apache2/error.log.
Ausencias predeterminadas son avisos si se puede analizar alguna entrada;
entradas explícitas fallidas son errores. Sin archivos elegibles se devuelve 2.

Directorios se recorren a un nivel salvo --recursive. Globs distinguen mayúsculas;
exclusiones prevalecen y podan directorios. Se deduplican inodos y se excluyen los
reportes reconocidos por contenido; --include-reports permite incluirlos.
El TOML activo, las salidas solicitadas y estado/lock activos se excluyen del scan.

La apertura conserva descriptores validados, requiere O_PATH y /proc/self/fd.
No admite symlinks en componentes de las rutas ni archivos especiales. No requiere
sudo: usar una cuenta con permisos de lectura. Los archivos activos no son una
instantánea; para auditorías reproducibles, analizar copias estables.

## Formatos y reglas

- --format text: ERROR/CRITICAL/FATAL y WARNING/WARN por palabras completas,
  sin distinguir mayúsculas; cuenta ocurrencias, no incidentes únicos.
- --format json: un objeto JSON por línea; clasifica por level/severity/log.level.
- --format syslog: requiere PRI; clasifica su nivel.
- --format auto: combina las detecciones anteriores.

JSON/syslog cuentan una vez por evento y no buscan palabras de error en mensajes
INFO. No agrupa trazas multilínea. --level-field modifica campos JSON;
--numeric-levels python|syslog elige la convención numérica.
--error-pattern/--warning-pattern agregan regex; --error-literal/--warning-literal
agregan texto fijo. Patrones/literales solo se aplican a text/auto. Las regex
personalizadas tienen proceso aislado, timeout por línea y memoria limitada.

--compression auto|none|gzip permite gzip por streaming. --encoding auto detecta
BOM UTF-16/32 y usa UTF-8 con fallback latin-1 para texto sin BOM. No adivina
codificaciones arbitrarias. La selección explícita está limitada a las familias
admitidas por el lector: ASCII, UTF-8, latin-1, cp1252 y UTF-16/32.
--decode-errors strict|replace|ignore controla bytes inválidos al elegir encoding.
Las pérdidas se registran; --strict convierte avisos operativos en errores.

## Evidencias y privacidad

```bash
python3 -m revlogs examples/sample.log --redact -o protegido.md
```

--redact aplica reglas heurísticas a contraseñas, tokens, Bearer, credenciales
HTTP(S) y correos habituales. --redact-literal agrega valores propios y activa la
redacción. Para secretos usar un TOML privado, evitando argumentos en el historial.
Se cuenta sobre el original y se redacta antes de truncar/guardar evidencias.
No anonimiza automáticamente nombres de archivos, avisos operativos ni formatos
desconocidos: revisar el contenido antes de compartir un reporte.

Por defecto: 50 evidencias por archivo/categoría y 1000 caracteres por evidencia.
--max-details 0 conserva solo métricas. Los totales incluyen todas las líneas
analizadas, aunque se omitan muestras por límites.

## Checkpoints v2 y administración

```bash
python3 -m revlogs /ruta/app.log --state /ruta/privada/estado.json -o primera.md
python3 -m revlogs /ruta/app.log --state /ruta/privada/estado.json -o siguiente.md
python3 -m revlogs --state /ruta/privada/estado.json --state-action show
python3 -m revlogs --state /ruta/privada/estado.json --state-action prune
python3 -m revlogs --state /ruta/privada/estado.json --state-action reset
```

Cada checkpoint guarda dispositivo/inodo, offset binario, número de línea y hash
SHA-256 completo del contenido procesado, sin almacenar texto. Versionado y
validación estricta de campos/tipos/hash/posición; límite 4 MiB. Solo archivos
regulares propios, sin enlaces duros ni simbólicos; apertura de directorios y
archivos mediante descriptores con NOFOLLOW y lock no bloqueante.

Solo clasifica líneas nuevas completas; conserva números originales y deja la
última línea sin salto final pendiente. Compara identidad, tamaño y hash completo:
una rotación, truncamiento o reescritura previa detectada reinicia ese archivo.
Si el contenido cambia durante el análisis y no coincide con el hash de los bytes
leídos, informa checkpoint_changed y no permite confirmar el avance del lote.

La verificación relee el prefijo procesado antes de reanudar y verifica otra vez
el prefijo completo al finalizar. Memoria de hash: bloques de hasta 1 MiB. Los
bytes de verificación se incluyen en bytes_read y en --max-total-bytes; cada
prefijo está sujeto a --max-file-bytes. El costo de E/S crece con el tamaño previo,
aunque el parseo se limita al delta. Los límites incluyen también esas lecturas.

Solo admite archivos sin comprimir UTF-8/latin-1/ASCII; gzip y UTF-16/32 quedan
para análisis completo. Cambiar reglas, formato, encoding o redacción requiere
otro estado o un reset explícito. Cada reporte contiene el delta de esa ejecución,
no un acumulado histórico.

show devuelve versión, cantidad de archivos, rutas y posiciones; no expone hashes,
firma ni contenido. prune elimina checkpoints de rutas desaparecidas, archivos
sustituidos o entradas que dejaron de ser regulares; conserva las demás. No elimina
logs. reset vacía el estado y permite recuperar JSON corrupto regular; provoca un
reanálisis completo. Los tres comandos toman el lock y no analizan logs ni generan
reportes; show/prune requieren un estado existente. El lock permanente no se borra:
puede crearse al consultar un estado y mantiene la coordinación entre procesos.

Estado y lock quedan con permisos 0600 al guardarse/abrirse respectivamente. El
estado se guarda con temporal exclusivo, fsync del archivo, reemplazo atómico y
fsync del directorio. Si otro proceso ajeno al lock sustituye el estado, se rechaza
el reemplazo. Un error operativo o de escritura de reportes impide confirmar el
lote. No hay transacción conjunta entre reportes y checkpoint: un fallo antes de
confirmar estado puede repetir eventos; después del reemplazo una falla de fsync
implica incertidumbre de durabilidad. Semántica de al menos una vez, sin promesa
de exactamente una vez ni protección absoluta frente a escritores concurrentes.

### Migrar estados de revlogs 1.1.0

Los estados v1 solo guardaban un hash de los primeros 4096 bytes: no alcanzan para
verificar el contenido restante. Se pueden inspeccionar con show, pero no se
reanuda ni se hace prune sobre ellos. Guardar una copia privada si se necesita,
ejecutar --state-action reset y volver a analizar. No se modifica silenciosamente
un estado anterior: el reset requiere una orden explícita y vuelve a contar el
archivo desde el principio. Los reportes anteriores permanecen intactos.

## Reportes y códigos de salida

```bash
python3 -m revlogs /ruta/logs -o informe.md \
  --json-output informe.json --csv-output informe.csv
python3 -m revlogs /ruta/app.log --report-format json -o informe.json --fail-on error
```

Un único análisis alimenta todas las salidas. Markdown por defecto; JSON esquema 1
y CSV con tipos de registro summary/file/category/evidence/issue. Las extensiones
deben coincidir con el formato. CSV neutraliza fórmulas; Markdown escapa contenido.
Destino por defecto reports/revlogs_FECHA_HORA_microsegundos.EXT. Cada reporte se
publica atómicamente, con 0600 y sin sobrescribir, usando hardlink en el mismo
filesystem. Varios reportes no forman una única transacción: si falla uno, pueden
existir otros ya completos y el estado no avanza. Cambiar destinos al reintentar.

| Código | Significado |
| --- | --- |
| 0 | Análisis o comando de diagnóstico/estado completado |
| 1 | Umbral --fail-on error o warning alcanzado |
| 2 | Configuración, lectura, límites, checkpoint o escritura fallidos |
| 130 | Interrupción durante el análisis |

El error operativo tiene prioridad sobre umbrales. Límites predeterminados:
línea 1 MiB; archivo 1 GiB; comprimido 1 GiB; total 4 GiB; 10000 archivos;
100000 entradas; profundidad 32; 10000 evidencias globales; 1000 incidencias.
Consultar --help para modificarlos. Resultados cortados se marcan incompletos.

## Pruebas y distribución

Ver [CONTRIBUTING](../CONTRIBUTING.md). Ejecutar unittest, Ruff, mypy y build;
comprobar instalación fuera del fuente con tools/check_distribution.py. La CI
cubre Python 3.10–3.14. tools/release_checksums.py genera/verifica SHA256SUMS de
wheel y sdist. Un hash detecta cambios, no autentica al publicador ni sustituye
una firma. No hay publicación automática a PyPI ni release implícita de GitHub.
GitHub usa la autenticación local de gh; no versionar credenciales, logs reales,
reportes operativos ni configuraciones personales de Codex/OpenCode.

## Validación de la entrega 16/17 — 01/12/2026

195 pruebas aprobadas en Python 3.14.4 local y Python 3.10.12 del host de pruebas,
con logs sintéticos y directorios temporales. Ruff check/format, mypy estricto y
compileall aprobados. Construcción wheel/sdist e instalación en venv fuera del
fuente comprobadas, incluyendo versión/metadatos, diagnósticos sin secretos,
checkpoints v2, ausencia de relecturas clasificadas y reset. SHA256SUMS generado
y verificado. La CI del repositorio valida adicionalmente Python 3.10–3.14.
