"""Protección transaccional del estado operativo de PowerFactory.

El guard no crea, activa ni elimina objetos. Solo toma una copia de atributos
operativos ya existentes y, al salir del contexto, restaura los que cambiaron.
La restauración es *best effort*: un fallo no impide intentar los atributos
restantes y queda reflejado en :class:`StateGuardReport`.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

# Lista cerrada y deliberadamente conservadora. Corresponde a escrituras que
# realiza actualmente el pipeline (contingencias, transferencia y curva PV),
# más los setpoints eléctricos importables por ``bridge.data_import``.
DEFAULT_OPERATIONAL_ATTRIBUTES: dict[str, tuple[str, ...]] = {
    "buses": ("outserv",),
    "lines": ("outserv",),
    "transformers": ("outserv",),
    "generators": ("outserv", "pgini", "qgini", "usetp"),
    "loads": (
        "outserv",
        "scale",
        "scale0",
        "pscale",
        "qscale",
        "plini",
        "qlini",
    ),
    "couplers": ("outserv", "on_off", "i_on", "iStatus", "nstatus"),
    "feeders": ("outserv",),
    "commands_ldf": (
        "iopt_net",
        "iopt_lim",
        "iopt_lev",
        "iopt_pq",
        "iopt_tem",
        "i_start",
        "iopt_init",
    ),
    "commands_shc": ("iopt_mde", "iopt_allbus"),
}


@dataclass(frozen=True)
class StateGuardIssue:
    """Problema concreto encontrado al capturar o restaurar un atributo."""

    phase: str
    group: str
    object_name: str
    object_class: str
    attribute: str
    detail: str


@dataclass
class StateGuardReport:
    """Resultado auditable de una transacción de estado."""

    status: str = "not_started"
    objects_seen: int = 0
    attributes_captured: int = 0
    attributes_restored: int = 0
    attributes_unchanged: int = 0
    attributes_missing: int = 0
    capture_errors: list[StateGuardIssue] = field(default_factory=list)
    restore_errors: list[StateGuardIssue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True cuando la captura y restauración terminaron sin errores."""

        return self.status == "restored" and not self.capture_errors and not self.restore_errors

    @property
    def restoration_complete(self) -> bool:
        """Indica si cada atributo capturado quedó restaurado o no cambió."""

        processed = self.attributes_restored + self.attributes_unchanged
        return (
            self.status == "restored"
            and processed == self.attributes_captured
            and not self.capture_errors
            and not self.restore_errors
        )

    def to_dict(self) -> dict[str, Any]:
        """Serializa el informe sin incluir referencias a objetos PowerFactory."""

        return {
            "status": self.status,
            "ok": self.ok,
            "restoration_complete": self.restoration_complete,
            "objects_seen": self.objects_seen,
            "attributes_captured": self.attributes_captured,
            "attributes_restored": self.attributes_restored,
            "attributes_unchanged": self.attributes_unchanged,
            "attributes_missing": self.attributes_missing,
            "capture_errors": [asdict(issue) for issue in self.capture_errors],
            "restore_errors": [asdict(issue) for issue in self.restore_errors],
        }


class StateRestorationError(RuntimeError):
    """Restauración incompleta cuando el guard se usa en modo estricto."""

    def __init__(self, report: StateGuardReport) -> None:
        self.report = report
        super().__init__(
            "PowerFactory no pudo restaurar todo el estado operativo "
            f"({len(report.restore_errors)} errores)"
        )


class StateCaptureError(RuntimeError):
    """Captura incompleta antes de ejecutar una transacción estricta."""

    def __init__(self, report: StateGuardReport) -> None:
        self.report = report
        super().__init__(
            "PowerFactory no pudo capturar todo el estado operativo "
            f"({len(report.capture_errors)} errores)"
        )


@dataclass(frozen=True)
class _Snapshot:
    group: str
    obj: Any
    object_name: str
    object_class: str
    attribute: str
    value: Any


_MISSING = object()


def _object_name(obj: Any) -> str:
    try:
        name = getattr(obj, "loc_name")
    except Exception:
        name = None
    if name not in (None, ""):
        return str(name)
    try:
        return str(obj.GetFullName())
    except Exception:
        return f"<{type(obj).__name__}>"


def _object_class(obj: Any) -> str:
    try:
        value = obj.GetClassName()
        if value:
            return str(value)
    except Exception:
        pass
    return type(obj).__name__


def _copy_value(value: Any) -> Any:
    try:
        return copy.deepcopy(value)
    except Exception:
        return value


def _read_attribute(obj: Any, attribute: str) -> tuple[Any, str | None]:
    """Devuelve ``(valor, error)``; ``_MISSING`` representa atributo ausente."""

    has_attribute = getattr(obj, "HasAttribute", None)
    if callable(has_attribute):
        try:
            if not bool(has_attribute(attribute)):
                return _MISSING, None
        except Exception:
            # Algunos wrappers exponen HasAttribute pero no lo implementan para
            # todos los tipos. Se continúa con acceso directo/GetAttribute.
            pass

    direct_error: Exception | None = None
    direct_missing = False
    try:
        return getattr(obj, attribute), None
    except AttributeError:
        direct_missing = True
    except Exception as exc:
        direct_error = exc

    getter = getattr(obj, "GetAttribute", None)
    if callable(getter):
        try:
            return getter(attribute), None
        except Exception as exc:
            if direct_error is not None:
                return _MISSING, f"getattr: {direct_error}; GetAttribute: {exc}"
            if direct_missing:
                return _MISSING, None
            if not isinstance(exc, AttributeError):
                return _MISSING, f"GetAttribute: {exc}"

    if direct_error is not None:
        return _MISSING, f"getattr: {direct_error}"
    return _MISSING, None


def _write_attribute(obj: Any, attribute: str, value: Any) -> str | None:
    """Restaura mediante SetAttribute y cae a setattr; devuelve error o None."""

    errors: list[str] = []
    setter = getattr(obj, "SetAttribute", None)
    if callable(setter):
        try:
            result = setter(attribute, value)
            # La API normalmente devuelve None/0. Un código no cero indica fallo.
            if result in (None, 0):
                return None
            errors.append(f"SetAttribute devolvió {result!r}")
        except Exception as exc:
            errors.append(f"SetAttribute: {exc}")

    try:
        setattr(obj, attribute, value)
        return None
    except Exception as exc:
        errors.append(f"setattr: {exc}")
    return "; ".join(errors)


def _values_equal(current: Any, original: Any) -> bool:
    if current is original:
        return True
    if isinstance(current, (int, float)) and isinstance(original, (int, float)):
        try:
            return math.isclose(float(current), float(original), rel_tol=1e-12, abs_tol=1e-12)
        except (TypeError, ValueError):
            pass
    try:
        result = current == original
        return bool(result) if isinstance(result, (bool, int)) else False
    except Exception:
        return False


class PowerFactoryStateGuard:
    """Context manager que preserva/restaura un conjunto acotado de atributos.

    Parameters
    ----------
    groups:
        Mapa ``nombre_grupo -> objetos``. No se consulta ni modifica la
        jerarquía del proyecto.
    attributes:
        Mapa por grupo. Si se omite usa :data:`DEFAULT_OPERATIONAL_ATTRIBUTES`.
    strict:
        Si es True, una restauración incompleta genera
        :class:`StateRestorationError`, salvo que ya exista una excepción en el
        cuerpo del contexto (esa excepción original nunca se enmascara).
    """

    def __init__(
        self,
        groups: Mapping[str, Iterable[Any]],
        *,
        attributes: Mapping[str, Sequence[str]] | None = None,
        strict: bool = False,
        logger: Any = None,
    ) -> None:
        self._groups = {name: list(objects) for name, objects in groups.items()}
        source = attributes or DEFAULT_OPERATIONAL_ATTRIBUTES
        self._attributes = {name: tuple(values) for name, values in source.items()}
        self._strict = strict
        self._logger = logger
        self._snapshots: list[_Snapshot] = []
        self._restored = False
        self.report = StateGuardReport()

    def capture(self) -> StateGuardReport:
        """Captura una vez; llamadas posteriores no duplican snapshots."""

        if self.report.status != "not_started":
            return self.report

        seen_objects: set[int] = set()
        seen_attributes: set[tuple[int, str]] = set()
        for group, objects in self._groups.items():
            attributes = self._attributes.get(group, ())
            for obj in objects:
                object_id = id(obj)
                if object_id not in seen_objects:
                    seen_objects.add(object_id)
                    self.report.objects_seen += 1
                name = _object_name(obj)
                class_name = _object_class(obj)
                for attribute in attributes:
                    key = (object_id, attribute)
                    if key in seen_attributes:
                        continue
                    seen_attributes.add(key)
                    value, error = _read_attribute(obj, attribute)
                    if value is _MISSING:
                        if error:
                            self.report.capture_errors.append(
                                StateGuardIssue(
                                    phase="capture",
                                    group=group,
                                    object_name=name,
                                    object_class=class_name,
                                    attribute=attribute,
                                    detail=error,
                                )
                            )
                        else:
                            self.report.attributes_missing += 1
                        continue
                    self._snapshots.append(
                        _Snapshot(
                            group=group,
                            obj=obj,
                            object_name=name,
                            object_class=class_name,
                            attribute=attribute,
                            value=_copy_value(value),
                        )
                    )
                    self.report.attributes_captured += 1

        self.report.status = "captured"
        return self.report

    def restore(self) -> StateGuardReport:
        """Restaura en orden inverso y continúa después de cualquier fallo."""

        if self._restored:
            return self.report
        if self.report.status == "not_started":
            self.capture()

        for snapshot in reversed(self._snapshots):
            current, read_error = _read_attribute(snapshot.obj, snapshot.attribute)
            if current is not _MISSING and _values_equal(current, snapshot.value):
                self.report.attributes_unchanged += 1
                continue

            error = _write_attribute(snapshot.obj, snapshot.attribute, snapshot.value)
            if error is None:
                verified, verification_error = _read_attribute(
                    snapshot.obj, snapshot.attribute
                )
                if verified is not _MISSING and _values_equal(verified, snapshot.value):
                    self.report.attributes_restored += 1
                    continue
                if verification_error:
                    error = f"no se pudo verificar: {verification_error}"
                else:
                    error = (
                        "verificación distinta al valor capturado"
                        if verified is not _MISSING
                        else "atributo ausente después de restaurar"
                    )
            elif read_error:
                error = f"lectura previa: {read_error}; {error}"

            self.report.restore_errors.append(
                StateGuardIssue(
                    phase="restore",
                    group=snapshot.group,
                    object_name=snapshot.object_name,
                    object_class=snapshot.object_class,
                    attribute=snapshot.attribute,
                    detail=error,
                )
            )

        self._restored = True
        self.report.status = "restored"
        if self.report.restore_errors and self._logger is not None:
            self._logger.warning(
                "Restauración parcial del estado PowerFactory: %d errores",
                len(self.report.restore_errors),
            )
        return self.report

    def __enter__(self) -> PowerFactoryStateGuard:
        report = self.capture()
        if self._strict and report.capture_errors:
            raise StateCaptureError(report)
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> Literal[False]:
        report = self.restore()
        if self._strict and report.restore_errors and exc_type is None:
            raise StateRestorationError(report)
        return False


def groups_from_network_cache(cache: Any) -> dict[str, list[Any]]:
    """Adapta ``NetworkCache`` sin acoplar el guard a PowerFactoryBridge."""

    return {
        name: list(getattr(cache, name, None) or [])
        for name in (
            "buses",
            "lines",
            "transformers",
            "generators",
            "loads",
            "couplers",
            "feeders",
        )
    }


__all__ = [
    "DEFAULT_OPERATIONAL_ATTRIBUTES",
    "PowerFactoryStateGuard",
    "StateCaptureError",
    "StateGuardIssue",
    "StateGuardReport",
    "StateRestorationError",
    "groups_from_network_cache",
]
