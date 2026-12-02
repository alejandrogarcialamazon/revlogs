"""Checkpoints tipados, privados y durables con verificación completa por bloques."""

import fcntl
import hashlib
import json
import os
import re
import secrets
import stat
from pathlib import Path
from types import TracebackType
from typing import Protocol, TypedDict

from .input_formats import InputFormatError
from .limits import ResourceLimitError, ScanBudget
from .safe_io import LogSource

MAX_STATE_BYTES = 4 * 1024 * 1024
BLOCK_BYTES = 1024 * 1024
_HEX = re.compile(r"[0-9a-f]{64}\Z")


class Entry(TypedDict):
    identity: list[int]
    offset: int
    lines: int
    digest: str


class Digest(Protocol):
    def update(self, data: bytes, /) -> None: ...
    def hexdigest(self) -> str: ...


def _object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Estado con claves duplicadas")
        result[key] = value
    return result


def _integer(value: object, maximum: int = 2**63 - 1) -> bool:
    return type(value) is int and 0 <= value <= maximum


def _directory(path: Path, create: bool) -> int:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open("/", flags)
    try:
        for part in path.parts[1:]:
            if create:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            next_fd = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        return fd
    except BaseException:
        os.close(fd)
        raise


def _regular(fd: int) -> os.stat_result:
    info = os.fstat(fd)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or info.st_uid != os.getuid()
    ):
        raise ValueError(
            "Estado y lock deben ser archivos regulares propios sin enlaces"
        )
    return info


class Checkpoints:
    """Mantiene el lock hasta terminar reportes y guardar el estado.

    v1 se puede inspeccionar; para analizar se requiere reset explícito a v2.
    No almacena contenido del log, únicamente identidad, posición y SHA-256.
    """

    def __init__(self, path: Path, *, reset: bool = False, create: bool = True) -> None:
        self.path = Path(os.path.abspath(path.expanduser()))
        self.lock_path = self.path.with_name(self.path.name + ".lock")
        self.entries: dict[str, Entry] = {}
        self.signature: str | None = None
        self.version = 2
        self.fd: int | None = None
        self._directory_fd: int | None = None
        self._reset = reset
        self._create = create
        self._identity: tuple[int, int] | None = None
        self._active: dict[str, Digest] = {}

    def __enter__(self) -> "Checkpoints":
        if self.fd is not None:
            raise ValueError("El mismo estado ya tiene un contexto activo")
        self.entries.clear()
        self._active.clear()
        self.signature = None
        self.version = 2
        self._identity = None
        directory = _directory(self.path.parent, self._create)
        self._directory_fd = directory
        try:
            self.fd = os.open(
                self.lock_path.name,
                os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                0o600,
                dir_fd=directory,
            )
            _regular(self.fd)
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.fchmod(self.fd, 0o600)
            try:
                state_fd = os.open(
                    self.path.name,
                    os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                    dir_fd=directory,
                )
            except FileNotFoundError:
                if not self._create:
                    raise
                return self
            with os.fdopen(state_fd, "rb") as stream:
                info = _regular(stream.fileno())
                self._identity = (info.st_dev, info.st_ino)
                if not self._reset:
                    if info.st_size > MAX_STATE_BYTES:
                        raise ValueError("Estado incremental supera 4 MiB")
                    self._load(stream.read(MAX_STATE_BYTES + 1))
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def _load(self, raw: bytes) -> None:
        if len(raw) > MAX_STATE_BYTES:
            raise ValueError("Estado incremental supera 4 MiB")
        try:
            data = json.loads(raw, object_pairs_hook=_object)
        except (ValueError, UnicodeError, RecursionError) as exc:
            raise ValueError(
                "Estado incremental inválido; use --state-action reset"
            ) from exc
        if not isinstance(data, dict) or set(data) != {"version", "signature", "files"}:
            raise ValueError("Esquema de estado inválido")
        if type(data["version"]) is not int or data["version"] not in (1, 2):
            raise ValueError("Versión de estado desconocida")
        files, signature = data["files"], data["signature"]
        if (
            not isinstance(files, dict)
            or (
                signature is not None
                and (not isinstance(signature, str) or not _HEX.fullmatch(signature))
            )
            or (files and signature is None)
        ):
            raise ValueError("Archivos o firma de estado inválidos")
        self.version = data["version"]
        digest_key = "digest" if self.version == 2 else "prefix"
        for path, value in files.items():
            if (
                not isinstance(path, str)
                or "\x00" in path
                or not Path(path).is_absolute()
                or os.path.normpath(path) != path
            ):
                raise ValueError("Ruta de checkpoint inválida")
            if not isinstance(value, dict) or set(value) != {
                "identity",
                "offset",
                "lines",
                digest_key,
            }:
                raise ValueError("Campos de checkpoint inválidos")
            identity = value["identity"]
            if (
                not isinstance(identity, list)
                or len(identity) != 2
                or not all(_integer(x, 2**64 - 1) for x in identity)
            ):
                raise ValueError("Identidad de checkpoint inválida")
            offset, lines, digest = value["offset"], value["lines"], value[digest_key]
            if (
                not _integer(offset)
                or not _integer(lines)
                or lines > offset
                or ((offset == 0) != (lines == 0))
            ):
                raise ValueError("Posición de checkpoint inválida")
            if not isinstance(digest, str) or not _HEX.fullmatch(digest):
                raise ValueError("Hash de checkpoint inválido")
            self.entries[path] = Entry(
                identity=identity, offset=offset, lines=lines, digest=digest
            )
        self.signature = signature

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        for name in ("fd", "_directory_fd"):
            fd = getattr(self, name)
            if fd is not None:
                os.close(fd)
                setattr(self, name, None)
        self._active.clear()

    def bind(self, signature: str) -> None:
        if self.version != 2:
            raise ValueError(
                "Estado v1: inspeccione y ejecute --state-action reset para migrar a v2"
            )
        if not _HEX.fullmatch(signature):
            raise ValueError("Firma de reglas inválida")
        if self.entries and self.signature != signature:
            raise ValueError(
                "Las reglas cambiaron; use otro --state o --state-action reset"
            )
        self.signature = signature

    def _hash(
        self, source: LogSource, offset: int, budget: ScanBudget | None
    ) -> Digest:
        if budget is not None and offset > budget.limits.max_file_bytes:
            raise ResourceLimitError(
                "Verificación incremental supera bytes por archivo"
            )
        digest = hashlib.sha256()
        position = source.stream.tell()
        try:
            source.stream.seek(0)
            remaining = offset
            while remaining:
                size = min(BLOCK_BYTES, remaining)
                if budget is not None:
                    size = min(
                        size,
                        max(0, budget.limits.max_total_bytes - budget.bytes_read) + 1,
                    )
                block = source.stream.read(size)
                if not block:
                    raise InputFormatError(
                        "Archivo truncado durante verificación", "checkpoint_changed"
                    )
                if budget is not None:
                    budget.bytes_read += len(block)
                    if budget.bytes_read > budget.limits.max_total_bytes:
                        raise ResourceLimitError(
                            "Límite global durante verificación incremental",
                            stop_scan=True,
                        )
                digest.update(block)
                remaining -= len(block)
            return digest
        finally:
            source.stream.seek(position)

    def start(
        self, source: LogSource, *, budget: ScanBudget | None = None
    ) -> tuple[int, int]:
        if self.version != 2:
            raise ValueError("Estado v1: use --state-action reset")
        if source.compression != "none":
            raise ValueError("El modo incremental requiere archivos sin comprimir")
        info = os.fstat(source.stream.fileno())
        key = str(source.path.absolute())
        entry = self.entries.get(key)
        digest: Digest = hashlib.sha256()
        offset, lines = 0, 0
        if (
            entry is not None
            and [info.st_dev, info.st_ino] == entry["identity"]
            and info.st_size >= entry["offset"]
        ):
            candidate = self._hash(source, entry["offset"], budget)
            if candidate.hexdigest() == entry["digest"]:
                offset, lines, digest = entry["offset"], entry["lines"], candidate
        self._active[key] = digest
        return offset, lines

    def consume(self, source: LogSource, data: bytes) -> None:
        self._active[str(source.path.absolute())].update(data)

    def record(
        self, source: LogSource, lines: int, *, budget: ScanBudget | None = None
    ) -> None:
        key = str(source.path.absolute())
        offset = source.stream.tell()
        digest = self._hash(source, offset, budget).hexdigest()
        if digest != self._active[key].hexdigest():
            raise InputFormatError(
                "Archivo reescrito durante análisis; checkpoint sin avanzar",
                "checkpoint_changed",
            )
        info = os.fstat(source.stream.fileno())
        self.entries[key] = Entry(
            identity=[info.st_dev, info.st_ino],
            offset=offset,
            lines=lines,
            digest=digest,
        )

    def inspect(self) -> dict[str, object]:
        return {
            "version": self.version,
            "file_count": len(self.entries),
            "files": [
                {"path": path, "offset": entry["offset"], "lines": entry["lines"]}
                for path, entry in sorted(self.entries.items())
            ],
        }

    def prune(self) -> int:
        if self.version != 2:
            raise ValueError("Estado v1: use --state-action reset")
        removed = []
        for path, entry in self.entries.items():
            try:
                info = Path(path).lstat()
            except FileNotFoundError:
                removed.append(path)
                continue
            if (
                not stat.S_ISREG(info.st_mode)
                or [info.st_dev, info.st_ino] != entry["identity"]
            ):
                removed.append(path)
        for path in removed:
            del self.entries[path]
        return len(removed)

    def save(self) -> None:
        if self._directory_fd is None or self.fd is None:
            raise ValueError("Guardar estado requiere lock activo")
        if self.version != 2:
            raise ValueError("Estado v1: use --state-action reset")
        data = json.dumps(
            {"version": 2, "signature": self.signature, "files": self.entries},
            sort_keys=True,
        ).encode()
        if len(data) > MAX_STATE_BYTES:
            raise ValueError("Estado incremental supera 4 MiB")
        try:
            info = os.stat(
                self.path.name, dir_fd=self._directory_fd, follow_symlinks=False
            )
            current: tuple[int, int] | None = (info.st_dev, info.st_ino)
        except FileNotFoundError:
            current = None
        if current != self._identity:
            raise ValueError("El estado cambió fuera del lock; no se sobrescribe")
        name = ".revlogs-state-" + secrets.token_hex(16)
        fd = os.open(
            name,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o600,
            dir_fd=self._directory_fd,
        )
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(
                name,
                self.path.name,
                src_dir_fd=self._directory_fd,
                dst_dir_fd=self._directory_fd,
            )
            info = os.stat(
                self.path.name, dir_fd=self._directory_fd, follow_symlinks=False
            )
            self._identity = (info.st_dev, info.st_ino)
            os.fsync(self._directory_fd)
        finally:
            try:
                os.unlink(name, dir_fd=self._directory_fd)
            except FileNotFoundError:
                pass
