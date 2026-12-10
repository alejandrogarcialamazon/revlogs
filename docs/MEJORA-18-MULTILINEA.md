# Mejora 18: eventos multilínea

Fecha: 01/12/2026. Versión: 1.3.0. Referencia vigente:
[guía consolidada](GUIA-CONSOLIDADA.md#eventos-multilínea).

--multiline auto agrupa cabeceras y continuaciones indentadas, trazas Python y
cadenas Java. Conserva número inicial/final y evidencia de todo el evento antes
de aplicar la redacción y el límite del extracto. none conserva una línea por evento.
La detección es heurística; una cabecera de nivel/fecha/PRI/JSON inicia otro evento.

Los conteos de ocurrencias se separan de los eventos afectados por categoría.
Una traza reconocida sin coincidencias ERROR aporta un error inferido; se informa
inferred_errors para distinguirlo del conteo literal. JSONL permanece por línea;
syslog clasifica por el nivel de la cabecera, aunque tenga continuaciones.

Límites predeterminados: 200 líneas y 1 Mi de caracteres por evento; excederlos
produce archivo parcial y código 2, sin clasificar el evento incompleto. El lector
usa como máximo una línea de anticipación, además del buffer de evento acotado.
Markdown muestra saltos seguros; JSON/CSV conservan rangos y contenido.

Multilínea no se combina con --state ni con --format json. Usar --format auto para
JSONL mezclado con texto. Unir EOF y trazas de ejecuciones incrementales requeriría
persistir eventos pendientes, no implementado aquí: se rechaza la combinación.
Para resultados reproducibles analizar archivos estables, no una traza en escritura.

Pruebas: Python/Java/Exception, encabezados indentados, separación de INFO, JSONL,
PRI syslog, límites, streaming, rangos y diferencia ocurrencias/eventos/inferencias.

Validación de entrega: 236 pruebas locales y remotas aprobadas; ver el detalle
en la guía consolidada y el smoke test de la distribución instalada.

Revalidación del 10/12/2026: implementación 1.3.0 ya publicada, 236 pruebas
aprobadas desde copia limpia e instalación del wheel original verificada.
La [guía consolidada](GUIA-CONSOLIDADA.md) registra el alcance, la fecha de cada
comprobación y un ejemplo combinado de las mejoras 18/19.
