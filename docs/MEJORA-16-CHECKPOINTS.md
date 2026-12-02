# Mejora 16: robustez y administración del estado incremental

Fecha: 01/12/2026. Versión: 1.2.0. Procedimiento vigente y migración:
[guía consolidada](GUIA-CONSOLIDADA.md#checkpoints-v2-y-administración).

Antes se comparaban solo 4096 bytes y se aceptaban entradas de estado parcialmente
validadas. Un archivo reescrito después del prefijo podía quedar sin reclasificar.
Ahora se verifica SHA-256 completo por bloques antes de reanudar y al confirmar,
con presupuesto de lectura y comparación contra los bytes efectivamente leídos.

El esquema v2 tiene campos y tipos estrictos. Estado/lock requieren archivos
regulares propios y sin enlaces; apertura anclada por descriptores, bloqueo,
reemplazo atómico y fsync de archivo/directorio. Sustituciones externas del estado
se rechazan. No avanza ante errores operativos o fallo de reportes.

--state-action show|reset|prune permite consultar, reiniciar y eliminar posiciones
obsoletas sin escanear logs. v1 se puede inspeccionar, pero requiere reset explícito
para analizar con v2; esto vuelve a contar desde el inicio. No existe migración
silenciosa capaz de certificar bytes que el esquema anterior nunca verificó.

Pruebas de regresión: reescritura central conservando tamaño/prefijo/cola, mutación
durante parseo, límites de verificación, esquema/campos duplicados, symlink/FIFO/
hardlink, cambios fuera del lock, reemplazo fallido, fallo de reporte,
show/reset/prune, migración explícita y cambio de reglas. Se conservan las pruebas
previas de append, rotación, truncamiento, líneas incompletas y bloqueo concurrente.

Resultado de entrega: suite de 195 pruebas aprobada localmente y en Python3.10;
Ruff, mypy y distribución instalada correctos. Ver validación en la guía consolidada.

Se corrige además el control de límites de líneas sin terminador: sus bytes se
contabilizan y validan antes de dejarlas pendientes para la próxima ejecución.
