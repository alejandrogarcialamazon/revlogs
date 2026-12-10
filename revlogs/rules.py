"""Reglas declarativas validadas y perfiles explícitos sin ejecución de código."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .models import Severity

_ID = re.compile(r"[a-z][a-z0-9_.-]{0,63}\Z")


@dataclass(frozen=True)
class RuleSpec:
    id: str
    description: str
    severity: Severity
    pattern: str
    kind: str = "literal"
    exclude: tuple[str, ...] = ()
    source: str = "custom"

    def __post_init__(self) -> None:
        if not _ID.fullmatch(self.id) or self.id.startswith("revlogs."):
            raise ValueError("Identificador de regla inválido o reservado")
        if not self.description.strip() or len(self.description) > 256:
            raise ValueError("Descripción de regla requerida, máximo 256 caracteres")
        if not isinstance(self.severity, Severity) or self.kind not in {
            "literal",
            "regex",
        }:
            raise ValueError("Severidad o tipo de regla inválidos")
        if not self.pattern or len(self.pattern) > 4096:
            raise ValueError("Patrón de regla requerido, máximo 4096 caracteres")
        if len(self.exclude) > 16 or any(not x or len(x) > 256 for x in self.exclude):
            raise ValueError(
                "Máximo 16 exclusiones literales no vacías de 256 caracteres"
            )

    @property
    def expression(self) -> str:
        return re.escape(self.pattern) if self.kind == "literal" else self.pattern


def parse_rules(raw: object) -> list[RuleSpec]:
    if not isinstance(raw, list) or len(raw) > 64:
        raise ValueError("rules debe ser una lista de hasta 64 tablas")
    rules = []
    required = {"id", "description", "severity", "pattern"}
    for record in raw:
        if (
            not isinstance(record, dict)
            or not required <= set(record)
            or set(record) - required - {"kind", "exclude"}
        ):
            raise ValueError("Campos de regla faltantes o desconocidos")
        if any(not isinstance(record[key], str) for key in required) or not isinstance(
            record.get("kind", "literal"), str
        ):
            raise ValueError("Los campos de regla deben ser cadenas")
        exclusions = record.get("exclude", [])
        if not isinstance(exclusions, list) or not all(
            isinstance(value, str) for value in exclusions
        ):
            raise ValueError("exclude de regla debe ser lista de cadenas")
        try:
            severity = Severity(record["severity"])
        except ValueError as exc:
            raise ValueError("Severidad de regla debe ser ERROR o WARNING") from exc
        rules.append(
            RuleSpec(
                record["id"],
                record["description"],
                severity,
                record["pattern"],
                record.get("kind", "literal"),
                tuple(exclusions),
            )
        )
    if len({rule.id for rule in rules}) != len(rules):
        raise ValueError("Identificadores de regla duplicados")
    return rules


PROFILES: Mapping[str, tuple[RuleSpec, ...]] = {
    "nginx": (
        RuleSpec(
            "nginx.error",
            "Nivel de error nginx entre corchetes",
            Severity.ERROR,
            r"\[(?:emerg|alert|crit|error)\]",
            "regex",
            source="profile:nginx",
        ),
        RuleSpec(
            "nginx.warning",
            "Nivel warning nginx",
            Severity.WARNING,
            "[warn]",
            source="profile:nginx",
        ),
        RuleSpec(
            "nginx.upstream_timeout",
            "Timeout del upstream nginx",
            Severity.ERROR,
            "upstream timed out",
            source="profile:nginx",
        ),
    ),
    "ssh": (
        RuleSpec(
            "ssh.failed_password",
            "Autenticación SSH fallida",
            Severity.ERROR,
            "Failed password",
            source="profile:ssh",
        ),
        RuleSpec(
            "ssh.invalid_user",
            "Usuario SSH inválido",
            Severity.ERROR,
            "Invalid user",
            source="profile:ssh",
        ),
        RuleSpec(
            "ssh.connection_closed",
            "Conexión SSH cerrada",
            Severity.WARNING,
            "Connection closed by",
            source="profile:ssh",
        ),
    ),
    "python": (
        RuleSpec(
            "python.traceback",
            "Inicio de traceback Python",
            Severity.ERROR,
            r"(?m:^Traceback \(most recent call last\):)",
            "regex",
            source="profile:python",
        ),
        RuleSpec(
            "python.exception",
            "Clase de excepción Python",
            Severity.ERROR,
            r"\b(?:[A-Za-z_][A-Za-z0-9_.]{0,100})?(?:Error|Exception)\b",
            "regex",
            source="profile:python",
        ),
        RuleSpec(
            "python.deprecated",
            "Advertencia de API obsoleta Python",
            Severity.WARNING,
            "DeprecationWarning",
            source="profile:python",
        ),
    ),
}


def resolve_rules(
    profiles: Sequence[str], rules: Sequence[RuleSpec]
) -> tuple[RuleSpec, ...]:
    selected: list[RuleSpec] = []
    for name in dict.fromkeys(profiles):
        if name not in PROFILES:
            raise ValueError("Perfil desconocido; usar nginx, ssh o python")
        selected.extend(PROFILES[name])
    selected.extend(rules)
    if len(selected) > 64 or len({rule.id for rule in selected}) != len(selected):
        raise ValueError("Identificadores de regla duplicados o más de 64 reglas")
    return tuple(selected)
