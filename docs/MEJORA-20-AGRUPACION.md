# Mejora 20: grupos de eventos similares

Fecha: 01/12/2026. Versión: 1.3.0. Referencia vigente:
[guía consolidada](GUIA-CONSOLIDADA.md#agrupación-de-eventos-similares).

--group-similar agrupa eventos seleccionados por severidad y texto normalizado.
Normaliza fechas ISO, UUID, direcciones/identificadores hexadecimales, etiquetas
request/trace/span/session/transaction/correlation/job id y números de seis o más
dígitos. Conserva códigos pequeños como 404/500 y las diferencias de texto/caso.
JSON usa message si es cadena; en otro caso usa el evento completo.

La redacción se aplica antes de normalizar, crear claves y guardar ejemplos. El
identificador SHA256 usa el texto normalizado completo, aunque el patrón mostrado
se limita a 512 caracteres. No modifica los conteos globales ni elimina eventos.
Es una heurística de similitud, no un diagnóstico de causa raíz.

Cada grupo muestra eventos, ocurrencias, mínimo/máximo timestamp UTC y ejemplos
con ruta y rango de líneas. Sin fechas válidas, los extremos son null/vacíos.
Orden: frecuencia de eventos descendente, ocurrencias descendentes, identificador.
Los grupos abarcan archivos del mismo scan; no persisten un histórico.

Máximo predeterminado: 1000 grupos, tres ejemplos por grupo (hasta 4096 caracteres
cada uno y sujetos al máximo de extracto). Grupos nuevos que excedan el límite se
contabilizan como ungrouped_events; los grupos existentes siguen acumulando.
Este contador cuenta pares evento/categoría, porque un evento puede tener ERROR y
WARNING. Alcanzar el límite no altera severidades ni implica un fallo de lectura.

JSON esquema 1 incorpora groups; CSV añade columnas al final y registros group/
group_example. Se conservan marcas y nombres previos. matching_lines/omitted_lines
son alias históricos de conteos de eventos afectados/sin evidencia en multilínea;
para interpretar trazas usar events y el rango explícito, no esos nombres como
conteos de líneas físicas.

Pruebas: normalización conservadora, rangos, claves sobre texto completo, límites,
conteos independientes, grupos entre archivos, fechas mínimas/máximas, privacidad,
fórmulas CSV y coherencia de Markdown/JSON/CSV, incluida distribución instalada.

Validación de entrega: 236 pruebas locales y remotas aprobadas; ver el detalle
en la guía consolidada y el smoke test de la distribución instalada.

## Integración con reglas identificadas — 10/12/2026

En 1.4.0 se revalida la agrupación y se agregan IDs de reglas a grupos y ejemplos.
El identificador del grupo sigue dependiendo de severidad/texto normalizado, no
de las reglas que coincidan. Se mantienen límites, redacción previa y conteos;
las métricas por regla son independientes de la frecuencia de cada grupo. Ver
[mejora 21](MEJORA-21-REGLAS-PERFILES.md) y guía consolidada.

Revalidación de entrega 1.4.0: la suite local de 259 pruebas incluye los casos
previos de normalización, límites, redacción y reportes, más la atribución de
reglas a grupos y ejemplos. El host habitual no fue accesible en esta ejecución.
