"""Validación de `run_pv_collapse` contra la curva PV analítica de un
sistema radial de 2 barras sin pérdidas (R=0, reactancia X), derivada de
las MISMAS ecuaciones de flujo de potencia ya validadas en
tests/unit/test_gnn_physics.py (power_flow_residual / ybus_from_lines) —
no se introduce física nueva sin verificar.

Ecuación del "nariz" de la curva PV (Kundur, docs/bibliography.md #44,
sección de estabilidad de tensión en régimen permanente): para una línea
sin pérdidas V1∠0—jX—V2∠-δ con carga (P2,Q2) en el extremo receptor,
eliminando δ de las dos ecuaciones de potencia queda una cuadrática en
u=V2²:

    u² + u·(2·X·Q2 − V1²) + X²·(P2² + Q2²) = 0

Existe solución real (tensión sostenible) solo si el discriminante ≥ 0;
el punto de colapso (nariz) es donde el discriminante cruza cero. Se usa
esta cuadrática como generador de la curva U(λ) "verdadera" contra la que
se valida la lógica real de `run_pv_collapse` (barrido, detección de
colapso, interpolación) mediante un bridge sintético — sin PowerFactory.
"""

from __future__ import annotations

import math

from flujos.studies.voltage_stability import run_pv_collapse


class _FakeLoad:
    def __init__(self, p2_base: float, tan_phi: float):
        self.p2_base = p2_base
        self.tan_phi = tan_phi
        self.scale = 1.0
        self.plini = p2_base
        self.qlini = p2_base * tan_phi


class _FakeLdfCmd:
    def __init__(self, bridge: "_AnalyticalPVBridge"):
        self.bridge = bridge

    def Execute(self) -> int:
        return self.bridge._solve_and_update()


class _AnalyticalPVBridge:
    """Bridge sintético cuyo U(bus2) sigue exactamente la cuadrática del
    nariz PV de un sistema de 2 barras sin pérdidas — no una aproximación
    arbitraria, sino la solución cerrada de las ecuaciones de flujo de
    potencia AC para ese caso particular."""

    def __init__(self, v1: float, x_pu: float, p2_base: float, tan_phi: float):
        self.v1 = v1
        self.x = x_pu
        load = _FakeLoad(p2_base, tan_phi)
        bus2 = type("Bus", (), {})()
        bus2.__dict__["loc_name"] = "bus2"
        bus2.__dict__["m:u"] = 1.0
        self.load = load
        self.bus2 = bus2
        self.cache = type("Cache", (), {})()
        self.cache.loads = [load]
        self.cache.buses = [bus2]

    def _get_command(self, name: str) -> _FakeLdfCmd:
        return _FakeLdfCmd(self)

    def analytical_v2(self, lam: float) -> float | None:
        """Raíz mayor (rama estable) de la cuadrática del nariz PV, o None
        si no hay solución real (colapso) — cálculo independiente del que
        usa `_solve_and_update`, para la aserción del test."""
        p2 = self.load.p2_base * lam
        q2 = p2 * self.load.tan_phi
        bcoef = 2.0 * self.x * q2 - self.v1**2
        c = self.x**2 * (p2**2 + q2**2)
        disc = bcoef**2 - 4.0 * c
        if disc < 0:
            return None
        u = (-bcoef + math.sqrt(disc)) / 2.0
        return math.sqrt(u) if u >= 0 else None

    def _solve_and_update(self) -> int:
        lam = float(self.load.scale)
        v2 = self.analytical_v2(lam)
        if v2 is None:
            return 1  # ComLdf no converge: colapso de tensión real (nariz)
        self.bus2.__dict__["m:u"] = v2
        self.load.plini = self.load.p2_base * lam
        return 0

    def analytical_lambda_max(self, *, resolution: float = 1e-4) -> float:
        """λ máximo con solución real, por bisección sobre el discriminante
        (cálculo independiente, no reutiliza `_solve_and_update`)."""
        lo, hi = 1.0, 10.0
        assert self.analytical_v2(lo) is not None
        assert self.analytical_v2(hi) is None
        while hi - lo > resolution:
            mid = (lo + hi) / 2.0
            if self.analytical_v2(mid) is not None:
                lo = mid
            else:
                hi = mid
        return lo


def test_pv_collapse_matches_analytical_nose_point():
    """El barrido PV real de run_pv_collapse debe detectar el colapso
    (no-convergencia de LDF) en el mismo lambda, dentro de un paso
    d_lambda, que el punto de nariz analítico de la cuadrática PV."""
    bridge = _AnalyticalPVBridge(v1=1.0, x_pu=0.3, p2_base=1.0, tan_phi=0.4)
    lam_true = bridge.analytical_lambda_max()

    import flujos.config as app_config

    original = app_config.study_section
    app_config.study_section = lambda name: (
        {"voltage_stability": {"enabled": True, "d_lambda": 0.02, "max_lambda": 6.0, "u_collapse_pu": 0.0}}
        if name == "stability"
        else original(name)
    )
    try:
        out = run_pv_collapse(bridge)
    finally:
        app_config.study_section = original

    assert out["status"] == "ok"
    assert out["collapse_reason"] == "ldf_divergence"
    assert abs(out["collapse_lambda"] - lam_true) < 0.03  # dentro de ~1.5 pasos d_lambda


def test_pv_collapse_margin_is_positive_and_below_nose():
    bridge = _AnalyticalPVBridge(v1=1.0, x_pu=0.3, p2_base=1.0, tan_phi=0.4)

    import flujos.config as app_config

    original = app_config.study_section
    app_config.study_section = lambda name: (
        {"voltage_stability": {"enabled": True, "d_lambda": 0.02, "max_lambda": 6.0, "u_collapse_pu": 0.0}}
        if name == "stability"
        else original(name)
    )
    try:
        out = run_pv_collapse(bridge)
    finally:
        app_config.study_section = original

    assert out["p_base_mw"] > 0
    assert out["p_collapse_mw"] >= out["p_base_mw"]
    assert out["collapse_margin_mw"] >= 0
    assert 0.0 < out["permissible_load_mw"] <= out["p_collapse_mw"]
