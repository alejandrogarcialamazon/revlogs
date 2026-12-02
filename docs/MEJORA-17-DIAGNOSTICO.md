# Mejora 17: diagnóstico de CLI y documentación consolidada

Fecha: 01/12/2026. Versión: 1.2.0. Referencia operativa:
[guía consolidada](GUIA-CONSOLIDADA.md).

--version informa la única versión definida en el paquete, compartida con los
metadatos de distribución. --check-config valida TOML y opciones efectivas sin
analizar logs ni modificar reportes/estados. --show-config agrega JSON sanitizado:
booleanos, límites y opciones enumeradas visibles; rutas y listas ocultas con
cantidad de elementos. CLI > TOML > predeterminados.

Se comprueban regex aisladas, límites, encoding, incompatibilidades conocidas y
sintaxis de destinos. Accesibilidad, contenido real y espacio libre no se verifican.
Los diagnósticos son excluyentes con la administración del estado. Help/version
no dependen de poder abrir el TOML. Errores de regex no imprimen el patrón.

El README se actualiza y la guía consolidada reúne selección, formatos, gzip,
codificaciones, límites, privacidad, estado v2/migración, reportes y distribución.
Las guías anteriores enlazan a la referencia vigente para separar historia y uso
actual. El TOML activo se excluye del scan para no contar sus reglas/literales.

Pruebas: precedencia real, ausencia de efectos, ocultamiento de valores y rutas,
regex/esquemas/encoding/límites inválidos, sintaxis de salidas, exclusión de modos,
version sin TOML accesible, config fuera del scan y CLI del wheel instalado.

Resultado de entrega: suite de 195 pruebas aprobada localmente y en Python3.10;
Ruff, mypy y distribución instalada correctos. Ver validación en la guía consolidada.
