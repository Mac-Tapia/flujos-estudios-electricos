"""Backend abierto pandapower con importacion opcional y resultados neutrales."""

from __future__ import annotations

from typing import Any

from flujos.solvers.base import BusResult, LineResult, NetworkModel, PowerFlowResult


class PandapowerUnavailableError(RuntimeError):
    pass


class PandapowerSolver:
    name = "pandapower"

    def __init__(self, *, algorithm: str = "nr", max_iteration: int = 20) -> None:
        self.algorithm = algorithm
        self.max_iteration = max_iteration

    @staticmethod
    def _module() -> Any:
        try:
            import pandapower as pp
        except ImportError as exc:
            raise PandapowerUnavailableError(
                "pandapower no esta instalado; use pip install -e '.[open-grid]'"
            ) from exc
        return pp

    def solve_power_flow(self, model: NetworkModel) -> PowerFlowResult:
        model.validate()
        pp = self._module()
        net = pp.create_empty_network(name=model.name, f_hz=model.frequency_hz)
        bus_index = {
            bus.id: pp.create_bus(net, vn_kv=bus.nominal_kv, name=bus.id) for bus in model.buses
        }
        line_index: dict[str, int] = {}
        for line in model.lines:
            line_index[line.id] = pp.create_line_from_parameters(
                net,
                from_bus=bus_index[line.from_bus],
                to_bus=bus_index[line.to_bus],
                length_km=line.length_km,
                r_ohm_per_km=line.r_ohm_per_km,
                x_ohm_per_km=line.x_ohm_per_km,
                c_nf_per_km=line.c_nf_per_km,
                max_i_ka=line.max_current_ka,
                name=line.id,
                in_service=line.in_service,
            )
        for transformer in model.transformers:
            pp.create_transformer_from_parameters(
                net,
                hv_bus=bus_index[transformer.hv_bus],
                lv_bus=bus_index[transformer.lv_bus],
                sn_mva=transformer.sn_mva,
                vn_hv_kv=next(
                    bus.nominal_kv for bus in model.buses if bus.id == transformer.hv_bus
                ),
                vn_lv_kv=next(
                    bus.nominal_kv for bus in model.buses if bus.id == transformer.lv_bus
                ),
                vk_percent=transformer.vk_percent,
                vkr_percent=transformer.vkr_percent,
                pfe_kw=0.0,
                i0_percent=0.0,
                name=transformer.id,
                in_service=transformer.in_service,
            )
        for load in model.loads:
            pp.create_load(
                net,
                bus=bus_index[load.bus],
                p_mw=load.p_mw,
                q_mvar=load.q_mvar,
                name=load.id,
                in_service=load.in_service,
            )
        for generator in model.generators:
            pp.create_gen(
                net,
                bus=bus_index[generator.bus],
                p_mw=generator.p_mw,
                vm_pu=generator.vm_pu,
                name=generator.id,
                in_service=generator.in_service,
            )
        for grid in model.external_grids:
            pp.create_ext_grid(
                net,
                bus=bus_index[grid.bus],
                vm_pu=grid.vm_pu,
                va_degree=grid.angle_deg,
            )
        pp.runpp(
            net,
            algorithm=self.algorithm,
            max_iteration=self.max_iteration,
            calculate_voltage_angles=True,
            init="auto",
        )
        buses = tuple(
            BusResult(
                bus_id=bus.id,
                voltage_pu=float(net.res_bus.at[index, "vm_pu"]),
                angle_deg=float(net.res_bus.at[index, "va_degree"]),
            )
            for bus, index in ((bus, bus_index[bus.id]) for bus in model.buses)
        )
        lines = tuple(
            LineResult(
                line_id=line.id,
                loading_percent=float(net.res_line.at[line_index[line.id], "loading_percent"]),
            )
            for line in model.lines
        )
        return PowerFlowResult(
            solver=self.name,
            converged=bool(net.converged),
            buses=buses,
            lines=lines,
            metadata={"algorithm": self.algorithm, "pandapower_version": str(pp.__version__)},
        )
