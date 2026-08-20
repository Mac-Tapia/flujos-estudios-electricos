"""Backend GridLAB-D aislado por proceso para flujo trifasico balanceado inicial."""

from __future__ import annotations

import csv
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

from flujos.solvers.base import BusResult, NetworkModel, PowerFlowResult


class GridlabdUnavailableError(RuntimeError):
    pass


class GridlabdExecutionError(RuntimeError):
    pass


def _complex_glm(real: float, imag: float) -> str:
    sign = "+" if imag >= 0 else "-"
    return f"{real:.12g}{sign}{abs(imag):.12g}j"


def _balanced_voltages(v_ln: float, angle_deg: float) -> tuple[complex, complex, complex]:
    return tuple(
        complex(
            v_ln * math.cos(math.radians(angle_deg + shift)),
            v_ln * math.sin(math.radians(angle_deg + shift)),
        )
        for shift in (0.0, -120.0, 120.0)
    )  # type: ignore[return-value]


class GridlabdSolver:
    """Genera un GLM sin interpolar identificadores externos y ejecuta GridLAB-D."""

    name = "gridlab-d"

    def __init__(self, *, executable: str = "gridlabd", timeout_seconds: int = 60) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        resolved = shutil.which(executable)
        if resolved is None:
            raise GridlabdUnavailableError(f"GridLAB-D executable not found: {executable}")
        self.executable = resolved
        self.timeout_seconds = timeout_seconds

    def _glm(self, model: NetworkModel, voltage_file: str) -> tuple[str, dict[str, str]]:
        model.validate()
        names = {bus.id: f"bus_{index}" for index, bus in enumerate(model.buses)}
        lines = [
            "module powerflow { solver_method NR; };",
            "clock { timezone UTC0; starttime '2020-01-01 00:00:00'; "
            "stoptime '2020-01-01 00:00:01'; };",
        ]
        grids = {grid.bus: grid for grid in model.external_grids}
        for bus in model.buses:
            grid = grids.get(bus.id)
            v_ln = bus.nominal_kv * 1000.0 / math.sqrt(3.0)
            angle = grid.angle_deg if grid else 0.0
            va, vb, vc = _balanced_voltages(v_ln * (grid.vm_pu if grid else 1.0), angle)
            props = [
                f"name {names[bus.id]};",
                "phases ABCN;",
                f"nominal_voltage {v_ln:.12g} V;",
            ]
            if grid:
                props.extend(
                    [
                        "bustype SWING;",
                        f"voltage_A {_complex_glm(va.real, va.imag)} V;",
                        f"voltage_B {_complex_glm(vb.real, vb.imag)} V;",
                        f"voltage_C {_complex_glm(vc.real, vc.imag)} V;",
                    ]
                )
            lines.append("object node { " + " ".join(props) + " };")
        for index, line in enumerate(model.lines):
            cfg = f"line_cfg_{index}"
            z = complex(line.r_ohm_per_km, line.x_ohm_per_km)
            z_text = _complex_glm(z.real, z.imag)
            lines.append(
                "object line_configuration { "
                f"name {cfg}; z11 {z_text} ohm/km; z22 {z_text} ohm/km; "
                f"z33 {z_text} ohm/km; }};"
            )
            status = "CLOSED" if line.in_service else "OPEN"
            lines.append(
                "object overhead_line { "
                f"name line_{index}; from {names[line.from_bus]}; to {names[line.to_bus]}; "
                f"phases ABCN; length {line.length_km:.12g} km; configuration {cfg}; "
                f"status {status}; }};"
            )
        for index, transformer in enumerate(model.transformers):
            hv = next(bus.nominal_kv for bus in model.buses if bus.id == transformer.hv_bus)
            lv = next(bus.nominal_kv for bus in model.buses if bus.id == transformer.lv_bus)
            resistance = transformer.vkr_percent / 100.0
            reactance = math.sqrt(max((transformer.vk_percent / 100.0) ** 2 - resistance**2, 0.0))
            status = "CLOSED" if transformer.in_service else "OPEN"
            lines.append(
                "object transformer_configuration { "
                f"name transformer_cfg_{index}; connect_type WYE_WYE; "
                f"primary_voltage {hv * 1000:.12g} V; secondary_voltage {lv * 1000:.12g} V; "
                f"power_rating {transformer.sn_mva * 1_000_000:.12g} VA; "
                f"resistance {resistance:.12g}; reactance {reactance:.12g}; }};"
            )
            lines.append(
                "object transformer { "
                f"name transformer_{index}; from {names[transformer.hv_bus]}; "
                f"to {names[transformer.lv_bus]}; phases ABCN; status {status}; "
                f"configuration transformer_cfg_{index}; }};"
            )
        for index, load in enumerate(model.loads):
            if not load.in_service:
                continue
            power = complex(load.p_mw, load.q_mvar) * (1_000_000.0 / 3.0)
            power_text = _complex_glm(power.real, power.imag)
            lines.append(
                "object load { "
                f"name load_{index}; parent {names[load.bus]}; phases ABCN; "
                f"nominal_voltage {next(b.nominal_kv for b in model.buses if b.id == load.bus) * 1000 / math.sqrt(3):.12g} V; "
                f"constant_power_A {power_text} VA; constant_power_B {power_text} VA; "
                f"constant_power_C {power_text} VA; }};"
            )
        lines.append(f'object voltdump {{ filename "{voltage_file}"; mode POLAR; }};')
        return "\n".join(lines) + "\n", names

    @staticmethod
    def _parse_voltages(
        path: Path, model: NetworkModel, names: dict[str, str]
    ) -> tuple[BusResult, ...]:
        reverse = {value: key for key, value in names.items()}
        nominal = {bus.id: bus.nominal_kv * 1000.0 / math.sqrt(3.0) for bus in model.buses}
        results: list[BusResult] = []
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            for row in csv.reader(stream):
                if not row:
                    continue
                key = row[0].strip().strip('"')
                bus_id = reverse.get(key)
                if bus_id is None:
                    continue
                numbers = [float(value.strip()) for value in row[1:7]]
                magnitude_a, angle_a = numbers[0], math.degrees(numbers[1])
                results.append(BusResult(bus_id, magnitude_a / nominal[bus_id], angle_a))
        if len(results) != len(model.buses):
            raise GridlabdExecutionError(
                f"incomplete voltage output: {len(results)}/{len(model.buses)} buses"
            )
        order = {bus.id: index for index, bus in enumerate(model.buses)}
        return tuple(sorted(results, key=lambda item: order[item.bus_id]))

    def solve_power_flow(self, model: NetworkModel) -> PowerFlowResult:
        with tempfile.TemporaryDirectory(prefix="flujos-gridlabd-") as raw_dir:
            workdir = Path(raw_dir)
            glm_path = workdir / "network.glm"
            voltage_path = workdir / "voltages.csv"
            glm, names = self._glm(model, voltage_path.name)
            glm_path.write_text(glm, encoding="ascii")
            try:
                completed = subprocess.run(
                    [self.executable, "--quiet", glm_path.name],
                    cwd=workdir,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_seconds,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise GridlabdExecutionError("GridLAB-D timed out") from exc
            if completed.returncode != 0 or not voltage_path.is_file():
                detail = (completed.stderr or completed.stdout).strip()[-2000:]
                raise GridlabdExecutionError(
                    f"GridLAB-D failed with code {completed.returncode}: {detail}"
                )
            buses = self._parse_voltages(voltage_path, model, names)
            version = subprocess.run(
                [self.executable, "--version"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            ).stdout.strip()
            return PowerFlowResult(
                solver=self.name,
                converged=True,
                buses=buses,
                lines=(),
                metadata={
                    "version": version,
                    "model_scope": "balanced ABCN; no transformers/regulators yet",
                },
            )
