# Mejora 21: reglas identificadas y perfiles por servicio

Fecha: 10/12/2026. Versión: 1.4.0. Referencia vigente:
[guía consolidada](GUIA-CONSOLIDADA.md).

--profile nginx|ssh|python agrega reglas predefinidas explícitas; puede repetirse.
TOML admite profiles, disabled_rules, default_rules y tablas raíz [[rules]]. Cada
regla tiene id, description, severity ERROR/WARNING, pattern, kind literal|regex y
exclude opcional. kind es literal por defecto; las exclusiones son subcadenas sin
distinción de mayúsculas del evento completo. No son globs ni regex y solo afectan
esa regla. Los perfiles no se infieren de nombres de archivo.

--disable-rule ID permite desactivar reglas identificadas seleccionadas.
--no-default-rules omite los patrones textuales implícitos de ERROR/WARNING;
permite que las reglas propias controlen las exclusiones. Sin esta opción, excluir
una regla no oculta coincidencias de los patrones generales. Debe quedar al menos
una entrada de búsqueda activa. Los patrones/literales explícitos se conservan.

El total por categoría se obtiene de una unión de patrones activos, con las mismas
alternativas no superpuestas del buscador anterior. Reglas coincidentes sobre el
mismo texto no se suman al total. Cada regla mantiene métricas independientes de
ocurrencias/eventos, por lo que sus contadores pueden superponerse y no se suman
para reconstruir el total global. Detecciones en distintas posiciones sí cuentan
por separado; usar events para contar eventos y no palabras o criterios.

Los IDs acompañan evidencias, grupos y ejemplos; JSON incorpora rules y CSV filas
rule y columnas adicionales. Markdown presenta catálogo y métricas. Las descripciones
se redactan antes de almacenarlas si se activa redacción; los IDs son identificadores
públicos. --show-config muestra IDs/severidad/origen/estado, ocultando patrones,
exclusiones y descripciones. --check-config valida antes de leer logs.

La evaluación de reglas se aísla en un worker Linux con límite de memoria y timeout
por evento que abarca totales y atribución. Los patrones deben consumir texto; las
coincidencias de ancho cero se ignoran. Las regex identificadas no admiten capturas:
usar (?:...) y flags locales como (?m:...). El compilador rechaza combinaciones
inválidas; no ejecuta código TOML. El cache de combinaciones activas está acotado.

Límites: 64 entradas de búsqueda incluyendo patrones/literales previos; 4096
caracteres por patrón; ID ASCII de 1–64, description hasta 256, hasta 16 exclusiones
de 256 caracteres. IDs duplicados y prefijo revlogs. se rechazan para reglas propias.
TOML sigue limitado a 64 KiB. Los perfiles/reglas textuales requieren text o auto;
en auto, JSON/syslog siguen clasificando por su nivel, no por el contenido INFO.
Atribuciones revlogs.structured_error/warning y revlogs.traceback explican niveles
e inferencias cuando se activa el motor identificado.

Sin opciones nuevas se conserva el buscador anterior y la firma de checkpoints de
1.3.0. Activar/cambiar reglas, perfiles o exclusiones requiere otro estado o reset
explícito. Los grupos conservan sus criterios y claves, agregando IDs de reglas;
no persisten métricas de reglas entre ejecuciones.

Pruebas: perfiles, reglas propias, solapamientos, exclusiones/desactivación,
regex/literales, timeout, privacidad, coherencia JSON/CSV/Markdown, grupos, selección
temporal, formatos estructurados, precedencia CLI/TOML y firma incremental.

Validación local: 259 pruebas, Ruff, mypy y compileall correctos. El host habitual
no estuvo accesible (sin ruta); ver el alcance de la comprobación de distribución
y matriz CI en la guía consolidada.

Compatibilidad de validación: los flags globales anidados, advertidos por Python
3.10 y rechazados por versiones posteriores, se rechazan en toda la matriz.
Se exige usar flags locales para conservar una semántica uniforme.
