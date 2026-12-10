"""Evaluación conjunta aislada; totales por unión y atribución independiente."""

import multiprocessing
import re
import warnings
from collections import OrderedDict
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from multiprocessing.connection import Connection

from .matching import Counter, Counts, RegexWorker, SearchError, count_rules
from .models import RuleResult, Severity
from .rules import RuleSpec


@dataclass(frozen=True)
class SearchRule:
    id: str
    expression: str
    severity: Severity
    exclude: tuple[str, ...] = ()
    named: bool = False


@dataclass(frozen=True)
class RuleHit:
    id: str
    occurrences: int


def _combined(rules: Sequence[SearchRule]) -> dict[Severity, re.Pattern[str]]:
    return {
        severity: re.compile(
            "|".join(
                f"(?:{rule.expression})" for rule in rules if rule.severity == severity
            ),
            re.I,
        )
        for severity in Severity
        if any(rule.severity == severity for rule in rules)
    }


def _worker(
    connection: Connection, rules: tuple[SearchRule, ...], memory_mib: int
) -> None:
    try:
        import resource

        cap = memory_mib * 1024**2
        _, hard = resource.getrlimit(resource.RLIMIT_AS)
        if hard != resource.RLIM_INFINITY:
            cap = min(cap, hard)
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
        compiled = {}
        try:
            with warnings.catch_warnings():
                # Python 3.10 advierte sobre flags globales anidados; 3.11+ los rechaza.
                warnings.simplefilter("error", DeprecationWarning)
                for rule in rules:
                    pattern = re.compile(rule.expression, re.I)
                    if pattern.search("") or (rule.named and pattern.groups):
                        raise ValueError(
                            "Regex de regla vacía o con capturas; usar grupos (?:...)"
                        )
                    compiled[rule.id] = pattern
                initial = _combined(rules)
        except (re.error, ValueError, RecursionError, MemoryError, DeprecationWarning):
            connection.send(
                (
                    "invalid",
                    "Reglas inválidas; revisar regex sin capturas y flags locales",
                )
            )
            return
        folded_excludes = {
            rule.id: tuple(x.casefold() for x in rule.exclude) for rule in rules
        }
        cache: OrderedDict[tuple[str, ...], dict[Severity, re.Pattern[str]]] = (
            OrderedDict()
        )
        cache[tuple(rule.id for rule in rules)] = initial
        re.purge()
        connection.send(("ready", ""))
        while True:
            text = connection.recv()
            folded = text.casefold()
            active = tuple(
                rule
                for rule in rules
                if not any(x in folded for x in folded_excludes[rule.id])
            )
            key = tuple(rule.id for rule in active)
            combined = cache.get(key)
            if combined is None:
                combined = _combined(active)
                cache[key] = combined
                re.purge()
                if len(cache) > 8:
                    cache.popitem(last=False)
            else:
                cache.move_to_end(key)
            counts = count_rules(combined, text)
            hits = [
                (
                    rule.id,
                    sum(
                        1
                        for match in compiled[rule.id].finditer(text)
                        if match.end() > match.start()
                    ),
                )
                for rule in active
            ]
            connection.send(
                (
                    "result",
                    {key.value: value for key, value in counts.items()},
                    [(identifier, count) for identifier, count in hits if count],
                )
            )
    except (EOFError, BrokenPipeError):
        pass
    except BaseException:
        try:
            connection.send(("failure", "No se pudo evaluar las reglas"))
        except (OSError, MemoryError):
            pass
    finally:
        connection.close()


class RuleWorker(RegexWorker):
    def __init__(
        self, rules: tuple[SearchRule, ...], timeout: float, memory_mib: int
    ) -> None:
        self.timeout = timeout
        context = multiprocessing.get_context("spawn")
        self.connection, child = context.Pipe()
        self.process = context.Process(
            target=_worker, args=(child, rules, memory_mib), daemon=True
        )
        try:
            self.process.start()
            child.close()
            if not self.connection.poll(5):
                raise ValueError("Timeout de compilación de reglas")
            message = self.connection.recv()
            if message[0] != "ready":
                raise ValueError(
                    "Reglas inválidas; revisar regex sin capturas y flags locales"
                )
        except (EOFError, OSError) as exc:
            child.close()
            self.close()
            raise ValueError(
                "Worker de reglas no disponible durante la compilación"
            ) from exc
        except BaseException:
            child.close()
            self.close()
            raise

    def evaluate(self, text: str) -> tuple[Counts, tuple[RuleHit, ...]]:
        try:
            self.connection.send(text)
            if not self.connection.poll(self.timeout):
                raise SearchError(
                    "Tiempo máximo de reglas por evento excedido", "regex_timeout"
                )
            message = self.connection.recv()
            if message[0] != "result":
                raise SearchError("El worker de reglas no pudo completar la búsqueda")
            return (
                {Severity(key): int(value) for key, value in message[1].items()},
                tuple(RuleHit(identifier, count) for identifier, count in message[2]),
            )
        except (EOFError, OSError) as exc:
            if isinstance(exc, SearchError):
                raise
            raise SearchError("Worker de reglas no disponible") from exc


class RuleCounter:
    def __init__(self, worker: RuleWorker) -> None:
        self.worker = worker
        self.last_hits: tuple[RuleHit, ...] = ()

    def reset(self) -> None:
        self.last_hits = ()

    def __call__(self, text: str) -> Counts:
        counts, self.last_hits = self.worker.evaluate(text)
        return counts


class RuleMatcher:
    def __init__(
        self,
        errors: Sequence[str],
        warnings: Sequence[str],
        *,
        error_literals: Sequence[str],
        warning_literals: Sequence[str],
        rules: tuple[RuleSpec, ...],
        disabled: Sequence[str],
        timeout: float,
        memory_mib: int,
    ) -> None:
        if not 0 < timeout <= 60 or not 64 <= memory_mib <= 4096:
            raise ValueError("Timeout debe ser (0,60] y memoria regex 64–4096 MiB")
        legacy = (*errors, *warnings, *error_literals, *warning_literals)
        if len(legacy) + len(rules) > 64 or any(
            not value or len(value) > 4096 for value in legacy
        ):
            raise ValueError("Máximo 64 entradas de búsqueda de 4096 caracteres")
        if set(disabled) - {rule.id for rule in rules}:
            raise ValueError(
                "Solo pueden desactivarse reglas identificadas seleccionadas"
            )
        self.rules: list[SearchRule] = []
        self.catalogue: list[RuleResult] = []
        for severity, patterns, literals in [
            (Severity.ERROR, errors, error_literals),
            (Severity.WARNING, warnings, warning_literals),
        ]:
            expressions = [*patterns, *(re.escape(value) for value in literals)]
            if expressions:
                identifier = "revlogs." + severity.value.lower()
                self.rules.append(
                    SearchRule(
                        identifier, "|".join(f"(?:{x})" for x in expressions), severity
                    )
                )
                self.catalogue.append(
                    RuleResult(
                        identifier,
                        "Patrones y literales de " + severity.value,
                        severity,
                        "legacy",
                    )
                )
        for rule in rules:
            enabled = rule.id not in disabled
            self.catalogue.append(
                RuleResult(
                    rule.id, rule.description, rule.severity, rule.source, enabled
                )
            )
            if enabled:
                self.rules.append(
                    SearchRule(
                        rule.id, rule.expression, rule.severity, rule.exclude, True
                    )
                )
        if not self.rules:
            raise ValueError("No hay reglas de búsqueda activas")
        self.catalogue.extend(
            [
                RuleResult(
                    "revlogs.structured_error",
                    "Nivel estructurado ERROR",
                    Severity.ERROR,
                    "builtin",
                ),
                RuleResult(
                    "revlogs.structured_warning",
                    "Nivel estructurado WARNING",
                    Severity.WARNING,
                    "builtin",
                ),
                RuleResult(
                    "revlogs.traceback",
                    "Error inferido de traza",
                    Severity.ERROR,
                    "builtin",
                ),
            ]
        )
        self.timeout, self.memory_mib = timeout, memory_mib
        worker = RuleWorker(tuple(self.rules), timeout, memory_mib)
        worker.close()

    @contextmanager
    def session(self) -> Iterator[Counter]:
        worker = RuleWorker(tuple(self.rules), self.timeout, self.memory_mib)
        try:
            yield RuleCounter(worker)
        finally:
            worker.close()
