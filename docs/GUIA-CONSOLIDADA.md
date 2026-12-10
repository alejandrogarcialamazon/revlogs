# Guía consolidada de revlogs 1.4.0

Esta guía describe el comportamiento vigente de las mejoras 1–21. Los documentos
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
INFO. Con --multiline none cada línea es un evento. El modo auto puede agrupar trazas, como se describe debajo. --level-field modifica campos JSON;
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

## Eventos multilínea

```bash
python3 -m revlogs examples/events.log --multiline auto --redact -o trazas.md
python3 -m revlogs --config examples/events.toml --json-output eventos.json -o eventos.md
```

--multiline none es el predeterminado y conserva el conteo anterior. auto une
continuaciones indentadas, trazas Python (incluidas Exception/ValueError) y Java
(at/Caused by/Suppressed). Una nueva cabecera con fecha ISO, nivel, PRI o JSON
marca otro evento. El modo es heurístico: validar ejemplos del servicio antes de
usarlo. No reconstruye JSON de varias líneas; JSONL sigue siendo un objeto por línea.
Syslog conserva la clasificación de su cabecera y no reclasifica su contexto INFO.

Líneas físicas leídas y eventos lógicos son métricas distintas. occurrences sigue
contando coincidencias; events cuenta una vez por evento/categoría. Si una traza
reconocida de texto no contiene una coincidencia ERROR, se infiere un error y se
incrementa inferred_errors. Así se distinguen detecciones inferidas de palabras
literales. Un evento puede aportar ERROR y WARNING y varias ocurrencias.

La evidencia lleva line_number/end_line_number y conserva el texto con saltos.
Se redacta antes de truncar. Markdown representa saltos con separadores HTML seguros;
JSON/CSV preservan el contenido y el rango. max_details limita eventos, no líneas
internas. Los campos históricos matching_lines/omitted_lines cuentan eventos de
origen/sin evidencia al usar auto; no miden la longitud física de una traza.

--max-event-lines (200) y --max-event-chars (1048576) acotan el buffer de auto.
Máximos admitidos: 10000 líneas y 16777216 caracteres. Exceder un límite devuelve
2 y marca el archivo parcial sin clasificar el evento incompleto. Solo se anticipa
una línea. Siguen vigentes los límites físicos de bytes/línea/archivo/globales.

auto no se combina con --state ni con --format json; --format auto sí admite JSONL
junto con texto. Esta versión no persiste una traza pendiente entre ejecuciones.
EOF cierra el evento final: analizar archivos estables para evitar cortar una traza
que todavía se está escribiendo. No es un monitor continuo ni una instantánea.

## Filtros por fecha y hora

```bash
python3 -m revlogs /ruta/app.log --since '2026-12-01T00:00:00Z' \
  --until '2026-12-02T00:00:00Z' --timezone America/Argentina/Buenos_Aires -o dia.md
python3 -m revlogs /ruta/syslog --since 2026-12-01 --syslog-year 2026 -o syslog.md
```

El intervalo es [since, until): inicio incluido, final excluido. Se puede indicar
solo uno. Se aceptan fechas YYYY-MM-DD y fechas ISO8601 con segundos, fracción de
hasta seis dígitos y offset opcional Z/±HH:MM. Una fecha sin hora significa medianoche.
Los valores sin offset usan --timezone (UTC por defecto); las comparaciones y
fechas reportadas se normalizan a UTC. Fechas DST ambiguas/inexistentes requieren
un offset explícito. No se interpretan épocas numéricas ni expresiones relativas.

Texto requiere fecha ISO al principio de la cabecera; syslog admite fecha ISO tras
PRI/versión. El formato tradicional de mes/día/hora necesita --syslog-year explícito,
sin inferir año actual. JSON busca timestamp/@timestamp/time/ts; --timestamp-field
reemplaza la lista y permite rutas anidadas. Campos presentes deben ser cadenas ISO
válidas y concordar; no se ignoran campos contradictorios o null.

Con filtro, eventos sin fecha producen error por defecto (--undated error).
--undated include o exclude cambia esa decisión. Una fecha presente pero inválida
siempre es bloqueante con filtro. Sin ventana, solo se extraen fechas al agrupar:
las inválidas generan avisos y se conserva la clasificación; --strict los vuelve
bloqueantes. La política se aplica a todos los eventos, también INFO.

Se usa la fecha de la primera línea, nunca una fecha incidental de la traza.
No se asume que el archivo esté ordenado: llegar a until no detiene la lectura.
Las métricas events_read/selected/filtered/undated/invalid_time hacen visibles las
exclusiones. Los errores de parseo/fecha siguen informándose; no se usa el filtro
para ocultar entradas inválidas. El resultado puede quedar vacío y ser correcto
si había archivos legibles, sin errores y todos sus eventos se excluyeron.

## Agrupación de eventos similares

```bash
python3 -m revlogs --config examples/events.toml --group-similar -o grupos.md
```

La agrupación es optativa e independiente de multilínea. Se ejecuta después de
filtrar fechas y de redactar el contenido. Agrupa por severidad y texto normalizado;
en JSON usa message si es cadena. Normaliza ISO/UUID/hexadecimales, etiquetas de
identificador frecuentes y números de seis o más dígitos. Conserva códigos pequeños,
como 404/500, y diferencias de texto/caso. Es similitud heurística, no causa raíz ni
un incidente único certificado. Distintos servicios pueden tener el mismo patrón.

Muestra frecuencia de eventos, ocurrencias, primera/última fecha válida y ejemplos
con origen/rango. Fechas extremas son mínimo y máximo UTC, aun en entradas fuera
de orden; son null si no hay fecha válida. Ordena por eventos y ocurrencias de
mayor a menor, con identificador como desempate. No genera histórico entre scans.
La clave usa el texto normalizado completo; el patrón visible se limita a 512
caracteres para evitar falsos merges por truncamiento.

--max-groups predeterminado 1000 (1–10000). --max-group-examples predeterminado 3
(0–10), hasta min(max_excerpt_chars,4096) caracteres por ejemplo, tras redacción.
Si se llena el máximo de grupos, los conocidos siguen acumulando y los nuevos se
cuentan en ungrouped_events sin conservar sus textos. Ese contador mide pares
evento/categoría; no se altera el total ERROR/WARNING. No es un fallo operativo.
--max-details 0 solo desactiva evidencias ordinarias: al activar grupos se siguen
mostrando patrones y sus ejemplos, que se controlan por separado. Para métricas
sin texto, mantener agrupación desactivada y usar --max-details 0.

JSON conserva esquema 1 con campos adicionales: summary de eventos/inferencias,
metadata.analysis, métricas por archivo, evidencia con rango/fecha y groups con
frecuencia/extremos/ejemplos. CSV conserva columnas anteriores y agrega events,
end_line_number, timestamp, group_id, first_seen y last_seen al final; incorpora
group/group_example. Los consumidores deben tolerar campos y tipos de fila nuevos.
Las marcas de reporte se conservan para que no se vuelvan a analizar como logs.

## Reglas identificadas y perfiles por servicio

```bash
python3 -m revlogs --config examples/rules.toml -o reglas.md \
  --json-output reglas.json --csv-output reglas.csv
python3 -m revlogs /ruta/auth.log --profile ssh -o ssh.md
python3 -m revlogs --config examples/rules.toml --show-config
```

--profile agrega un perfil nginx, ssh o python. Se puede repetir; duplicados se
ignoran. TOML usa profiles=["ssh"]. La lista de CLI reemplaza la de TOML, conservando
las reglas propias del archivo. Los perfiles se aplican a todas las entradas de
texto seleccionadas; no autodetectan el servicio ni prometen clasificar todo su
formato. Son reglas iniciales que deben comprobarse con ejemplos del servicio.

- nginx: niveles [emerg]/[alert]/[crit]/[error], [warn] y upstream timed out.
- ssh: Failed password, Invalid user y Connection closed by.
- python: inicio de Traceback, clases Error/Exception y DeprecationWarning.

Las reglas propias se declaran en tablas raíz [[rules]], junto a [revlogs]:

```toml
schema_version = 1
[revlogs]
profiles = ["ssh"]
redact = true
group_similar = true

[[rules]]
id = "app.database"
description = "Base de datos no disponible"
severity = "ERROR"
kind = "literal"
pattern = "database unavailable"
exclude = ["expected maintenance"]
```

id debe ser ASCII minúsculo: letra inicial y luego letras/dígitos/punto/guion o
guion bajo; máximo 64 caracteres. Debe ser único entre reglas propias y perfiles;
revlogs. es un espacio reservado. Los IDs se muestran y deben ser públicos.
description es obligatoria, hasta 256 caracteres; severity es ERROR o WARNING.
kind es literal por defecto; regex es explícito. pattern no puede estar vacío y
admite hasta 4096 caracteres. exclude permite hasta 16 subcadenas no vacías de
256 caracteres, sin distinción de mayúsculas. Se evalúan sobre el evento completo,
no sobre la ruta; no son globs ni regex.

Las exclusiones y --disable-rule ID solo afectan a la regla correspondiente.
TOML usa disabled_rules=["ssh.invalid_user"]. Un ID desconocido se rechaza.
Los IDs reservados no se desactivan con --disable-rule; para patrones generales
usar --no-default-rules. Los patrones generales siguen funcionando: un ERROR puede coincidir aunque una
regla propia lo excluya. Para controlar toda la detección textual con reglas propias,
usar --no-default-rules o default_rules=false; los patrones/literales explícitos
se conservan. Debe quedar al menos una entrada de búsqueda activa.

Los totales por categoría se calculan como unión ordenada de los patrones activos:
coincidencias no superpuestas, sin distinguir mayúsculas. Solapamientos entre reglas
no se suman al total global. Cada regla conserva además sus coincidencias
independientes; varias pueden coincidir con un mismo fragmento. Sus métricas no se
suman para reconstruir totales. Una línea con dos criterios en posiciones distintas
puede aportar dos ocurrencias, pero sigue siendo un evento por categoría.

Los IDs acompañan cada evidencia, grupo y ejemplo. Agrupar sigue normalizando el
mismo contenido y no usa los IDs en la clave; se conserva la mejora 20. El catálogo
muestra descripción, severidad, origen, activa/desactivada y métricas de eventos y
ocurrencias, calculadas sobre eventos seleccionados después del filtro temporal.
No dependen de que se guarde evidencia y no acumulan histórico entre scans.

Las regex identificadas y sus combinaciones se ejecutan en un worker Linux con
memoria limitada y timeout por evento, incluyendo la atribución. No se permiten
capturas en reglas nuevas; usar (?:...) y flags locales como (?m:...). Las
coincidencias de longitud cero se ignoran y los patrones que coinciden con texto
vacío se rechazan. No se interpreta TOML como código. La memoria del cache de
combinaciones está acotada; se mantienen los límites de lectura y de eventos.

Hay hasta 64 entradas de búsqueda en total, incluyendo patrones/literales de la
CLI. Las dos entradas predeterminadas también ocupan lugar. Los perfiles pueden
requerir más de una entrada. Siguen vigentes 64 KiB máximos del TOML y las validaciones
de esquema. --check-config verifica reglas antes de leer logs. --show-config muestra
solo IDs, severidad, origen y estado; oculta patrones, exclusiones y descripciones.
La redacción de reportes también se aplica a las descripciones del catálogo.

Las reglas son textuales: requieren --format text o auto. En auto, JSON/syslog
conservan la clasificación por nivel y no ejecutan reglas sobre un mensaje INFO.
Las atribuciones reservadas revlogs.structured_error/warning y revlogs.traceback
identifican esos casos cuando está activo el motor de reglas identificadas.

JSON esquema 1 agrega rules y rule_ids en evidencia/grupos/ejemplos. CSV agrega filas
rule y columnas rule_ids/rule_id/description/source/enabled al final, conservando
el marcador y columnas anteriores. Markdown muestra el catálogo y las reglas
coincidentes por evidencia/grupo. Consumidores deben aceptar campos y filas nuevos.

Sin perfiles/reglas nuevos ni --no-default-rules se conserva la ruta de búsqueda
anterior y sus firmas incrementales. Activar o cambiar reglas, desactivaciones,
perfiles o exclusiones requiere un estado nuevo o reset explícito. Los niveles
estructurados y las inferencias de trazas son independientes de los defaults
textuales; --no-default-rules no desactiva esas funciones.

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
para análisis completo. Cambiar reglas, formato, encoding, redacción o activar/modificar ventanas y agrupación requiere
otro estado o un reset explícito. Cada reporte contiene el delta de esa ejecución,
no un acumulado histórico. Sin activar funciones nuevas, el estado v2 de 1.2.0
permanece compatible. Multilínea auto no admite --state; filtros y grupos sí,
siempre sobre el delta y con la firma correspondiente a sus opciones activas.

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

## Validación de la entrega 18/19/20 — 01/12/2026

236 pruebas aprobadas en Python 3.14.4 local y Python 3.10.12 del host de pruebas.
Se mantienen las 195 pruebas de la entrega anterior y se agregan 41 regresiones
para eventos, fechas, grupos y CLI. Ruff check/format, mypy estricto y compileall
aprobados. Se comprobó con un estado real generado por 1.2.0 que 1.3.0 no vuelve a
contar eventos si no se activan opciones nuevas. El ejemplo events.toml produce
cuatro eventos leídos, tres seleccionados, dos errores, un warning y dos grupos.

La verificación del wheel instalado fuera del fuente cubre además la combinación
multilínea + ventana + grupos + redacción y la coherencia JSON/CSV, junto con los
smoke tests anteriores de gzip, encodings, regex aisladas e incremental v2. Los
paquetes wheel/sdist se acompañan de SHA256SUMS generado y verificado; la CI del
repositorio comprueba Python 3.10–3.14 y calidad.

## Revalidación de las mejoras 18 y 19 — 10/12/2026

Ambas mejoras ya estaban desarrolladas y publicadas en revlogs 1.3.0 desde el
01/12/2026, commit 851af5f454a6fc6a048c67a04e71b7cf3be301e6. Esta revisión
confirma esa implementación y actualiza la documentación; no modifica el código
ni publica otra versión del paquete.

Verificaciones repetidas desde una copia limpia en Python 3.14.4: las 236 pruebas
unitarias aprobadas, compileall y validación de examples/events.toml. Se verificó
SHA256SUMS de los paquetes originales 1.3.0 y se instaló su wheel en un venv nuevo
fuera del fuente. La prueba de distribución comprobó multilínea, filtros, rangos,
redacción, coherencia JSON/CSV e incremental, además de las verificaciones previas.
La ejecución remota de Python 3.10.12 documentada arriba corresponde al 01/12;
no se presenta como una nueva ejecución del 10/12.

### Ejemplo específico de multilínea y ventana temporal

```bash
python3 -m revlogs examples/events.log --multiline auto \
  --since '2026-12-01T00:00:00Z' --until '2026-12-02T00:00:00Z' \
  --timezone UTC --undated error --redact -o reports/eventos-filtrados.md
```

Las fechas corresponden al fixture sintético, no a logs operativos actuales.
Resultado comprobado: cuatro eventos leídos, tres seleccionados, uno excluido,
dos errores y un warning. Las evidencias ERROR abarcan líneas 1–4 y 5–8. La
agrupación no se activa en este comando. El intervalo incluye since y excluye
until; --multiline auto sigue siendo incompatible con --state y --format json.

## Validación de las mejoras 20/21 — 10/12/2026

Versión 1.4.0. Las 236 pruebas anteriores, incluida la mejora 20, se conservan y
se agregan 23 pruebas de reglas/perfiles: 259 pruebas locales aprobadas en Python
3.14.4. Ruff check/format, mypy estricto y compileall aprobados. El ejemplo
examples/rules.toml produce cinco eventos leídos, tres errores, un warning y tres
grupos; la regla app.database tiene dos eventos y la exclusión evita clasificar el
mensaje de mantenimiento. Las métricas por regla conservan la atribución sin sumar
solapamientos a los totales globales.

Se comprobó que un checkpoint real generado por 1.3.0 se reanuda en 1.4.0 sin
recontar si no se activan opciones nuevas. La distribución incluye una prueba de
CLI instalada fuera del fuente con perfil nginx, regla propia, solapamientos,
redacción, atribución a evidencia/grupos y coherencia JSON/CSV, además de las
verificaciones anteriores. Wheel/sdist se verifican con SHA256SUMS.

El host habitual de pruebas no estuvo accesible durante esta entrega (sin ruta);
no se acredita una nueva ejecución allí. Las pruebas remotas de versiones previas
conservan sus fechas originales. La CI valida calidad y Python 3.10–3.14 para el
commit publicado; sus resultados se consultan en GitHub Actions.

La validación de regex identificadas también rechaza las advertencias de flags
globales anidados de Python 3.10, que 3.11+ rechaza como sintaxis inválida. Así
--check-config aplica el mismo criterio en todas las versiones soportadas; usar
flags locales como (?m:...).
