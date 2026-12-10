# Mejora 19: ventanas temporales explícitas

Fecha: 01/12/2026. Versión: 1.3.0. Referencia vigente:
[guía consolidada](GUIA-CONSOLIDADA.md#filtros-por-fecha-y-hora).

--since incluye el inicio y --until excluye el final. Admite fecha ISO8601 o fecha
con hora hasta segundos/fracciones de hasta seis dígitos y offset. Fechas sin
offset usan --timezone (IANA, UTC por defecto); todas se comparan en UTC. Una
fecha local ambigua o inexistente por DST requiere offset explícito.

Se extrae la fecha de la primera línea del evento, del timestamp JSON configurable
o de syslog ISO8601. Los campos por defecto son timestamp/@timestamp/time/ts;
--timestamp-field admite campos anidados. Valores contradictorios o fechas
inválidas se registran, sin imprimir sus valores. Syslog tradicional requiere
--syslog-year explícito: no se adivina el año del archivo.

Con ventana activa, --undated error (predeterminado) produce código 2 ante eventos
sin fecha; include/exclude permite elegir otra política. Fechas inválidas siempre
son bloqueantes con filtro, incluso con include. Sin filtro, al agrupar son avisos
que --strict hace bloqueantes; no se descarta su clasificación por severidad.

No se asume orden cronológico; se recorren todas las entradas dentro del presupuesto.
Las métricas distinguen eventos seleccionados, filtrados, sin fecha y fecha inválida.
TOML y --check-config admiten todas las opciones nuevas. Cambiar ventana/opciones
activas invalida la firma incremental: usar otro estado o reset explícito.

Pruebas: límites de ventana, offsets, UTC/local, DST, JSON anidado/contradictorio,
fechas no válidas, RFC5424, syslog con año, orden irregular y checkpoint sin avance
ante error de fecha. Se prueba el pipeline combinado desde el wheel instalado.

Validación de entrega: 236 pruebas locales y remotas aprobadas; ver el detalle
en la guía consolidada y el smoke test de la distribución instalada.

Revalidación del 10/12/2026: implementación 1.3.0 ya publicada, 236 pruebas
aprobadas desde copia limpia e instalación del wheel original verificada.
La [guía consolidada](GUIA-CONSOLIDADA.md) registra el alcance, la fecha de cada
comprobación y un ejemplo combinado de las mejoras 18/19.
