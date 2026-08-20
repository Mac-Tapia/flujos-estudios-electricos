"""Criterios normativos por estado operativo.

El perfil COES PR-08 distingue operacion normal, contingencia N-1, evaluacion
dinamica, alerta, situacion excepcional y cribado de planificacion. Las
propiedades historicas de :class:`NormProfile` y el argumento ``contingency``
se conservan para no romper los estudios existentes.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from flujos import config as app_config


class OperationalState(str, Enum):
    """Estados para los que un perfil puede declarar criterios diferentes."""

    NORMAL = "normal"
    CONTINGENCY_N1 = "contingency_n1"
    DYNAMIC_CONTINGENCY = "dynamic_contingency"
    ALERT = "alert"
    EXCEPTIONAL = "exceptional"
    PLANNING_SCREEN = "planning_screen"


# Alias descriptivo para consumidores que ya usan el termino ``OperatingState``.
OperatingState = OperationalState
StateLike = OperationalState | str


@dataclass(frozen=True)
class VoltageBand:
    min: float
    max: float

    def __post_init__(self) -> None:
        if not math.isfinite(self.min) or not math.isfinite(self.max):
            raise ValueError("voltage limits must be finite")
        if self.min > self.max:
            raise ValueError("minimum voltage cannot exceed maximum voltage")


@dataclass(frozen=True)
class FrequencyBand:
    min: float
    max: float

    def __post_init__(self) -> None:
        if not math.isfinite(self.min) or not math.isfinite(self.max):
            raise ValueError("frequency limits must be finite")
        if self.min > self.max:
            raise ValueError("minimum frequency cannot exceed maximum frequency")


@dataclass(frozen=True)
class VoltageBandByKv:
    """Banda aplicable a un intervalo de tension nominal."""

    name: str
    band: VoltageBand
    min_kv: float | None = None
    max_kv: float | None = None
    min_inclusive: bool = True
    max_inclusive: bool = True

    def matches(self, kv: float) -> bool:
        value = float(kv)
        if not math.isfinite(value):
            return False
        if self.min_kv is not None:
            if self.min_inclusive and value < self.min_kv:
                return False
            if not self.min_inclusive and value <= self.min_kv:
                return False
        if self.max_kv is not None:
            if self.max_inclusive and value > self.max_kv:
                return False
            if not self.max_inclusive and value >= self.max_kv:
                return False
        return True


@dataclass(frozen=True)
class DynamicVoltageCriteria:
    """Limites temporales de recuperacion de tension."""

    threshold_pu: float
    max_duration_below_s: float
    post_event_min_pu: float | None = None
    note: str = ""

    def __post_init__(self) -> None:
        values = (self.threshold_pu, self.max_duration_below_s)
        if not all(math.isfinite(value) for value in values):
            raise ValueError("dynamic voltage criteria must be finite")
        if self.threshold_pu <= 0.0:
            raise ValueError("dynamic voltage threshold must be positive")
        if self.max_duration_below_s < 0.0:
            raise ValueError("maximum duration cannot be negative")
        if self.post_event_min_pu is not None:
            if not math.isfinite(self.post_event_min_pu):
                raise ValueError("post-event voltage limit must be finite")
            if self.post_event_min_pu <= 0.0:
                raise ValueError("post-event voltage limit must be positive")


@dataclass(frozen=True)
class OperatingCriteria:
    state: OperationalState
    label: str
    frequency: FrequencyBand
    voltage_default: VoltageBand
    voltage_by_kv: tuple[VoltageBandByKv, ...] = ()
    loading_line_max: float = 100.0
    loading_transformer_max: float = 100.0
    dynamic_voltage: DynamicVoltageCriteria | None = None
    normative: bool = True
    note: str = ""
    raw: dict[str, Any] = field(default_factory=dict, compare=False)

    def __post_init__(self) -> None:
        limits = (self.loading_line_max, self.loading_transformer_max)
        if not all(math.isfinite(value) and value >= 0.0 for value in limits):
            raise ValueError("loading limits must be finite and non-negative")

    def voltage_band(self, kv: float | None = None) -> VoltageBand:
        if kv is not None:
            for rule in self.voltage_by_kv:
                if rule.matches(kv):
                    return rule.band
        return self.voltage_default

    def loading_limit(self, element_class: str = "ElmLne") -> float:
        return (
            self.loading_transformer_max
            if _is_transformer(element_class)
            else self.loading_line_max
        )


@dataclass
class NormProfile:
    key: str
    label: str
    references: list[str] = field(default_factory=list)
    # Campos legados, sincronizados al cargar con los estados normal/N-1.
    freq_min: float = 59.5
    freq_max: float = 60.5
    v_normal: VoltageBand = field(default_factory=lambda: VoltageBand(0.95, 1.05))
    v_n1_default: VoltageBand = field(default_factory=lambda: VoltageBand(0.90, 1.05))
    v_n1_ge_200: VoltageBand | None = None
    v_n1_100_200: VoltageBand | None = None
    loading_normal_max: float = 100.0
    loading_line_n1_max: float = 100.0
    loading_tr_n1_max: float = 100.0
    planning_screen_threshold: float = 80.0
    states: dict[OperationalState, OperatingCriteria] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)

    def criteria(self, state: StateLike = OperationalState.NORMAL) -> OperatingCriteria:
        resolved = normalize_operational_state(state)
        criteria = self.states.get(resolved)
        if criteria is not None:
            return criteria
        return _criteria_from_legacy_profile(self, resolved)


def normalize_operational_state(state: StateLike) -> OperationalState:
    if isinstance(state, OperationalState):
        return state
    try:
        return OperationalState(str(state).strip().lower())
    except ValueError as exc:
        choices = ", ".join(item.value for item in OperationalState)
        raise ValueError(f"unknown operational state {state!r}; expected one of: {choices}") from exc


def _band(data: dict[str, Any] | None, default: VoltageBand) -> VoltageBand:
    if not data:
        return default
    return VoltageBand(float(data.get("min", default.min)), float(data.get("max", default.max)))


def _frequency_band(
    data: dict[str, Any] | None,
    default: FrequencyBand,
) -> FrequencyBand:
    if not data:
        return default
    return FrequencyBand(float(data.get("min", default.min)), float(data.get("max", default.max)))


def _is_transformer(element_class: str) -> bool:
    cls = (element_class or "").strip().lower()
    return cls.startswith("elmtr") or "trafo" in cls or "transformer" in cls


def _parse_voltage_rules(voltage: dict[str, Any]) -> tuple[VoltageBandByKv, ...]:
    result: list[VoltageBandByKv] = []
    for index, item in enumerate(voltage.get("by_nominal_kv") or []):
        if not isinstance(item, dict):
            continue
        band_data = item.get("band") if isinstance(item.get("band"), dict) else item
        result.append(
            VoltageBandByKv(
                name=str(item.get("name") or f"band_{index}"),
                band=_band(band_data, VoltageBand(0.90, 1.05)),
                min_kv=float(item["min_kv"]) if item.get("min_kv") is not None else None,
                max_kv=float(item["max_kv"]) if item.get("max_kv") is not None else None,
                min_inclusive=bool(item.get("min_inclusive", True)),
                max_inclusive=bool(item.get("max_inclusive", True)),
            )
        )

    # Compatibilidad con el esquema v1.
    if not result:
        if voltage.get("kv_ge_200"):
            result.append(
                VoltageBandByKv(
                    name="kv_ge_200_legacy",
                    min_kv=200.0,
                    band=_band(voltage.get("kv_ge_200"), VoltageBand(0.90, 1.075)),
                )
            )
        if voltage.get("kv_100_200"):
            result.append(
                VoltageBandByKv(
                    name="kv_100_200_legacy",
                    min_kv=100.0,
                    max_kv=200.0,
                    band=_band(voltage.get("kv_100_200"), VoltageBand(0.90, 1.10)),
                )
            )
    return tuple(result)


def _parse_dynamic(data: dict[str, Any] | None) -> DynamicVoltageCriteria | None:
    if not data:
        return None
    post = data.get("post_event_min_pu")
    return DynamicVoltageCriteria(
        threshold_pu=float(data.get("threshold_pu", 0.80)),
        max_duration_below_s=float(data.get("max_duration_below_s", 1.0)),
        post_event_min_pu=float(post) if post is not None else None,
        note=str(data.get("note") or ""),
    )


def _parse_operating_criteria(
    state: OperationalState,
    raw: dict[str, Any],
    fallback: OperatingCriteria,
) -> OperatingCriteria:
    voltage = raw.get("voltage_pu") or {}
    loading = raw.get("loading_pct") or {}
    return OperatingCriteria(
        state=state,
        label=str(raw.get("label") or state.value),
        frequency=_frequency_band(raw.get("frequency_hz"), fallback.frequency),
        voltage_default=_band(voltage.get("default"), fallback.voltage_default),
        voltage_by_kv=_parse_voltage_rules(voltage) or fallback.voltage_by_kv,
        loading_line_max=float(loading.get("line_max", fallback.loading_line_max)),
        loading_transformer_max=float(
            loading.get("transformer_max", fallback.loading_transformer_max)
        ),
        dynamic_voltage=_parse_dynamic(raw.get("dynamic_voltage")),
        normative=bool(raw.get("normative", fallback.normative)),
        note=str(raw.get("note") or ""),
        raw=raw,
    )


def _base_criteria(state: OperationalState) -> OperatingCriteria:
    return OperatingCriteria(
        state=state,
        label=state.value,
        frequency=FrequencyBand(59.5, 60.5),
        voltage_default=VoltageBand(0.95, 1.05),
    )


def _copy_criteria(
    source: OperatingCriteria,
    state: OperationalState,
    *,
    loading_line_max: float | None = None,
    loading_transformer_max: float | None = None,
) -> OperatingCriteria:
    return OperatingCriteria(
        state=state,
        label=state.value,
        frequency=source.frequency,
        voltage_default=source.voltage_default,
        voltage_by_kv=source.voltage_by_kv,
        loading_line_max=(
            source.loading_line_max if loading_line_max is None else loading_line_max
        ),
        loading_transformer_max=(
            source.loading_transformer_max
            if loading_transformer_max is None
            else loading_transformer_max
        ),
        normative=source.normative,
    )


def _complete_states(
    states: dict[OperationalState, OperatingCriteria],
    *,
    planning_threshold: float,
) -> dict[OperationalState, OperatingCriteria]:
    normal = states.get(OperationalState.NORMAL) or _base_criteria(OperationalState.NORMAL)
    n1 = states.get(OperationalState.CONTINGENCY_N1) or _copy_criteria(
        normal, OperationalState.CONTINGENCY_N1
    )
    complete = dict(states)
    complete[OperationalState.NORMAL] = normal
    complete[OperationalState.CONTINGENCY_N1] = n1
    for state in (
        OperationalState.DYNAMIC_CONTINGENCY,
        OperationalState.ALERT,
        OperationalState.EXCEPTIONAL,
    ):
        complete.setdefault(state, _copy_criteria(n1, state))
    complete.setdefault(
        OperationalState.PLANNING_SCREEN,
        _copy_criteria(
            normal,
            OperationalState.PLANNING_SCREEN,
            loading_line_max=planning_threshold,
            loading_transformer_max=planning_threshold,
        ),
    )
    return complete


def _states_from_v1(raw: dict[str, Any]) -> dict[OperationalState, OperatingCriteria]:
    voltage = raw.get("voltage_pu") or {}
    loading = raw.get("loading_pct") or {}
    frequency = _frequency_band(raw.get("frequency_hz"), FrequencyBand(59.5, 60.5))
    normal = OperatingCriteria(
        state=OperationalState.NORMAL,
        label="normal",
        frequency=frequency,
        voltage_default=_band(voltage.get("normal"), VoltageBand(0.95, 1.05)),
        loading_line_max=float(loading.get("normal_max", 100.0)),
        loading_transformer_max=float(loading.get("normal_max", 100.0)),
    )
    n1_voltage = voltage.get("contingency_n1") or {}
    n1 = OperatingCriteria(
        state=OperationalState.CONTINGENCY_N1,
        label="contingency_n1",
        frequency=frequency,
        voltage_default=_band(n1_voltage.get("default"), VoltageBand(0.90, 1.05)),
        voltage_by_kv=_parse_voltage_rules(n1_voltage),
        loading_line_max=float(loading.get("contingency_line_max", 100.0)),
        loading_transformer_max=float(loading.get("contingency_transformer_max", 100.0)),
    )
    threshold = float(loading.get("planning_screen_threshold", 80.0))
    return _complete_states(
        {
            OperationalState.NORMAL: normal,
            OperationalState.CONTINGENCY_N1: n1,
        },
        planning_threshold=threshold,
    )


def _states_from_v2(raw: dict[str, Any]) -> dict[OperationalState, OperatingCriteria]:
    raw_states = raw.get("operating_states") or {}
    states: dict[OperationalState, OperatingCriteria] = {}
    normal_raw = raw_states.get(OperationalState.NORMAL.value) or {}
    normal = _parse_operating_criteria(
        OperationalState.NORMAL,
        normal_raw,
        _base_criteria(OperationalState.NORMAL),
    )
    states[OperationalState.NORMAL] = normal

    n1_raw = raw_states.get(OperationalState.CONTINGENCY_N1.value) or {}
    n1 = _parse_operating_criteria(
        OperationalState.CONTINGENCY_N1,
        n1_raw,
        _copy_criteria(normal, OperationalState.CONTINGENCY_N1),
    )
    states[OperationalState.CONTINGENCY_N1] = n1
    for state in OperationalState:
        if state in states:
            continue
        state_raw = raw_states.get(state.value)
        if isinstance(state_raw, dict):
            fallback = normal if state is OperationalState.PLANNING_SCREEN else n1
            states[state] = _parse_operating_criteria(state, state_raw, fallback)

    planning_raw = raw_states.get(OperationalState.PLANNING_SCREEN.value) or {}
    planning_loading = planning_raw.get("loading_pct") or {}
    threshold = float(planning_loading.get("line_max", 80.0))
    return _complete_states(states, planning_threshold=threshold)


def _criteria_from_legacy_profile(
    profile: NormProfile,
    state: OperationalState,
) -> OperatingCriteria:
    normal = OperatingCriteria(
        state=OperationalState.NORMAL,
        label="normal",
        frequency=FrequencyBand(profile.freq_min, profile.freq_max),
        voltage_default=profile.v_normal,
        loading_line_max=profile.loading_normal_max,
        loading_transformer_max=profile.loading_normal_max,
    )
    rules: list[VoltageBandByKv] = []
    if profile.v_n1_ge_200:
        rules.append(
            VoltageBandByKv("kv_ge_200", profile.v_n1_ge_200, min_kv=200.0)
        )
    if profile.v_n1_100_200:
        rules.append(
            VoltageBandByKv(
                "kv_100_200", profile.v_n1_100_200, min_kv=100.0, max_kv=200.0
            )
        )
    n1 = OperatingCriteria(
        state=OperationalState.CONTINGENCY_N1,
        label="contingency_n1",
        frequency=normal.frequency,
        voltage_default=profile.v_n1_default,
        voltage_by_kv=tuple(rules),
        loading_line_max=profile.loading_line_n1_max,
        loading_transformer_max=profile.loading_tr_n1_max,
    )
    if state is OperationalState.NORMAL:
        return normal
    if state is OperationalState.PLANNING_SCREEN:
        return _copy_criteria(
            normal,
            state,
            loading_line_max=profile.planning_screen_threshold,
            loading_transformer_max=profile.planning_screen_threshold,
        )
    return _copy_criteria(n1, state)


def norms_path() -> Path:
    return app_config.CONFIG_DIR / "norms.yaml"


@lru_cache(maxsize=1)
def _read_norms_yaml() -> dict[str, Any] | None:
    """Lee y parsea ``norms.yaml`` una sola vez por proceso."""
    path = norms_path()
    if not path.is_file():
        return None
    parsed = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(parsed, dict):
        raise ValueError("config/norms.yaml must contain a mapping")
    return parsed


def clear_norms_cache() -> None:
    """Invalida la cache; util al cambiar configuracion durante pruebas."""
    _read_norms_yaml.cache_clear()


def load_norms(*, profile: str | None = None) -> NormProfile:
    data = _read_norms_yaml()
    if data is None:
        return NormProfile(key="fallback_ieee", label="Fallback +/-5% / 100%")

    env_profile = os.getenv("FLUJOS_NORMS_PROFILE", "").strip()
    requested = profile or env_profile or data.get("active_profile") or "peru_coes_pr08"
    profiles = data.get("profiles") or {}
    key = str(requested)
    if key not in profiles:
        key = "ieee_iec_planning" if "ieee_iec_planning" in profiles else key
    raw = profiles.get(key) or {}
    states = (
        _states_from_v2(raw)
        if isinstance(raw.get("operating_states"), dict)
        else _states_from_v1(raw)
    )
    normal = states[OperationalState.NORMAL]
    n1 = states[OperationalState.CONTINGENCY_N1]
    planning = states[OperationalState.PLANNING_SCREEN]
    return NormProfile(
        key=key,
        label=str(raw.get("label") or key),
        references=list(raw.get("references") or []),
        freq_min=normal.frequency.min,
        freq_max=normal.frequency.max,
        v_normal=normal.voltage_default,
        v_n1_default=n1.voltage_default,
        v_n1_ge_200=n1.voltage_band(220.0),
        v_n1_100_200=n1.voltage_band(138.0),
        loading_normal_max=normal.loading_line_max,
        loading_line_n1_max=n1.loading_line_max,
        loading_tr_n1_max=n1.loading_transformer_max,
        planning_screen_threshold=planning.loading_line_max,
        states=states,
        raw=raw,
    )


def geography_settings() -> dict[str, Any]:
    data = _read_norms_yaml()
    if data is None:
        return {}
    return dict(data.get("geography") or {})


def operating_criteria_for(
    profile: NormProfile | None = None,
    *,
    state: StateLike = OperationalState.NORMAL,
) -> OperatingCriteria:
    return (profile or load_norms()).criteria(state)


def _resolve_state(
    state: StateLike | None,
    contingency: bool | None,
) -> OperationalState:
    if state is None:
        return (
            OperationalState.CONTINGENCY_N1
            if contingency
            else OperationalState.NORMAL
        )
    resolved = normalize_operational_state(state)
    if contingency is True and resolved is OperationalState.NORMAL:
        raise ValueError("state='normal' conflicts with contingency=True")
    return resolved


def _is_contingency_state(state: OperationalState) -> bool:
    return state in {
        OperationalState.CONTINGENCY_N1,
        OperationalState.DYNAMIC_CONTINGENCY,
        OperationalState.EXCEPTIONAL,
    }


def voltage_band_for(
    profile: NormProfile,
    *,
    contingency: bool | None = None,
    kv: float | None = None,
    state: StateLike | None = None,
) -> VoltageBand:
    resolved = _resolve_state(state, contingency)
    return profile.criteria(resolved).voltage_band(kv)


def check_voltage(
    u_pu: float,
    profile: NormProfile | None = None,
    *,
    contingency: bool | None = None,
    kv: float | None = None,
    state: StateLike | None = None,
) -> dict[str, Any]:
    p = profile or load_norms()
    resolved = _resolve_state(state, contingency)
    criteria = p.criteria(resolved)
    band = criteria.voltage_band(kv)
    value = float(u_pu)
    ok = math.isfinite(value) and band.min <= value <= band.max
    return {
        "ok": ok,
        "u_pu": value,
        "min": band.min,
        "max": band.max,
        "nominal_kv": kv,
        "profile": p.key,
        "operational_state": resolved.value,
        "contingency": _is_contingency_state(resolved),
        "normative": criteria.normative,
        "norm_ref": p.references[:1],
    }


def check_frequency(
    frequency_hz: float,
    profile: NormProfile | None = None,
    *,
    state: StateLike = OperationalState.NORMAL,
) -> dict[str, Any]:
    p = profile or load_norms()
    resolved = normalize_operational_state(state)
    criteria = p.criteria(resolved)
    value = float(frequency_hz)
    band = criteria.frequency
    ok = math.isfinite(value) and band.min <= value <= band.max
    return {
        "ok": ok,
        "frequency_hz": value,
        "min": band.min,
        "max": band.max,
        "profile": p.key,
        "operational_state": resolved.value,
        "normative": criteria.normative,
        "norm_ref": p.references[:1],
    }


def check_loading(
    loading_pct: float,
    profile: NormProfile | None = None,
    *,
    element_class: str = "ElmLne",
    contingency: bool | None = None,
    state: StateLike | None = None,
) -> dict[str, Any]:
    p = profile or load_norms()
    resolved = _resolve_state(state, contingency)
    criteria = p.criteria(resolved)
    limit = criteria.loading_limit(element_class)
    value = float(loading_pct)
    ok = math.isfinite(value) and value <= limit + 1e-9
    return {
        "ok": ok,
        "loading_pct": value,
        "limit_pct": float(limit),
        "profile": p.key,
        "operational_state": resolved.value,
        "contingency": _is_contingency_state(resolved),
        "normative": criteria.normative,
        "screen_threshold": p.planning_screen_threshold,
    }


def check_dynamic_voltage(
    minimum_u_pu: float,
    duration_below_threshold_s: float,
    profile: NormProfile | None = None,
    *,
    post_event_u_pu: float | None = None,
    state: StateLike = OperationalState.DYNAMIC_CONTINGENCY,
) -> dict[str, Any]:
    """Evalua la duracion de una depresion y, si aplica, su recuperacion.

    ``duration_below_threshold_s`` debe calcularse respecto del umbral devuelto
    en ``threshold_pu``. Si el estado exige tension post-evento, omitirla deja
    la evaluacion incompleta y por tanto ``ok=False``.
    """
    p = profile or load_norms()
    resolved = normalize_operational_state(state)
    criteria = p.criteria(resolved)
    dynamic = criteria.dynamic_voltage
    if dynamic is None:
        raise ValueError(f"state {resolved.value!r} has no dynamic voltage criteria")

    minimum = float(minimum_u_pu)
    duration = float(duration_below_threshold_s)
    if not math.isfinite(minimum):
        raise ValueError("minimum voltage must be finite")
    if not math.isfinite(duration) or duration < 0.0:
        raise ValueError("duration below threshold must be finite and non-negative")

    dip_ok = (
        minimum >= dynamic.threshold_pu
        or duration <= dynamic.max_duration_below_s + 1e-12
    )
    post_required = dynamic.post_event_min_pu is not None
    post_ok: bool | None = None
    if post_event_u_pu is not None:
        post = float(post_event_u_pu)
        if not math.isfinite(post):
            raise ValueError("post-event voltage must be finite")
        post_ok = dynamic.post_event_min_pu is None or post >= dynamic.post_event_min_pu
    complete = not post_required or post_event_u_pu is not None
    violations: list[str] = []
    if not dip_ok:
        violations.append(
            f"voltage remained below {dynamic.threshold_pu} pu for {duration} s "
            f"(maximum {dynamic.max_duration_below_s} s)"
        )
    if post_required and post_event_u_pu is None:
        violations.append("post-event voltage is required")
    elif post_ok is False:
        violations.append(
            f"post-event voltage {post_event_u_pu} pu is below "
            f"{dynamic.post_event_min_pu} pu"
        )
    return {
        "ok": complete and dip_ok and post_ok is not False,
        "data_complete": complete,
        "minimum_u_pu": minimum,
        "duration_below_threshold_s": duration,
        "threshold_pu": dynamic.threshold_pu,
        "max_duration_below_s": dynamic.max_duration_below_s,
        "post_event_u_pu": post_event_u_pu,
        "post_event_min_pu": dynamic.post_event_min_pu,
        "dip_ok": dip_ok,
        "post_event_ok": post_ok,
        "profile": p.key,
        "operational_state": resolved.value,
        "violations": violations,
    }


def evaluate_records_against_norms(
    records: list[dict[str, Any]],
    profile: NormProfile | None = None,
    *,
    contingency: bool | None = None,
    state: StateLike | None = None,
) -> dict[str, Any]:
    """Evalua tensiones, frecuencia y carga de registros tabulares."""
    p = profile or load_norms()
    resolved = _resolve_state(state, contingency)
    criteria = p.criteria(resolved)
    violations: list[str] = []
    n_voltage = n_loading = n_frequency = 0
    for record in records:
        if not isinstance(record, dict):
            continue
        name = str(record.get("element") or "?")
        kv_raw = record.get("nominal_kv", record.get("kv"))
        kv = float(kv_raw) if isinstance(kv_raw, (int, float)) else None
        voltage = record.get("u_pu")
        if isinstance(voltage, (int, float)) and voltage != 0.0:
            check = check_voltage(float(voltage), p, kv=kv, state=resolved)
            if not check["ok"]:
                n_voltage += 1
                violations.append(
                    f"NORM[{p.key}/{resolved.value}] tension {name}: {voltage} pu "
                    f"fuera de [{check['min']},{check['max']}]"
                )
        loading = record.get("loading_pct")
        if isinstance(loading, (int, float)):
            check = check_loading(
                float(loading),
                p,
                element_class=str(record.get("class") or ""),
                state=resolved,
            )
            if not check["ok"]:
                n_loading += 1
                violations.append(
                    f"NORM[{p.key}/{resolved.value}] loading {name}: {loading}% "
                    f"> {check['limit_pct']}%"
                )
        frequency = record.get("frequency_hz", record.get("f_hz"))
        if isinstance(frequency, (int, float)):
            check = check_frequency(float(frequency), p, state=resolved)
            if not check["ok"]:
                n_frequency += 1
                violations.append(
                    f"NORM[{p.key}/{resolved.value}] frecuencia {name}: {frequency} Hz "
                    f"fuera de [{check['min']},{check['max']}]"
                )
    return {
        "profile": p.key,
        "label": p.label,
        "operational_state": resolved.value,
        "normative": criteria.normative,
        "references": p.references,
        "n_voltage_violations": n_voltage,
        "n_loading_violations": n_loading,
        "n_frequency_violations": n_frequency,
        "violations": violations,
        "compliant": len(violations) == 0,
    }


__all__ = [
    "DynamicVoltageCriteria",
    "FrequencyBand",
    "NormProfile",
    "OperatingCriteria",
    "OperatingState",
    "OperationalState",
    "VoltageBand",
    "VoltageBandByKv",
    "check_dynamic_voltage",
    "check_frequency",
    "check_loading",
    "check_voltage",
    "clear_norms_cache",
    "evaluate_records_against_norms",
    "geography_settings",
    "load_norms",
    "normalize_operational_state",
    "operating_criteria_for",
    "voltage_band_for",
]
